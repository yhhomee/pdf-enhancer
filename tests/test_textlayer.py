import hashlib
from pathlib import Path

import numpy as np
from PIL import Image
import pymupdf
import pytest

from prototype.__main__ import PROJECT_ROOT, run
from prototype.ocr_rapid import OcrLine, OcrResult
from prototype.pdf_to_image import RenderedPage, render_page
from prototype.textlayer import write_searchable


def blank_render(tmp_path):
    image = tmp_path / "source.png"
    Image.new("RGB", (600, 400), "white").save(image)
    return RenderedPage(image, (600, 400), (300, 200), {})


def test_unicode_extraction_search_and_invisibility(tmp_path):
    rendered = blank_render(tmp_path)
    lines = [OcrLine("中文搜索 测试123", [[40, 40], [480, 40], [480, 80], [40, 80]], None, 0),
             OcrLine("English, punctuation 456!", [[40, 140], [550, 140], [550, 180], [40, 180]], 0.95, 1)]
    output = tmp_path / "searchable.pdf"
    transform, validation = write_searchable(rendered, OcrResult("ok", (600, 400), lines), output)
    assert validation["passed"]
    assert validation["strict_text_equal"]
    assert validation["text_object_count"] == 2
    assert all(row["hits"] == 1 for row in validation["line_search"])
    assert all(row["max_edge_error_pt"] < 1 for row in validation["line_search"])
    with pymupdf.open(output) as doc:
        assert doc[0].search_for("中文搜索")
        assert doc[0].search_for("456")
    assert np.allclose(transform["T_P_from_O"], np.diag([0.5, 0.5, 1]))


@pytest.mark.parametrize("angle", [-5, 5])
def test_tilted_line_affine_placement(tmp_path, angle):
    rendered = blank_render(tmp_path)
    theta = np.radians(angle)
    rotation = np.array([[np.cos(theta), -np.sin(theta)], [np.sin(theta), np.cos(theta)]])
    quad = np.array([[0, 0], [400, 0], [400, 30], [0, 30]]) @ rotation.T + [60, 100]
    result = OcrResult("ok", (600, 400), [OcrLine("Tilted English 123", quad.tolist(), None, 0)])
    _, validation = write_searchable(rendered, result, tmp_path / "tilted.pdf")
    assert validation["passed"]


def test_original_ocr_on_independent_four_times_display_image(tmp_path):
    rendered = blank_render(tmp_path)
    display = tmp_path / "AI display.png"
    # Deliberately different pixels prove that the new PDF displays D, not O.
    Image.new("RGB", (2400, 1600), (220, 240, 255)).save(display)
    result = OcrResult("ok", rendered.image_size, [
        OcrLine("原图 OCR Original 123", [[40, 40], [480, 40], [480, 80], [40, 80]], 0.9, 0)])
    before = result.to_dict()
    original_pdf, hybrid_pdf = tmp_path / "original.pdf", tmp_path / "hybrid.pdf"
    write_searchable(rendered, result, original_pdf)
    mapping, validation = write_searchable(rendered, result, hybrid_pdf, display_image=display)
    assert validation["passed"]
    assert result.to_dict() == before  # No OCR text changes or in-place box scaling.
    assert mapping["image_size_O"] == [600, 400]
    assert mapping["image_size_D"] == [2400, 1600]
    assert np.allclose(mapping["T_D_from_S"], np.diag([4, 4, 1]))
    assert np.allclose(mapping["T_P_from_D"], np.diag([0.125, 0.125, 1]))
    assert np.allclose(np.array(mapping["T_P_from_D"]) @ mapping["T_D_from_S"],
                       mapping["T_P_from_O"])
    with pymupdf.open(original_pdf) as old, pymupdf.open(hybrid_pdf) as new, pymupdf.open() as ref:
        page = ref.new_page(width=300, height=200)
        page.insert_image(page.rect, filename=str(display), keep_proportion=False)
        assert new[0].get_text() == old[0].get_text()
        assert new[0].search_for(result.lines[0].text) == old[0].search_for(result.lines[0].text)
        assert new[0].get_pixmap().samples == page.get_pixmap().samples
        assert new[0].get_pixmap().samples != old[0].get_pixmap().samples


def test_separate_display_rejects_wrong_aspect_ratio_before_writing(tmp_path):
    rendered = blank_render(tmp_path)
    display = tmp_path / "cropped.png"
    Image.new("RGB", (2400, 1500), "white").save(display)
    output = tmp_path / "invalid.pdf"
    with pytest.raises(ValueError, match="aspect ratio"):
        write_searchable(rendered, OcrResult("no_text", rendered.image_size), output,
                         display_image=display)
    assert not output.exists()
    assert not list(tmp_path.glob("*.tmp-*.pdf"))


def test_display_rounding_allows_fourfold_integer_resize_but_rejects_crop(tmp_path):
    rendered = blank_render(tmp_path)
    result = OcrResult("no_text", rendered.image_size)
    display = tmp_path/"scaled.png"
    # Both axes come from floor(source_size * 0.503) * 4.
    Image.new("RGB", (1204, 804), "white").save(display)
    _, validation = write_searchable(rendered, result, tmp_path/"rounded.pdf",
                                     display_image=display, display_rounding_px=4)
    assert validation["passed"]
    Image.new("RGB", (1204, 600), "white").save(display)
    with pytest.raises(ValueError, match="aspect ratio"):
        write_searchable(rendered, result, tmp_path/"cropped.pdf",
                         display_image=display, display_rounding_px=4)


def test_separate_display_rejects_stale_ocr_source_dimensions(tmp_path):
    rendered = blank_render(tmp_path)
    Image.new("RGB", (300, 200), "white").save(rendered.image_path)
    with pytest.raises(ValueError, match="OCR source image dimensions"):
        write_searchable(rendered, OcrResult("no_text", rendered.image_size), tmp_path / "invalid.pdf",
                         display_image=rendered.image_path)


def test_blank_page_is_valid_and_contains_no_text(tmp_path):
    rendered = blank_render(tmp_path)
    _, validation = write_searchable(rendered, OcrResult("no_text", (600, 400)), tmp_path / "blank.pdf")
    assert validation["passed"]
    assert validation["extracted_text"] == ""
    assert validation["text_object_count"] == 0


@pytest.mark.parametrize("rotation", [0, 90, 270])
@pytest.mark.parametrize("cropped", [False, True])
def test_crop_rotate_visible_geometry_and_marker(tmp_path, rotation, cropped):
    source = tmp_path / "geometry.pdf"
    original = pymupdf.Rect(90, 140, 240, 180)
    crop = pymupdf.Rect(30, 40, 550, 810) if cropped else pymupdf.Rect(0, 0, 600, 840)
    with pymupdf.open() as doc:
        page = doc.new_page(width=600, height=840)
        page.draw_rect(original, color=None, fill=(1, 0, 0))
        page.set_cropbox(crop)
        page.set_rotation(rotation)
        expected_rect = (original - (crop.x0, crop.y0, crop.x0, crop.y0)) * page.rotation_matrix
        expected_size = (page.rect.width, page.rect.height)
        doc.save(source)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    rendered = render_page(source, 1, tmp_path / "source.png", dpi=144)
    assert rendered.page_size == expected_size
    image = np.array(Image.open(rendered.image_path))
    ys, xs = np.where((image[:, :, 0] > 240) & (image[:, :, 1] < 10) & (image[:, :, 2] < 10))
    actual = np.array([xs.min(), ys.min(), xs.max() + 1, ys.max() + 1]) / 2
    assert np.allclose(actual, list(expected_rect), atol=0.5)
    _, validation = write_searchable(rendered, OcrResult("no_text", rendered.image_size), tmp_path / "result.pdf")
    assert validation["passed"]
    assert hashlib.sha256(source.read_bytes()).hexdigest() == digest


def test_no_existing_output_or_input_is_overwritten(tmp_path):
    rendered = blank_render(tmp_path)
    output = tmp_path / "original.pdf"
    output.write_bytes(b"preserve these bytes")
    with pytest.raises(FileExistsError):
        write_searchable(rendered, OcrResult("no_text", (600, 400)), output)
    assert output.read_bytes() == b"preserve these bytes"


def test_invalid_output_is_not_published(tmp_path, monkeypatch):
    rendered = blank_render(tmp_path)
    output = tmp_path / "invalid.pdf"
    monkeypatch.setattr("prototype.textlayer.validate_pdf", lambda *args: {"passed": False})
    with pytest.raises(ValueError, match="verification failed"):
        write_searchable(rendered, OcrResult("no_text", (600, 400)), output)
    assert not output.exists()
    assert list(tmp_path.glob("invalid.tmp-*.pdf"))


def test_bad_pdf_has_a_failed_report_and_preserves_original(tmp_path):
    source = tmp_path / "bad.pdf"
    source.write_bytes(b"not a PDF")
    report = run(source, tmp_path / "run")
    assert report["status"] == "failed"
    assert report["stage"] == "render"
    assert (tmp_path / "run" / "report.json").is_file()
    assert source.read_bytes() == b"not a PDF"
    assert not list((tmp_path / "run").glob("*searchable.pdf"))


def test_output_inside_shared_project_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="outside the shared"):
        run(tmp_path / "unused.pdf", PROJECT_ROOT / "forbidden-output")


def test_invalid_page_number_fails_before_ocr(tmp_path):
    source = tmp_path / "one.pdf"
    with pymupdf.open() as doc:
        doc.new_page()
        doc.save(source)
    report = run(source, tmp_path / "bad-page", page=2)
    assert report["status"] == "failed"
    assert "Page must be between" in report["error"]
