"""Core split engine for dividing PDF documents."""

import io
import re
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
import pikepdf
from rich.console import Console
from rich.table import Table

from pdftool.core.input_resolution import parse_page_spec
from pdftool.core.merge_engine import open_pdf_safely
from pdftool.core.options import SplitOptions, SplitPartInfo, SplitResult
from pdftool.utils import (
    format_size,
    get_console,
    parse_size,
    reset_allocated_paths,
    sanitize_filename,
    unique_path,
)

VALID_PLACEHOLDERS = {"stem", "n", "total", "start", "end", "title"}


@dataclass
class _PlannedPart:
    page_indices: list[int]  # 0-indexed page indices
    start_page: int  # 1-indexed
    end_page: int  # 1-indexed
    title: str | None = None
    size_bytes: int | None = None


def validate_template(template: str) -> None:
    """Validate that template only contains supported placeholders."""
    found = re.findall(r"\{([^{}]+)\}", template)
    invalid = [f"{{{name}}}" for name in found if name not in VALID_PLACEHOLDERS]
    if invalid:
        valid_str = ", ".join(f"{{{p}}}" for p in sorted(VALID_PLACEHOLDERS))
        raise ValueError(
            f"Unknown placeholder(s) {', '.join(invalid)} in template '{template}'. "
            f"Valid placeholders are: {valid_str}."
        )


def _resolve_named_dest(pdf: pikepdf.Pdf, dest_name: str | pikepdf.Name) -> Any:
    """Resolve a named destination to its target destination object."""
    key = str(dest_name)
    # Check pdf.Root.Dests
    if "/Dests" in pdf.Root:
        dests_dict = pdf.Root.Dests
        if key in dests_dict:
            res = dests_dict[key]
            if isinstance(res, (pikepdf.Dictionary, dict)) and "/D" in res:
                return res["/D"]
            return res

    # Check pdf.Root.Names.Dests
    if "/Names" in pdf.Root and "/Dests" in pdf.Root.Names:
        try:
            name_tree = pikepdf.NameTree(pdf.Root.Names.Dests)
            if key in name_tree:
                res = name_tree[key]
                if isinstance(res, (pikepdf.Dictionary, dict)) and "/D" in res:
                    return res["/D"]
                return res
        except Exception:
            pass

    return None


def _get_outline_item_page_index(
    pdf: pikepdf.Pdf,
    item: pikepdf.OutlineItem,
    page_idx_map: dict[tuple[int, int], int],
) -> int | None:
    """Resolve an outline item's target page index (0-indexed)."""
    dest = item.destination

    # 1. Direct destination array
    if dest is not None and not isinstance(dest, (str, pikepdf.Name)):
        if isinstance(dest, (list, pikepdf.Array)) and len(dest) > 0:
            target = dest[0]
            if hasattr(target, "objgen"):
                return page_idx_map.get(target.objgen)
            if isinstance(target, int):
                return target
        elif hasattr(dest, "objgen"):
            return page_idx_map.get(dest.objgen)

    # 2. Named destination as string / Name
    if isinstance(dest, (str, pikepdf.Name)):
        resolved = _resolve_named_dest(pdf, dest)
        if resolved is not None:
            if isinstance(resolved, (list, pikepdf.Array)) and len(resolved) > 0:
                target = resolved[0]
                if hasattr(target, "objgen"):
                    return page_idx_map.get(target.objgen)
                if isinstance(target, int):
                    return target
            elif hasattr(resolved, "objgen"):
                return page_idx_map.get(resolved.objgen)

    # 3. Action-based /GoTo destination
    if dest is None and item.action is not None:
        action = item.action
        if action.get("/S") == pikepdf.Name("/GoTo") and "/D" in action:
            act_dest = action["/D"]
            if isinstance(act_dest, (list, pikepdf.Array)) and len(act_dest) > 0:
                target = act_dest[0]
                if hasattr(target, "objgen"):
                    return page_idx_map.get(target.objgen)
                if isinstance(target, int):
                    return target
            elif isinstance(act_dest, (str, pikepdf.Name)):
                resolved = _resolve_named_dest(pdf, act_dest)
                if resolved is not None and isinstance(resolved, (list, pikepdf.Array)) and len(resolved) > 0:
                    target = resolved[0]
                    if hasattr(target, "objgen"):
                        return page_idx_map.get(target.objgen)
                    if isinstance(target, int):
                        return target

    return None


def _filter_and_remap_outline(
    pdf: pikepdf.Pdf,
    items: list[pikepdf.OutlineItem],
    page_indices_set: set[int],
    page_to_local_idx: dict[int, int],
    page_idx_map: dict[tuple[int, int], int],
) -> list[pikepdf.OutlineItem]:
    """Rebuild outline hierarchy for a part.

    Only keeps items whose target page is in page_indices_set.
    Remaps destinations to part-local indices.
    If a parent is outside the part but children are inside, reparents children
    to nearest kept ancestor or root.
    """
    result: list[pikepdf.OutlineItem] = []

    for item in items:
        target_page = _get_outline_item_page_index(pdf, item, page_idx_map)
        kept_children = _filter_and_remap_outline(
            pdf,
            list(item.children),
            page_indices_set,
            page_to_local_idx,
            page_idx_map,
        )

        if target_page is not None and target_page in page_indices_set:
            local_page = page_to_local_idx[target_page]
            new_item = pikepdf.OutlineItem(item.title, local_page)
            new_item.children.extend(kept_children)
            result.append(new_item)
        else:
            # Re-parent children to this level
            result.extend(kept_children)

    return result


def _measure_part_size(
    src_pdf: pikepdf.Pdf,
    page_indices: list[int],
    save_kwargs: dict[str, Any],
) -> int:
    """Save given page indices to an in-memory BytesIO buffer and return the byte size."""
    temp_pdf = pikepdf.Pdf.new()
    try:
        temp_pdf.pages.extend(src_pdf.pages[i] for i in page_indices)
        buf = io.BytesIO()
        temp_pdf.save(buf, **save_kwargs)
        return buf.tell()
    finally:
        temp_pdf.close()


def plan_split(
    options: SplitOptions,
    src_pdf: pikepdf.Pdf,
    input_path: Path,
    console: Console,
) -> tuple[list[_PlannedPart], str]:
    """Plan the parts according to the selected mode.

    Returns:
    - parts: list of _PlannedPart
    - default_template: string default template for this mode
    """
    total_pages = len(src_pdf.pages)
    if total_pages == 0:
        raise ValueError(f"Input file '{input_path}' contains zero pages.")

    # 1. Mode validation: exactly one mode required
    active_modes = []
    if options.ranges is not None:
        active_modes.append("--ranges")
    if options.every is not None:
        active_modes.append("--every")
    if options.parts is not None:
        active_modes.append("--parts")
    if options.each_page:
        active_modes.append("--each-page")
    if options.by_bookmarks:
        active_modes.append("--by-bookmarks")
    if options.max_size is not None:
        active_modes.append("--max-size")
    if options.odd_even:
        active_modes.append("--odd-even")
    if options.extract is not None:
        active_modes.append("--extract")

    if not active_modes:
        raise ValueError(
            "Exactly one split mode must be specified. "
            "Choose from --ranges, --every, --parts, --each-page, --by-bookmarks, --max-size, --odd-even, or --extract."
        )
    if len(active_modes) > 1:
        raise ValueError(
            f"Multiple conflicting split modes specified: {', '.join(active_modes)}. "
            "Exactly one mode must be chosen."
        )

    # Prepare save kwargs for size measurements if needed
    save_kwargs: dict[str, Any] = {}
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

    parts: list[_PlannedPart] = []
    default_template = "{stem}_part{n}"

    # Mode 1: --ranges SPEC
    if options.ranges is not None:
        default_template = "{stem}_part{n}"
        spec_items = [s.strip() for s in options.ranges.split(",") if s.strip()]
        if not spec_items:
            raise ValueError(f"Invalid empty ranges specification: '{options.ranges}'")
        for item in spec_items:
            indices = parse_page_spec(item, total_pages, input_path.name)
            if not indices:
                raise ValueError(f"Range '{item}' resolved to zero pages.")
            parts.append(
                _PlannedPart(
                    page_indices=indices,
                    start_page=indices[0] + 1,
                    end_page=indices[-1] + 1,
                )
            )

    # Mode 2: --every N
    elif options.every is not None:
        default_template = "{stem}_part{n}"
        if options.every < 1:
            raise ValueError(f"--every must be >= 1, got {options.every}.")
        n = options.every
        for start_idx in range(0, total_pages, n):
            end_idx = min(start_idx + n, total_pages)
            indices = list(range(start_idx, end_idx))
            parts.append(
                _PlannedPart(
                    page_indices=indices,
                    start_page=start_idx + 1,
                    end_page=end_idx,
                )
            )

    # Mode 3: --parts N
    elif options.parts is not None:
        default_template = "{stem}_part{n}"
        n_parts = options.parts
        if n_parts < 1:
            raise ValueError(f"--parts must be >= 1, got {n_parts}.")
        if n_parts > total_pages:
            raise ValueError(
                f"Cannot split {total_pages} page(s) into {n_parts} parts (--parts exceeds page count)."
            )
        base = total_pages // n_parts
        rem = total_pages % n_parts
        cur = 0
        for i in range(n_parts):
            chunk_size = base + (1 if i < rem else 0)
            indices = list(range(cur, cur + chunk_size))
            parts.append(
                _PlannedPart(
                    page_indices=indices,
                    start_page=cur + 1,
                    end_page=cur + chunk_size,
                )
            )
            cur += chunk_size

    # Mode 4: --each-page
    elif options.each_page:
        default_template = "{stem}_page{n}"
        for i in range(total_pages):
            parts.append(
                _PlannedPart(
                    page_indices=[i],
                    start_page=i + 1,
                    end_page=i + 1,
                )
            )

    # Mode 5: --by-bookmarks
    elif options.by_bookmarks:
        default_template = "{stem}_{n}_{title}"
        target_level = options.level if options.level is not None else 1
        if target_level < 1:
            raise ValueError(f"--level must be >= 1, got {target_level}.")

        page_idx_map = {p.obj.objgen: i for i, p in enumerate(src_pdf.pages)}

        depth_counts: dict[int, int] = {}
        bookmarks_at_level: list[tuple[int, str]] = []  # (page_idx, title)
        unresolvable_warnings: list[str] = []

        def traverse_outline(items: list[pikepdf.OutlineItem], depth: int) -> None:
            depth_counts[depth] = depth_counts.get(depth, 0) + len(items)
            for itm in items:
                if depth == target_level:
                    p_idx = _get_outline_item_page_index(src_pdf, itm, page_idx_map)
                    if p_idx is not None:
                        bookmarks_at_level.append((p_idx, itm.title))
                    else:
                        unresolvable_warnings.append(itm.title)
                if itm.children:
                    traverse_outline(list(itm.children), depth + 1)

        try:
            with src_pdf.open_outline() as ol:
                if ol.root:
                    traverse_outline(list(ol.root), 1)
        except Exception as e:
            raise ValueError(f"Failed to read outline/bookmarks from '{input_path.name}': {e}") from e

        for w_title in unresolvable_warnings:
            console.print(
                f"[yellow]Warning:[/yellow] Bookmark '{w_title}' at level {target_level} "
                f"could not be resolved to a destination page and was skipped."
            )

        if not bookmarks_at_level:
            if not depth_counts:
                raise ValueError(
                    f"File '{input_path.name}' contains no outline bookmarks. "
                    "Cannot use --by-bookmarks on a document without bookmarks."
                )
            counts_str = ", ".join(
                f"level {lvl} ({cnt})" for lvl, cnt in sorted(depth_counts.items())
            )
            raise ValueError(
                f"Zero usable bookmarks found at level {target_level}. "
                f"Available bookmark levels: {counts_str}."
            )

        # Sort by page index, drop duplicates on the same page (keep first)
        bookmarks_at_level.sort(key=lambda b: b[0])
        unique_bookmarks: list[tuple[int, str]] = []
        seen_pages: set[int] = set()
        for p_idx, b_title in bookmarks_at_level:
            if p_idx not in seen_pages:
                seen_pages.add(p_idx)
                unique_bookmarks.append((p_idx, b_title))

        first_bm_page = unique_bookmarks[0][0]
        # Front matter check
        if first_bm_page > 0 and not options.skip_front_matter:
            parts.append(
                _PlannedPart(
                    page_indices=list(range(0, first_bm_page)),
                    start_page=1,
                    end_page=first_bm_page,
                    title="Front matter",
                )
            )

        for i, (b_page, b_title) in enumerate(unique_bookmarks):
            next_page = (
                unique_bookmarks[i + 1][0]
                if i + 1 < len(unique_bookmarks)
                else total_pages
            )
            parts.append(
                _PlannedPart(
                    page_indices=list(range(b_page, next_page)),
                    start_page=b_page + 1,
                    end_page=next_page,
                    title=b_title,
                )
            )

    # Mode 6: --max-size SIZE
    elif options.max_size is not None:
        default_template = "{stem}_part{n}"
        size_limit = parse_size(options.max_size)
        if size_limit <= 0:
            raise ValueError(f"--max-size must be > 0 bytes, got {size_limit}.")

        # 1. One pass: estimate each page's weight alone
        page_weights: list[int] = []
        for i in range(total_pages):
            weight = _measure_part_size(src_pdf, [i], save_kwargs)
            page_weights.append(weight)

        # 2. Packing algorithm
        current = 0
        while current < total_pages:
            # Check if current page alone exceeds SIZE
            single_size = page_weights[current]
            if single_size > size_limit:
                console.print(
                    f"[yellow]Warning:[/yellow] Page {current + 1} ({format_size(single_size)}) "
                    f"alone exceeds max size limit ({format_size(size_limit)})."
                )
                parts.append(
                    _PlannedPart(
                        page_indices=[current],
                        start_page=current + 1,
                        end_page=current + 1,
                        size_bytes=single_size,
                    )
                )
                current += 1
                continue

            # Guess starting page count g using weights
            accum = 0
            g = 0
            while current + g < total_pages and accum + page_weights[current + g] <= size_limit:
                accum += page_weights[current + g]
                g += 1
            g = max(1, g)

            # Measurement cache for this part
            measured_cache: dict[int, int] = {}

            def measure(k: int) -> int:
                if k not in measured_cache:
                    measured_cache[k] = _measure_part_size(
                        src_pdf, list(range(current, current + k)), save_kwargs
                    )
                return measured_cache[k]

            size_g = measure(g)

            if size_g <= size_limit:
                # Exponential growth
                low = g
                step = 1
                high: int | None = None
                while current + low + step <= total_pages:
                    candidate = low + step
                    if measure(candidate) <= size_limit:
                        low = candidate
                        step *= 2
                    else:
                        high = candidate
                        break

                if high is None:
                    high = min(total_pages - current, low + step)

                # Binary search between low and high
                best_k = low
                l = low + 1
                r = high
                while l <= r:
                    mid = (l + r) // 2
                    if measure(mid) <= size_limit:
                        best_k = mid
                        l = mid + 1
                    else:
                        r = mid - 1
                k_chosen = best_k
            else:
                # Binary search down between 1 and g
                low = 1
                high = g - 1
                best_k = 1
                while low <= high:
                    mid = (low + high) // 2
                    if measure(mid) <= size_limit:
                        best_k = mid
                        low = mid + 1
                    else:
                        high = mid - 1
                k_chosen = best_k

            final_size = measure(k_chosen)
            parts.append(
                _PlannedPart(
                    page_indices=list(range(current, current + k_chosen)),
                    start_page=current + 1,
                    end_page=current + k_chosen,
                    size_bytes=final_size,
                )
            )
            current += k_chosen

    # Mode 7: --odd-even
    elif options.odd_even:
        default_template = "{stem}_{title}"
        odd_indices = [i for i in range(total_pages) if i % 2 == 0]  # pages 1, 3, 5...
        even_indices = [i for i in range(total_pages) if i % 2 == 1]  # pages 2, 4, 6...

        if odd_indices:
            parts.append(
                _PlannedPart(
                    page_indices=odd_indices,
                    start_page=odd_indices[0] + 1,
                    end_page=odd_indices[-1] + 1,
                    title="odd",
                )
            )
        if even_indices:
            parts.append(
                _PlannedPart(
                    page_indices=even_indices,
                    start_page=even_indices[0] + 1,
                    end_page=even_indices[-1] + 1,
                    title="even",
                )
            )

    # Mode 8: --extract SPEC
    elif options.extract is not None:
        default_template = "{stem}_extract"
        indices = parse_page_spec(options.extract, total_pages, input_path.name)
        if not indices:
            raise ValueError(f"Extract specification '{options.extract}' resolved to zero pages.")
        parts.append(
            _PlannedPart(
                page_indices=indices,
                start_page=indices[0] + 1,
                end_page=indices[-1] + 1,
            )
        )

    return parts, default_template


def format_page_display(indices: list[int]) -> str:
    """Format list of 0-indexed page indices for human display (1-indexed)."""
    if not indices:
        return ""
    # Check if consecutive
    is_consecutive = all(indices[i] + 1 == indices[i + 1] for i in range(len(indices) - 1))
    if is_consecutive:
        if len(indices) == 1:
            return str(indices[0] + 1)
        return f"{indices[0] + 1}–{indices[-1] + 1}"
    # Non-consecutive list
    display_pages = [str(i + 1) for i in indices]
    if len(display_pages) <= 6:
        return ", ".join(display_pages)
    return f"{', '.join(display_pages[:5])}, ... ({len(display_pages)} pages)"


def execute(options: SplitOptions, console: Console | None = None) -> SplitResult:
    """Execute split operation according to SplitOptions.

    Single entry point for CLI, interactive, and manifest modes.
    """
    if console is None:
        console = get_console()

    if not options.input:
        raise ValueError("Input file path is required for split operation.")

    input_path = Path(options.input).resolve()
    if not input_path.exists():
        raise FileNotFoundError(f"Input file not found: '{input_path}'")
    if not input_path.is_file():
        raise ValueError(f"Input path is not a regular file: '{input_path}'")

    # Destination directory
    if options.out_dir:
        out_dir = Path(options.out_dir).resolve()
    else:
        out_dir = input_path.parent / f"{input_path.stem}_split"

    # Open single source PDF for whole run
    src_pdf = open_pdf_safely(input_path, options.input_password)

    try:
        parts_plan, default_template = plan_split(options, src_pdf, input_path, console)
        template = options.name if options.name else default_template
        validate_template(template)

        total_parts = len(parts_plan)
        digits = max(2, len(str(total_parts)))

        # Reset run allocated paths
        allocated_paths: set[Path] = set()

        planned_files: list[SplitPartInfo] = []
        for idx, part in enumerate(parts_plan, start=1):
            n_str = str(idx).zfill(digits)
            total_str = str(total_parts)
            stem_str = input_path.stem
            start_str = str(part.start_page)
            end_str = str(part.end_page)
            title_str = (
                sanitize_filename(part.title)
                if part.title is not None
                else str(idx)
            )

            raw_filename = template.format(
                stem=stem_str,
                n=n_str,
                total=total_str,
                start=start_str,
                end=end_str,
                title=title_str,
            )

            safe_stem = sanitize_filename(raw_filename)
            target_path = unique_path(out_dir / f"{safe_stem}.pdf", allocated_paths)

            planned_files.append(
                SplitPartInfo(
                    index=idx,
                    filename=target_path.name,
                    target_path=target_path,
                    page_indices=part.page_indices,
                    start_page=part.start_page,
                    end_page=part.end_page,
                    title=part.title,
                    size_bytes=part.size_bytes,
                )
            )

        # Pre-execution overwrite conflict check
        conflicts = [info.target_path for info in planned_files if info.target_path.exists()]
        if conflicts and not options.yes:
            conflict_list = "\n  ".join(str(p) for p in conflicts)
            raise FileExistsError(
                f"Target file(s) already exist and overwrite was not confirmed (-y):\n  {conflict_list}"
            )

        # Handle Dry-Run
        if options.dry_run:
            table = Table(title="Split Plan (Dry Run)", show_header=True, header_style="bold cyan")
            table.add_column("File", style="white")
            table.add_column("Pages (start–end, or list)", justify="right", style="cyan")
            table.add_column("Page count", justify="right", style="green")
            if options.max_size is not None:
                table.add_column("Size", justify="right", style="magenta")

            for info in planned_files:
                pages_disp = format_page_display(info.page_indices)
                row = [info.filename, pages_disp, str(len(info.page_indices))]
                if options.max_size is not None:
                    row.append(format_size(info.size_bytes) if info.size_bytes is not None else "-")
                table.add_row(*row)

            console.print(table)
            console.print(
                f"[bold green]Dry run complete:[/bold green] Would create {len(planned_files)} part(s) "
                f"in '{out_dir}'. No files written."
            )
            return SplitResult(
                success=True,
                parts_created=[info.target_path for info in planned_files],
                total_pages_split=sum(len(info.page_indices) for info in planned_files),
            )

        # Ensure output directory exists
        out_dir.mkdir(parents=True, exist_ok=True)

        # Write all parts into an atomic temp subfolder inside out_dir
        tmp_folder = out_dir / f".pdftool_tmp_{uuid.uuid4().hex[:8]}"
        tmp_folder.mkdir(parents=True, exist_ok=True)

        page_idx_map = {p.obj.objgen: i for i, p in enumerate(src_pdf.pages)}

        save_kwargs: dict[str, Any] = {}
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

        created_files: list[Path] = []
        total_size = 0

        try:
            for info in planned_files:
                part_pdf = pikepdf.Pdf.new()
                part_tmp_file = tmp_folder / info.filename

                # Add pages
                part_pdf.pages.extend(src_pdf.pages[i] for i in info.page_indices)

                # Metadata inheritance
                if not options.no_inherit_metadata and src_pdf.docinfo:
                    for key in ["/Title", "/Author", "/Subject", "/Keywords"]:
                        if key in src_pdf.docinfo and src_pdf.docinfo[key] is not None:
                            part_pdf.docinfo[key] = str(src_pdf.docinfo[key])

                # Carry outline bookmarks unless --drop-bookmarks
                if not options.drop_bookmarks:
                    page_indices_set = set(info.page_indices)
                    page_to_local_idx = {
                        global_idx: local_idx
                        for local_idx, global_idx in enumerate(info.page_indices)
                    }

                    try:
                        with src_pdf.open_outline() as src_ol:
                            if src_ol.root:
                                remapped_items = _filter_and_remap_outline(
                                    src_pdf,
                                    list(src_ol.root),
                                    page_indices_set,
                                    page_to_local_idx,
                                    page_idx_map,
                                )
                                if remapped_items:
                                    with part_pdf.open_outline() as part_ol:
                                        part_ol.root.extend(remapped_items)
                    except Exception:
                        pass

                part_pdf.save(part_tmp_file, **save_kwargs)
                part_pdf.close()

            # All parts saved successfully! Now atomically move into place
            for info in planned_files:
                part_tmp_file = tmp_folder / info.filename
                part_tmp_file.replace(info.target_path)
                created_files.append(info.target_path)
                part_size = info.target_path.stat().st_size
                info.size_bytes = part_size
                total_size += part_size

            # Summary table
            table = Table(title="Split Summary", show_header=True, header_style="bold cyan")
            table.add_column("File", style="white")
            table.add_column("Pages (start–end, or list)", justify="right", style="cyan")
            table.add_column("Page count", justify="right", style="green")
            table.add_column("Size", justify="right", style="magenta")

            for info in planned_files:
                table.add_row(
                    info.filename,
                    format_page_display(info.page_indices),
                    str(len(info.page_indices)),
                    format_size(info.size_bytes) if info.size_bytes is not None else "-",
                )

            console.print(table)
            console.print(
                f"[bold green]✓ Successfully split into {len(created_files)} part(s) "
                f"({format_size(total_size)}) in:[/bold green] {out_dir}"
            )

            return SplitResult(
                success=True,
                parts_created=created_files,
                total_pages_split=sum(len(info.page_indices) for info in planned_files),
                total_size_bytes=total_size,
            )

        finally:
            # Delete temp folder
            if tmp_folder.exists():
                shutil.rmtree(tmp_folder, ignore_errors=True)

    finally:
        src_pdf.close()
