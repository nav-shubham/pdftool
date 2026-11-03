"""Tests for the interactive wizard mode."""

from pathlib import Path
from unittest.mock import patch
from PIL import Image
import pikepdf
import pytest
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from pdftool.interactive import (
    run_command_picker,
    run_compress_wizard,
    run_interactive,
    run_split_wizard,
)


def test_interactive_wizard_flow(pdf_1page: Path, pdf_3pages: Path, tmp_path: Path):
    out_file = tmp_path / "interactive_out.pdf"

    prompt_responses = [
        str(pdf_1page),  # Add file 1
        "",  # pagespec for file 1 (all)
        str(pdf_3pages),  # Add file 2
        "1-2",  # pagespec for file 2
        "done",  # done adding
        str(out_file),  # output path
        "Interactive Title",  # Title
        "Interactive Author",  # Author
        "Interactive Subject",  # Subject
        "",  # Password
    ]

    confirm_responses = [
        False,  # Interleave?
        True,  # Bookmarks?
        False,  # Compress?
        True,  # Final proceed?
    ]

    with patch("rich.prompt.Prompt.ask", side_effect=prompt_responses), \
         patch("rich.prompt.Confirm.ask", side_effect=confirm_responses):
        ret = run_interactive()

    assert ret == 0
    assert out_file.exists()

    with pikepdf.open(out_file) as pdf:
        assert len(pdf.pages) == 3
        assert str(pdf.docinfo.get("/Title")) == "Interactive Title"
        with pdf.open_outline() as outline:
            items = list(outline.root)
            assert len(items) == 2


def test_command_picker_dispatch():
    with patch("rich.prompt.Prompt.ask", return_value="merge"), \
         patch("pdftool.interactive.run_merge_wizard", return_value=0) as mock_merge:
        assert run_command_picker() == 0
        mock_merge.assert_called_once()

    with patch("rich.prompt.Prompt.ask", return_value="split"), \
         patch("pdftool.interactive.run_split_wizard", return_value=0) as mock_split:
        assert run_command_picker() == 0
        mock_split.assert_called_once()

    with patch("rich.prompt.Prompt.ask", return_value="compress"), \
         patch("pdftool.interactive.run_compress_wizard", return_value=0) as mock_comp:
        assert run_command_picker() == 0
        mock_comp.assert_called_once()


def test_split_wizard_flow(pdf_5pages: Path, tmp_path: Path):
    out_dir = tmp_path / "split_wizard_out"

    # Wizard steps:
    # 1. input path: str(pdf_5pages)
    # 2. mode choice: "2" (--every)
    # 3. chunk size: "2"
    # 4. out_dir: str(out_dir)
    # 5. template: "" (default)
    # 6. password: "" (none)
    prompt_responses = [
        str(pdf_5pages),
        "2",
        "2",
        str(out_dir),
        "",
        "",
    ]
    confirm_responses = [
        True,  # Proceed with split?
    ]

    with patch("rich.prompt.Prompt.ask", side_effect=prompt_responses), \
         patch("rich.prompt.Confirm.ask", side_effect=confirm_responses):
        ret = run_split_wizard()

    assert ret == 0
    assert out_dir.exists()
    parts = list(out_dir.glob("*.pdf"))
    assert len(parts) == 3


def test_compress_wizard_flow(tmp_path: Path):
    # Create compressible image PDF
    img_path = tmp_path / "wiz_img.jpg"
    data = bytes((x * 7 + y * 13) % 256 for y in range(400) for x in range(400) for _ in range(3))
    img = Image.frombytes("RGB", (400, 400), data)
    img.save(img_path, format="JPEG", quality=95)

    pdf_path = tmp_path / "wiz_doc.pdf"
    c = canvas.Canvas(str(pdf_path), pagesize=letter)
    c.drawImage(str(img_path), 100, 400, width=72, height=72)
    c.showPage()
    c.save()
    img_path.unlink()

    out_dir = tmp_path / "comp_wizard_out"

    # Wizard steps:
    # 1. input: str(pdf_path)
    # 2. 'done'
    # 3. level: "2" (balanced)
    # 4. target size: "" (none)
    # 5. output destination: "2" (output folder)
    # 6. output folder: str(out_dir)
    prompt_responses = [
        str(pdf_path),
        "done",
        "2",
        "",
        "2",
        str(out_dir),
    ]
    confirm_responses = [
        False,  # Grayscale?
        False,  # Strip metadata?
        True,   # Proceed?
    ]

    with patch("rich.prompt.Prompt.ask", side_effect=prompt_responses), \
         patch("rich.prompt.Confirm.ask", side_effect=confirm_responses):
        ret = run_compress_wizard()

    assert ret == 0
    assert out_dir.exists()
    assert (out_dir / "wiz_doc.pdf").exists()
