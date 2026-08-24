"""Utility helpers for pdftool."""

import re
from pathlib import Path
from rich.console import Console

console = Console()


def get_console() -> Console:
    """Return the shared Rich console."""
    return console


def natural_sort_key(val: str | Path) -> list[int | str]:
    """Sort key for natural alphanumeric sorting (e.g. file2.pdf before file10.pdf)."""
    s = str(val)
    return [
        int(chunk) if chunk.isdigit() else chunk.lower()
        for chunk in re.split(r"(\d+)", s)
    ]


def human_readable_size(size_bytes: int | float) -> str:
    """Convert a byte count to a human-readable string with units."""
    if size_bytes < 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    size = float(size_bytes)
    for unit in units:
        if size < 1024.0 or unit == units[-1]:
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{size:.2f} TB"
