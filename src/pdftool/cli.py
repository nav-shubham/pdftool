"""Command-line interface entry point for pdftool."""

import argparse
import sys
from pdftool.commands import compress, merge, split
from pdftool.interactive import (
    run_command_picker,
    run_compress_wizard,
    run_merge_wizard,
    run_split_wizard,
)


def build_parser() -> argparse.ArgumentParser:
    """Build root CLI parser with all registered subcommands."""
    parser = argparse.ArgumentParser(
        prog="pdftool",
        description="pdftool - A fidelity-first CLI PDF editor tool.",
    )
    parser.add_argument(
        "-v",
        "--version",
        action="version",
        version="%(prog)s 0.2.0",
    )

    subparsers = parser.add_subparsers(dest="subcommand", title="Commands")
    merge.register_subparser(subparsers)
    split.register_subparser(subparsers)
    compress.register_subparser(subparsers)

    return parser


def main(argv: list[str] | None = None) -> int:
    """Main CLI entry point."""
    if argv is None:
        argv = sys.argv[1:]

    # Bare `pdftool` (no args) -> command picker wizard
    if len(argv) == 0:
        return run_command_picker()

    # `pdftool <command>` with no inputs -> that command's interactive wizard
    if len(argv) == 1:
        cmd = argv[0].lower()
        if cmd == "merge":
            return run_merge_wizard()
        elif cmd == "split":
            return run_split_wizard()
        elif cmd == "compress":
            return run_compress_wizard()

    parser = build_parser()
    args = parser.parse_args(argv)

    if args.subcommand == "merge":
        return merge.handle_merge(args)
    elif args.subcommand == "split":
        return split.handle_split(args)
    elif args.subcommand == "compress":
        return compress.handle_compress(args)
    else:
        parser.print_help()
        return 0


if __name__ == "__main__":
    sys.exit(main())
