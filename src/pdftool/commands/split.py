"""Split command subparser and execution handler."""

import argparse
from pdftool.core import manifest, split_engine
from pdftool.core.options import SplitOptions
from pdftool.utils import get_console


def register_subparser(subparsers: argparse._SubParsersAction) -> argparse.ArgumentParser:
    """Register the 'split' subcommand with all its options."""
    parser = subparsers.add_parser(
        "split",
        help="Split a PDF document into multiple files by ranges, page counts, bookmarks, or size.",
        description="Split a PDF document into multiple files with fidelity-first controls.",
    )

    # Positional input
    parser.add_argument(
        "input",
        nargs="?",
        default=None,
        metavar="INPUT",
        help="Input PDF file to split (single file).",
    )

    # Mode group
    mode_group = parser.add_argument_group("Split Modes (exactly one required)")
    mode_group.add_argument(
        "--ranges",
        metavar="SPEC",
        help="Split by comma-separated page ranges (e.g. '1-5,6-10,11-end'). Each range becomes one file.",
    )
    mode_group.add_argument(
        "--every",
        type=int,
        metavar="N",
        help="Split into consecutive chunks of N pages.",
    )
    mode_group.add_argument(
        "--parts",
        type=int,
        metavar="N",
        help="Split into N equal parts (sizes differ by at most 1).",
    )
    mode_group.add_argument(
        "--each-page",
        action="store_true",
        help="Split every single page into its own file (equivalent to --every 1).",
    )
    mode_group.add_argument(
        "--by-bookmarks",
        action="store_true",
        help="Split at document outline bookmarks at the specified depth (--level).",
    )
    mode_group.add_argument(
        "--level",
        type=int,
        default=1,
        metavar="L",
        help="Bookmark hierarchy depth for --by-bookmarks (1 = top-level). Default: 1.",
    )
    mode_group.add_argument(
        "--max-size",
        metavar="SIZE",
        help="Pack consecutive pages into parts no larger than SIZE (e.g. '10MB').",
    )
    mode_group.add_argument(
        "--odd-even",
        action="store_true",
        help="Split into two files: odd pages and even pages.",
    )
    mode_group.add_argument(
        "--extract",
        metavar="SPEC",
        help="Pull the specified page selection into ONE file (e.g. '1-5,8').",
    )

    # Output options
    out_group = parser.add_argument_group("Output Options")
    out_group.add_argument(
        "-o",
        "--out-dir",
        metavar="DIR",
        help="Directory to save split parts (default: '<stem>_split' next to input file).",
    )
    out_group.add_argument(
        "--name",
        metavar="TEMPLATE",
        help="Filename template without '.pdf' (placeholders: {stem}, {n}, {total}, {start}, {end}, {title}).",
    )
    out_group.add_argument(
        "--no-inherit-metadata",
        action="store_true",
        help="Do not inherit document metadata from the source file; start parts blank.",
    )
    out_group.add_argument(
        "--drop-bookmarks",
        action="store_true",
        help="Do not carry outline bookmarks into split parts.",
    )
    out_group.add_argument(
        "--skip-front-matter",
        action="store_true",
        help="In --by-bookmarks mode, discard pages before the first bookmark instead of creating a 'Front matter' part.",
    )

    # Encryption
    enc_group = parser.add_argument_group("Passwords & Encryption")
    enc_group.add_argument(
        "--input-password",
        metavar="PWD",
        help="Password to decrypt the input PDF if encrypted.",
    )
    enc_group.add_argument(
        "--output-password",
        metavar="PWD",
        help="User password to protect all created parts.",
    )
    enc_group.add_argument(
        "--owner-password",
        metavar="PWD",
        help="Owner password for all created parts (defaults to --output-password if omitted).",
    )

    # General
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Display the split plan table; write no files.",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Overwrite existing files without prompting.",
    )
    parser.add_argument(
        "--manifest",
        metavar="PATH",
        help="Execute batch jobs defined in a TOML manifest file.",
    )

    return parser


def handle_split(args: argparse.Namespace) -> int:
    """Handle split command execution from parsed arguments."""
    console = get_console()

    # Manifest mode
    if getattr(args, "manifest", None):
        passed, failed = manifest.run_manifest(
            manifest_path=args.manifest,
            dry_run_override=args.dry_run,
            yes_override=args.yes,
            console=console,
        )
        return 1 if failed > 0 else 0

    # If no input provided, launch interactive split wizard
    if not args.input:
        from pdftool.interactive import run_split_wizard

        return run_split_wizard()

    options = SplitOptions(
        input=args.input,
        ranges=args.ranges,
        every=args.every,
        parts=args.parts,
        each_page=args.each_page,
        by_bookmarks=args.by_bookmarks,
        level=args.level,
        max_size=args.max_size,
        odd_even=args.odd_even,
        extract=args.extract,
        out_dir=args.out_dir,
        name=args.name,
        no_inherit_metadata=args.no_inherit_metadata,
        drop_bookmarks=args.drop_bookmarks,
        skip_front_matter=args.skip_front_matter,
        input_password=args.input_password,
        output_password=args.output_password,
        owner_password=args.owner_password,
        dry_run=args.dry_run,
        yes=args.yes,
    )

    try:
        res = split_engine.execute(options, console=console)
        return 0 if res.success else 1
    except Exception as e:
        console.print(f"[bold red]Error:[/bold red] {e}")
        return 1
