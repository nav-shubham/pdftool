# pdftool

A fast, fidelity-first CLI PDF editor tool built with Python 3.11+, `pikepdf` (QPDF), and `rich`.

`pdftool` is designed around the core principle: **correctness/fidelity first, flexibility second, speed third**. It copies PDF content streams losslessly without re-encoding, preserving quality, vectors, color spaces, and fonts unless you explicitly opt into compression.

---

## Installation

`pdftool` is managed with [`uv`](https://docs.astral.sh/uv/):

```bash
# Clone or navigate to the repository
cd D:\PythonTools\pdftool

# Install all dependencies and setup virtual environment
uv sync --all-groups
```

To run `pdftool` directly:

```bash
# Using uv run
uv run pdftool --help

# Or activate the virtual environment
.venv\Scripts\activate
pdftool --help

# Or as a module
python -m pdftool --help
```

---

## Quick Start & Modes of Operation

`pdftool` supports three primary modes of operation:

1. **Flag-driven CLI Mode**: Direct automation with flags and options.
2. **Interactive Wizard Mode**: Triggered by running `pdftool` or `pdftool merge` without input arguments.
3. **Batch Manifest Mode**: Run multiple merge jobs defined in a TOML file.

---

## CLI Reference (`pdftool merge`)

```text
pdftool merge [INPUT ...] -o OUTPUT [options]
```

### Positional Arguments
- `INPUT`: One or more input specifications (paths, directories, or glob patterns, with optional inline page ranges and bookmark labels).

### Output & Overwrite
- `-o, --output PATH`: Target output PDF file path (required in flag mode unless `--dry-run` or `--manifest`).
- `-y, --yes`: Skip confirmation if output file already exists.

### Input Resolution & Sorting
- `--sort {natural,name,mtime,none}`: Sort order when an input expands to multiple files (directory or glob). Default: `natural` (e.g. `page2.pdf` comes before `page10.pdf`).
- `--recursive`: Recursively search subdirectories when an input is a directory.

### Merge Behavior
- `--interleave`: Round-robin pages across inputs instead of sequential concatenation. Each top-level input is treated as one page stream. (Incompatible with `--bookmarks`).
- `--bookmarks, --toc`: Generate top-level outline / table-of-contents bookmarks for each input section. Labeled with the inline `@label` or derived from the filename. (Incompatible with `--interleave`).

### Document Metadata
- `--title TEXT`: Set the merged PDF document title.
- `--author TEXT`: Set the merged PDF author.
- `--subject TEXT`: Set the merged PDF subject.
- `--keywords TEXT`: Set document keywords.
- `--no-inherit-metadata`: Do not inherit metadata from the first input file; start with blank metadata.

### Passwords & Encryption
- `--input-password PWD`: Password to decrypt password-protected input files.
- `--output-password PWD`: Set user (open) password on the output file.
- `--owner-password PWD`: Set owner (permissions) password on the output file (defaults to `--output-password` if omitted).

### Quality & Optimization
- `--compress`: Opt-in: enable object stream generation, flate recompression, and linearization (Fast Web View). *Default: preserve original stream encodings losslessly.*

### Dry-Run & Batch Mode
- `--dry-run`: Display a detailed table of the resolved page-by-page mapping and summary; write no files.
- `--manifest PATH`: Execute batch merge jobs from a TOML manifest file.

---

## Inline Input Grammar

Page selections, reversals, and bookmark labels are specified directly on each input token:

```text
INPUT    := PATH [":" PAGESPEC] ["@" LABEL]
PAGESPEC := ITEM ("," ITEM)*
ITEM     := PAGENUM | PAGENUM "-" PAGENUM
PAGENUM  := <positive integer> | "end"
LABEL    := free text
```

### Examples:
- `report.pdf` — Include all pages in natural forward order.
- `report.pdf:1-5` — Pages 1 through 5 inclusive.
- `report.pdf:1-3,7,10-12` — Specific pages and ranges in exact listed order.
- `report.pdf:end` — Just the last page.
- `report.pdf:10-end` — Page 10 through the end of the document.
- `scans.pdf:end-1` — **Descending range = reverse order**. Reverses all pages from last to first (ideal for duplex scan backsides).
- `chapter1.pdf@Chapter 1 - Introduction` — Set a custom outline/bookmark title.
- `chapter1.pdf:1-10@Chapter 1` — Combine page range and custom bookmark label.
- `"docs/*.pdf"` — Glob pattern expansion (sorted per `--sort`). Note: inline page specs cannot be applied to globs or directories.

---

## Flag Examples

### 1. Basic Sequential Merge
```bash
pdftool merge cover.pdf body.pdf appendix.pdf -o final_report.pdf
```

### 2. Slicing Specific Pages and Setting Bookmarks
```bash
pdftool merge cover.pdf:1 "chapter1.pdf:1-15@Chapter 1" "chapter2.pdf:1-20@Chapter 2" --bookmarks -o manual.pdf
```

### 3. Merging a Directory with Natural Sorting
```bash
pdftool merge "invoices/" --sort natural -o all_invoices.pdf
```

### 4. Duplex Scanner Interleaving (Front + Back Reversal)
```bash
pdftool merge front_pages.pdf "back_pages.pdf:end-1" --interleave -o document.pdf
```

### 5. Encrypted & Compressed Output
```bash
pdftool merge report.pdf -o confidential.pdf --output-password "MySecret" --compress
```

### 6. Dry Run Inspection
```bash
pdftool merge doc1.pdf:1-2 doc2.pdf:3-4 --dry-run
```

---

## Batch Manifest Mode (`--manifest`)

For automated or complex workflows, define merge jobs in a TOML file:

```toml
# manifest.toml
[[jobs]]
output = "output/annual_report_2026.pdf"
inputs = [
  "docs/cover.pdf",
  "docs/chapter1.pdf:1-10@Chapter 1 - Overview",
  "docs/chapter2.pdf@Chapter 2 - Financials",
  "docs/appendix.pdf:1-5@Appendix A",
]
bookmarks = true
sort = "natural"
title = "Annual Company Report 2026"
author = "Finance Team"
compress = true
yes = true

[[jobs]]
output = "output/scans_merged.pdf"
inputs = ["scans/front.pdf", "scans/back.pdf:end-1"]
interleave = true
yes = true
```

Execute with:
```bash
pdftool merge --manifest manifest.toml
```

If any job in a batch fails, `pdftool` logs the error, continues executing remaining jobs, and exits with a non-zero status at the end.

---

## Interactive Wizard Mode

Run `pdftool` or `pdftool merge` without arguments to start the interactive wizard:

```bash
pdftool
```

The wizard guides you step-by-step:
1. Interactive input prompt with immediate page validation, live input table, and `remove` / `done` commands.
2. Interleaving prompt (if 2+ inputs provided).
3. Bookmark generation selection.
4. Output path selection with overwrite safety check.
5. Optional document metadata (Title, Author, Subject).
6. Optional password encryption.
7. Optional compression optimization.
8. Live preview summary table and confirmation before writing.

---

## Architecture & Future Extensibility

The codebase is cleanly decoupled into:
- `pdftool/cli.py` & `pdftool/commands/`: CLI parsing and subparser registration.
- `pdftool/core/options.py`: Unified `MergeOptions` dataclass schema.
- `pdftool/core/input_resolution.py`: Grammar parsing, glob/dir expansions, natural sort key.
- `pdftool/core/merge_engine.py`: Core `pikepdf` engine execution.
- `pdftool/core/manifest.py`: TOML batch parsing and progress tracking.
- `pdftool/interactive.py`: Rich interactive wizard.

Future commands (`split`, `rotate`, `compress`, `watermark`) can be cleanly plugged into `commands/` and `core/` without modifying `merge.py`.
