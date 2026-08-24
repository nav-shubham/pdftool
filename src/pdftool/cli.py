"""Command-line interface entry point for pdftool."""

import argparse
import sys
from pdftool.commands import merge
from pdftool.interactive import run_interactive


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
        version="%(prog)s 0.1.0",
    )

    subparsers = parser.add_subparsers(dest="subcommand", title="Commands")
    merge.register_subparser(subparsers)

    return parser


def main(argv: list[str] | None = None) -> int:
    """Main CLI entry point."""
    if argv is None:
        argv = sys.argv[1:]

    # Bare `pdftool` or `pdftool merge` without further args -> enter interactive mode
    if len(argv) == 0:
        return run_interactive()
    if len(argv) == 1 and argv[0] == "merge":
        return run_interactive()

    parser = build_parser()
    args = parser.parse_args(argv)

    if args.subcommand == "merge":
        return merge.handle_merge(args)
    else:
        parser.print_help()
        return 0


if __name__ == "__main__":
    sys.exit(main())
