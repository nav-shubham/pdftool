"""Tests for the split command and core split engine."""

import io
from pathlib import Path
import pikepdf
import pytest
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from pdftool.core import split_engine
from pdftool.core.options import SplitOptions


@pytest.fixture
def pdf_with_bookmarks(tmp_path: Path) -> Path:
    """Generate a 10-page PDF with nested outline bookmarks.

    Layout:
    - Page 1: (Front matter, no bookmark)
    - Page 2: Chapter 1 (Level 1)
    - Page 3: Section 1.1 (Level 2)
    - Page 5: Chapter 2 (Level 1)
    - Page 6: Section 2.1 (Level 2)
    - Page 6: Section 2.1 Dup (Level 2 duplicate on same page)
    - Page 8: Chapter 3 (Level 1)
    """
    path = tmp_path / "bookmarked_doc.pdf"
    c = canvas.Canvas(str(path), pagesize=letter)

    for i in range(1, 11):
        if i == 2:
            c.bookmarkPage("ch1")
            c.addOutlineEntry("Chapter 1", "ch1", level=0)
        elif i == 3:
            c.bookmarkPage("sec11")
            c.addOutlineEntry("Section 1.1", "sec11", level=1)
        elif i == 5:
            c.bookmarkPage("ch2")
            c.addOutlineEntry("Chapter 2", "ch2", level=0)
        elif i == 6:
            c.bookmarkPage("sec21")
            c.addOutlineEntry("Section 2.1", "sec21", level=1)
            c.bookmarkPage("sec21_dup")
            c.addOutlineEntry("Section 2.1 Dup", "sec21_dup", level=1)
        elif i == 8:
            c.bookmarkPage("ch3")
            c.addOutlineEntry("Chapter 3", "ch3", level=0)

        c.drawString(100, 700, f"Page {i}")
        c.showPage()

    c.save()
    return path


def test_split_mode_validation(pdf_10pages: Path, tmp_path: Path):
    out_dir = tmp_path / "split_val"

    # Zero modes
    with pytest.raises(ValueError, match="Exactly one split mode must be specified"):
        split_engine.execute(SplitOptions(input=str(pdf_10pages), out_dir=str(out_dir)))

    # Multiple modes
    with pytest.raises(ValueError, match="Multiple conflicting split modes"):
        split_engine.execute(
            SplitOptions(
                input=str(pdf_10pages),
                out_dir=str(out_dir),
                every=2,
                parts=3,
            )
        )


def test_split_ranges(pdf_10pages: Path, tmp_path: Path):
    out_dir = tmp_path / "split_ranges"
    opts = SplitOptions(
        input=str(pdf_10pages),
        ranges="1-3,4-7,8-end",
        out_dir=str(out_dir),
        yes=True,
    )
    res = split_engine.execute(opts)
    assert res.success
    assert len(res.parts_created) == 3

    p1, p2, p3 = res.parts_created
    with pikepdf.open(p1) as pdf:
        assert len(pdf.pages) == 3
    with pikepdf.open(p2) as pdf:
        assert len(pdf.pages) == 4
    with pikepdf.open(p3) as pdf:
        assert len(pdf.pages) == 3


def test_split_ranges_descending_and_repeats(pdf_10pages: Path, tmp_path: Path):
    out_dir = tmp_path / "split_ranges_desc"
    opts = SplitOptions(
        input=str(pdf_10pages),
        ranges="3-1,1-2,1-2",
        out_dir=str(out_dir),
        yes=True,
    )
    res = split_engine.execute(opts)
    assert res.success
    assert len(res.parts_created) == 3

    # Check reversed pages in part 1
    with pikepdf.open(res.parts_created[0]) as pdf:
        assert len(pdf.pages) == 3
        # Check text or verify order
        txt = pdf.pages[0].Contents.read_bytes().decode("latin1", errors="ignore")
        assert "Page 3" in txt


def test_split_every(pdf_10pages: Path, tmp_path: Path):
    out_dir = tmp_path / "split_every"
    opts = SplitOptions(
        input=str(pdf_10pages),
        every=3,
        out_dir=str(out_dir),
        yes=True,
    )
    res = split_engine.execute(opts)
    assert res.success
    assert len(res.parts_created) == 4  # 3, 3, 3, 1

    page_counts = []
    for p in res.parts_created:
        with pikepdf.open(p) as pdf:
            page_counts.append(len(pdf.pages))
    assert page_counts == [3, 3, 3, 1]


def test_split_parts_distribution(pdf_10pages: Path, tmp_path: Path):
    out_dir = tmp_path / "split_parts"
    # 10 pages into 3 parts -> 4, 3, 3
    opts = SplitOptions(
        input=str(pdf_10pages),
        parts=3,
        out_dir=str(out_dir),
        yes=True,
    )
    res = split_engine.execute(opts)
    assert res.success
    assert len(res.parts_created) == 3

    page_counts = []
    for p in res.parts_created:
        with pikepdf.open(p) as pdf:
            page_counts.append(len(pdf.pages))
    assert page_counts == [4, 3, 3]


def test_split_parts_exceed_page_count(pdf_10pages: Path, tmp_path: Path):
    out_dir = tmp_path / "split_parts_err"
    opts = SplitOptions(
        input=str(pdf_10pages),
        parts=15,
        out_dir=str(out_dir),
    )
    with pytest.raises(ValueError, match="exceeds page count"):
        split_engine.execute(opts)


def test_split_each_page(pdf_5pages: Path, tmp_path: Path):
    out_dir = tmp_path / "split_each"
    opts = SplitOptions(
        input=str(pdf_5pages),
        each_page=True,
        out_dir=str(out_dir),
        yes=True,
    )
    res = split_engine.execute(opts)
    assert res.success
    assert len(res.parts_created) == 5
    for p in res.parts_created:
        with pikepdf.open(p) as pdf:
            assert len(pdf.pages) == 1


def test_split_odd_even(pdf_5pages: Path, tmp_path: Path):
    out_dir = tmp_path / "split_odd_even"
    opts = SplitOptions(
        input=str(pdf_5pages),
        odd_even=True,
        out_dir=str(out_dir),
        yes=True,
    )
    res = split_engine.execute(opts)
    assert res.success
    assert len(res.parts_created) == 2

    # Part 1: Odd pages (1, 3, 5 -> 3 pages)
    # Part 2: Even pages (2, 4 -> 2 pages)
    with pikepdf.open(res.parts_created[0]) as pdf_odd:
        assert len(pdf_odd.pages) == 3
    with pikepdf.open(res.parts_created[1]) as pdf_even:
        assert len(pdf_even.pages) == 2


def test_split_extract(pdf_10pages: Path, tmp_path: Path):
    out_dir = tmp_path / "split_extract"
    opts = SplitOptions(
        input=str(pdf_10pages),
        extract="2-4,8,end",
        out_dir=str(out_dir),
        yes=True,
    )
    res = split_engine.execute(opts)
    assert res.success
    assert len(res.parts_created) == 1
    with pikepdf.open(res.parts_created[0]) as pdf:
        assert len(pdf.pages) == 5  # 2, 3, 4, 8, 10


def test_split_by_bookmarks_level1(pdf_with_bookmarks: Path, tmp_path: Path):
    out_dir = tmp_path / "split_bm_l1"
    opts = SplitOptions(
        input=str(pdf_with_bookmarks),
        by_bookmarks=True,
        level=1,
        out_dir=str(out_dir),
        yes=True,
    )
    res = split_engine.execute(opts)
    assert res.success
    # Bookmarks at level 1: Chapter 1 (pg 2), Chapter 2 (pg 5), Chapter 3 (pg 8)
    # Plus Front matter (pg 1)
    # Total parts: 4
    assert len(res.parts_created) == 4

    p_front, p_ch1, p_ch2, p_ch3 = res.parts_created
    assert "Front matter" in p_front.name
    with pikepdf.open(p_front) as pdf:
        assert len(pdf.pages) == 1
    with pikepdf.open(p_ch1) as pdf:
        assert len(pdf.pages) == 3  # pages 2, 3, 4
    with pikepdf.open(p_ch2) as pdf:
        assert len(pdf.pages) == 3  # pages 5, 6, 7
    with pikepdf.open(p_ch3) as pdf:
        assert len(pdf.pages) == 3  # pages 8, 9, 10


def test_split_by_bookmarks_skip_front_matter(pdf_with_bookmarks: Path, tmp_path: Path):
    out_dir = tmp_path / "split_bm_skip_fm"
    opts = SplitOptions(
        input=str(pdf_with_bookmarks),
        by_bookmarks=True,
        level=1,
        skip_front_matter=True,
        out_dir=str(out_dir),
        yes=True,
    )
    res = split_engine.execute(opts)
    assert res.success
    # Without front matter: 3 parts (Ch 1, Ch 2, Ch 3)
    assert len(res.parts_created) == 3
    assert not any("Front_matter" in p.name for p in res.parts_created)


def test_split_by_bookmarks_level2(pdf_with_bookmarks: Path, tmp_path: Path):
    out_dir = tmp_path / "split_bm_l2"
    opts = SplitOptions(
        input=str(pdf_with_bookmarks),
        by_bookmarks=True,
        level=2,
        out_dir=str(out_dir),
        yes=True,
    )
    res = split_engine.execute(opts)
    assert res.success
    # Level 2 bookmarks: Section 1.1 (pg 3), Section 2.1 (pg 6), Section 2.1 Dup (pg 6 duplicate dropped!)
    # First bookmark is at pg 3 -> Front matter (pg 1-2)
    # Sec 1.1 (pg 3-5 -> 3 pages)
    # Sec 2.1 (pg 6-10 -> 5 pages)
    assert len(res.parts_created) == 3


def test_split_by_bookmarks_no_bookmarks(pdf_10pages: Path, tmp_path: Path):
    out_dir = tmp_path / "split_bm_none"
    opts = SplitOptions(
        input=str(pdf_10pages),
        by_bookmarks=True,
        level=1,
        out_dir=str(out_dir),
    )
    with pytest.raises(ValueError, match="contains no outline bookmarks"):
        split_engine.execute(opts)


def test_split_by_bookmarks_wrong_level(pdf_with_bookmarks: Path, tmp_path: Path):
    out_dir = tmp_path / "split_bm_wrong_lvl"
    opts = SplitOptions(
        input=str(pdf_with_bookmarks),
        by_bookmarks=True,
        level=5,
        out_dir=str(out_dir),
    )
    with pytest.raises(ValueError, match="Zero usable bookmarks found at level 5"):
        split_engine.execute(opts)


def test_split_bookmarks_carried_and_remapped(pdf_with_bookmarks: Path, tmp_path: Path):
    out_dir = tmp_path / "split_bm_carried"
    opts = SplitOptions(
        input=str(pdf_with_bookmarks),
        ranges="1-4,5-10",
        out_dir=str(out_dir),
        yes=True,
    )
    res = split_engine.execute(opts)
    assert res.success

    # In part 1 (pages 1-4):
    # Should have Chapter 1 (global pg 2 -> local index 1)
    # and child Section 1.1 (global pg 3 -> local index 2)
    with pikepdf.open(res.parts_created[0]) as pdf1:
        with pdf1.open_outline() as ol:
            assert len(ol.root) == 1
            ch1 = ol.root[0]
            assert ch1.title == "Chapter 1"
            assert ch1.destination[0].objgen == pdf1.pages[1].obj.objgen
            assert len(ch1.children) == 1
            sec11 = ch1.children[0]
            assert sec11.title == "Section 1.1"
            assert sec11.destination[0].objgen == pdf1.pages[2].obj.objgen

    # In part 2 (pages 5-10):
    # Should have Chapter 2 (global pg 5 -> local index 0), Chapter 3 (global pg 8 -> local index 3)
    with pikepdf.open(res.parts_created[1]) as pdf2:
        with pdf2.open_outline() as ol:
            titles = [item.title for item in ol.root]
            assert "Chapter 2" in titles
            assert "Chapter 3" in titles


def test_split_drop_bookmarks(pdf_with_bookmarks: Path, tmp_path: Path):
    out_dir = tmp_path / "split_bm_drop"
    opts = SplitOptions(
        input=str(pdf_with_bookmarks),
        ranges="1-4",
        drop_bookmarks=True,
        out_dir=str(out_dir),
        yes=True,
    )
    res = split_engine.execute(opts)
    assert res.success
    with pikepdf.open(res.parts_created[0]) as pdf:
        with pdf.open_outline() as ol:
            assert len(ol.root) == 0


def test_split_max_size(tmp_path: Path):
    # Create a 6-page PDF where each page has distinct size
    path = tmp_path / "size_doc.pdf"
    c = canvas.Canvas(str(path), pagesize=letter)
    for i in range(1, 7):
        c.drawString(100, 700, f"Page {i}")
        # Add some text content to give page weight
        for line in range(50):
            c.drawString(100, 650 - line * 10, f"Line {line} of text content for page {i}")
        c.showPage()
    c.save()

    # Split with max-size 5KB (each page is ~2-3KB)
    out_dir = tmp_path / "split_max_size"
    opts = SplitOptions(
        input=str(path),
        max_size="3KB",
        out_dir=str(out_dir),
        yes=True,
    )
    res = split_engine.execute(opts)
    assert res.success
    assert len(res.parts_created) >= 2

    # Check that each part exists and pages are consecutive
    total_split_pages = 0
    for p in res.parts_created:
        with pikepdf.open(p) as pdf:
            total_split_pages += len(pdf.pages)
    assert total_split_pages == 6


def test_split_overwrite_conflict_and_cleanup(pdf_10pages: Path, tmp_path: Path):
    out_dir = tmp_path / "conflict_dir"
    out_dir.mkdir(parents=True, exist_ok=True)
    # Pre-create a conflicting file
    conflict_file = out_dir / f"{pdf_10pages.stem}_part01.pdf"
    conflict_file.write_text("existing content")

    opts = SplitOptions(
        input=str(pdf_10pages),
        every=5,
        out_dir=str(out_dir),
        yes=False,  # no -y
    )

    with pytest.raises(FileExistsError, match="Target file.*already exist"):
        split_engine.execute(opts)

    # Verify conflicting file was not overwritten
    assert conflict_file.read_text() == "existing content"

    # Verify no temp folders left behind
    tmp_folders = list(out_dir.glob(".pdftool_tmp_*"))
    assert len(tmp_folders) == 0


def test_split_encrypted_round_trip(encrypted_pdf: Path, tmp_path: Path):
    out_dir = tmp_path / "split_enc"
    opts = SplitOptions(
        input=str(encrypted_pdf),
        input_password="secret123",
        every=1,
        output_password="newsecret456",
        out_dir=str(out_dir),
        yes=True,
    )
    res = split_engine.execute(opts)
    assert res.success
    assert len(res.parts_created) == 3

    # Verify each part is encrypted with new password
    for p in res.parts_created:
        with pytest.raises(pikepdf.PasswordError):
            pikepdf.open(p)
        with pikepdf.open(p, password="newsecret456") as pdf:
            assert len(pdf.pages) == 1
