"""Input grammar parsing, path expansion, and page specification resolution."""

import glob
import os
from pathlib import Path
from typing import Sequence

from pdftool.core.options import InputSpec, SortMode
from pdftool.utils import natural_sort_key


def parse_input_token(token: str) -> InputSpec:
    """Parse an inline input token into an InputSpec.

    Grammar: PATH [":" PAGESPEC] ["@" LABEL]
    """
    raw_input = token.strip()
    if not raw_input:
        raise ValueError("Input token cannot be empty.")

    # 1. Extract optional @LABEL
    label: str | None = None
    if "@" in raw_input:
        # Split on the last '@' to allow paths with special characters if any
        path_and_spec, label_part = raw_input.rsplit("@", 1)
        label = label_part
    else:
        path_and_spec = raw_input

    # 2. Extract optional :PAGESPEC, taking care of Windows drive letters (e.g. C:\)
    start_idx = 0
    if len(path_and_spec) >= 2 and path_and_spec[0].isalpha() and path_and_spec[1] == ":":
        start_idx = 2

    colon_idx = path_and_spec.find(":", start_idx)
    if colon_idx != -1:
        path_part = path_and_spec[:colon_idx]
        pagespec = path_and_spec[colon_idx + 1 :]
    else:
        path_part = path_and_spec
        pagespec = None

    return InputSpec(
        raw_input=raw_input,
        path=path_part,
        pagespec=pagespec,
        label=label,
    )


def sort_paths(paths: Sequence[Path], sort_mode: SortMode = "natural") -> list[Path]:
    """Sort a list of paths according to the requested sort mode."""
    paths_list = list(paths)
    if sort_mode == "natural":
        paths_list.sort(key=lambda p: natural_sort_key(str(p)))
    elif sort_mode == "name":
        paths_list.sort(key=lambda p: str(p).lower())
    elif sort_mode == "mtime":
        paths_list.sort(key=lambda p: p.stat().st_mtime)
    elif sort_mode == "none":
        pass
    else:
        # Fallback to natural if unknown
        paths_list.sort(key=lambda p: natural_sort_key(str(p)))
    return paths_list


def is_glob_pattern(path_str: str) -> bool:
    """Return True if path_str contains glob wildcards."""
    return any(c in path_str for c in ["*", "?", "["])


def expand_input_spec(
    spec: InputSpec,
    sort_mode: SortMode = "natural",
    recursive: bool = False,
) -> list[tuple[Path, str | None, str | None]]:
    """Expand an InputSpec into a list of (resolved_file_path, pagespec, label).

    Validates that directories and glob patterns do not specify a pagespec.
    """
    path_str = spec.path
    # Check glob pattern
    if is_glob_pattern(path_str):
        if spec.pagespec is not None:
            raise ValueError(
                f"Page specification ':{spec.pagespec}' cannot be applied to glob pattern '{spec.raw_input}'. "
                "Page ranges only apply to single resolved files."
            )
        matched_strs = glob.glob(path_str, recursive=recursive)
        matched_paths = [Path(p) for p in matched_strs if Path(p).is_file() and Path(p).suffix.lower() == ".pdf"]
        if not matched_paths:
            raise FileNotFoundError(f"No PDF files matched glob pattern: '{path_str}'")
        sorted_matched = sort_paths(matched_paths, sort_mode)
        return [(p, None, spec.label) for p in sorted_matched]

    resolved_path = Path(path_str)

    # Check directory
    if resolved_path.is_dir():
        if spec.pagespec is not None:
            raise ValueError(
                f"Page specification ':{spec.pagespec}' cannot be applied to directory '{spec.raw_input}'. "
                "Page ranges only apply to single resolved files."
            )
        if recursive:
            found = [p for p in resolved_path.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf"]
        else:
            found = [p for p in resolved_path.glob("*") if p.is_file() and p.suffix.lower() == ".pdf"]
        if not found:
            raise FileNotFoundError(f"No PDF files found in directory: '{path_str}'")
        sorted_found = sort_paths(found, sort_mode)
        return [(p, None, spec.label) for p in sorted_found]

    # Check single file
    if not resolved_path.exists():
        raise FileNotFoundError(f"Input file not found: '{path_str}'")
    if not resolved_path.is_file():
        raise ValueError(f"Input path is not a regular file: '{path_str}'")

    return [(resolved_path, spec.pagespec, spec.label)]


def parse_page_spec(spec: str | None, total_pages: int, filename: str) -> list[int]:
    """Parse a PAGESPEC string into a list of 0-indexed page indices.

    Supports:
    - single pages: '1', '5', 'end'
    - ranges: '1-5', '10-end'
    - descending ranges: 'end-1', '5-1'
    - comma-separated combinations: '1-3,7,10-12,end'

    Validates bounds against total_pages.
    """
    if spec is None:
        return list(range(total_pages))

    spec_clean = spec.strip()
    if not spec_clean:
        return list(range(total_pages))

    items = [item.strip() for item in spec_clean.split(",") if item.strip()]
    if not items:
        raise ValueError(f"Invalid empty page specification '{spec}' for file '{filename}'.")

    resolved_pages: list[int] = []

    for item in items:
        if "-" in item:
            parts = item.split("-")
            if len(parts) != 2:
                raise ValueError(
                    f"Invalid page range format '{item}' in spec '{spec}' for file '{filename}'."
                )
            p1_str, p2_str = parts[0].strip(), parts[1].strip()

            # Parse start page
            if p1_str.lower() == "end":
                p1 = total_pages
            elif p1_str.isdigit():
                p1 = int(p1_str)
            else:
                raise ValueError(
                    f"Invalid page number '{p1_str}' in range '{item}' for file '{filename}'."
                )

            # Parse end page
            if p2_str.lower() == "end":
                p2 = total_pages
            elif p2_str.isdigit():
                p2 = int(p2_str)
            else:
                raise ValueError(
                    f"Invalid page number '{p2_str}' in range '{item}' for file '{filename}'."
                )

            if p1 <= 0:
                raise ValueError(
                    f"Page numbers must be positive (>= 1). Got {p1} in file '{filename}'."
                )
            if p2 <= 0:
                raise ValueError(
                    f"Page numbers must be positive (>= 1). Got {p2} in file '{filename}'."
                )

            if p1 > total_pages:
                raise ValueError(
                    f"Requested page {p1} exceeds total page count ({total_pages}) for file '{filename}'."
                )
            if p2 > total_pages:
                raise ValueError(
                    f"Requested page {p2} exceeds total page count ({total_pages}) for file '{filename}'."
                )

            # Ascending vs Descending
            if p1 <= p2:
                resolved_pages.extend(p - 1 for p in range(p1, p2 + 1))
            else:
                resolved_pages.extend(p - 1 for p in range(p1, p2 - 1, -1))

        else:
            # Single page item
            if item.lower() == "end":
                p = total_pages
            elif item.isdigit():
                p = int(item)
            else:
                raise ValueError(
                    f"Invalid page number '{item}' in spec '{spec}' for file '{filename}'."
                )

            if p <= 0:
                raise ValueError(
                    f"Page numbers must be positive (>= 1). Got {p} in file '{filename}'."
                )
            if p > total_pages:
                raise ValueError(
                    f"Requested page {p} exceeds total page count ({total_pages}) for file '{filename}'."
                )

            resolved_pages.append(p - 1)

    return resolved_pages


def default_label_for_file(path: Path) -> str:
    """Generate default bookmark label from filename stem (replace _ and - with spaces, Title Cased)."""
    return path.stem.replace("_", " ").replace("-", " ").title()
