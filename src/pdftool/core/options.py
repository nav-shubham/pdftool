"""Data structures for pdftool."""

from dataclasses import dataclass, field
from typing import Literal

SortMode = Literal["natural", "name", "mtime", "none"]


@dataclass
class InputSpec:
    """Represents a parsed inline input argument before or during resolution."""

    raw_input: str
    path: str
    pagespec: str | None = None
    label: str | None = None


@dataclass
class ResolvedPage:
    """Information about a single resolved page in the output plan."""

    output_page_num: int  # 1-indexed for human display
    source_file: str
    source_page_num: int  # 1-indexed for human display
    source_page_idx: int  # 0-indexed for pikepdf
    bookmark_label: str | None = None


@dataclass
class MergeOptions:
    """Options for a single merge job. Single source of truth for CLI, interactive, and manifest modes."""

    inputs: list[str] = field(default_factory=list)
    output: str | None = None
    sort: str = "natural"
    recursive: bool = False
    interleave: bool = False
    bookmarks: bool = False
    title: str | None = None
    author: str | None = None
    subject: str | None = None
    keywords: str | None = None
    no_inherit_metadata: bool = False
    input_password: str | None = None
    output_password: str | None = None
    owner_password: str | None = None
    compress: bool = False
    dry_run: bool = False
    manifest: str | None = None
    yes: bool = False


@dataclass
class MergeResult:
    """Result of executing a merge operation."""

    success: bool
    output_path: str | None = None
    total_input_files: int = 0
    total_output_pages: int = 0
    file_size_bytes: int | None = None
    error_message: str | None = None
