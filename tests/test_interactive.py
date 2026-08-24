"""Tests for the interactive wizard mode."""

from pathlib import Path
from unittest.mock import patch
import pikepdf
import pytest

from pdftool.interactive import run_interactive


def test_interactive_wizard_flow(pdf_1page: Path, pdf_3pages: Path, tmp_path: Path):
    out_file = tmp_path / "interactive_out.pdf"

    # Simulate user answers for interactive wizard:
    # 1. Input 1: str(pdf_1page) -> all pages
    # 2. Input 2: str(pdf_3pages) -> range "1-2"
    # 3. 'done' to finish input collection
    # 4. Interleave? False
    # 5. Bookmarks? True
    # 6. Output path: str(out_file)
    # 7. Title: "Interactive Title"
    # 8. Author: "Interactive Author"
    # 9. Subject: "Interactive Subject"
    # 10. Output user pwd: "" (none)
    # 11. Compression: False
    # 12. Proceed with merge? True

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
