import builtins
import hashlib
import json

import numpy as np
from PIL import Image
import pymupdf
import pytest

from prototype.compare import PROJECT_ROOT, publish, run
from prototype.enhance import EnhanceConfig, enhance_image


def test_geometry_faint_line_and_colored_foreground(tmp_path):
    pixels = np.full((128, 192, 3), 230, dtype=np.uint8)
    pixels[30:90, 40:42] = 180  # thin, faint neutral stroke
    pixels[50:80, 100:140] = [210, 30, 50]  # red stamp-like region
    pixels[90:95, 80:160] = [20, 70, 180]  # blue annotation-like region
    source, output = tmp_path / "source.png", tmp_path / "enhanced.png"
    Image.fromarray(pixels).save(source)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    report = enhance_image(source, output, EnhanceConfig())
    with Image.open(output) as image:
        actual = np.array(image)
    assert actual.shape == pixels.shape
    assert np.array_equal(actual[50:80, 100:140], pixels[50:80, 100:140])
    assert np.array_equal(actual[90:95, 80:160], pixels[90:95, 80:160])
    assert actual[60, 40, 0] < actual[60, 50, 0] - 20
    assert report["protected_color_pixels_unchanged"]
    assert report["changed_pixel_fraction"] > 0
    assert report["T_B_from_A"] == np.eye(3).tolist()
    assert hashlib.sha256(source.read_bytes()).hexdigest() == digest


def test_zero_strength_is_exact_identity_and_output_is_not_overwritten(tmp_path):
    source, output = tmp_path / "source.png", tmp_path / "enhanced.png"
    pixels = np.random.default_rng(42).integers(0, 256, (40, 60, 3), dtype=np.uint8)
    Image.fromarray(pixels).save(source)
    report = enhance_image(source, output, EnhanceConfig(contrast_blend=0, sharpen_amount=0))
    assert np.array_equal(np.array(Image.open(output)), pixels)
    assert report["changed_pixel_fraction"] == 0
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    with pytest.raises(FileExistsError):
        enhance_image(source, output, EnhanceConfig())
    assert hashlib.sha256(output.read_bytes()).hexdigest() == digest


@pytest.mark.parametrize("kwargs", [
    {"contrast_blend": -0.1}, {"contrast_blend": float("nan")}, {"clahe_clip": 0},
    {"clahe_grid": 8.5}, {"sharpen_amount": 2}, {"sharpen_sigma": float("inf")},
    {"color_threshold": 0}, {"color_threshold": True},
])
def test_invalid_settings_rejected(kwargs):
    with pytest.raises(ValueError):
        EnhanceConfig(**kwargs)


@pytest.mark.parametrize("rotation", [0, 90, 270])
def test_image_only_pipeline_preserves_crop_rotation_and_never_imports_ocr(tmp_path, monkeypatch, rotation):
    source = tmp_path / "中文 测试.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page(width=240, height=320)
        page.draw_rect(pymupdf.Rect(40, 70, 80, 120), color=None, fill=(0.8, 0.2, 0.1))
        page.insert_text((40, 160), "Faint test 123", fontsize=16, color=(0.5, 0.5, 0.5))
        page.set_cropbox(pymupdf.Rect(20, 30, 220, 300))
        page.set_rotation(rotation)
        expected_size = (page.rect.width, page.rect.height)
        doc.save(source)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    original_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name.startswith(("rapidocr", "onnxruntime")) or "ocr_rapid" in name:
            raise AssertionError(f"Image-only comparison imported OCR: {name}")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    report = run(source, tmp_path / "run", dpi=144)
    assert report["status"] == "ok", report.get("error")
    assert report["ocr_executed"] is False
    assert report["cer"] is None
    assert report["page_size_pt"] == list(expected_size)
    assert report["original_unchanged"]
    for variant in report["variants"].values():
        assert variant["validation"]["passed"]
        with pymupdf.open(variant["pdf"]) as doc:
            assert not doc[0].get_text()
            assert (doc[0].rect.width, doc[0].rect.height) == expected_size
    with pymupdf.open(tmp_path / "run" / "comparison.pdf") as doc:
        assert len(doc) == 1
        assert doc[0].rect.width == expected_size[0] * 2
    with Image.open(tmp_path / "run" / "comparison.png") as image:
        assert max(image.size) <= 1601
    final_dir = publish(report, tmp_path / "review")
    published = json.loads((final_dir / "report.json").read_text(encoding="utf-8"))
    assert len(published["published_sha256"]) == 4
    for name, file_hash in published["published_sha256"].items():
        assert hashlib.sha256((final_dir / name).read_bytes()).hexdigest() == file_hash
    assert not (final_dir / "source.png").exists()
    with pytest.raises(FileExistsError):
        publish(report, final_dir)
    assert hashlib.sha256(source.read_bytes()).hexdigest() == digest


def test_failure_preserves_source_records_stage_and_cannot_publish(tmp_path):
    source = tmp_path / "bad.pdf"
    source.write_bytes(b"bad input")
    report = run(source, tmp_path / "failed")
    assert report["status"] == "failed"
    assert report["stage"] == "render"
    assert report["original_unchanged"]
    assert json.loads((tmp_path / "failed" / "report.json").read_text(encoding="utf-8"))["status"] == "failed"
    with pytest.raises(ValueError, match="failed"):
        publish(report, tmp_path / "review")
    assert not (tmp_path / "review").exists()


def test_project_run_directory_and_existing_run_rejected(tmp_path):
    with pytest.raises(ValueError, match="outside the shared"):
        run(tmp_path / "unused.pdf", PROJECT_ROOT / "run")
    source = tmp_path / "source.pdf"
    source.write_bytes(b"preserve")
    existing = tmp_path / "existing"
    existing.mkdir()
    with pytest.raises(FileExistsError):
        run(source, existing)
    with pytest.raises(ValueError, match="outputs/"):
        publish({"status": "ok"}, PROJECT_ROOT / "data" / "review")
