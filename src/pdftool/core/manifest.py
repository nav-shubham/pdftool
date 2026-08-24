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

from pdftool.core import merge_engine
from pdftool.core.options import MergeOptions
from pdftool.utils import get_console, human_readable_size


def load_manifest(
    manifest_path: str | Path,
    dry_run_override: bool = False,
    yes_override: bool = False,
) -> list[MergeOptions]:
    """Load a TOML manifest file and return a list of MergeOptions instances."""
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

    options_list: list[MergeOptions] = []
    for idx, job_dict in enumerate(jobs_data, start=1):
        if not isinstance(job_dict, dict):
            raise ValueError(f"Job #{idx} in manifest must be a table/dictionary.")

        # Ensure required output is present if not dry-run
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

    return options_list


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
        try:
            res = merge_engine.execute(job, console=console)
            if res.success:
                passed_count += 1
                if not job.dry_run:
                    size_str = (
                        f" ({human_readable_size(res.file_size_bytes)})"
                        if res.file_size_bytes is not None
                        else ""
                    )
                    console.print(
                        f"[bold green]✓ Job succeeded:[/bold green] {res.output_path}{size_str}"
                    )
            else:
                failed_count += 1
                console.print(f"[bold red]✗ Job failed:[/bold red] {res.error_message}")
        except Exception as e:
            failed_count += 1
            console.print(f"[bold red]✗ Job failed:[/bold red] {e}")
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
                out_name = job.output or f"Job #{idx}"
                progress.update(overall_task, description=f"[cyan]Job {idx}/{total_jobs}: {out_name}")
                try:
                    res = merge_engine.execute(job, console=console)
                    if res.success:
                        passed_count += 1
                        if not job.dry_run:
                            size_str = (
                                f" ({human_readable_size(res.file_size_bytes)})"
                                if res.file_size_bytes is not None
                                else ""
                            )
                            console.print(
                                f"[bold green]✓ Job {idx}/{total_jobs} succeeded:[/bold green] {res.output_path}{size_str}"
                            )
                    else:
                        failed_count += 1
                        console.print(f"[bold red]✗ Job {idx}/{total_jobs} failed:[/bold red] {res.error_message}")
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
