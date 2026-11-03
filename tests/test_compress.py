"""Tests for the compress command and core compress engine."""

import io
from pathlib import Path
from PIL import Image
import pikepdf
import pytest
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from pdftool.core import compress_engine
from pdftool.core.options import CompressOptions


def _create_patterned_image(path: Path, width: int = 400, height: int = 400) -> Path:
    """Generate a non-solid image whose raw JPEG bytes exceed 10 KB."""
    data = bytes((x * 7 + y * 13) % 256 for y in range(height) for x in range(width) for _ in range(3))
    img = Image.frombytes("RGB", (width, height), data)
    img.save(path, format="JPEG", quality=95)
    return path


@pytest.fixture
def image_pdf(tmp_path: Path) -> Path:
    """Create a PDF with a 400x400 JPEG image placed at 72x72 points (400 DPI)."""
    img_path = tmp_path / "sample_img.jpg"
    _create_patterned_image(img_path, 400, 400)

    pdf_path = tmp_path / "doc_with_image.pdf"
    c = canvas.Canvas(str(pdf_path), pagesize=letter)
    c.drawString(100, 700, "Page 1 with high-DPI image")
    c.drawImage(str(img_path), 100, 400, width=72, height=72)
    c.showPage()
    c.save()
    img_path.unlink()
    return pdf_path


@pytest.fixture
def shared_image_pdf(tmp_path: Path) -> Path:
    """Create a 2-page PDF sharing the same image object across both pages."""
    img_path = tmp_path / "shared_img.jpg"
    _create_patterned_image(img_path, 400, 400)

    pdf_path = tmp_path / "shared_image_doc.pdf"
    c = canvas.Canvas(str(pdf_path), pagesize=letter)
    # Page 1
    c.drawString(100, 700, "Page 1")
    c.drawImage(str(img_path), 100, 400, width=72, height=72)
    c.showPage()
    # Page 2
    c.drawString(100, 700, "Page 2")
    c.drawImage(str(img_path), 100, 400, width=72, height=72)
    c.showPage()
    c.save()
    img_path.unlink()
    return pdf_path


def test_compress_lossless(pdf_10pages: Path, tmp_path: Path):
    out_pdf = tmp_path / "compressed_lossless.pdf"
    opts = CompressOptions(
        inputs=[str(pdf_10pages)],
        level="lossless",
        output=str(out_pdf),
        yes=True,
    )
    res = compress_engine.execute(opts)
    assert res.success

    if out_pdf.exists():
        with pikepdf.open(out_pdf) as pdf:
            assert len(pdf.pages) == 10
            # Check text is intact
            txt = pdf.pages[0].Contents.read_bytes().decode("latin1", errors="ignore")
            assert "Doc10P - Page 1" in txt


def test_compress_balanced_downsampling(image_pdf: Path, tmp_path: Path):
    orig_size = image_pdf.stat().st_size
    out_pdf = tmp_path / "compressed_balanced.pdf"
    opts = CompressOptions(
        inputs=[str(image_pdf)],
        level="balanced",  # target 150 DPI
        output=str(out_pdf),
        yes=True,
    )
    res = compress_engine.execute(opts)
    assert res.success
    assert out_pdf.exists()
    assert out_pdf.stat().st_size < orig_size

    with pikepdf.open(out_pdf) as pdf:
        img_xobj = list(pdf.pages[0].images.values())[0]
        # Placed at 72 pt = 1 inch, at 150 DPI new size should be 150x150
        assert int(img_xobj.Width) == 150
        assert int(img_xobj.Height) == 150


def test_compress_shared_image_processed_once(shared_image_pdf: Path, tmp_path: Path):
    out_pdf = tmp_path / "compressed_shared.pdf"
    opts = CompressOptions(
        inputs=[str(shared_image_pdf)],
        level="balanced",
        output=str(out_pdf),
        yes=True,
    )
    res = compress_engine.execute(opts)
    assert res.success
    assert out_pdf.exists()

    report = res.file_reports[0]
    # One shared image across 2 pages -> only 1 recompressed image!
    assert report.images_recompressed == 1

    with pikepdf.open(out_pdf) as pdf:
        img1 = list(pdf.pages[0].images.values())[0]
        img2 = list(pdf.pages[1].images.values())[0]
        assert img1.objgen == img2.objgen
        assert int(img1.Width) == 150


def test_compress_skip_rules(tmp_path: Path):
    # Create PDF with 1-bit image and image mask
    pdf_path = tmp_path / "special_images.pdf"
    pdf = pikepdf.Pdf.new()
    page = pdf.add_blank_page(page_size=(300, 300))

    # Add 1-bit image
    stream_1bit = pdf.make_stream(b"\x00" * 32)
    stream_1bit.Type = pikepdf.Name.XObject
    stream_1bit.Subtype = pikepdf.Name.Image
    stream_1bit.Width = 16
    stream_1bit.Height = 16
    stream_1bit.BitsPerComponent = 1
    stream_1bit.ColorSpace = pikepdf.Name.DeviceGray

    # Add ImageMask
    stream_mask = pdf.make_stream(b"\xFF" * 128)
    stream_mask.Type = pikepdf.Name.XObject
    stream_mask.Subtype = pikepdf.Name.Image
    stream_mask.Width = 32
    stream_mask.Height = 32
    stream_mask.BitsPerComponent = 1
    stream_mask.ImageMask = True

    page.Resources = pikepdf.Dictionary()
    page.Resources.XObject = pikepdf.Dictionary()
    page.Resources.XObject[pikepdf.Name("/Im1Bit")] = stream_1bit
    page.Resources.XObject[pikepdf.Name("/ImMask")] = stream_mask

    pdf.save(pdf_path)
    pdf.close()

    out_pdf = tmp_path / "compressed_skipped.pdf"
    opts = CompressOptions(
        inputs=[str(pdf_path)],
        level="balanced",
        output=str(out_pdf),
        yes=True,
    )
    res = compress_engine.execute(opts)
    assert res.success
    report = res.file_reports[0]
    # Both special images should be skipped
    assert report.images_recompressed == 0
    assert report.images_skipped >= 2


def test_compress_never_larger_rule(tmp_path: Path):
    # Create already tiny / optimal PDF
    pdf_path = tmp_path / "already_optimal.pdf"
    pdf = pikepdf.Pdf.new()
    pdf.add_blank_page()
    pdf.save(pdf_path, compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.generate)
    pdf.close()

    orig_mtime = pdf_path.stat().st_mtime

    opts = CompressOptions(
        inputs=[str(pdf_path)],
        level="lossless",
        in_place=True,
        yes=True,
    )
    res = compress_engine.execute(opts)
    assert res.success
    assert res.file_reports[0].status == "already_optimal"
    # Original file was not modified
    assert pdf_path.stat().st_mtime == orig_mtime


def test_compress_target_size(image_pdf: Path, tmp_path: Path):
    orig_size = image_pdf.stat().st_size
    target = f"{orig_size // 2}B"

    out_pdf = tmp_path / "target_size_out.pdf"
    opts = CompressOptions(
        inputs=[str(image_pdf)],
        level="lossless",  # target-size implies at least balanced
        target_size=target,
        output=str(out_pdf),
        yes=True,
    )
    res = compress_engine.execute(opts)
    assert res.success
    assert out_pdf.exists()
    assert out_pdf.stat().st_size <= orig_size // 2


def test_compress_digital_signatures_refusal(tmp_path: Path):
    # Create signed PDF
    pdf_path = tmp_path / "signed_doc.pdf"
    pdf = pikepdf.Pdf.new()
    pdf.add_blank_page()
    pdf.Root.AcroForm = pikepdf.Dictionary(SigFlags=1)
    pdf.save(pdf_path)
    pdf.close()

    out_pdf = tmp_path / "signed_out.pdf"
    opts = CompressOptions(
        inputs=[str(pdf_path)],
        output=str(out_pdf),
        yes=False,  # no -y
    )
    with pytest.raises(ValueError, match="digital signatures"):
        compress_engine.execute(opts)


def test_compress_dry_run(image_pdf: Path, tmp_path: Path):
    out_pdf = tmp_path / "dry_out.pdf"
    opts = CompressOptions(
        inputs=[str(image_pdf)],
        level="balanced",
        output=str(out_pdf),
        dry_run=True,
    )
    res = compress_engine.execute(opts)
    assert res.success
    assert not out_pdf.exists()


def test_compress_encrypted_round_trip(encrypted_pdf: Path, tmp_path: Path):
    out_pdf = tmp_path / "compressed_enc.pdf"
    opts = CompressOptions(
        inputs=[str(encrypted_pdf)],
        input_password="secret123",
        output_password="secret123",
        output=str(out_pdf),
        yes=True,
    )
    res = compress_engine.execute(opts)
    assert res.success
    if out_pdf.exists():
        with pytest.raises(pikepdf.PasswordError):
            pikepdf.open(out_pdf)
        with pikepdf.open(out_pdf, password="secret123") as pdf:
            assert len(pdf.pages) == 3
