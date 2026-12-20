"""Embed a measured Unicode font and fit its invisible line metrics to OCR boxes."""

from dataclasses import replace
import hashlib
import os
from pathlib import Path
from uuid import uuid4

import numpy as np
from PIL import Image
import pymupdf

from .geometry import map_points, page_transform, quad_axis, quad_basis, legacy_horizontal
from .fonts import LocalFonts, embedded_cid_widths, encoded_text_length
from .ocr_rapid import OcrResult
from .pdf_to_image import RenderedPage
from .text_validation import bounds, normalized_content, validate_text_page


def line_geometry(quad, rotation_cw):
    quad = np.asarray(quad, dtype=float)
    if quad_basis(quad) is None:
        return None
    canonical = quad.copy()
    if rotation_cw is not None and (type(rotation_cw) is not int or rotation_cw not in {0,90,180,270}):
        raise ValueError('Invalid OCR reading direction')
    if rotation_cw is None:
        if not legacy_horizontal(quad):
            raise ValueError('OCR reading direction missing for rotated text; rerun OCR with direction metadata')
    else:
        quad = np.roll(quad, -((rotation_cw-quad_axis(quad)) % 360 // 90), axis=0)
    u, v, area = quad_basis(quad)
    angle = float(np.degrees(np.arctan2(u[1], u[0])))
    expected_axis = 0 if rotation_cw is None else rotation_cw
    deviation = abs((angle-expected_axis+180) % 360-180)
    # Measured direction chooses the reading edge; the quad retains its actual
    # angle. Only directionless legacy callers rely on the horizontal contract.
    if rotation_cw is None and deviation > 15:
        raise ValueError('Unmeasured text line angle exceeds the near-horizontal range (+/-15 degrees)')
    top_left = quad.mean(axis=0) - u / 2 - v / 2
    fit = np.array([top_left, top_left + u, top_left + u + v, top_left + v])
    residual = float(np.max(np.linalg.norm(fit - quad, axis=1)))
    # Bound distortion relative to the shorter altitude of the fitted box.
    short_altitude = area / max(np.linalg.norm(u), np.linalg.norm(v))
    if residual > max(3.0, short_altitude / 2):
        raise ValueError(f"Perspective text box cannot reasonably be fitted ({residual:.2f} pt residual)")
    return {"target": bounds(fit).tolist(), "fitted_quad_P": fit.tolist(),
            "quad_P": quad.tolist(), "canonical_quad_P": canonical.tolist(),
            "rotation_cw": rotation_cw, "reading_angle_deg": angle, "affine_fit_residual_pt": residual}


def prepare_ocr_geometry(result, transform):
    placements, warnings = [], list(result.warnings)
    for line in result.lines:
        geometry = line_geometry(map_points(line.quad_O, transform), line.rotation_cw)
        if geometry is None:
            warnings.append(f"OCR reading order {line.reading_order}: skipped degenerate box")
            continue
        residual = geometry["affine_fit_residual_pt"]
        if residual > 1.0:
            warning = f"OCR reading order {line.reading_order}: affine fit residual {residual:.2f} pt"
            geometry["warning"] = warning
            warnings.append(warning)
        geometry.update(reading_order=line.reading_order, orientation_score=line.orientation_score)
        placements.append((line, geometry))
    return placements, warnings


def place_line(page, fonts, widths, text, geometry, *, render_mode=3):
    top_left, top_right, _, bottom_left = np.asarray(geometry["fitted_quad_P"])
    u = top_right - top_left
    v = bottom_left - top_left
    segments = []
    for selected, segment in fonts.choose(text):
        if selected.resource not in widths:
            xref = page.insert_font(fontname=selected.resource, fontbuffer=selected.font.buffer)
            widths[selected.resource] = embedded_cid_widths(page.parent, xref)
        advance = encoded_text_length(selected.font, segment, widths[selected.resource])
        segments.append((selected, segment, advance))
    width = sum(advance for _, _, advance in segments)
    if width <= 0:
        raise ValueError("Text has no measurable font width")
    first_font = segments[0][0].font
    above = first_font.ascender / (first_font.ascender - first_font.descender)
    baseline = top_left + above * v
    across = u / width
    direction = (u / np.linalg.norm(u)).tolist()
    offset = 0.0
    spans = []
    for selected, segment, advance in segments:
        font = selected.font
        # Share a baseline and keep each font's ascender/descender inside the line.
        height_scale = min(above / font.ascender, (1 - above) / -font.descender)
        down = v * height_scale
        start = baseline + offset * across
        end = start + advance * across
        top, bottom = -down * font.ascender, -down * font.descender
        origin = pymupdf.Point(*start)
        # PyMuPDF emits this matrix in PDF's upward-y coordinates.
        morph = pymupdf.Matrix(across[0], -across[1], -down[0], down[1], 0, 0)
        page.insert_text(origin, segment, fontname=selected.resource, fontsize=1,
                         render_mode=render_mode, morph=(origin, morph))
        spans.append({"text": segment, "font_resource": selected.resource, "baseline_P": start.tolist(),
                      "direction": direction,
                      "target": bounds([start + top, end + top, end + bottom, start + bottom]).tolist(),
                      "font_ascender": font.ascender, "font_descender": font.descender,
                      "morph_pdf": list(morph), "fitted_text_width_at_1pt": advance})
        offset += advance
    # Font-specific heights can leave an oblique corner uncovered. The
    # placements still span the fitted baseline and have exact individual targets.
    target = bounds([span["target"] for span in spans]).tolist()
    return {**spans[0], **geometry, "target": target, "spans": spans, "fitted_text_width_at_1pt": width}


def validate_pdf(path, rendered, result, mappings, reference_pixels, tolerance=1.0):
    expected = "\n".join(line.text for line in result.lines)
    with pymupdf.open(path) as doc:
        page = doc[0]
        # TextPage extraction can alter a later render of this Page object.
        # Check visible pixels on the fresh page before any text inspection.
        visible_pixels_ok = page.get_pixmap(dpi=96, alpha=False).samples == reference_pixels
        text = validate_text_page(page, expected, mappings, render_mode=3, tolerance=tolerance)
        extracted = text["extracted_text"]
        geometry_ok = len(doc) == 1 and page.rotation == 0 and np.allclose(
            (page.rect.width, page.rect.height), rendered.page_size, atol=0.001, rtol=0)
        checks = {
            "page_geometry": bool(geometry_ok),
            "text_matches_ignoring_layout_whitespace": text["text_matches"],
            "text_is_invisible": text["render_mode"],
            "visible_pixels_unchanged": visible_pixels_ok,
            "texttrace_alignment": text["texttrace_alignment"],
            "searchable": text["searchable"],
            "search_and_alignment": text["texttrace_alignment"] and text["searchable"],
        }
        return {"passed": all(checks.values()), "checks": checks, "extracted_text": extracted,
                "ocr_text": expected, "strict_text_equal": expected + ("\n" if expected else "") == extracted,
                "normalization": "NFC; ignore Unicode whitespace only; preserve case/punctuation/spelling",
                "alignment_tolerance_pt": tolerance, "line_search": text["line_search"],
                "text_object_count": text["text_object_count"], "output_bytes": Path(path).stat().st_size}


def write_searchable(rendered: RenderedPage, result: OcrResult, output: Path,
                     *, display_image: Path | None = None, display_pdf: tuple[Path, int] | None = None,
                     display_rounding_px: int = 0):
    """Use OCR coordinates from rendered; optionally display a uniformly scaled image.

    The caller must establish identical framing and orientation for both images.
    Matching aspect ratios cannot detect a crop, rotation, or content change.
    Allow a declared pixel-rounding bound for a floored uniform resize.
    """
    if result.status not in {"ok", "no_text"}:
        raise ValueError("Cannot write a PDF from failed OCR")
    if tuple(result.image_size_O) != tuple(rendered.image_size):
        raise ValueError("OCR input dimensions differ from recorded source image")
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite {output}")
    if display_pdf is not None and display_image is not None:
        raise ValueError('Choose one display source: image or original PDF')
    display_path = rendered.image_path if display_image is None else Path(display_image)
    display_size = rendered.image_size
    if display_image is not None:
        with Image.open(rendered.image_path) as original:
            if original.size != tuple(rendered.image_size):
                raise ValueError("OCR source image dimensions differ from recorded source image")
        with Image.open(display_path) as image:
            display_size = image.size
            image.verify()
        ow, oh = rendered.image_size
        dw, dh = display_size
        # Flooring each axis loses less than one pixel before any integer upscale.
        # The losses have the same sign, so their cross-product difference is
        # bounded by the upscale times the longer original axis.
        if abs(dw * oh - dh * ow) > display_rounding_px * max(ow, oh):
            raise ValueError("Display image must preserve OCR image aspect ratio and framing")
    display_from_source = np.diag([display_size[0] / rendered.image_size[0],
                                   display_size[1] / rendered.image_size[1], 1.0])
    page_from_display = page_transform(display_size, rendered.page_size)
    # Fit OCR coordinates to the page directly, independently of display rounding.
    transform = page_transform(rendered.image_size, rendered.page_size)
    placements, warnings = prepare_ocr_geometry(result, transform)
    mappings = []
    candidate = output.with_name(f"{output.stem}.tmp-{uuid4().hex}.pdf")
    fonts = LocalFonts()
    font = fonts.primary.font
    cid_widths = {}
    with pymupdf.open() as doc:
        page = doc.new_page(width=rendered.page_size[0], height=rendered.page_size[1])
        if display_pdf is None:
            page.insert_image(page.rect, filename=str(display_path), keep_proportion=False)
            reference = page.get_pixmap(dpi=96, alpha=False).samples
        else:
            source_pdf, source_page = display_pdf
            with pymupdf.open(source_pdf) as original:
                visible = original[source_page]
                # show_pdf_page does not apply /Rotate and uses the unrotated
                # CropBox transform. Normalize in memory only; preserve streams.
                reference = visible.get_pixmap(dpi=96, alpha=False).samples
                rotation = visible.rotation
                visible.set_rotation(0)
                if visible.first_annot is not None and not rotation and visible.cropbox == visible.mediabox:
                    # show_pdf_page omits annotations. Keep them in the validated single page.
                    doc.delete_page(0)
                    doc.insert_pdf(original, from_page=source_page, to_page=source_page, links=False, widgets=False)
                    page = doc[0]
                elif visible.get_contents():
                    page.show_pdf_page(page.rect, original, source_page, keep_proportion=False, rotate=-rotation)
        for line, geometry in placements:
            mappings.append(place_line(page, fonts, cid_widths, line.text, geometry))
        doc.save(candidate, deflate=display_pdf is None, deflate_fonts=True)
    written = replace(result, lines=[line for line, _ in placements])
    validation = validate_pdf(candidate, rendered, written, mappings, reference)
    if not validation["passed"]:
        raise ValueError(f"Output verification failed; candidate retained at {candidate}: {validation}")
    if output.exists():
        raise FileExistsError(f"Output appeared during validation: {output}")
    os.replace(candidate, output)
    record = {"T_O_from_S": np.eye(3).tolist(), "T_D_from_S": display_from_source.tolist(),
            "T_P_from_D": page_from_display.tolist(), "T_P_from_O": transform.tolist(),
            "matrix_convention": "column vectors; left multiplication",
            "image_size_O": list(rendered.image_size), "image_size_D": list(display_size),
            "ocr_image_path": str(rendered.image_path), "display_image_path": str(display_path),
            "display_geometry": "same framing and orientation; uniform scaling only",
            "page_size_P_pt": list(rendered.page_size), "image_rect_P": [0, 0, *rendered.page_size],
            "keep_proportion": False, "font": font.name, "font_source": "PyMuPDF bundled cjk font buffer",
            "font_sha256": hashlib.sha256(font.buffer).hexdigest(),
            "fonts": fonts.records(cid_widths),
            "lines": mappings, "warnings": warnings}
    if display_pdf is not None:
        record.pop('display_image_path')
        record.update(display_pdf={'path':str(display_pdf[0]), 'page':display_pdf[1]+1},
                      T_D_from_S=transform.tolist(), T_P_from_D=np.eye(3).tolist(), image_size_D=None,
                      display_geometry='original PDF visible canvas in points; native image streams, no resampling')
    return record, validation
