"""Batch manifest loading and execution for pdftool."""

import tomllib
from pathlib import Path
from rich.console import Console
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
)

from pdftool.core import compress_engine, merge_engine, split_engine
from pdftool.core.options import CompressOptions, MergeOptions, SplitOptions
from pdftool.utils import format_size, get_console, human_readable_size


def load_manifest(
    manifest_path: str | Path,
    dry_run_override: bool = False,
    yes_override: bool = False,
) -> list[MergeOptions | SplitOptions | CompressOptions]:
    """Load a TOML manifest file and return a list of job options instances."""
    m_path = Path(manifest_path).resolve()
    if not m_path.exists():
        raise FileNotFoundError(f"Manifest file not found: '{manifest_path}'")

    with open(m_path, "rb") as f:
        try:
            data = tomllib.load(f)
        except Exception as e:
            raise ValueError(f"Failed to parse TOML manifest '{m_path}': {e}") from e

    jobs_data = data.get("jobs", [])
    if not jobs_data:
        raise ValueError(f"Manifest '{m_path}' contains no [[jobs]] definitions.")

    options_list: list[MergeOptions | SplitOptions | CompressOptions] = []
    for idx, job_dict in enumerate(jobs_data, start=1):
        if not isinstance(job_dict, dict):
            raise ValueError(f"Job #{idx} in manifest must be a table/dictionary.")

        command = str(job_dict.get("command", "merge")).lower()

        if command == "merge":
            job_inputs = job_dict.get("inputs", [])
            if isinstance(job_inputs, str):
                job_inputs = [job_inputs]

            job_options = MergeOptions(
                inputs=job_inputs,
                output=job_dict.get("output"),
                sort=job_dict.get("sort", "natural"),
                recursive=job_dict.get("recursive", False),
                interleave=job_dict.get("interleave", False),
                bookmarks=job_dict.get("bookmarks", False),
                title=job_dict.get("title"),
                author=job_dict.get("author"),
                subject=job_dict.get("subject"),
                keywords=job_dict.get("keywords"),
                no_inherit_metadata=job_dict.get("no_inherit_metadata", False),
                input_password=job_dict.get("input_password"),
                output_password=job_dict.get("output_password"),
                owner_password=job_dict.get("owner_password"),
                compress=job_dict.get("compress", False),
                dry_run=dry_run_override or job_dict.get("dry_run", False),
                yes=yes_override or job_dict.get("yes", False),
            )
            options_list.append(job_options)

        elif command == "split":
            inp = job_dict.get("input")
            if inp is None and "inputs" in job_dict:
                raw_inps = job_dict["inputs"]
                inp = raw_inps[0] if isinstance(raw_inps, list) and raw_inps else str(raw_inps)

            job_options = SplitOptions(
                input=inp,
                ranges=job_dict.get("ranges"),
                every=job_dict.get("every"),
                parts=job_dict.get("parts"),
                each_page=job_dict.get("each_page", False),
                by_bookmarks=job_dict.get("by_bookmarks", False),
                level=job_dict.get("level", 1),
                max_size=job_dict.get("max_size"),
                odd_even=job_dict.get("odd_even", False),
                extract=job_dict.get("extract"),
                out_dir=job_dict.get("out_dir"),
                name=job_dict.get("name"),
                no_inherit_metadata=job_dict.get("no_inherit_metadata", False),
                drop_bookmarks=job_dict.get("drop_bookmarks", False),
                skip_front_matter=job_dict.get("skip_front_matter", False),
                input_password=job_dict.get("input_password"),
                output_password=job_dict.get("output_password"),
                owner_password=job_dict.get("owner_password"),
                dry_run=dry_run_override or job_dict.get("dry_run", False),
                yes=yes_override or job_dict.get("yes", False),
            )
            options_list.append(job_options)

        elif command == "compress":
            job_inputs = job_dict.get("inputs", [])
            if isinstance(job_inputs, str):
                job_inputs = [job_inputs]
            elif not job_inputs and "input" in job_dict:
                job_inputs = [job_dict["input"]]

            job_options = CompressOptions(
                inputs=job_inputs,
                level=job_dict.get("level", "lossless"),
                image_dpi=job_dict.get("image_dpi"),
                jpeg_quality=job_dict.get("jpeg_quality"),
                grayscale=job_dict.get("grayscale", False),
                strip_metadata=job_dict.get("strip_metadata", False),
                strip_extras=job_dict.get("strip_extras", False),
                no_linearize=job_dict.get("no_linearize", False),
                target_size=job_dict.get("target_size"),
                output=job_dict.get("output"),
                out_dir=job_dict.get("out_dir"),
                in_place=job_dict.get("in_place", False),
                sort=job_dict.get("sort", "natural"),
                recursive=job_dict.get("recursive", False),
                input_password=job_dict.get("input_password"),
                output_password=job_dict.get("output_password"),
                owner_password=job_dict.get("owner_password"),
                dry_run=dry_run_override or job_dict.get("dry_run", False),
                yes=yes_override or job_dict.get("yes", False),
            )
            options_list.append(job_options)

        else:
            raise ValueError(
                f"Job #{idx} in manifest has unknown command '{command}'. "
                "Supported commands: 'merge', 'split', 'compress'."
            )

    return options_list


def _execute_job(
    job: MergeOptions | SplitOptions | CompressOptions,
    console: Console,
) -> tuple[bool, str]:
    """Execute a single job and return (success, message)."""
    if isinstance(job, MergeOptions):
        res = merge_engine.execute(job, console=console)
        if res.success:
            size_str = (
                f" ({human_readable_size(res.file_size_bytes)})"
                if res.file_size_bytes is not None
                else ""
            )
            return True, f"{res.output_path}{size_str}"
        return False, res.error_message or "Merge failed"

    elif isinstance(job, SplitOptions):
        res = split_engine.execute(job, console=console)
        if res.success:
            return True, f"{len(res.parts_created)} part(s) ({format_size(res.total_size_bytes)})"
        return False, res.error_message or "Split failed"

    elif isinstance(job, CompressOptions):
        res = compress_engine.execute(job, console=console)
        if res.success:
            return True, f"Saved {format_size(res.total_saved_bytes)} across {len(res.file_reports)} file(s)"
        return False, res.error_message or "Compress failed"

    else:
        raise ValueError(f"Unknown job type: {type(job)}")


def _get_job_name(job: MergeOptions | SplitOptions | CompressOptions, idx: int) -> str:
    """Return descriptive name for a job."""
    if isinstance(job, MergeOptions):
        return job.output or f"Merge Job #{idx}"
    elif isinstance(job, SplitOptions):
        return job.out_dir or job.input or f"Split Job #{idx}"
    elif isinstance(job, CompressOptions):
        return job.output or job.out_dir or (job.inputs[0] if job.inputs else f"Compress Job #{idx}")
    return f"Job #{idx}"


def run_manifest(
    manifest_path: str | Path,
    dry_run_override: bool = False,
    yes_override: bool = False,
    console: Console | None = None,
) -> tuple[int, int]:
    """Execute all jobs in the manifest in order.

    Returns:
    (passed_count, failed_count)
    """
    if console is None:
        console = get_console()

    jobs = load_manifest(
        manifest_path,
        dry_run_override=dry_run_override,
        yes_override=yes_override,
    )
    total_jobs = len(jobs)
    passed_count = 0
    failed_count = 0

    console.print(f"[bold cyan]Running manifest:[/bold cyan] {manifest_path} ({total_jobs} job{'s' if total_jobs > 1 else ''})\n")

    if total_jobs == 1:
        job = jobs[0]
        out_name = _get_job_name(job, 1)
        try:
            success, msg = _execute_job(job, console=console)
            if success:
                passed_count += 1
                if not job.dry_run:
                    console.print(f"[bold green]✓ Job succeeded:[/bold green] {msg}")
            else:
                failed_count += 1
                console.print(f"[bold red]✗ Job failed:[/bold red] {msg}")
        except Exception as e:
            failed_count += 1
            console.print(f"[bold red]✗ Job failed ({out_name}):[/bold red] {e}")
    else:
        # Multi-job execution with progress bar
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            console=console,
        ) as progress:
            overall_task = progress.add_task("[cyan]Processing jobs...", total=total_jobs)

            for idx, job in enumerate(jobs, start=1):
                out_name = _get_job_name(job, idx)
                progress.update(overall_task, description=f"[cyan]Job {idx}/{total_jobs}: {out_name}")
                try:
                    success, msg = _execute_job(job, console=console)
                    if success:
                        passed_count += 1
                        if not job.dry_run:
                            console.print(
                                f"[bold green]✓ Job {idx}/{total_jobs} succeeded:[/bold green] {msg}"
                            )
                    else:
                        failed_count += 1
                        console.print(f"[bold red]✗ Job {idx}/{total_jobs} failed:[/bold red] {msg}")
                except Exception as e:
                    failed_count += 1
                    console.print(f"[bold red]✗ Job {idx}/{total_jobs} failed ({out_name}):[/bold red] {e}")
                finally:
                    progress.advance(overall_task)

    console.print(
        f"\n[bold]Manifest execution complete:[/bold] "
        f"[green]{passed_count} passed[/green], "
        f"[{'red' if failed_count > 0 else 'green'}]{failed_count} failed[/{'red' if failed_count > 0 else 'green'}] "
        f"out of {total_jobs} total."
    )

    return passed_count, failed_count
