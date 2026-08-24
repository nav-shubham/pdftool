"""Interactive guided wizard for pdftool."""

from pathlib import Path
import pikepdf
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table

from pdftool.core import merge_engine
from pdftool.core.input_resolution import is_glob_pattern, parse_page_spec
from pdftool.core.options import MergeOptions
from pdftool.utils import get_console, human_readable_size


def run_interactive() -> int:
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

        # Check if path or glob exists
        p = Path(val)
        if not is_glob_pattern(val) and not p.exists():
            console.print(f"[red]Error: Path '{val}' does not exist. Please try again.[/red]")
            continue

        # If it's a single PDF file, prompt for page spec immediately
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
                    console.print(f"[red]Invalid page spec: {ve}. Please re-enter.[/red]")
        else:
            raw_inputs.append(val)

    # 2. Interleave mode
    interleave = False
    if len(raw_inputs) >= 2:
        interleave = Confirm.ask(
            "\n[bold]Step 2:[/bold] Interleave pages (round-robin) across inputs instead of sequential merge?",
            default=False,
        )

    # 3. Bookmarks / TOC (only if not interleaving)
    bookmarks = False
    if not interleave:
        bookmarks = Confirm.ask(
            "\n[bold]Step 3:[/bold] Generate bookmarks (TOC outline) for each input section?",
            default=True,
        )

    # 4. Output Path
    console.print("\n[bold]Step 4: Output File[/bold]")
    while True:
        out_str = Prompt.ask("[green]Enter output PDF path[/green]").strip()
        if not out_str:
            console.print("[red]Output path cannot be empty.[/red]")
            continue
        out_p = Path(out_str)
        if out_p.exists():
            overwrite = Confirm.ask(f"[yellow]File '{out_str}' already exists. Overwrite?[/yellow]", default=False)
            if not overwrite:
                continue
        break

    # 5. Metadata
    console.print("\n[bold]Step 5: Document Metadata[/bold] [dim](leave blank to inherit from first input)[/dim]")
    title = Prompt.ask("Title", default="") or None
    author = Prompt.ask("Author", default="") or None
    subject = Prompt.ask("Subject", default="") or None

    # 6. Encryption
    console.print("\n[bold]Step 6: Encryption / Security[/bold] [dim](leave blank for no password)[/dim]")
    output_pwd = Prompt.ask("Output User Password", password=True, default="") or None
    owner_pwd = None
    if output_pwd:
        owner_pwd = Prompt.ask("Output Owner/Permissions Password [dim](Enter to use same as user password)[/dim]", password=True, default="") or output_pwd

    # 7. Compression
    console.print("\n[bold]Step 7: Compression & Optimization[/bold]")
    console.print("[dim]Compression enables object stream generation, flate recompression, and linearization. (Default: preserve original streams)[/dim]")
    compress = Confirm.ask("Apply compression optimization?", default=False)

    # Build MergeOptions
    options = MergeOptions(
        inputs=raw_inputs,
        output=out_str,
        sort="natural",
        interleave=interleave,
        bookmarks=bookmarks,
        title=title,
        author=author,
        subject=subject,
        output_password=output_pwd,
        owner_password=owner_pwd,
        compress=compress,
        dry_run=False,
        yes=True,
    )

    # 8. Dry-run summary preview
    console.print("\n[bold]Summary Preview:[/bold]")
    plan_options = MergeOptions(
        inputs=raw_inputs,
        output=out_str,
        sort="natural",
        interleave=interleave,
        bookmarks=bookmarks,
        dry_run=True,
    )
    merge_engine.execute(plan_options, console=console)

    # Final confirmation
    if not Confirm.ask("\n[bold green]Proceed with merge?[/bold green]", default=True):
        console.print("[yellow]Merge cancelled.[/yellow]")
        return 0

    # 9. Execute
    try:
        res = merge_engine.execute(options, console=console)
        if res.success:
            size_str = (
                f" ({human_readable_size(res.file_size_bytes)})"
                if res.file_size_bytes is not None
                else ""
            )
            console.print(
                f"\n[bold green]✓ Successfully merged {res.total_input_files} file(s) ({res.total_output_pages} pages) into:[/bold green] {res.output_path}{size_str}\n"
            )
            return 0
        else:
            console.print(f"[bold red]Merge failed:[/bold red] {res.error_message}")
            return 1
    except Exception as e:
        console.print(f"[bold red]Merge failed:[/bold red] {e}")
        return 1
