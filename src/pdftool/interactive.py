"""Interactive guided wizards for pdftool."""

from pathlib import Path
import pikepdf
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table

from pdftool.core import compress_engine, merge_engine, split_engine
from pdftool.core.input_resolution import is_glob_pattern, parse_page_spec
from pdftool.core.options import CompressOptions, MergeOptions, SplitOptions
from pdftool.utils import format_size, get_console, human_readable_size, parse_size


def run_command_picker() -> int:
    """Bare pdftool launcher: prompts user to select a command, then starts its wizard."""
    console = get_console()
    console.print(
        Panel.fit(
            "[bold cyan]pdftool - Interactive PDF Toolkit[/bold cyan]\n"
            "[dim]A fidelity-first PDF manipulation tool built with pikepdf and rich.[/dim]",
            border_style="cyan",
        )
    )
    console.print("\n[bold]Select a tool to run:[/bold]")
    console.print("  [cyan]1[/cyan]. [bold]Merge[/bold]    - Combine multiple PDFs, select page ranges, set bookmarks")
    console.print("  [cyan]2[/cyan]. [bold]Split[/bold]    - Divide a PDF by ranges, bookmarks, size, or page counts")
    console.print("  [cyan]3[/cyan]. [bold]Compress[/bold] - Optimize PDF size (lossless or lossy image re-encoding)")

    choice = Prompt.ask(
        "\nEnter choice",
        choices=["1", "2", "3", "merge", "split", "compress"],
        default="1",
    ).strip().lower()

    if choice in ("1", "merge"):
        return run_merge_wizard()
    elif choice in ("2", "split"):
        return run_split_wizard()
    elif choice in ("3", "compress"):
        return run_compress_wizard()
    return 0


def run_merge_wizard() -> int:
    """Run the interactive wizard to construct MergeOptions and execute merge."""
    console = get_console()
    console.print(
        Panel.fit(
            "[bold cyan]pdftool - Interactive Merge Wizard[/bold cyan]\n"
            "[dim]Combine PDFs, select page ranges, set bookmarks, metadata, and encryption.[/dim]",
            border_style="cyan",
        )
    )

    # 1. Collect inputs
    raw_inputs: list[str] = []

    console.print("\n[bold]Step 1: Add Input Files / Directories / Glob Patterns[/bold]")
    console.print("[dim]Type a path or pattern and press Enter. Type 'done' when finished, or 'remove <number>' to remove an entry.[/dim]\n")

    while True:
        if raw_inputs:
            table = Table(title="Current Input List", show_header=True, header_style="bold blue")
            table.add_column("#", justify="right", style="cyan")
            table.add_column("Input Path / Pattern", style="white")
            for idx, inp in enumerate(raw_inputs, start=1):
                table.add_row(str(idx), inp)
            console.print(table)

        prompt_text = "Enter input path or pattern (or 'done')" if raw_inputs else "Enter input path or pattern"
        val = Prompt.ask(f"[green]{prompt_text}[/green]").strip()

        if not val:
            continue

        if val.lower() == "done":
            if not raw_inputs:
                console.print("[yellow]Please add at least one input before proceeding.[/yellow]")
                continue
            break

        if val.lower().startswith("remove "):
            parts = val.split()
            if len(parts) == 2 and parts[1].isdigit():
                rem_idx = int(parts[1]) - 1
                if 0 <= rem_idx < len(raw_inputs):
                    removed = raw_inputs.pop(rem_idx)
                    console.print(f"[yellow]Removed:[/yellow] {removed}")
                else:
                    console.print("[red]Invalid entry number.[/red]")
            else:
                console.print("[red]Usage: remove <number>[/red]")
            continue

        p = Path(val)
        if not is_glob_pattern(val) and not p.exists():
            console.print(f"[red]Error: Path '{val}' does not exist. Please try again.[/red]")
            continue

        if p.is_file() and p.suffix.lower() == ".pdf":
            try:
                with pikepdf.open(p) as test_pdf:
                    total_pages = len(test_pdf.pages)
            except pikepdf.PasswordError:
                pwd = Prompt.ask(f"[yellow]File '{p.name}' is password-protected. Enter password[/yellow]", password=True)
                try:
                    with pikepdf.open(p, password=pwd) as test_pdf:
                        total_pages = len(test_pdf.pages)
                except Exception as e:
                    console.print(f"[red]Failed to open '{p.name}': {e}[/red]")
                    continue
            except Exception as e:
                console.print(f"[red]Failed to open '{p.name}': {e}[/red]")
                continue

            console.print(f"[dim]'{p.name}' has {total_pages} page(s).[/dim]")
            while True:
                pagespec = Prompt.ask(
                    f"Page selection for [bold]{p.name}[/bold] [dim](Enter for all, or e.g. 1-5, 1-3,7, end-1)[/dim]",
                    default="",
                ).strip()
                if not pagespec:
                    raw_inputs.append(val)
                    break
                try:
                    parse_page_spec(pagespec, total_pages, str(p))
                    raw_inputs.append(f"{val}:{pagespec}")
                    break
                except ValueError as ve:
                    console.print(f"[red]Invalid page range:[/red] {ve}")
        else:
            raw_inputs.append(val)

    # 2. Options
    console.print("\n[bold]Step 2: Merge Behavior & Organization[/bold]")
    interleave = Confirm.ask("Interleave pages round-robin across inputs?", default=False)
    bookmarks = False
    if not interleave:
        bookmarks = Confirm.ask("Generate outline bookmarks (table of contents) for each input?", default=True)

    # 3. Output destination
    console.print("\n[bold]Step 3: Output Destination[/bold]")
    while True:
        out_val = Prompt.ask("Enter output PDF file path", default="merged_output.pdf").strip()
        if out_val:
            break

    # 4. Metadata
    console.print("\n[bold]Step 4: Document Metadata (optional)[/bold]")
    title = Prompt.ask("Title (press Enter to skip)", default="").strip() or None
    author = Prompt.ask("Author (press Enter to skip)", default="").strip() or None
    subject = Prompt.ask("Subject (press Enter to skip)", default="").strip() or None

    # 5. Security & Compression
    console.print("\n[bold]Step 5: Security & Compression[/bold]")
    out_pwd = Prompt.ask("Output open password (press Enter for unencrypted)", default="").strip() or None
    compress = Confirm.ask("Enable compression & web optimization (Fast Web View)?", default=False)

    options = MergeOptions(
        inputs=raw_inputs,
        output=out_val,
        interleave=interleave,
        bookmarks=bookmarks,
        title=title,
        author=author,
        subject=subject,
        output_password=out_pwd,
        compress=compress,
    )

    console.print("\n[bold]Step 6: Preview & Confirmation[/bold]")
    try:
        merge_engine.execute(
            MergeOptions(**{**options.__dict__, "dry_run": True}),
            console=console,
        )
    except Exception as e:
        console.print(f"[red]Validation failed during dry run: {e}[/red]")
        return 1

    if not Confirm.ask("\nProceed with merge?", default=True):
        console.print("[yellow]Merge cancelled by user.[/yellow]")
        return 0

    try:
        res = merge_engine.execute(options, console=console)
        if res.success:
            size_str = f" ({human_readable_size(res.file_size_bytes)})" if res.file_size_bytes is not None else ""
            console.print(
                f"[bold green]✓ Successfully merged {res.total_input_files} file(s) ({res.total_output_pages} pages) into:[/bold green] {res.output_path}{size_str}"
            )
            return 0
        else:
            console.print(f"[red]Error: {res.error_message}[/red]")
            return 1
    except Exception as e:
        console.print(f"[red]Error: {e}[/red]")
        return 1


run_interactive = run_merge_wizard


def run_split_wizard() -> int:
    """Run interactive split wizard."""
    console = get_console()
    console.print(
        Panel.fit(
            "[bold cyan]pdftool - Interactive Split Wizard[/bold cyan]\n"
            "[dim]Divide a PDF by page ranges, bookmarks, size, or equal chunks.[/dim]",
            border_style="cyan",
        )
    )

    # 1. Ask for input file
    input_file: Path | None = None
    input_pwd: str | None = None
    total_pages = 0
    has_bookmarks = False

    while True:
        val = Prompt.ask("\n[bold green]Enter input PDF file path[/bold green]").strip()
        if not val:
            continue
        p = Path(val).resolve()
        if not p.exists() or not p.is_file():
            console.print(f"[red]Error: File '{val}' does not exist. Please try again.[/red]")
            continue

        try:
            with pikepdf.open(p) as pdf:
                total_pages = len(pdf.pages)
                with pdf.open_outline() as ol:
                    has_bookmarks = bool(ol.root)
            input_file = p
            break
        except pikepdf.PasswordError:
            input_pwd = Prompt.ask(f"[yellow]File '{p.name}' is password-protected. Enter password[/yellow]", password=True)
            try:
                with pikepdf.open(p, password=input_pwd) as pdf:
                    total_pages = len(pdf.pages)
                    with pdf.open_outline() as ol:
                        has_bookmarks = bool(ol.root)
                input_file = p
                break
            except Exception as e:
                console.print(f"[red]Failed to open '{p.name}' with password: {e}[/red]")
                continue
        except Exception as e:
            console.print(f"[red]Failed to open '{p.name}': {e}[/red]")
            continue

    console.print(f"[cyan]Loaded '{input_file.name}':[/cyan] {total_pages} page(s), bookmarks: {'Yes' if has_bookmarks else 'No'}.")

    # 2. Pick a mode
    console.print("\n[bold]Select a split mode:[/bold]")
    console.print("  [cyan]1[/cyan]. Split by comma-separated page ranges (--ranges)")
    console.print("  [cyan]2[/cyan]. Split every N pages (--every)")
    console.print("  [cyan]3[/cyan]. Split into N equal parts (--parts)")
    console.print("  [cyan]4[/cyan]. Split each page into separate file (--each-page)")
    if has_bookmarks:
        console.print("  [cyan]5[/cyan]. Split at outline bookmarks (--by-bookmarks)")
    console.print("  [cyan]6[/cyan]. Split by maximum part size (--max-size)")
    console.print("  [cyan]7[/cyan]. Split odd and even pages (--odd-even)")
    console.print("  [cyan]8[/cyan]. Extract page selection to a single file (--extract)")

    allowed_choices = ["1", "2", "3", "4", "6", "7", "8"]
    if has_bookmarks:
        allowed_choices.append("5")

    choice = Prompt.ask("Choose mode", choices=allowed_choices, default="1").strip()

    # Collect parameters
    ranges_val: str | None = None
    every_val: int | None = None
    parts_val: int | None = None
    each_page_val = False
    by_bookmarks_val = False
    level_val = 1
    max_size_val: str | None = None
    odd_even_val = False
    extract_val: str | None = None

    if choice == "1":
        while True:
            v = Prompt.ask("Enter page ranges (e.g. '1-5,6-10,11-end')").strip()
            items = [s.strip() for s in v.split(",") if s.strip()]
            if not items:
                console.print("[red]Ranges cannot be empty.[/red]")
                continue
            try:
                for item in items:
                    parse_page_spec(item, total_pages, input_file.name)
                ranges_val = v
                break
            except ValueError as ve:
                console.print(f"[red]Invalid range: {ve}[/red]")

    elif choice == "2":
        while True:
            v = Prompt.ask("Enter page chunk size N (e.g. 5)").strip()
            if v.isdigit() and int(v) >= 1:
                every_val = int(v)
                break
            console.print("[red]N must be a positive integer >= 1.[/red]")

    elif choice == "3":
        while True:
            v = Prompt.ask(f"Enter number of parts N (1 to {total_pages})").strip()
            if v.isdigit() and 1 <= int(v) <= total_pages:
                parts_val = int(v)
                break
            console.print(f"[red]N must be between 1 and {total_pages}.[/red]")

    elif choice == "4":
        each_page_val = True

    elif choice == "5":
        by_bookmarks_val = True
        while True:
            v = Prompt.ask("Bookmark hierarchy depth level", default="1").strip()
            if v.isdigit() and int(v) >= 1:
                level_val = int(v)
                break
            console.print("[red]Level must be a positive integer >= 1.[/red]")

    elif choice == "6":
        while True:
            v = Prompt.ask("Enter maximum part size (e.g. '500KB', '10MB', '1.5GB')").strip()
            try:
                parse_size(v)
                max_size_val = v
                break
            except ValueError as ve:
                console.print(f"[red]{ve}[/red]")

    elif choice == "7":
        odd_even_val = True

    elif choice == "8":
        while True:
            v = Prompt.ask("Enter page selection to extract (e.g. '1-5,8,end')").strip()
            try:
                parse_page_spec(v, total_pages, input_file.name)
                extract_val = v
                break
            except ValueError as ve:
                console.print(f"[red]{ve}[/red]")

    # 3. Output folder & naming
    default_out_dir = str(input_file.parent / f"{input_file.stem}_split")
    out_dir_val = Prompt.ask("\nOutput folder path", default=default_out_dir).strip()
    name_template = Prompt.ask(
        "Filename template (press Enter for mode default, placeholders: {stem}, {n}, {total}, {start}, {end}, {title})",
        default="",
    ).strip() or None

    # 4. Optional passwords
    out_pwd = Prompt.ask("Output password for parts (press Enter for unencrypted)", default="").strip() or None

    options = SplitOptions(
        input=str(input_file),
        ranges=ranges_val,
        every=every_val,
        parts=parts_val,
        each_page=each_page_val,
        by_bookmarks=by_bookmarks_val,
        level=level_val,
        max_size=max_size_val,
        odd_even=odd_even_val,
        extract=extract_val,
        out_dir=out_dir_val,
        name=name_template,
        input_password=input_pwd,
        output_password=out_pwd,
    )

    console.print("\n[bold]Preview & Confirmation[/bold]")
    try:
        split_engine.execute(
            SplitOptions(**{**options.__dict__, "dry_run": True}),
            console=console,
        )
    except Exception as e:
        console.print(f"[red]Validation failed during dry run: {e}[/red]")
        return 1

    if not Confirm.ask("\nProceed with split?", default=True):
        console.print("[yellow]Split cancelled by user.[/yellow]")
        return 0

    try:
        res = split_engine.execute(options, console=console)
        return 0 if res.success else 1
    except Exception as e:
        console.print(f"[red]Error: {e}[/red]")
        return 1


def run_compress_wizard() -> int:
    """Run interactive compress wizard."""
    console = get_console()
    console.print(
        Panel.fit(
            "[bold cyan]pdftool - Interactive Compress Wizard[/bold cyan]\n"
            "[dim]Optimize PDF file size using lossless or lossy image re-encoding.[/dim]",
            border_style="cyan",
        )
    )

    # 1. Collect inputs
    raw_inputs: list[str] = []
    console.print("\n[bold]Step 1: Add Input Files / Directories / Glob Patterns[/bold]")
    console.print("[dim]Type a path or pattern and press Enter. Type 'done' when finished.[/dim]\n")

    while True:
        if raw_inputs:
            table = Table(title="Current Input List", show_header=True, header_style="bold blue")
            table.add_column("#", justify="right", style="cyan")
            table.add_column("Input Path / Pattern", style="white")
            for idx, inp in enumerate(raw_inputs, start=1):
                table.add_row(str(idx), inp)
            console.print(table)

        prompt_text = "Enter input path or pattern (or 'done')" if raw_inputs else "Enter input path or pattern"
        val = Prompt.ask(f"[green]{prompt_text}[/green]").strip()

        if not val:
            continue

        if val.lower() == "done":
            if not raw_inputs:
                console.print("[yellow]Please add at least one input before proceeding.[/yellow]")
                continue
            break

        p = Path(val)
        if not is_glob_pattern(val) and not p.exists():
            console.print(f"[red]Error: Path '{val}' does not exist. Please try again.[/red]")
            continue
        raw_inputs.append(val)

    # 2. Pick level
    console.print("\n[bold]Step 2: Select Compression Level[/bold]")
    console.print("  [cyan]1[/cyan]. [bold]Lossless[/bold]   - Cleans unused objects, flate recompression, generates object streams. Zero quality loss.")
    console.print("  [cyan]2[/cyan]. [bold]Balanced[/bold]   - Downsamples images >225 DPI to 150 DPI, re-encodes JPEG quality 75. Recommended for sharing.")
    console.print("  [cyan]3[/cyan]. [bold]Aggressive[/bold] - Downsamples images >150 DPI to 100 DPI, re-encodes JPEG quality 60. Maximum size reduction.")

    lvl_choice = Prompt.ask(
        "Choose level",
        choices=["1", "2", "3", "lossless", "balanced", "aggressive"],
        default="1",
    ).strip().lower()

    level_map = {
        "1": "lossless",
        "lossless": "lossless",
        "2": "balanced",
        "balanced": "balanced",
        "3": "aggressive",
        "aggressive": "aggressive",
    }
    level_val = level_map[lvl_choice]

    # Optional target size
    target_size_val: str | None = None
    ts_input = Prompt.ask(
        "\nOptional target file size (e.g. '500KB', '5MB', or press Enter to skip)",
        default="",
    ).strip()
    if ts_input:
        try:
            parse_size(ts_input)
            target_size_val = ts_input
        except ValueError as ve:
            console.print(f"[yellow]Invalid size: {ve}. Skipping target size.[/yellow]")

    # 3. Output choice
    console.print("\n[bold]Step 3: Output Destination[/bold]")
    console.print("  [cyan]1[/cyan]. Create a new file beside original with '_compressed.pdf' suffix")
    console.print("  [cyan]2[/cyan]. Save to a specified output folder")
    console.print("  [cyan]3[/cyan]. Overwrite original file in-place")

    dest_choice = Prompt.ask("Choose output location", choices=["1", "2", "3"], default="1").strip()
    out_dir_val: str | None = None
    in_place_val = False

    if dest_choice == "2":
        out_dir_val = Prompt.ask("Enter output folder path", default="compressed_output").strip()
    elif dest_choice == "3":
        in_place_val = True

    # 4. Optional extras
    console.print("\n[bold]Step 4: Optional Extras[/bold]")
    grayscale = Confirm.ask("Convert images to grayscale?", default=False)
    strip_meta = Confirm.ask("Strip document metadata & XMP info?", default=False)

    options = CompressOptions(
        inputs=raw_inputs,
        level=level_val,
        target_size=target_size_val,
        out_dir=out_dir_val,
        in_place=in_place_val,
        grayscale=grayscale,
        strip_metadata=strip_meta,
        yes=True if in_place_val else False,
    )

    console.print("\n[bold]Preview & Analysis[/bold]")
    try:
        compress_engine.execute(
            CompressOptions(**{**options.__dict__, "dry_run": True}),
            console=console,
        )
    except Exception as e:
        console.print(f"[red]Dry run analysis failed: {e}[/red]")
        return 1

    if not Confirm.ask("Proceed with compression?", default=True):
        console.print("[yellow]Compression cancelled by user.[/yellow]")
        return 0

    try:
        res = compress_engine.execute(options, console=console)
        return 0 if res.success else 1
    except Exception as e:
        console.print(f"[red]Error: {e}[/red]")
        return 1
