> **Archived.** Replaced by the Rust version: [nav-shubham/pdftool-rs](https://github.com/nav-shubham/pdftool-rs).

# pdftool

A fast, fidelity-first CLI PDF editor tool built with Python 3.11+, `pikepdf` (QPDF), Pillow, and `rich`.

`pdftool` is designed around the core principle: **correctness and fidelity first, flexibility second, speed third**. It copies PDF content streams losslessly without re-encoding, preserving quality, vectors, color spaces, and fonts unless you explicitly opt into lossy compression.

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

1. **Flag-driven CLI Mode**: Direct automation with flags and options (`merge`, `split`, `compress`).
2. **Interactive Wizard Mode**:
   - Bare `pdftool` launches the top-level command picker (merge / split / compress).
   - `pdftool <command>` without inputs launches that specific command's interactive wizard.
3. **Batch Manifest Mode**: Run multiple merge, split, and compress jobs defined in a TOML file via `--manifest`.

---

## Command Reference

### 1. `pdftool merge`

Combine multiple PDFs, select page ranges, set bookmarks, metadata, and encryption.

```text
pdftool merge [INPUT ...] -o OUTPUT [options]
```

#### Flags & Options
- `INPUT`: One or more input paths, directories, or globs with optional inline ranges (`:1-5`) and labels (`@Label`).
- `-o, --output PATH`: Target output PDF file path.
- `-y, --yes`: Skip confirmation if output file already exists.
- `--sort {natural,name,mtime,none}`: Sort order when an input expands to multiple files (default: `natural`).
- `--recursive`: Recursively search subdirectories when an input is a directory.
- `--interleave`: Round-robin pages across inputs instead of sequential concatenation.
- `--bookmarks, --toc`: Generate outline / TOC bookmarks for each input section.
- `--title, --author, --subject, --keywords`: Document metadata overrides.
- `--no-inherit-metadata`: Start with blank metadata.
- `--input-password PWD`: Password to decrypt input files.
- `--output-password PWD`, `--owner-password PWD`: Encrypt output PDF (AES 256).
- `--compress`: Opt-in: enable object stream generation, flate recompression, and linearization.
- `--dry-run`: Display detailed page plan; write no files.
- `--manifest PATH`: Execute batch jobs from a TOML manifest file.

---

### 2. `pdftool split`

Split a single PDF document into multiple files. **Exactly one mode is required.**

```text
pdftool split INPUT (mode) [options]
```

#### Split Modes
| Flag | Behavior | Default Name Template |
|---|---|---|
| `--ranges SPEC` | Comma-separated ranges; each item becomes its own file (`SPEC` uses PAGESPEC grammar: `1-5,6-10,11-end`, descending = reversed). | `{stem}_part{n}` |
| `--every N` | Consecutive chunks of N pages; last chunk may be shorter. N >= 1. | `{stem}_part{n}` |
| `--parts N` | N chunks as equal as possible (differ by at most 1, larger chunks first). | `{stem}_part{n}` |
| `--each-page` | One file per page (equivalent to `--every 1`). | `{stem}_page{n}` |
| `--by-bookmarks` | Split at outline bookmarks at `--level L` (default: 1). Unresolvable bookmarks skipped with warning. Pages before first bookmark become "Front matter". | `{stem}_{n}_{title}` |
| `--max-size SIZE` | Pack consecutive pages into parts <= SIZE (e.g. `10MB`). Preserves page order; single oversize page gets its own part with warning. | `{stem}_part{n}` |
| `--odd-even` | Two files: odd pages (`odd`) and even pages (`even`). | `{stem}_{title}` |
| `--extract SPEC` | Extract selected pages into ONE single file. | `{stem}_extract` |

#### Output & Options
- `-o, --out-dir DIR`: Directory for split parts (default: `<stem>_split` beside input).
- `--name TEMPLATE`: Filename template without `.pdf`.
  Placeholders: `{stem}`, `{n}` (zero-padded part number), `{total}`, `{start}`, `{end}`, `{title}`.
- `--level L`: Hierarchy depth for `--by-bookmarks` (1 = top-level, default: 1).
- `--skip-front-matter`: In `--by-bookmarks`, discard pages before first bookmark instead of creating a "Front matter" part.
- `--drop-bookmarks`: Do not carry outline bookmarks into split parts (default: remapped bookmarks are preserved).
- `--no-inherit-metadata`: Start parts with blank docinfo.
- `--input-password PWD`: Password for encrypted input.
- `--output-password PWD`, `--owner-password PWD`: Protect all created parts.
- `--dry-run`: Display split plan table; write no files.
- `-y, --yes`: Overwrite existing files without prompting.

---

### 3. `pdftool compress`

Optimize and compress PDF documents losslessly or with lossy image re-encoding.

```text
pdftool compress INPUT [INPUT ...] [options]
```

#### Optimization Levels & Settings
- `--level {lossless,balanced,aggressive}`:
  - `lossless` (default): Cleans unreferenced objects, flate recompression, generates object streams, linearizes. Never re-encodes images.
  - `balanced`: Target 150 DPI, JPEG quality 75. Downsamples only when effective DPI > 1.5x target (>225 DPI).
  - `aggressive`: Target 100 DPI, JPEG quality 60. Downsamples only when effective DPI > 1.5x target (>150 DPI).
- `--image-dpi N`: Override target DPI.
- `--jpeg-quality Q`: Override JPEG quality (1–95).
- `--grayscale`: Convert eligible images to grayscale (explicit opt-in).
- `--target-size SIZE`: Progressively try stronger ladder settings until the file is <= SIZE (e.g. `5MB`).
- `--strip-metadata`: Remove docinfo and XMP metadata.
- `--strip-extras`: Remove page thumbnails (`/Thumb`) and `/PieceInfo`.
- `--no-linearize`: Disable Fast Web View linearization (enabled by default).

#### Output Destinations
- `-o, --output PATH`: Single input only.
- `--out-dir DIR`: Directory for multiple compressed files (preserves filenames).
- `--in-place`: Overwrite original file in-place (requires `-y` or confirmation).
- Default: `{stem}_compressed.pdf` next to each input file.

#### Safety & Features
- **Never larger**: If compressed size >= original size, the file is not written and reported as "already optimal".
- **Effective DPI**: Derived from content stream transformation matrices (`cm`/`q`/`Q`), never page boundaries.
- **Deduplication**: Images shared across multiple pages (`objgen`) are processed only once.
- **Digital signatures**: Refuses to compress signed PDFs unless `-y` is passed.
- `--dry-run`: Analysis table of all images (page, dimensions, effective DPI, action, reason) without writing.

---

## Examples

### Split Examples

```bash
# 1. Split by custom ranges
pdftool split document.pdf --ranges "1-5,6-10,11-end"

# 2. Split every 10 pages
pdftool split book.pdf --every 10 -o output/chunks/

# 3. Split into 3 equal parts
pdftool split report.pdf --parts 3 --name "{stem}_section{n}"

# 4. Split each page into individual files
pdftool split portfolio.pdf --each-page

# 5. Split by outline bookmarks (level 1 chapters)
pdftool split manual.pdf --by-bookmarks --level 1 -o output/chapters/

# 6. Split by maximum part size (pack pages <= 5MB)
pdftool split archive.pdf --max-size 5MB

# 7. Split into odd and even pages
pdftool split scan.pdf --odd-even

# 8. Extract specific pages into one file
pdftool split report.pdf --extract "1-3,7,12-end"
```

### Compress Examples

```bash
# 1. Lossless optimization (default)
pdftool compress large_document.pdf

# 2. Balanced compression (150 DPI, 75 quality)
pdftool compress scan.pdf --level balanced

# 3. Aggressive compression with grayscale conversion
pdftool compress scan.pdf --level aggressive --grayscale

# 4. Target a specific maximum file size
pdftool compress presentation.pdf --target-size 5MB

# 5. Strip metadata and page thumbnails
pdftool compress confidential.pdf --level balanced --strip-metadata --strip-extras

# 6. In-place compression of multiple files
pdftool compress "archive/*.pdf" --level balanced --in-place -y

# 7. Dry run image analysis
pdftool compress document.pdf --level balanced --dry-run
```

---

## Batch Manifest Mode (`--manifest`)

Define multi-command batch operations (`merge`, `split`, `compress`) in a single TOML file:

```toml
# sample_manifest.toml

# Merge job
[[jobs]]
command = "merge"
output = "output/annual_report_2026.pdf"
inputs = [
  "docs/cover.pdf",
  "docs/chapter1.pdf:1-10@Chapter 1 - Overview",
  "docs/chapter2.pdf@Chapter 2 - Financials",
]
bookmarks = true
compress = true
yes = true

# Split job by page count
[[jobs]]
command = "split"
input = "big_report.pdf"
every = 20
out_dir = "output/report_parts"
name = "{stem}_part{n}"
yes = true

# Split job by bookmarks
[[jobs]]
command = "split"
input = "book.pdf"
by_bookmarks = true
level = 1
out_dir = "output/chapters"
yes = true

# Compress job
[[jobs]]
command = "compress"
inputs = ["scans/a.pdf", "scans/b.pdf"]
level = "balanced"
out_dir = "output/small"
yes = true
```

Execute with:
```bash
pdftool merge --manifest sample_manifest.toml
```

If any job fails, `pdftool` logs the error, continues executing remaining jobs, and exits with non-zero exit code at the end. Existing manifests without `command` default to `merge`.

---

## Interactive Wizards

Run `pdftool` with no arguments to open the command picker:

```bash
pdftool
```

Or run any command without inputs:
- `pdftool merge` -> launches merge wizard
- `pdftool split` -> launches split wizard
- `pdftool compress` -> launches compress wizard
