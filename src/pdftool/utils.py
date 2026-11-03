"""Utility helpers for pdftool."""

import re
from pathlib import Path
from rich.console import Console

console = Console()

_allocated_paths_in_run: set[Path] = set()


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


def format_size(size_bytes: int | float) -> str:
    """Format a byte count as a human-readable string with binary units."""
    return human_readable_size(size_bytes)


def parse_size(size_str: str) -> int:
    """Parse size string into integer byte count.

    Accepts format like '500KB', '10MB', '1.5GB', case-insensitive, binary units (1 MB = 1024*1024).
    Invalid input raises ValueError with a clear error message.
    """
    if not isinstance(size_str, str):
        raise ValueError(f"Size must be a string, got {type(size_str).__name__}")
    s = size_str.strip()
    if not s:
        raise ValueError("Size string cannot be empty.")

    m = re.match(r"^([0-9]+(?:\.[0-9]+)?)\s*([a-zA-Z]*)$", s)
    if not m:
        raise ValueError(
            f"Invalid size string: '{size_str}'. Expected format like '500KB', '10MB', '1.5GB'."
        )

    num_str, unit_str = m.groups()
    try:
        val = float(num_str)
    except ValueError:
        raise ValueError(
            f"Invalid numeric value '{num_str}' in size string '{size_str}'."
        )

    unit = unit_str.upper()
    units_map = {
        "": 1,
        "B": 1,
        "K": 1024,
        "KB": 1024,
        "KIB": 1024,
        "M": 1024**2,
        "MB": 1024**2,
        "MIB": 1024**2,
        "G": 1024**3,
        "GB": 1024**3,
        "GIB": 1024**3,
        "T": 1024**4,
        "TB": 1024**4,
        "TIB": 1024**4,
    }
    if unit not in units_map:
        raise ValueError(
            f"Unknown size unit '{unit_str}' in size string '{size_str}'. Valid units: B, KB, MB, GB, TB."
        )

    return int(round(val * units_map[unit]))


_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def sanitize_filename(name: str, max_len: int = 80) -> str:
    """Sanitize string for use as a Windows/cross-platform safe filename.

    - Replaces < > : " / \\ | ? * and control chars with '_'
    - Strips trailing dots and spaces
    - Prefixes '_' to Windows reserved names (CON, PRN, AUX, NUL, COM1-9, LPT1-9)
    - Collapses whitespace
    - Falls back to 'untitled' if empty
    - Truncates to max_len
    """
    if not isinstance(name, str):
        name = str(name)

    # Replace invalid chars and control characters with '_'
    sanitized = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f-\x9f]', "_", name)

    # Collapse multiple whitespaces
    sanitized = re.sub(r"\s+", " ", sanitized).strip()

    # Strip trailing dots and spaces
    sanitized = sanitized.rstrip(". ")

    # Truncate to max_len if needed
    if len(sanitized) > max_len:
        sanitized = sanitized[:max_len].rstrip(". ")

    if not sanitized:
        sanitized = "untitled"

    # Prefix '_' to Windows reserved names
    stem = Path(sanitized).stem.upper()
    if stem in _RESERVED_NAMES or sanitized.upper() in _RESERVED_NAMES:
        sanitized = f"_{sanitized}"
        if len(sanitized) > max_len:
            sanitized = sanitized[:max_len].rstrip(". ")

    return sanitized


def reset_allocated_paths() -> None:
    """Reset the set of allocated unique paths for the current run."""
    _allocated_paths_in_run.clear()


def unique_path(path: Path, allocated: set[Path] | None = None) -> Path:
    """Append _2, _3... on collision within the current run."""
    target_set = _allocated_paths_in_run if allocated is None else allocated
    candidate = path
    counter = 2
    while candidate in target_set:
        candidate = path.with_stem(f"{path.stem}_{counter}")
        counter += 1
    target_set.add(candidate)
    return candidate
