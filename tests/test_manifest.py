"""Tests for TOML manifest parsing and batch execution."""

from pathlib import Path
import pikepdf
import pytest

from pdftool.core.manifest import load_manifest, run_manifest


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
    assert job1.output == "output1.pdf"
    assert job1.inputs == ["doc1.pdf:1-2@Chapter 1", "doc2.pdf"]
    assert job1.bookmarks is True
    assert job1.sort == "name"
    assert job1.title == "Batch Title"
    assert job1.compress is True

    job2 = jobs[1]
    assert job2.output == "output2.pdf"
    assert job2.interleave is True
    assert job2.output_password == "pwd"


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
