"""Integration tests for pdftool CLI entry point."""

from pathlib import Path
from unittest.mock import patch
from PIL import Image
import pikepdf
import pytest
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from pdftool.cli import main


def test_cli_help(capsys):
    with pytest.raises(SystemExit) as exc_info:
        main(["--help"])
    assert exc_info.value.code == 0
    captured = capsys.readouterr()
    assert "pdftool" in captured.out


def test_cli_bare_invokes_command_picker():
    with patch("pdftool.cli.run_command_picker", return_value=0) as mock_picker:
        ret = main([])
        assert ret == 0
        mock_picker.assert_called_once()


def test_cli_subcommand_no_args_invokes_wizard():
    with patch("pdftool.cli.run_merge_wizard", return_value=0) as mock_merge:
        ret = main(["merge"])
        assert ret == 0
        mock_merge.assert_called_once()

    with patch("pdftool.cli.run_split_wizard", return_value=0) as mock_split:
        ret = main(["split"])
        assert ret == 0
        mock_split.assert_called_once()

    with patch("pdftool.cli.run_compress_wizard", return_value=0) as mock_comp:
        ret = main(["compress"])
        assert ret == 0
        mock_comp.assert_called_once()


def test_cli_merge_basic(pdf_1page: Path, pdf_3pages: Path, tmp_path: Path):
    out_file = tmp_path / "cli_out.pdf"
    ret = main([
        "merge",
        str(pdf_1page),
        f"{pdf_3pages}:1-2",
        "-o",
        str(out_file),
        "-y",
    ])
    assert ret == 0
    assert out_file.exists()
    with pikepdf.open(out_file) as pdf:
        assert len(pdf.pages) == 3


def test_cli_merge_dry_run(pdf_1page: Path, pdf_3pages: Path, tmp_path: Path):
    out_file = tmp_path / "cli_dry_out.pdf"
    ret = main([
        "merge",
        str(pdf_1page),
        str(pdf_3pages),
        "--dry-run",
    ])
    assert ret == 0
    assert not out_file.exists()


def test_cli_split_basic(pdf_5pages: Path, tmp_path: Path):
    out_dir = tmp_path / "cli_split_out"
    ret = main([
        "split",
        str(pdf_5pages),
        "--every",
        "2",
        "-o",
        str(out_dir),
        "-y",
    ])
    assert ret == 0
    assert out_dir.exists()
    parts = list(out_dir.glob("*.pdf"))
    assert len(parts) == 3


def test_cli_compress_basic(tmp_path: Path):
    # Create an image-heavy PDF that can be compressed
    img_path = tmp_path / "cli_img.jpg"
    data = bytes((x * 7 + y * 13) % 256 for y in range(400) for x in range(400) for _ in range(3))
    img = Image.frombytes("RGB", (400, 400), data)
    img.save(img_path, format="JPEG", quality=95)

    pdf_path = tmp_path / "cli_img_doc.pdf"
    c = canvas.Canvas(str(pdf_path), pagesize=letter)
    c.drawImage(str(img_path), 100, 400, width=72, height=72)
    c.showPage()
    c.save()
    img_path.unlink()

    out_file = tmp_path / "cli_comp_out.pdf"
    ret = main([
        "compress",
        str(pdf_path),
        "--level",
        "balanced",
        "-o",
        str(out_file),
        "-y",
    ])
    assert ret == 0
    assert out_file.exists()
    with pikepdf.open(out_file) as pdf:
        assert len(pdf.pages) == 1


def test_cli_manifest(pdf_1page: Path, pdf_3pages: Path, tmp_path: Path):
    out_file = tmp_path / "cli_manifest_out.pdf"
    manifest_path = tmp_path / "cli_manifest.toml"
    manifest_path.write_text(
        f"""
[[jobs]]
output = "{out_file.as_posix()}"
inputs = ["{pdf_1page.as_posix()}", "{pdf_3pages.as_posix()}"]
yes = true
""",
        encoding="utf-8",
    )
    ret = main(["merge", "--manifest", str(manifest_path)])
    assert ret == 0
    assert out_file.exists()
    with pikepdf.open(out_file) as pdf:
        assert len(pdf.pages) == 4


def test_cli_conflict_bookmarks_interleave(pdf_1page: Path, pdf_3pages: Path, tmp_path: Path):
    out_file = tmp_path / "cli_conflict.pdf"
    ret = main([
        "merge",
        str(pdf_1page),
        str(pdf_3pages),
        "-o",
        str(out_file),
        "--bookmarks",
        "--interleave",
    ])
    assert ret == 1
    assert not out_file.exists()
