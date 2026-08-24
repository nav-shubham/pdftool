"""Core merge engine for combining PDFs with pikepdf."""

import uuid
from pathlib import Path
import pikepdf
from rich.console import Console
from rich.prompt import Confirm
from rich.table import Table

from pdftool.core.input_resolution import (
    default_label_for_file,
    expand_input_spec,
    parse_input_token,
    parse_page_spec,
)
from pdftool.core.options import MergeOptions, MergeResult, ResolvedPage
from pdftool.utils import get_console, human_readable_size


def open_pdf_safely(file_path: Path, input_password: str | None = None) -> pikepdf.Pdf:
    """Open a PDF safely: try unauthenticated first, retry with input_password on PasswordError."""
    try:
        return pikepdf.open(file_path)
    except pikepdf.PasswordError:
        if input_password:
            try:
                return pikepdf.open(file_path, password=input_password)
            except pikepdf.PasswordError as pe:
                raise ValueError(
                    f"File '{file_path}' is encrypted and the provided password was incorrect."
                ) from pe
        else:
            raise ValueError(
                f"File '{file_path}' is encrypted, but no password was provided (--input-password)."
            )
    except pikepdf.PdfError as pde:
        raise ValueError(f"Failed to read PDF '{file_path}': {pde}") from pde


def plan_merge(
    options: MergeOptions,
) -> tuple[list[ResolvedPage], list[tuple[str, int]], list[Path]]:
    """Resolve and plan the merge operation.

    Returns:
    - resolved_pages: list of ResolvedPage items in output order
    - bookmarks: list of (bookmark_label, 0-indexed_first_page)
    - unique_input_files: list of unique Path objects accessed
    """
    if not options.inputs:
        raise ValueError("No input files or patterns provided.")

    if options.bookmarks and options.interleave:
        raise ValueError(
            "--bookmarks and --interleave cannot be used together (sections are not contiguous under interleave)."
        )

    # 1. Parse and expand each top-level input
    # Each top-level input produces a stream of pages
    top_level_streams: list[list[tuple[Path, int, str | None]]] = []
    top_level_labels: list[str | None] = []
    unique_files: set[Path] = set()

    for raw_token in options.inputs:
        spec = parse_input_token(raw_token)
        expanded = expand_input_spec(
            spec, sort_mode=options.sort, recursive=options.recursive
        )

        stream_pages: list[tuple[Path, int, str | None]] = []
        group_label: str | None = spec.label

        for file_path, pagespec, _ in expanded:
            unique_files.add(file_path)
            # Open safely to get page count
            with open_pdf_safely(file_path, options.input_password) as src:
                total_pages = len(src.pages)

            page_indices = parse_page_spec(pagespec, total_pages, str(file_path))
            for idx in page_indices:
                stream_pages.append((file_path, idx, None))

        if not stream_pages:
            raise ValueError(f"No pages resolved for input token: '{raw_token}'")

        if group_label is None and expanded:
            group_label = default_label_for_file(expanded[0][0])

        top_level_streams.append(stream_pages)
        top_level_labels.append(group_label)

    # 2. Build output sequence: sequential vs interleave
    ordered_items: list[tuple[Path, int, str | None]] = []
    bookmarks: list[tuple[str, int]] = []

    if options.interleave:
        max_stream_len = max(len(s) for s in top_level_streams)
        for round_idx in range(max_stream_len):
            for stream in top_level_streams:
                if round_idx < len(stream):
                    ordered_items.append(stream[round_idx])
    else:
        # Sequential
        for group_idx, stream in enumerate(top_level_streams):
            if stream:
                first_page_out_idx = len(ordered_items)
                lbl = top_level_labels[group_idx]
                if options.bookmarks and lbl:
                    bookmarks.append((lbl, first_page_out_idx))
                ordered_items.extend(stream)

    # 3. Create ResolvedPage objects
    resolved_pages: list[ResolvedPage] = []
    bookmark_map = {page_idx: label for label, page_idx in bookmarks}

    for out_idx, (src_file, src_page_idx, _) in enumerate(ordered_items):
        resolved_pages.append(
            ResolvedPage(
                output_page_num=out_idx + 1,
                source_file=str(src_file),
                source_page_num=src_page_idx + 1,
                source_page_idx=src_page_idx,
                bookmark_label=bookmark_map.get(out_idx),
            )
        )

    return resolved_pages, bookmarks, list(unique_files)


def execute(options: MergeOptions, console: Console | None = None) -> MergeResult:
    """Execute merge operation according to MergeOptions.

    Single entry point for CLI flag mode, interactive mode, and batch manifest mode.
    """
    if console is None:
        console = get_console()

    # Fast validation
    if not options.dry_run and not options.output:
        raise ValueError("Output file path is required when not in --dry-run mode.")

    # Plan merge
    resolved_pages, bookmarks, unique_files = plan_merge(options)

    if not resolved_pages:
        raise ValueError("Merge plan yielded zero pages.")

    # Handle Dry-Run
    if options.dry_run:
        table = Table(title="Merge Plan (Dry Run)", show_header=True, header_style="bold cyan")
        table.add_column("Output Page #", justify="right", style="green")
        table.add_column("Source File", style="white")
        table.add_column("Source Page #", justify="right", style="cyan")
        table.add_column("Bookmark (TOC)", style="magenta")

        for p in resolved_pages:
            table.add_row(
                str(p.output_page_num),
                p.source_file,
                str(p.source_page_num),
                p.bookmark_label or "",
            )

        console.print(table)
        console.print(
            f"[bold green]Dry run complete:[/bold green] {len(unique_files)} input file(s) -> {len(resolved_pages)} output page(s). No files written."
        )
        return MergeResult(
            success=True,
            output_path=options.output,
            total_input_files=len(unique_files),
            total_output_pages=len(resolved_pages),
        )

    # Check output file overwrite
    out_path = Path(options.output).resolve()
    if out_path.exists() and not options.yes:
        if console.is_interactive:
            if not Confirm.ask(f"[yellow]Output file '{out_path}' already exists. Overwrite?[/yellow]", console=console):
                console.print("[red]Merge aborted by user.[/red]")
                return MergeResult(
                    success=False,
                    output_path=str(out_path),
                    error_message=f"Output file '{out_path}' already exists and overwrite was declined.",
                )
        else:
            raise FileExistsError(
                f"Output file '{out_path}' already exists. Use -y / --yes to overwrite."
            )

    # Execute PDF Merge
    out_pdf = pikepdf.Pdf.new()
    temp_file: Path | None = None

    try:
        # Group consecutive pages from the same source file to minimize open/close overhead
        consecutive_batches: list[tuple[Path, list[int]]] = []
        for page in resolved_pages:
            src_p = Path(page.source_file)
            if consecutive_batches and consecutive_batches[-1][0] == src_p:
                consecutive_batches[-1][1].append(page.source_page_idx)
            else:
                consecutive_batches.append((src_p, [page.source_page_idx]))

        for src_path, page_indices in consecutive_batches:
            with open_pdf_safely(src_path, options.input_password) as src:
                out_pdf.pages.extend(src.pages[i] for i in page_indices)

        # Add Bookmarks / TOC
        if options.bookmarks and bookmarks:
            with out_pdf.open_outline() as outline:
                for label, first_page_0indexed in bookmarks:
                    outline.root.append(pikepdf.OutlineItem(label, first_page_0indexed))

        # Handle Metadata
        # 1. Inherit from first input if not disabled
        if not options.no_inherit_metadata and unique_files:
            first_input_file = Path(resolved_pages[0].source_file)
            try:
                with open_pdf_safely(first_input_file, options.input_password) as first_src:
                    if first_src.docinfo:
                        for key in ["/Title", "/Author", "/Subject", "/Keywords"]:
                            if key in first_src.docinfo and first_src.docinfo[key] is not None:
                                out_pdf.docinfo[key] = str(first_src.docinfo[key])
            except Exception:
                pass

        # 2. Explicit metadata overrides
        if options.title is not None:
            out_pdf.docinfo["/Title"] = str(options.title)
        if options.author is not None:
            out_pdf.docinfo["/Author"] = str(options.author)
        if options.subject is not None:
            out_pdf.docinfo["/Subject"] = str(options.subject)
        if options.keywords is not None:
            out_pdf.docinfo["/Keywords"] = str(options.keywords)

        # Prepare save directory and atomic temp file
        out_dir = out_path.parent
        out_dir.mkdir(parents=True, exist_ok=True)
        temp_file = out_dir / f".{out_path.name}.{uuid.uuid4().hex[:8]}.tmp"

        save_kwargs = {}

        # Handle Encryption
        if options.output_password:
            owner_pwd = (
                options.owner_password
                if options.owner_password is not None
                else options.output_password
            )
            save_kwargs["encryption"] = pikepdf.Encryption(
                user=options.output_password,
                owner=owner_pwd,
                R=6,
                aes=True,
            )

        # Handle Compression
        if options.compress:
            save_kwargs["object_stream_mode"] = pikepdf.ObjectStreamMode.generate
            save_kwargs["linearize"] = True
            save_kwargs["recompress_flate"] = True

        # Save to temp file
        out_pdf.save(temp_file, **save_kwargs)
        out_pdf.close()

        # Atomic replacement
        temp_file.replace(out_path)
        temp_file = None

        file_size = out_path.stat().st_size
        return MergeResult(
            success=True,
            output_path=str(out_path),
            total_input_files=len(unique_files),
            total_output_pages=len(resolved_pages),
            file_size_bytes=file_size,
        )

    except Exception as e:
        if out_pdf is not None:
            try:
                out_pdf.close()
            except Exception:
                pass
        if temp_file is not None and temp_file.exists():
            try:
                temp_file.unlink()
            except Exception:
                pass
        raise e
