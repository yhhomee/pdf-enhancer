"""Real CPU-model checks on self-generated pages; all fixtures stay outside the repo."""

import numpy as np
from PIL import Image
import pymupdf
import pytest

from prototype.ocr_rapid import LocalOCR
from prototype.pdf_to_image import render_page
from prototype.textlayer import normalized_content, write_searchable


@pytest.fixture(scope="module")
def local_engine():
    return LocalOCR()


@pytest.fixture
def chinese_scan(tmp_path):
    vector = pymupdf.open()
    page = vector.new_page(width=600, height=300)
    font = pymupdf.Font("cjk")
    page.insert_font(fontname="FixtureFont", fontbuffer=font.buffer)
    for y, text in [(70, "English baseline 123"), (140, "扫描文档识别测试"), (210, "中文搜索复制 456")]:
        page.insert_text((40, y), text, fontsize=30, fontname="FixtureFont")
    pix = page.get_pixmap(dpi=144, alpha=False)
    scan = tmp_path / "中文 扫描样本.pdf"
    with pymupdf.open() as raster:
        output_page = raster.new_page(width=600, height=300)
        output_page.insert_image(output_page.rect, pixmap=pix)
        raster.save(scan, deflate=True)
    vector.close()
    return scan


@pytest.mark.ocr
def test_local_chinese_ocr_and_unicode_pdf(local_engine, chinese_scan, tmp_path):
    rendered = render_page(chinese_scan, 1, tmp_path / "chinese.png", dpi=144)
    result = local_engine.recognize(rendered.image_path)
    assert result.status == "ok", result.error
    text = "\n".join(line.text for line in result.lines)
    assert "扫描文档识别测试" in normalized_content(text)
    assert "中文搜索复制" in normalized_content(text)
    assert "Englishbaseline123" in normalized_content(text)
    assert all(providers == ["CPUExecutionProvider"] for providers in result.providers.values())
    _, validation = write_searchable(rendered, result, tmp_path / "中文 可搜索.pdf")
    assert validation["passed"]


@pytest.mark.ocr
def test_boxes_are_in_input_coordinates_after_internal_resize(local_engine, chinese_scan, tmp_path):
    rendered = render_page(chinese_scan, 1, tmp_path / "normal.png", dpi=144)
    first = local_engine.recognize(rendered.image_path)
    large = tmp_path / "large.png"
    with Image.open(rendered.image_path) as image:
        image.resize((image.width * 3, image.height * 3)).save(large)
    second = local_engine.recognize(large)
    assert first.status == second.status == "ok"
    for result in (first, second):
        line = next(line for line in result.lines if "English" in line.text)
        quad = np.asarray(line.quad_O) / np.asarray(result.image_size_O)
        # Visible baseline is at (40,70) pt on a 600x300 pt page.
        assert 0.04 < quad[:, 0].min() < 0.09
        assert 0.12 < quad[:, 1].min() < 0.25
    q1 = next(line.quad_O for line in first.lines if "English" in line.text)
    q2 = next(line.quad_O for line in second.lines if "English" in line.text)
    assert np.allclose(np.array(q1) / first.image_size_O, np.array(q2) / second.image_size_O, atol=0.015)
    assert second.image_size_O == (3600, 1800)
    assert second.effective_params["Global"]["max_side_len"] == 2000


@pytest.mark.ocr
def test_real_blank_and_decode_failure_remain_distinct(local_engine, tmp_path):
    blank = tmp_path / "blank.png"
    Image.new("RGB", (600, 400), "white").save(blank)
    assert local_engine.recognize(blank).status == "no_text"
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"invalid image")
    assert local_engine.recognize(broken).status == "failed"
