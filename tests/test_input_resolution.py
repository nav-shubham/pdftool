"""Tests for input resolution, grammar parsing, and page range logic."""

from pathlib import Path
import pytest

from pdftool.core.input_resolution import (
    default_label_for_file,
    expand_input_spec,
    parse_input_token,
    parse_page_spec,
    sort_paths,
)
from pdftool.core.options import InputSpec
from pdftool.utils import natural_sort_key


def test_parse_input_token_variations():
    # 1. Bare file
    spec1 = parse_input_token("report.pdf")
    assert spec1.path == "report.pdf"
    assert spec1.pagespec is None
    assert spec1.label is None

    # 2. File with range
    spec2 = parse_input_token("report.pdf:1-5")
    assert spec2.path == "report.pdf"
    assert spec2.pagespec == "1-5"
    assert spec2.label is None

    # 3. File with label
    spec3 = parse_input_token("report.pdf@Annual Report")
    assert spec3.path == "report.pdf"
    assert spec3.pagespec is None
    assert spec3.label == "Annual Report"

    # 4. File with range and label
    spec4 = parse_input_token("report.pdf:1-3,7,10-end@Chapter 1")
    assert spec4.path == "report.pdf"
    assert spec4.pagespec == "1-3,7,10-end"
    assert spec4.label == "Chapter 1"

    # 5. Windows path with drive letter
    spec5 = parse_input_token(r"C:\Users\Docs\report.pdf:1-5@Summary")
    assert spec5.path == r"C:\Users\Docs\report.pdf"
    assert spec5.pagespec == "1-5"
    assert spec5.label == "Summary"

    # 6. Windows path without range
    spec6 = parse_input_token(r"D:\Data\sheet.pdf")
    assert spec6.path == r"D:\Data\sheet.pdf"
    assert spec6.pagespec is None

    # 7. Empty token
    with pytest.raises(ValueError):
        parse_input_token("   ")


def test_parse_page_spec_ranges():
    total_pages = 10

    # None / empty -> all pages (0-indexed)
    assert parse_page_spec(None, total_pages, "test.pdf") == list(range(10))
    assert parse_page_spec("", total_pages, "test.pdf") == list(range(10))

    # Single page
    assert parse_page_spec("1", total_pages, "test.pdf") == [0]
    assert parse_page_spec("5", total_pages, "test.pdf") == [4]
    assert parse_page_spec("end", total_pages, "test.pdf") == [9]

    # Simple range
    assert parse_page_spec("1-5", total_pages, "test.pdf") == [0, 1, 2, 3, 4]
    assert parse_page_spec("8-end", total_pages, "test.pdf") == [7, 8, 9]

    # Comma-separated combination (exact order preserved)
    assert parse_page_spec("1-3,7,9-10", total_pages, "test.pdf") == [0, 1, 2, 6, 8, 9]
    assert parse_page_spec("3,1,3", total_pages, "test.pdf") == [2, 0, 2]

    # Descending ranges (reverse order)
    assert parse_page_spec("5-1", total_pages, "test.pdf") == [4, 3, 2, 1, 0]
    assert parse_page_spec("end-1", total_pages, "test.pdf") == list(range(9, -1, -1))
    assert parse_page_spec("end-8", total_pages, "test.pdf") == [9, 8, 7]


def test_parse_page_spec_errors():
    total_pages = 5

    # Out of range (> total_pages)
    with pytest.raises(ValueError, match=r"exceeds total page count \(5\)"):
        parse_page_spec("6", total_pages, "test.pdf")

    with pytest.raises(ValueError, match=r"exceeds total page count \(5\)"):
        parse_page_spec("1-7", total_pages, "test.pdf")

    # Invalid <= 0
    with pytest.raises(ValueError, match=r"must be positive"):
        parse_page_spec("0", total_pages, "test.pdf")

    # Malformed formats
    with pytest.raises(ValueError):
        parse_page_spec("1-2-3", total_pages, "test.pdf")

    with pytest.raises(ValueError):
        parse_page_spec("abc", total_pages, "test.pdf")


def test_natural_sorting(tmp_path: Path):
    names = ["file10.pdf", "file2.pdf", "file1.pdf", "file20.pdf", "file3.pdf"]
    paths = [tmp_path / name for name in names]
    sorted_paths = sort_paths(paths, sort_mode="natural")
    sorted_names = [p.name for p in sorted_paths]
    assert sorted_names == ["file1.pdf", "file2.pdf", "file3.pdf", "file10.pdf", "file20.pdf"]


def test_expand_input_spec_directory_and_glob(tmp_path: Path):
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import letter

    def _make_dummy_pdf(p: Path):
        p.parent.mkdir(parents=True, exist_ok=True)
        c = canvas.Canvas(str(p), pagesize=letter)
        c.drawString(100, 700, "Test")
        c.showPage()
        c.save()

    # Create directory with test files
    dir_path = tmp_path / "pdf_folder"
    dir_path.mkdir()
    _make_dummy_pdf(dir_path / "file2.pdf")
    _make_dummy_pdf(dir_path / "file10.pdf")
    _make_dummy_pdf(dir_path / "file1.pdf")

    # 1. Directory expansion
    spec_dir = InputSpec(raw_input=str(dir_path), path=str(dir_path))
    expanded = expand_input_spec(spec_dir, sort_mode="natural")
    assert len(expanded) == 3
    assert [p[0].name for p in expanded] == ["file1.pdf", "file2.pdf", "file10.pdf"]

    # 2. Pagespec on directory must fail
    spec_dir_with_spec = InputSpec(
        raw_input=f"{dir_path}:1-2", path=str(dir_path), pagespec="1-2"
    )
    with pytest.raises(ValueError, match="Page specification '.*' cannot be applied to directory"):
        expand_input_spec(spec_dir_with_spec)

    # 3. Glob expansion
    glob_pat = str(dir_path / "*.pdf")
    spec_glob = InputSpec(raw_input=glob_pat, path=glob_pat)
    expanded_glob = expand_input_spec(spec_glob, sort_mode="natural")
    assert len(expanded_glob) == 3

    # 4. Pagespec on glob must fail
    spec_glob_with_spec = InputSpec(
        raw_input=f"{glob_pat}:1-2", path=glob_pat, pagespec="1-2"
    )
    with pytest.raises(ValueError, match="Page specification '.*' cannot be applied to glob pattern"):
        expand_input_spec(spec_glob_with_spec)


def test_default_label_for_file():
    p = Path("annual_financial_report-2026.pdf")
    assert default_label_for_file(p) == "Annual Financial Report 2026"
