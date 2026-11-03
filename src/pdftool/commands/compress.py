"""Compress command subparser and execution handler."""

import argparse
from pdftool.core import compress_engine, manifest
from pdftool.core.options import CompressOptions
from pdftool.utils import get_console


def register_subparser(subparsers: argparse._SubParsersAction) -> argparse.ArgumentParser:
    """Register the 'compress' subcommand with all its options."""
    parser = subparsers.add_parser(
        "compress",
        help="Compress and optimize PDF documents (lossless or lossy image re-encoding).",
        description="Compress and optimize PDF documents with fidelity-first controls.",
    )

    # Positional inputs
    parser.add_argument(
        "inputs",
        nargs="*",
        metavar="INPUT",
        help="Input PDF file(s), directory, or glob pattern to compress.",
    )

    # Level & Quality
    qual_group = parser.add_argument_group("Optimization & Quality Options")
    qual_group.add_argument(
        "--level",
        choices=["lossless", "balanced", "aggressive"],
        default="lossless",
        help="Compression level (default: lossless - never re-encodes images).",
    )
    qual_group.add_argument(
        "--image-dpi",
        type=int,
        metavar="N",
        help="Override the target image DPI for balanced (150) or aggressive (100).",
    )
    qual_group.add_argument(
        "--jpeg-quality",
        type=int,
        metavar="Q",
        help="Override the target JPEG quality (1–95) for balanced (75) or aggressive (60).",
    )
    qual_group.add_argument(
        "--grayscale",
        action="store_true",
        help="Convert eligible images to grayscale (explicit opt-in).",
    )
    qual_group.add_argument(
        "--target-size",
        metavar="SIZE",
        help="Progressively try stronger settings until the file is <= SIZE (e.g. '5MB').",
    )

    # Stream & Metadata cleaning
    clean_group = parser.add_argument_group("Metadata & Stream Options")
    clean_group.add_argument(
        "--strip-metadata",
        action="store_true",
        help="Remove docinfo and XMP metadata from the PDF.",
    )
    clean_group.add_argument(
        "--strip-extras",
        action="store_true",
        help="Remove page thumbnails (/Thumb) and /PieceInfo.",
    )
    clean_group.add_argument(
        "--no-linearize",
        action="store_true",
        help="Disable Fast Web View linearization (linearization is enabled by default for compress).",
    )

    # Output options
    out_group = parser.add_argument_group("Output Options")
    out_group.add_argument(
        "-o",
        "--output",
        metavar="PATH",
        help="Output PDF file path (single input only).",
    )
    out_group.add_argument(
        "--out-dir",
        metavar="DIR",
        help="Output directory when compressing multiple files (preserves original filenames).",
    )
    out_group.add_argument(
        "--in-place",
        action="store_true",
        help="Replace the original file in place (requires -y or interactive confirmation).",
    )

    # Resolution
    res_group = parser.add_argument_group("Input Resolution")
    res_group.add_argument(
        "--sort",
        choices=["natural", "name", "mtime", "none"],
        default="natural",
        help="Sort order when expanding directories or glob patterns (default: natural).",
    )
    res_group.add_argument(
        "--recursive",
        action="store_true",
        help="Recursively search directories for PDF files.",
    )

    # Encryption
    enc_group = parser.add_argument_group("Passwords & Encryption")
    enc_group.add_argument(
        "--input-password",
        metavar="PWD",
        help="Password to decrypt input PDF(s) if encrypted.",
    )
    enc_group.add_argument(
        "--output-password",
        metavar="PWD",
        help="User password to protect output PDF(s).",
    )
    enc_group.add_argument(
        "--owner-password",
        metavar="PWD",
        help="Owner password for output PDF(s) (defaults to --output-password value if omitted).",
    )

    # General
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Display image analysis table and proposed optimization actions; write no files.",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Overwrite existing files or modify in-place without prompting.",
    )
    parser.add_argument(
        "--manifest",
        metavar="PATH",
        help="Execute batch jobs defined in a TOML manifest file.",
    )

    return parser


def handle_compress(args: argparse.Namespace) -> int:
    """Handle compress command execution from parsed arguments."""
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

    # If no inputs provided, launch interactive compress wizard
    if not args.inputs:
        from pdftool.interactive import run_compress_wizard

        return run_compress_wizard()

    options = CompressOptions(
        inputs=args.inputs,
        level=args.level,
        image_dpi=args.image_dpi,
        jpeg_quality=args.jpeg_quality,
        grayscale=args.grayscale,
        strip_metadata=args.strip_metadata,
        strip_extras=args.strip_extras,
        no_linearize=args.no_linearize,
        target_size=args.target_size,
        output=args.output,
        out_dir=args.out_dir,
        in_place=args.in_place,
        sort=args.sort,
        recursive=args.recursive,
        input_password=args.input_password,
        output_password=args.output_password,
        owner_password=args.owner_password,
        dry_run=args.dry_run,
        yes=args.yes,
    )

    try:
        res = compress_engine.execute(options, console=console)
        return 0 if res.success else 1
    except Exception as e:
        console.print(f"[bold red]Error:[/bold red] {e}")
        return 1
