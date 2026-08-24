"""Integration tests for pdftool CLI entry point."""

from pathlib import Path
import pikepdf
import pytest

from pdftool.cli import main


def test_cli_help(capsys):
    with pytest.raises(SystemExit) as exc_info:
        main(["--help"])
    assert exc_info.value.code == 0
    captured = capsys.readouterr()
    assert "pdftool" in captured.out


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
