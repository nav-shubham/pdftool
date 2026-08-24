"""Merge command subparser and execution handler."""

import argparse
import sys
from pdftool.core import manifest, merge_engine
from pdftool.core.options import MergeOptions
from pdftool.utils import get_console, human_readable_size


def register_subparser(subparsers: argparse._SubParsersAction) -> argparse.ArgumentParser:
    """Register the 'merge' subcommand with all its options."""
    parser = subparsers.add_parser(
        "merge",
        help="Merge multiple PDFs or page ranges into a single PDF document.",
        description="Merge multiple PDFs or page ranges into a single PDF document with fidelity-first controls.",
    )

    # Positional inputs
    parser.add_argument(
        "inputs",
        nargs="*",
        metavar="INPUT",
        help="Input PDF file, directory, or glob pattern, with optional inline page ranges (:1-5) and bookmark label (@Label).",
    )

    # Output
    parser.add_argument(
        "-o",
        "--output",
        metavar="PATH",
        help="Output PDF file path (required in flag mode unless --manifest or --dry-run).",
    )

    # Input resolution
    parser.add_argument(
        "--sort",
        choices=["natural", "name", "mtime", "none"],
        default="natural",
        help="Sort order when an INPUT expands to multiple files (directory or glob). Default: natural.",
    )
    parser.add_argument(
        "--recursive",
        action="store_true",
        help="When an INPUT is a directory, recurse into subdirectories.",
    )

    # Merge behavior
    parser.add_argument(
        "--interleave",
        action="store_true",
        help="Round-robin pages across inputs instead of concatenating sequentially. Incompatible with --bookmarks.",
    )
    parser.add_argument(
        "--bookmarks",
        "--toc",
        action="store_true",
        dest="bookmarks",
        help="Add a top-level outline/bookmark entry at the first page contributed by each INPUT. Incompatible with --interleave.",
    )

    # Metadata
    parser.add_argument(
        "--title",
        metavar="TEXT",
        help="Set document title (overrides inherited title).",
    )
    parser.add_argument(
        "--author",
        metavar="TEXT",
        help="Set document author (overrides inherited author).",
    )
    parser.add_argument(
        "--subject",
        metavar="TEXT",
        help="Set document subject (overrides inherited subject).",
    )
    parser.add_argument(
        "--keywords",
        metavar="TEXT",
        help="Set document keywords (overrides inherited keywords).",
    )
    parser.add_argument(
        "--no-inherit-metadata",
        action="store_true",
        help="Do not inherit metadata from the first input file; start blank.",
    )

    # Encryption
    parser.add_argument(
        "--input-password",
        metavar="PWD",
        help="Password to try when opening encrypted input PDFs.",
    )
    parser.add_argument(
        "--output-password",
        metavar="PWD",
        help="User (open) password to protect the output PDF.",
    )
    parser.add_argument(
        "--owner-password",
        metavar="PWD",
        help="Owner (permissions) password. Defaults to --output-password value if omitted.",
    )

    # Quality / Size
    parser.add_argument(
        "--compress",
        action="store_true",
        help="Opt-in: enable object-stream generation, flate recompression, and linearization on save.",
    )

    # Other
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the full output-page mapping and summary; write nothing.",
    )
    parser.add_argument(
        "--manifest",
        metavar="PATH",
        help="Execute batch merge jobs defined in a TOML manifest file.",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Skip interactive overwrite confirmation if OUTPUT already exists.",
    )

    return parser


def handle_merge(args: argparse.Namespace) -> int:
    """Handle merge command execution from parsed arguments."""
    console = get_console()

    # If --manifest is given, run batch mode
    if getattr(args, "manifest", None):
        passed, failed = manifest.run_manifest(
            manifest_path=args.manifest,
            dry_run_override=args.dry_run,
            yes_override=args.yes,
            console=console,
        )
        return 1 if failed > 0 else 0

    # If no inputs provided, launch interactive wizard
    if not args.inputs:
        from pdftool.interactive import run_interactive

        return run_interactive()

    # Fast validation for flag mode
    if not args.dry_run and not args.output:
        console.print("[bold red]Error:[/bold red] -o / --output is required when merging files.")
        return 1

    if args.bookmarks and args.interleave:
        console.print(
            "[bold red]Error:[/bold red] --bookmarks and --interleave cannot be used together (sections are not contiguous under interleave)."
        )
        return 1

    options = MergeOptions(
        inputs=args.inputs,
        output=args.output,
        sort=args.sort,
        recursive=args.recursive,
        interleave=args.interleave,
        bookmarks=args.bookmarks,
        title=args.title,
        author=args.author,
        subject=args.subject,
        keywords=args.keywords,
        no_inherit_metadata=args.no_inherit_metadata,
        input_password=args.input_password,
        output_password=args.output_password,
        owner_password=args.owner_password,
        compress=args.compress,
        dry_run=args.dry_run,
        yes=args.yes,
    )

    try:
        res = merge_engine.execute(options, console=console)
        if res.success:
            if not options.dry_run:
                size_str = (
                    f" ({human_readable_size(res.file_size_bytes)})"
                    if res.file_size_bytes is not None
                    else ""
                )
                console.print(
                    f"[bold green]✓ Successfully merged {res.total_input_files} file(s) ({res.total_output_pages} pages) into:[/bold green] {res.output_path}{size_str}"
                )
            return 0
        else:
            if res.error_message:
                console.print(f"[bold red]Error:[/bold red] {res.error_message}")
            return 1
    except Exception as e:
        console.print(f"[bold red]Error:[/bold red] {e}")
        return 1
