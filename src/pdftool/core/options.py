"""Data structures for pdftool."""

from dataclasses import dataclass, field
from pathlib import Path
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


@dataclass
class SplitOptions:
    """Options for splitting a PDF document. Single source of truth for CLI, interactive, and manifest modes."""

    input: str | None = None
    # Modes (exactly one required in flag mode)
    ranges: str | None = None
    every: int | None = None
    parts: int | None = None
    each_page: bool = False
    by_bookmarks: bool = False
    level: int = 1
    max_size: str | None = None
    odd_even: bool = False
    extract: str | None = None

    # Output options
    out_dir: str | None = None
    name: str | None = None
    no_inherit_metadata: bool = False
    drop_bookmarks: bool = False
    skip_front_matter: bool = False
    input_password: str | None = None
    output_password: str | None = None
    owner_password: str | None = None
    dry_run: bool = False
    yes: bool = False
    manifest: str | None = None


@dataclass
class SplitPartInfo:
    """Information about a planned or created part in a split operation."""

    index: int  # 1-indexed part number
    filename: str
    target_path: Path
    page_indices: list[int]  # 0-indexed page indices
    start_page: int  # 1-indexed
    end_page: int  # 1-indexed
    title: str | None = None
    size_bytes: int | None = None


@dataclass
class SplitResult:
    """Result of executing a split operation."""

    success: bool
    parts_created: list[Path] = field(default_factory=list)
    total_pages_split: int = 0
    total_size_bytes: int = 0
    error_message: str | None = None


@dataclass
class CompressOptions:
    """Options for compressing PDF documents. Single source of truth for CLI, interactive, and manifest modes."""

    inputs: list[str] = field(default_factory=list)
    level: str = "lossless"  # "lossless", "balanced", "aggressive"
    image_dpi: int | None = None
    jpeg_quality: int | None = None
    grayscale: bool = False
    strip_metadata: bool = False
    strip_extras: bool = False
    no_linearize: bool = False
    target_size: str | None = None
    output: str | None = None
    out_dir: str | None = None
    in_place: bool = False
    sort: str = "natural"
    recursive: bool = False
    input_password: str | None = None
    output_password: str | None = None
    owner_password: str | None = None
    dry_run: bool = False
    yes: bool = False
    manifest: str | None = None


@dataclass
class CompressFileReport:
    """Per-file report for a compress operation."""

    file_path: Path
    original_size: int
    new_size: int
    saved_bytes: int
    saved_pct: float
    images_recompressed: int = 0
    images_skipped: int = 0
    duration_sec: float = 0.0
    status: str = "optimized"  # "optimized", "already_optimal", "skipped", "failed"
    error: str | None = None


@dataclass
class CompressResult:
    """Result of executing a compress operation."""

    success: bool
    file_reports: list[CompressFileReport] = field(default_factory=list)
    total_original_bytes: int = 0
    total_new_bytes: int = 0
    total_saved_bytes: int = 0
    error_message: str | None = None
