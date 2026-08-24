"""Pytest fixtures for generating sample PDFs with reportlab."""

import os
from pathlib import Path
import pikepdf
import pytest
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas


def generate_pdf(
    path: Path,
    num_pages: int,
    prefix: str = "Sample",
    title: str | None = None,
    author: str | None = None,
    subject: str | None = None,
) -> Path:
    """Generate a sample PDF with numbered pages and optional metadata."""
    path.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(path), pagesize=letter)
    if title:
        c.setTitle(title)
    if author:
        c.setAuthor(author)
    if subject:
        c.setSubject(subject)

    for i in range(1, num_pages + 1):
        c.drawString(100, 700, f"{prefix} - Page {i}")
        c.drawString(100, 650, f"Token: {prefix}_P{i}")
        c.showPage()
    c.save()
    return path


@pytest.fixture
def temp_dir(tmp_path: Path) -> Path:
    """Provide a temporary directory."""
    return tmp_path


@pytest.fixture
def pdf_1page(tmp_path: Path) -> Path:
    """1-page sample PDF."""
    return generate_pdf(
        tmp_path / "doc_1p.pdf",
        num_pages=1,
        prefix="Doc1P",
        title="Doc 1P Title",
        author="Author A",
        subject="Subject A",
    )


@pytest.fixture
def pdf_3pages(tmp_path: Path) -> Path:
    """3-page sample PDF."""
    return generate_pdf(
        tmp_path / "doc_3p.pdf",
        num_pages=3,
        prefix="Doc3P",
        title="Doc 3P Title",
        author="Author B",
        subject="Subject B",
    )


@pytest.fixture
def pdf_5pages(tmp_path: Path) -> Path:
    """5-page sample PDF."""
    return generate_pdf(
        tmp_path / "doc_5p.pdf",
        num_pages=5,
        prefix="Doc5P",
        title="Doc 5P Title",
        author="Author C",
    )


@pytest.fixture
def pdf_10pages(tmp_path: Path) -> Path:
    """10-page sample PDF."""
    return generate_pdf(
        tmp_path / "doc_10p.pdf",
        num_pages=10,
        prefix="Doc10P",
        title="Doc 10P Title",
    )


@pytest.fixture
def encrypted_pdf(tmp_path: Path) -> Path:
    """Password-protected 3-page sample PDF (password: 'secret123')."""
    plain = generate_pdf(tmp_path / "plain_enc.pdf", num_pages=3, prefix="EncryptedDoc")
    enc_path = tmp_path / "encrypted.pdf"
    with pikepdf.open(plain) as src:
        src.save(
            enc_path,
            encryption=pikepdf.Encryption(
                user="secret123",
                owner="secret123",
                R=6,
                aes=True,
            ),
        )
    plain.unlink(missing_ok=True)
    return enc_path
