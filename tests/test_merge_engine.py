"""Tests for the pikepdf merge engine."""

from pathlib import Path
import pikepdf
import pytest

from pdftool.core import merge_engine
from pdftool.core.options import MergeOptions


def test_sequential_merge(pdf_1page: Path, pdf_3pages: Path, tmp_path: Path):
    out_file = tmp_path / "merged_seq.pdf"
    options = MergeOptions(
        inputs=[f"{pdf_1page}", f"{pdf_3pages}:1-2"],
        output=str(out_file),
        yes=True,
    )
    res = merge_engine.execute(options)
    assert res.success is True
    assert res.total_output_pages == 3
    assert out_file.exists()

    with pikepdf.open(out_file) as merged:
        assert len(merged.pages) == 3


def test_bookmarks_generation(pdf_1page: Path, pdf_3pages: Path, tmp_path: Path):
    out_file = tmp_path / "merged_bookmarks.pdf"
    options = MergeOptions(
        inputs=[
            f"{pdf_1page}@Cover Page",
            f"{pdf_3pages}:1-2@Section 1",
        ],
        output=str(out_file),
        bookmarks=True,
        yes=True,
    )
    res = merge_engine.execute(options)
    assert res.success is True
    assert out_file.exists()

    with pikepdf.open(out_file) as merged:
        with merged.open_outline() as outline:
            items = list(outline.root)
            assert len(items) == 2
            assert items[0].title == "Cover Page"
            assert items[1].title == "Section 1"


def test_interleave_unequal_lengths(pdf_1page: Path, pdf_5pages: Path, tmp_path: Path):
    # Stream 1: 1 page (P1)
    # Stream 2: 5 pages (P1, P2, P3, P4, P5)
    # Interleaved order: Stream1_P1, Stream2_P1, Stream2_P2, Stream2_P3, Stream2_P4, Stream2_P5 -> 6 pages
    out_file = tmp_path / "merged_interleave.pdf"
    options = MergeOptions(
        inputs=[str(pdf_1page), str(pdf_5pages)],
        output=str(out_file),
        interleave=True,
        yes=True,
    )
    res = merge_engine.execute(options)
    assert res.success is True
    assert res.total_output_pages == 6

    with pikepdf.open(out_file) as merged:
        assert len(merged.pages) == 6


def test_interleave_with_descending_reverse_pages(pdf_3pages: Path, pdf_5pages: Path, tmp_path: Path):
    # Stream 1: 3 pages (1, 2, 3)
    # Stream 2: 5 pages reversed (5, 4, 3, 2, 1)
    out_file = tmp_path / "merged_duplex.pdf"
    options = MergeOptions(
        inputs=[str(pdf_3pages), f"{pdf_5pages}:end-1"],
        output=str(out_file),
        interleave=True,
        yes=True,
    )
    res = merge_engine.execute(options)
    assert res.success is True
    assert res.total_output_pages == 8


def test_bookmarks_and_interleave_conflict(pdf_1page: Path, pdf_3pages: Path, tmp_path: Path):
    out_file = tmp_path / "conflict.pdf"
    options = MergeOptions(
        inputs=[str(pdf_1page), str(pdf_3pages)],
        output=str(out_file),
        bookmarks=True,
        interleave=True,
        yes=True,
    )
    with pytest.raises(ValueError, match=r"--bookmarks and --interleave cannot be used together"):
        merge_engine.execute(options)


def test_metadata_inheritance_and_override(pdf_1page: Path, pdf_3pages: Path, tmp_path: Path):
    # 1. Inherited metadata
    out_inherited = tmp_path / "meta_inherited.pdf"
    opt1 = MergeOptions(
        inputs=[str(pdf_1page), str(pdf_3pages)],
        output=str(out_inherited),
        yes=True,
    )
    merge_engine.execute(opt1)
    with pikepdf.open(out_inherited) as pdf:
        assert str(pdf.docinfo.get("/Title")) == "Doc 1P Title"
        assert str(pdf.docinfo.get("/Author")) == "Author A"

    # 2. Overridden metadata
    out_override = tmp_path / "meta_override.pdf"
    opt2 = MergeOptions(
        inputs=[str(pdf_1page), str(pdf_3pages)],
        output=str(out_override),
        title="Custom Title",
        author="Custom Author",
        yes=True,
    )
    merge_engine.execute(opt2)
    with pikepdf.open(out_override) as pdf:
        assert str(pdf.docinfo.get("/Title")) == "Custom Title"
        assert str(pdf.docinfo.get("/Author")) == "Custom Author"

    # 3. No inherit metadata
    out_no_inherit = tmp_path / "meta_none.pdf"
    opt3 = MergeOptions(
        inputs=[str(pdf_1page), str(pdf_3pages)],
        output=str(out_no_inherit),
        no_inherit_metadata=True,
        yes=True,
    )
    merge_engine.execute(opt3)
    with pikepdf.open(out_no_inherit) as pdf:
        assert "/Title" not in pdf.docinfo


def test_encryption_roundtrip(pdf_1page: Path, tmp_path: Path):
    out_enc = tmp_path / "encrypted_output.pdf"
    options = MergeOptions(
        inputs=[str(pdf_1page)],
        output=str(out_enc),
        output_password="mypassword123",
        yes=True,
    )
    res = merge_engine.execute(options)
    assert res.success is True

    # Reopen without password must fail
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.open(out_enc)

    # Reopen with wrong password must fail
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.open(out_enc, password="wrongpassword")

    # Reopen with correct password must succeed
    with pikepdf.open(out_enc, password="mypassword123") as enc_pdf:
        assert len(enc_pdf.pages) == 1


def test_encrypted_input_decryption(encrypted_pdf: Path, pdf_1page: Path, tmp_path: Path):
    out_file = tmp_path / "decrypted_merged.pdf"
    # Merging encrypted input with correct input_password
    options = MergeOptions(
        inputs=[str(encrypted_pdf), str(pdf_1page)],
        output=str(out_file),
        input_password="secret123",
        yes=True,
    )
    res = merge_engine.execute(options)
    assert res.success is True
    assert res.total_output_pages == 4

    # Merging encrypted input with WRONG input_password must fail
    options_bad_pwd = MergeOptions(
        inputs=[str(encrypted_pdf), str(pdf_1page)],
        output=str(tmp_path / "fail_wrong.pdf"),
        input_password="wrong",
        yes=True,
    )
    with pytest.raises(ValueError, match="is encrypted and the provided password was incorrect"):
        merge_engine.execute(options_bad_pwd)

    # Merging encrypted input with NO input_password must fail
    options_no_pwd = MergeOptions(
        inputs=[str(encrypted_pdf), str(pdf_1page)],
        output=str(tmp_path / "fail_no_pwd.pdf"),
        input_password=None,
        yes=True,
    )
    with pytest.raises(ValueError, match="is encrypted, but no password was provided"):
        merge_engine.execute(options_no_pwd)


def test_compression_flag(pdf_5pages: Path, tmp_path: Path):
    out_uncompressed = tmp_path / "uncompressed.pdf"
    out_compressed = tmp_path / "compressed.pdf"

    # Uncompressed
    opt_uncomp = MergeOptions(
        inputs=[str(pdf_5pages)],
        output=str(out_uncompressed),
        compress=False,
        yes=True,
    )
    merge_engine.execute(opt_uncomp)

    # Compressed
    opt_comp = MergeOptions(
        inputs=[str(pdf_5pages)],
        output=str(out_compressed),
        compress=True,
        yes=True,
    )
    merge_engine.execute(opt_comp)

    # Both open properly and have 5 pages
    with pikepdf.open(out_uncompressed) as u_pdf:
        assert len(u_pdf.pages) == 5
    with pikepdf.open(out_compressed) as c_pdf:
        assert len(c_pdf.pages) == 5

    # Confirm files were written and are valid PDFs
    assert out_uncompressed.stat().st_size > 0
    assert out_compressed.stat().st_size > 0


def test_dry_run_mode(pdf_1page: Path, pdf_3pages: Path, tmp_path: Path):
    out_file = tmp_path / "should_not_exist.pdf"
    options = MergeOptions(
        inputs=[str(pdf_1page), str(pdf_3pages)],
        output=str(out_file),
        dry_run=True,
    )
    res = merge_engine.execute(options)
    assert res.success is True
    assert res.total_output_pages == 4
    assert res.total_input_files == 2
    # Ensure no file was created on disk
    assert not out_file.exists()
