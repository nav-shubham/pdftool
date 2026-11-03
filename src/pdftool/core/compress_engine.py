"""Core compress engine for optimizing and compressing PDF documents."""

import io
import math
import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from PIL import Image
import pikepdf
from rich.console import Console
from rich.table import Table

from pdftool.core.input_resolution import (
    expand_input_spec,
    parse_input_token,
    sort_paths,
)
from pdftool.core.merge_engine import open_pdf_safely
from pdftool.core.options import (
    CompressFileReport,
    CompressOptions,
    CompressResult,
)
from pdftool.utils import format_size, get_console, parse_size

# Level defaults
LEVEL_SETTINGS = {
    "lossless": {"dpi": None, "quality": None},
    "balanced": {"dpi": 150, "quality": 75},
    "aggressive": {"dpi": 100, "quality": 60},
}


def _multiply_matrix(m1: list[float], m2: list[float]) -> list[float]:
    """Multiply two 2D affine transformation matrices in PDF order: m2 x m1."""
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return [
        a2 * a1 + b2 * c1,
        a2 * b1 + b2 * d1,
        c2 * a1 + d2 * c1,
        c2 * b1 + d2 * d1,
        e2 * a1 + f2 * c1 + e1,
        e2 * b1 + f2 * d1 + f1,
    ]


@dataclass
class _ImagePlacement:
    max_effective_dpi: float
    min_placed_pt: tuple[float, float]
    page_numbers: set[int]


def _analyze_page_images(
    page: pikepdf.Page,
    page_num: int,
    pdf: pikepdf.Pdf,
    placements: dict[tuple[int, int], _ImagePlacement],
) -> None:
    """Walk content stream tracking CTM and calculate placed effective DPI for images."""
    try:
        content_ops = pikepdf.parse_content_stream(page)
    except Exception:
        return

    ctm_stack: list[list[float]] = []
    current_ctm = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]

    def process_xobject(xobj_name: str, ctm: list[float], depth: int = 0) -> None:
        if depth > 10:
            return

        # Check resources on page or pdf
        xobjects_dict = None
        if "/Resources" in page and "/XObject" in page.Resources:
            xobjects_dict = page.Resources.XObject
        if not xobjects_dict or xobj_name not in xobjects_dict:
            return

        xobj = xobjects_dict[xobj_name]
        subtype = xobj.get("/Subtype")

        if subtype == pikepdf.Name.Image:
            objgen = xobj.objgen
            w_px = int(xobj.get("/Width", 0))
            h_px = int(xobj.get("/Height", 0))
            if w_px <= 0 or h_px <= 0:
                return

            placed_w = math.hypot(ctm[0], ctm[1])
            placed_h = math.hypot(ctm[2], ctm[3])
            if placed_w <= 0.01 or placed_h <= 0.01:
                return

            dpi_x = (w_px * 72.0) / placed_w
            dpi_y = (h_px * 72.0) / placed_h
            effective_dpi = max(dpi_x, dpi_y)

            if objgen not in placements:
                placements[objgen] = _ImagePlacement(
                    max_effective_dpi=effective_dpi,
                    min_placed_pt=(placed_w, placed_h),
                    page_numbers={page_num},
                )
            else:
                existing = placements[objgen]
                existing.page_numbers.add(page_num)
                if effective_dpi > existing.max_effective_dpi:
                    existing.max_effective_dpi = effective_dpi
                    existing.min_placed_pt = (placed_w, placed_h)

        elif subtype == pikepdf.Name.Form:
            # Recurse into Form XObject
            form_ctm = list(ctm)
            if "/Matrix" in xobj:
                form_matrix = [float(v) for v in xobj.Matrix]
                form_ctm = _multiply_matrix(form_ctm, form_matrix)

            try:
                form_ops = pikepdf.parse_content_stream(xobj)
            except Exception:
                return

            sub_stack: list[list[float]] = []
            sub_ctm = list(form_ctm)
            for op in form_ops:
                op_name = str(op.operator)
                if op_name == "q":
                    sub_stack.append(list(sub_ctm))
                elif op_name == "Q":
                    if sub_stack:
                        sub_ctm = sub_stack.pop()
                elif op_name == "cm":
                    if len(op.operands) >= 6:
                        matrix = [float(v) for v in op.operands[:6]]
                        sub_ctm = _multiply_matrix(sub_ctm, matrix)
                elif op_name == "Do":
                    if len(op.operands) >= 1:
                        sub_name = str(op.operands[0])
                        # If Form has its own Resources
                        if "/Resources" in xobj and "/XObject" in xobj.Resources and sub_name in xobj.Resources.XObject:
                            nested_xobj = xobj.Resources.XObject[sub_name]
                            if nested_xobj.get("/Subtype") == pikepdf.Name.Image:
                                n_objgen = nested_xobj.objgen
                                n_w = int(nested_xobj.get("/Width", 0))
                                n_h = int(nested_xobj.get("/Height", 0))
                                if n_w > 0 and n_h > 0:
                                    n_pw = math.hypot(sub_ctm[0], sub_ctm[1])
                                    n_ph = math.hypot(sub_ctm[2], sub_ctm[3])
                                    if n_pw > 0.01 and n_ph > 0.01:
                                        n_dpi = max((n_w * 72.0) / n_pw, (n_h * 72.0) / n_ph)
                                        if n_objgen not in placements:
                                            placements[n_objgen] = _ImagePlacement(
                                                max_effective_dpi=n_dpi,
                                                min_placed_pt=(n_pw, n_ph),
                                                page_numbers={page_num},
                                            )
                                        else:
                                            existing = placements[n_objgen]
                                            existing.page_numbers.add(page_num)
                                            if n_dpi > existing.max_effective_dpi:
                                                existing.max_effective_dpi = n_dpi
                                                existing.min_placed_pt = (n_pw, n_ph)

    for op in content_ops:
        op_name = str(op.operator)
        if op_name == "q":
            ctm_stack.append(list(current_ctm))
        elif op_name == "Q":
            if ctm_stack:
                current_ctm = ctm_stack.pop()
        elif op_name == "cm":
            if len(op.operands) >= 6:
                matrix = [float(v) for v in op.operands[:6]]
                current_ctm = _multiply_matrix(current_ctm, matrix)
        elif op_name == "Do":
            if len(op.operands) >= 1:
                x_name = str(op.operands[0])
                process_xobject(x_name, current_ctm)


def _check_image_skip_rules(
    raw: pikepdf.Stream,
    placement: _ImagePlacement | None,
) -> tuple[bool, str]:
    """Check if image must be skipped based on §3.2 rules.

    Returns (should_skip, reason).
    """
    # 1. /ImageMask true
    if bool(raw.get("/ImageMask", False)):
        return True, "image mask"

    # 2. /Mask array
    if "/Mask" in raw and isinstance(raw["/Mask"], (list, pikepdf.Array)):
        return True, "mask array"

    # 3. Non-default /Decode
    if "/Decode" in raw:
        decode_val = list(raw["/Decode"])
        # Standard default decode for 1-component is [0, 1], 3-component is [0, 1, 0, 1, 0, 1]
        default_1 = [0, 1]
        default_3 = [0, 1, 0, 1, 0, 1]
        if decode_val != default_1 and decode_val != default_3:
            return True, "custom decode"

    # 4. ColorSpace check: skip Indexed, CMYK, Separation, DeviceN
    cs = raw.get("/ColorSpace")
    if cs is not None:
        cs_str = str(cs)
        if any(unsupported in cs_str for unsupported in ["Indexed", "CMYK", "Separation", "DeviceN"]):
            return True, f"unsupported colorspace ({cs_str})"

    # 5. JPX, JBIG2, CCITT, 1-bit images
    flt = raw.get("/Filter")
    if flt is not None:
        flt_str = str(flt)
        if any(f in flt_str for f in ["JPXDecode", "JBIG2Decode", "CCITTFaxDecode"]):
            return True, f"filter {flt_str}"

    bpc = int(raw.get("/BitsPerComponent", 8))
    if bpc == 1:
        return True, "1-bit image"

    # 6. Tiny images (< 64 px on either side or < ~10 KB raw)
    w = int(raw.get("/Width", 0))
    h = int(raw.get("/Height", 0))
    if w < 64 or h < 64:
        return True, f"tiny dimensions ({w}x{h})"

    try:
        raw_bytes_len = len(raw.read_raw_bytes())
    except Exception:
        raw_bytes_len = 0

    if raw_bytes_len < 10240:  # ~10 KB
        return True, f"tiny file size ({raw_bytes_len} bytes)"

    return False, ""


def has_digital_signatures(pdf: pikepdf.Pdf) -> bool:
    """Detect digital signatures in document."""
    if "/AcroForm" in pdf.Root:
        acro = pdf.Root.AcroForm
        if "/SigFlags" in acro and int(acro["/SigFlags"]) > 0:
            return True
        if "/Fields" in acro:
            for field_obj in acro["/Fields"]:
                if field_obj.get("/FT") == pikepdf.Name.Sig:
                    return True
    return False


def is_pdfa(pdf: pikepdf.Pdf) -> bool:
    """Detect if PDF declares PDF/A conformance in XMP metadata."""
    if "/Metadata" in pdf.Root:
        try:
            raw_meta = bytes(pdf.Root.Metadata.read_raw_bytes()).decode("utf-8", errors="ignore")
            if "pdfaid" in raw_meta.lower():
                return True
        except Exception:
            pass
    return False


def _process_images_in_pdf(
    pdf: pikepdf.Pdf,
    placements: dict[tuple[int, int], _ImagePlacement],
    target_dpi: int | None,
    quality: int,
    grayscale: bool,
    console: Console | None = None,
) -> tuple[int, int]:
    """Process all eligible images in pdf according to rules.

    Returns (recompressed_count, skipped_count).
    """
    # Enumerate unique images by objgen
    unique_images: dict[tuple[int, int], tuple[str, pikepdf.Stream]] = {}
    for page in pdf.pages:
        img_dict = getattr(page, "get_images", lambda: page.images)()
        for name, raw in img_dict.items():
            if raw.objgen not in unique_images:
                unique_images[raw.objgen] = (name, raw)
        if "/Resources" in page and "/XObject" in page.Resources:
            for name, obj in page.Resources.XObject.items():
                if obj.get("/Subtype") == pikepdf.Name.Image and obj.objgen not in unique_images:
                    unique_images[obj.objgen] = (str(name), obj)

    recompressed_count = 0
    skipped_count = 0

    for objgen, (name, raw) in unique_images.items():
        placement = placements.get(objgen)
        should_skip, skip_reason = _check_image_skip_rules(raw, placement)
        if should_skip:
            skipped_count += 1
            continue

        try:
            # Decode to PIL image
            pil_img = pikepdf.PdfImage(raw).as_pil_image()
        except Exception:
            skipped_count += 1
            continue

        # Convert to RGB if needed (or L if grayscale)
        if grayscale:
            pil_img = pil_img.convert("L")
        elif pil_img.mode not in ("RGB", "L"):
            # e.g. RGBA -> composite or convert to RGB
            if "A" in pil_img.mode:
                # If image has SMask in PDF, keep base RGB
                pil_img = pil_img.convert("RGB")
            else:
                pil_img = pil_img.convert("RGB")

        orig_w, orig_h = pil_img.size
        new_w, new_h = orig_w, orig_h

        # Downsample check
        if target_dpi is not None and placement is not None:
            max_dpi = placement.max_effective_dpi
            if max_dpi > 1.5 * target_dpi:
                pw, ph = placement.min_placed_pt
                calc_w = max(1, round(pw * target_dpi / 72.0))
                calc_h = max(1, round(ph * target_dpi / 72.0))
                # Only downsample, never upscale
                if calc_w < orig_w and calc_h < orig_h:
                    new_w, new_h = calc_w, calc_h
                    pil_img = pil_img.resize((new_w, new_h), Image.Resampling.LANCZOS)

        # Re-encode as JPEG
        out_buf = io.BytesIO()
        pil_img.save(out_buf, format="JPEG", quality=quality, optimize=True)
        jpeg_bytes = out_buf.getvalue()

        orig_raw_len = len(raw.read_raw_bytes())

        # Only replace if new stream is smaller than original raw bytes
        if len(jpeg_bytes) < orig_raw_len:
            raw.write(jpeg_bytes, filter=pikepdf.Name.DCTDecode)
            raw.Width, raw.Height = new_w, new_h
            if "/DecodeParms" in raw:
                del raw["/DecodeParms"]
            if grayscale:
                raw.ColorSpace = pikepdf.Name.DeviceGray
            recompressed_count += 1
        else:
            skipped_count += 1

    return recompressed_count, skipped_count


def _save_pdf_lossless(
    pdf: pikepdf.Pdf,
    dest: io.BytesIO | Path,
    options: CompressOptions,
) -> None:
    """Apply lossless pass modifications and save with optimization settings."""
    pdf.remove_unreferenced_resources()

    if options.strip_metadata:
        if pdf.docinfo:
            pdf.docinfo.clear()
        if "/Metadata" in pdf.Root:
            del pdf.Root["/Metadata"]

    if options.strip_extras:
        if "/PieceInfo" in pdf.Root:
            del pdf.Root["/PieceInfo"]
        for p in pdf.pages:
            if "/Thumb" in p:
                del p["/Thumb"]
            if "/PieceInfo" in p:
                del p["/PieceInfo"]

    save_kwargs: dict[str, Any] = {
        "compress_streams": True,
        "object_stream_mode": pikepdf.ObjectStreamMode.generate,
        "recompress_flate": True,
        "linearize": not options.no_linearize,
    }

    if options.output_password:
        owner_pwd = (
            options.owner_password
            if options.owner_password is not None
            else options.output_password
        )
        save_kwargs["encryption"] = pikepdf.Encryption(
            user=options.output_password,
            owner=owner_pwd,
            R=6,
            aes=True,
        )

    pdf.save(dest, **save_kwargs)


def _run_dry_run_analysis(
    input_file: Path,
    pdf: pikepdf.Pdf,
    placements: dict[tuple[int, int], _ImagePlacement],
    target_dpi: int | None,
    console: Console,
) -> None:
    """Perform dry-run analysis and display image analysis table."""
    table = Table(
        title=f"Compression Analysis (Dry Run): {input_file.name}",
        show_header=True,
        header_style="bold cyan",
    )
    table.add_column("Page", justify="right", style="cyan")
    table.add_column("Image Name", style="white")
    table.add_column("Dimensions", justify="right", style="green")
    table.add_column("Effective DPI", justify="right", style="yellow")
    table.add_column("Action", style="magenta")
    table.add_column("Details", style="dim")

    unique_images: dict[tuple[int, int], tuple[str, pikepdf.Stream, set[int]]] = {}
    for p_idx, page in enumerate(pdf.pages, start=1):
        img_dict = getattr(page, "get_images", lambda: page.images)()
        for name, raw in img_dict.items():
            if raw.objgen not in unique_images:
                unique_images[raw.objgen] = (name, raw, {p_idx})
            else:
                unique_images[raw.objgen][2].add(p_idx)
        if "/Resources" in page and "/XObject" in page.Resources:
            for name, obj in page.Resources.XObject.items():
                if obj.get("/Subtype") == pikepdf.Name.Image:
                    if obj.objgen not in unique_images:
                        unique_images[obj.objgen] = (str(name), obj, {p_idx})
                    else:
                        unique_images[obj.objgen][2].add(p_idx)

    for objgen, (name, raw, pages_set) in unique_images.items():
        pages_str = ", ".join(str(p) for p in sorted(pages_set))
        w = int(raw.get("/Width", 0))
        h = int(raw.get("/Height", 0))
        dim_str = f"{w}x{h}"

        placement = placements.get(objgen)
        dpi_str = f"{placement.max_effective_dpi:.1f}" if placement else "N/A"

        should_skip, reason = _check_image_skip_rules(raw, placement)
        if should_skip:
            action = "[yellow]Skip[/yellow]"
            details = reason
        elif target_dpi is None:
            action = "[cyan]Preserve[/cyan]"
            details = "lossless mode"
        elif placement is not None and placement.max_effective_dpi > 1.5 * target_dpi:
            pw, ph = placement.min_placed_pt
            calc_w = max(1, round(pw * target_dpi / 72.0))
            calc_h = max(1, round(ph * target_dpi / 72.0))
            action = "[green]Downsample[/green]"
            details = f"resample to ~{calc_w}x{calc_h} ({target_dpi} DPI)"
        else:
            action = "[blue]Recompress[/blue]"
            details = f"re-encode JPEG (DPI {dpi_str} <= 1.5x target)"

        table.add_row(pages_str, name, dim_str, dpi_str, action, details)

    console.print(table)
    console.print(
        f"[dim]Total unique images analyzed: {len(unique_images)}. No files written.[/dim]\n"
    )


def compress_single_file(
    input_file: Path,
    target_output: Path,
    options: CompressOptions,
    console: Console,
) -> CompressFileReport:
    """Compress a single PDF file according to CompressOptions."""
    start_time = time.time()
    orig_size = input_file.stat().st_size

    # Open PDF
    pdf = open_pdf_safely(input_file, options.input_password)

    try:
        # Check digital signatures
        if has_digital_signatures(pdf) and not options.yes:
            raise ValueError(
                f"File '{input_file.name}' contains digital signatures. "
                "Compression will invalidate them. Re-run with -y / --yes to proceed anyway."
            )

        # PDF/A warning
        if is_pdfa(pdf) and options.level != "lossless":
            console.print(
                f"[yellow]Warning:[/yellow] '{input_file.name}' declares PDF/A conformance. "
                "Lossy image compression may break PDF/A conformance."
            )

        # Password warning
        if options.input_password and not options.output_password:
            console.print(
                f"[yellow]Warning:[/yellow] Encrypted file '{input_file.name}' is being saved without --output-password; "
                "output will be unencrypted."
            )

        # Analyze placements across all pages
        placements: dict[tuple[int, int], _ImagePlacement] = {}
        for p_idx, page in enumerate(pdf.pages, start=1):
            _analyze_page_images(page, p_idx, pdf, placements)

        # Handle Dry-Run
        if options.dry_run:
            level_cfg = LEVEL_SETTINGS.get(options.level, LEVEL_SETTINGS["lossless"])
            target_dpi = options.image_dpi if options.image_dpi is not None else level_cfg["dpi"]
            _run_dry_run_analysis(input_file, pdf, placements, target_dpi, console)
            return CompressFileReport(
                file_path=target_output,
                original_size=orig_size,
                new_size=orig_size,
                saved_bytes=0,
                saved_pct=0.0,
                status="dry_run",
            )

        # Handle Target Size ladder vs normal compression
        recompressed_images = 0
        skipped_images = 0

        if options.target_size is not None:
            target_bytes = parse_size(options.target_size)
            chosen_level = options.level
            if chosen_level == "lossless":
                console.print(
                    "[dim]Notice: --target-size requires lossy compression; using 'balanced' as starting level.[/dim]"
                )
                chosen_level = "balanced"

            base_cfg = LEVEL_SETTINGS[chosen_level]
            chosen_dpi = options.image_dpi if options.image_dpi is not None else base_cfg["dpi"]
            chosen_q = options.jpeg_quality if options.jpeg_quality is not None else base_cfg["quality"]

            # Ladder pairs
            dpi_ladder = [chosen_dpi, 150, 120, 96, 72]
            q_ladder = [chosen_q, 65, 55, 45, 35]
            steps = list(zip(dpi_ladder, q_ladder))

            best_bytes: bytes | None = None
            best_size = orig_size
            target_achieved = False

            # Ladder search
            for step_dpi, step_q in steps:
                # Re-open fresh instance
                test_pdf = open_pdf_safely(input_file, options.input_password)
                try:
                    r_count, s_count = _process_images_in_pdf(
                        test_pdf,
                        placements,
                        target_dpi=step_dpi,
                        quality=step_q,
                        grayscale=options.grayscale,
                        console=console,
                    )
                    buf = io.BytesIO()
                    _save_pdf_lossless(test_pdf, buf, options)
                    current_size = buf.tell()

                    if current_size < best_size:
                        best_size = current_size
                        best_bytes = buf.getvalue()
                        recompressed_images = r_count
                        skipped_images = s_count

                    if current_size <= target_bytes:
                        target_achieved = True
                        break
                finally:
                    test_pdf.close()

            if not target_achieved:
                console.print(
                    f"[yellow]Target size {format_size(target_bytes)} was not reached for '{input_file.name}' "
                    f"(achieved {format_size(best_size)}, +{format_size(best_size - target_bytes)}).[/yellow]"
                )

            # If best size >= original size, file is already optimal
            if best_size >= orig_size or best_bytes is None:
                duration = time.time() - start_time
                console.print(f"[dim]'{input_file.name}' is already optimal. No changes written.[/dim]")
                return CompressFileReport(
                    file_path=target_output,
                    original_size=orig_size,
                    new_size=orig_size,
                    saved_bytes=0,
                    saved_pct=0.0,
                    images_recompressed=0,
                    images_skipped=skipped_images,
                    duration_sec=duration,
                    status="already_optimal",
                )

            # Atomic write best result
            target_output.parent.mkdir(parents=True, exist_ok=True)
            tmp_target = target_output.parent / f".tmp_{uuid.uuid4().hex[:8]}_{target_output.name}"
            try:
                tmp_target.write_bytes(best_bytes)
                tmp_target.replace(target_output)
            finally:
                if tmp_target.exists():
                    tmp_target.unlink()

            duration = time.time() - start_time
            saved = orig_size - best_size
            pct = (saved / orig_size) * 100.0
            return CompressFileReport(
                file_path=target_output,
                original_size=orig_size,
                new_size=best_size,
                saved_bytes=saved,
                saved_pct=pct,
                images_recompressed=recompressed_images,
                images_skipped=skipped_images,
                duration_sec=duration,
                status="optimized",
            )

        # Normal single-pass compression
        level_cfg = LEVEL_SETTINGS.get(options.level, LEVEL_SETTINGS["lossless"])
        target_dpi = options.image_dpi if options.image_dpi is not None else level_cfg["dpi"]
        quality = options.jpeg_quality if options.jpeg_quality is not None else (level_cfg["quality"] or 75)

        if options.level in ("balanced", "aggressive"):
            recompressed_images, skipped_images = _process_images_in_pdf(
                pdf,
                placements,
                target_dpi=target_dpi,
                quality=quality,
                grayscale=options.grayscale,
                console=console,
            )

        # Save to temp file
        target_output.parent.mkdir(parents=True, exist_ok=True)
        tmp_target = target_output.parent / f".tmp_{uuid.uuid4().hex[:8]}_{target_output.name}"
        try:
            _save_pdf_lossless(pdf, tmp_target, options)
            new_size = tmp_target.stat().st_size

            # Never produce a larger file rule
            if new_size >= orig_size:
                tmp_target.unlink()
                duration = time.time() - start_time
                console.print(f"[dim]'{input_file.name}' is already optimal. No changes written.[/dim]")
                return CompressFileReport(
                    file_path=target_output,
                    original_size=orig_size,
                    new_size=orig_size,
                    saved_bytes=0,
                    saved_pct=0.0,
                    images_recompressed=recompressed_images,
                    images_skipped=skipped_images,
                    duration_sec=duration,
                    status="already_optimal",
                )

            # Atomic replace
            tmp_target.replace(target_output)

        finally:
            if tmp_target.exists():
                tmp_target.unlink()

        duration = time.time() - start_time
        saved = orig_size - new_size
        pct = (saved / orig_size) * 100.0

        if options.level == "lossless" and pct < 10.0:
            console.print(
                "[dim]Tip: Try --level balanced for more savings (re-encodes images).[/dim]"
            )

        return CompressFileReport(
            file_path=target_output,
            original_size=orig_size,
            new_size=new_size,
            saved_bytes=saved,
            saved_pct=pct,
            images_recompressed=recompressed_images,
            images_skipped=skipped_images,
            duration_sec=duration,
            status="optimized",
        )

    finally:
        pdf.close()


def execute(options: CompressOptions, console: Console | None = None) -> CompressResult:
    """Execute compress operation according to CompressOptions."""
    if console is None:
        console = get_console()

    if not options.inputs:
        raise ValueError("No input files or patterns provided for compression.")

    # 1. Input resolution and validation
    resolved_paths: list[Path] = []
    for token in options.inputs:
        spec = parse_input_token(token)
        if spec.pagespec is not None or spec.label is not None:
            raise ValueError(
                f"Page specifications (':{spec.pagespec}') and labels ('@{spec.label}') "
                f"are not supported in compress mode: '{token}'."
            )
        expanded = expand_input_spec(
            spec, sort_mode=options.sort, recursive=options.recursive
        )
        for f_path, _, _ in expanded:
            if f_path not in resolved_paths:
                resolved_paths.append(f_path)

    if not resolved_paths:
        raise ValueError("No PDF files resolved from input arguments.")

    # 2. Output destination determination
    if options.output and len(resolved_paths) > 1:
        raise ValueError("-o / --output can only be used with a single input file.")

    if options.in_place and (options.output or options.out_dir):
        raise ValueError("--in-place cannot be combined with -o/--output or --out-dir.")

    file_targets: list[tuple[Path, Path]] = []
    for p in resolved_paths:
        if options.in_place:
            target = p
        elif options.output:
            target = Path(options.output).resolve()
        elif options.out_dir:
            out_d = Path(options.out_dir).resolve()
            target = out_d / p.name
        else:
            target = p.parent / f"{p.stem}_compressed.pdf"
        file_targets.append((p, target))

    # Overwrite check for existing non-in-place targets
    if not options.yes and not options.dry_run:
        conflicts = [
            tgt for src, tgt in file_targets if tgt.exists() and not (options.in_place and tgt == src)
        ]
        if conflicts:
            conflict_str = "\n  ".join(str(c) for c in conflicts)
            raise FileExistsError(
                f"Output file(s) already exist and overwrite was not confirmed (-y):\n  {conflict_str}"
            )

    reports: list[CompressFileReport] = []

    for src_path, tgt_path in file_targets:
        report = compress_single_file(src_path, tgt_path, options, console)
        reports.append(report)

    if options.dry_run:
        return CompressResult(success=True, file_reports=reports)

    # Print summary table
    table = Table(title="Compression Summary", show_header=True, header_style="bold cyan")
    table.add_column("File", style="white")
    table.add_column("Original", justify="right", style="cyan")
    table.add_column("New", justify="right", style="green")
    table.add_column("Saved %", justify="right", style="magenta")
    table.add_column("Images (recomp/skip)", justify="center", style="yellow")
    table.add_column("Time", justify="right", style="dim")

    tot_orig = sum(r.original_size for r in reports)
    tot_new = sum(r.new_size for r in reports)
    tot_saved = tot_orig - tot_new
    tot_pct = (tot_saved / tot_orig * 100.0) if tot_orig > 0 else 0.0

    for r in reports:
        saved_str = f"-{r.saved_pct:.1f}%" if r.saved_bytes > 0 else "0.0%"
        img_str = f"{r.images_recompressed} / {r.images_skipped}"
        time_str = f"{r.duration_sec:.2f}s"
        table.add_row(
            r.file_path.name,
            format_size(r.original_size),
            format_size(r.new_size),
            saved_str,
            img_str,
            time_str,
        )

    if len(reports) > 1:
        table.add_section()
        table.add_row(
            "[bold]Total[/bold]",
            format_size(tot_orig),
            format_size(tot_new),
            f"[bold]-{tot_pct:.1f}%[/bold]",
            f"{sum(r.images_recompressed for r in reports)} / {sum(r.images_skipped for r in reports)}",
            f"{sum(r.duration_sec for r in reports):.2f}s",
        )

    console.print(table)
    console.print(
        f"[bold green]✓ Compression complete:[/bold green] Saved {format_size(tot_saved)} ({tot_pct:.1f}%) across {len(reports)} file(s)."
    )

    return CompressResult(
        success=True,
        file_reports=reports,
        total_original_bytes=tot_orig,
        total_new_bytes=tot_new,
        total_saved_bytes=tot_saved,
    )
