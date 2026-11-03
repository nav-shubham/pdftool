"""Tests for TOML manifest parsing and batch execution."""

from pathlib import Path
from PIL import Image
import pikepdf
import pytest
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from pdftool.core.manifest import load_manifest, run_manifest
from pdftool.core.options import CompressOptions, MergeOptions, SplitOptions


def test_load_manifest(tmp_path: Path):
    manifest_content = """
[[jobs]]
output = "output1.pdf"
inputs = ["doc1.pdf:1-2@Chapter 1", "doc2.pdf"]
bookmarks = true
sort = "name"
title = "Batch Title"
compress = true

[[jobs]]
output = "output2.pdf"
inputs = ["scan1.pdf", "scan2.pdf:end-1"]
interleave = true
output_password = "pwd"
"""
    manifest_path = tmp_path / "test_manifest.toml"
    manifest_path.write_text(manifest_content, encoding="utf-8")

    jobs = load_manifest(manifest_path)
    assert len(jobs) == 2

    job1 = jobs[0]
    assert isinstance(job1, MergeOptions)
    assert job1.output == "output1.pdf"
    assert job1.inputs == ["doc1.pdf:1-2@Chapter 1", "doc2.pdf"]
    assert job1.bookmarks is True
    assert job1.sort == "name"
    assert job1.title == "Batch Title"
    assert job1.compress is True

    job2 = jobs[1]
    assert isinstance(job2, MergeOptions)
    assert job2.output == "output2.pdf"
    assert job2.interleave is True
    assert job2.output_password == "pwd"


def test_load_manifest_mixed_commands(tmp_path: Path):
    manifest_content = """
[[jobs]]
command = "split"
input = "big_report.pdf"
every = 20
out_dir = "output/report_parts"
name = "{stem}_part{n}"

[[jobs]]
command = "split"
input = "book.pdf"
by_bookmarks = true
level = 1
out_dir = "output/chapters"

[[jobs]]
command = "compress"
inputs = ["scans/a.pdf", "scans/b.pdf"]
level = "balanced"
out_dir = "output/small"
"""
    manifest_path = tmp_path / "mixed_manifest.toml"
    manifest_path.write_text(manifest_content, encoding="utf-8")

    jobs = load_manifest(manifest_path)
    assert len(jobs) == 3

    assert isinstance(jobs[0], SplitOptions)
    assert jobs[0].input == "big_report.pdf"
    assert jobs[0].every == 20
    assert jobs[0].out_dir == "output/report_parts"
    assert jobs[0].name == "{stem}_part{n}"

    assert isinstance(jobs[1], SplitOptions)
    assert jobs[1].input == "book.pdf"
    assert jobs[1].by_bookmarks is True
    assert jobs[1].level == 1
    assert jobs[1].out_dir == "output/chapters"

    assert isinstance(jobs[2], CompressOptions)
    assert jobs[2].inputs == ["scans/a.pdf", "scans/b.pdf"]
    assert jobs[2].level == "balanced"
    assert jobs[2].out_dir == "output/small"


def test_run_manifest_multi_jobs_with_failure(pdf_1page: Path, pdf_3pages: Path, tmp_path: Path):
    out1 = tmp_path / "job1_success.pdf"
    out2 = tmp_path / "job2_fail.pdf"
    out3 = tmp_path / "job3_success.pdf"

    manifest_content = f"""
[[jobs]]
output = "{out1.as_posix()}"
inputs = ["{pdf_1page.as_posix()}", "{pdf_3pages.as_posix()}:1-2"]
bookmarks = true
yes = true

[[jobs]]
output = "{out2.as_posix()}"
inputs = ["non_existent_file.pdf"]
yes = true

[[jobs]]
output = "{out3.as_posix()}"
inputs = ["{pdf_3pages.as_posix()}"]
yes = true
"""
    manifest_path = tmp_path / "batch.toml"
    manifest_path.write_text(manifest_content, encoding="utf-8")

    passed, failed = run_manifest(manifest_path)

    # Job 1 and Job 3 should succeed; Job 2 should fail
    assert passed == 2
    assert failed == 1
    assert out1.exists()
    assert not out2.exists()
    assert out3.exists()

    with pikepdf.open(out1) as pdf1:
        assert len(pdf1.pages) == 3
    with pikepdf.open(out3) as pdf3:
        assert len(pdf3.pages) == 3


def test_run_manifest_mixed_merge_split_compress(pdf_1page: Path, pdf_5pages: Path, tmp_path: Path):
    # Create compressible image PDF for job 4
    img_path = tmp_path / "manifest_img.jpg"
    data = bytes((x * 7 + y * 13) % 256 for y in range(400) for x in range(400) for _ in range(3))
    img = Image.frombytes("RGB", (400, 400), data)
    img.save(img_path, format="JPEG", quality=95)

    comp_input = tmp_path / "manifest_comp_input.pdf"
    c = canvas.Canvas(str(comp_input), pagesize=letter)
    c.drawImage(str(img_path), 100, 400, width=72, height=72)
    c.showPage()
    c.save()
    img_path.unlink()

    merge_out = tmp_path / "manifest_merged.pdf"
    split_dir = tmp_path / "manifest_split"
    comp_out = tmp_path / "manifest_comp.pdf"

    manifest_content = f"""
# Job 1: Merge
[[jobs]]
command = "merge"
output = "{merge_out.as_posix()}"
inputs = ["{pdf_1page.as_posix()}", "{pdf_5pages.as_posix()}:1-2"]
yes = true

# Job 2: Split (deliberate failure: input doesn't exist)
[[jobs]]
command = "split"
input = "missing_input.pdf"
every = 1
yes = true

# Job 3: Split
[[jobs]]
command = "split"
input = "{pdf_5pages.as_posix()}"
every = 2
out_dir = "{split_dir.as_posix()}"
yes = true

# Job 4: Compress
[[jobs]]
command = "compress"
inputs = ["{comp_input.as_posix()}"]
output = "{comp_out.as_posix()}"
level = "balanced"
yes = true
"""
    manifest_path = tmp_path / "mixed_run.toml"
    manifest_path.write_text(manifest_content, encoding="utf-8")

    passed, failed = run_manifest(manifest_path)

    # Jobs 1, 3, 4 should pass; Job 2 should fail
    assert passed == 3
    assert failed == 1
    assert merge_out.exists()
    assert split_dir.exists()
    assert len(list(split_dir.glob("*.pdf"))) == 3  # 5 pages every 2 -> 3 parts
    assert comp_out.exists()


def test_run_manifest_dry_run_override(pdf_1page: Path, tmp_path: Path):
    out1 = tmp_path / "dry_job.pdf"
    manifest_content = f"""
[[jobs]]
output = "{out1.as_posix()}"
inputs = ["{pdf_1page.as_posix()}"]
yes = true
"""
    manifest_path = tmp_path / "dry_batch.toml"
    manifest_path.write_text(manifest_content, encoding="utf-8")

    passed, failed = run_manifest(manifest_path, dry_run_override=True)
    assert passed == 1
    assert failed == 0
    assert not out1.exists()
