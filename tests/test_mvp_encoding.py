"""Encoding may reduce display pixels, but cannot change the paper rectangle."""
from PIL import Image
import pytest


def test_compact_caps_dpi_without_upscaling_or_changing_paper(tmp_path):
    from pdf_enhancer.image_encode import encode_display
    source = tmp_path / 'source.png'; Image.new('RGB', (800, 1200), 'white').save(source)
    out = tmp_path / 'encoded.jpg'
    record = encode_display(source, out, (100, 150), 'compact')
    with Image.open(out) as image:
        assert image.size == (300, 450)
        assert image.mode == 'RGB'
    assert record['size_px'] == [300, 450]
    assert record['page_size_pt'] == [100, 150]
    assert record['quality'] == 90
    smaller = tmp_path / 'small.png'; Image.new('RGB', (100, 150)).save(smaller)
    encode_display(smaller, tmp_path / 'small.jpg', (100, 150), 'balanced')
    with Image.open(tmp_path / 'small.jpg') as image: assert image.size == (100, 150)


def test_lossless_preserves_rgb_pixels_and_refuses_overwrite(tmp_path):
    from pdf_enhancer.image_encode import encode_display
    source = tmp_path / 'source.png'; Image.new('RGB', (101, 151), (10, 20, 30)).save(source)
    out = tmp_path / 'encoded.png'; encode_display(source, out, (72.5, 100.1), 'lossless')
    with Image.open(out) as image: assert image.tobytes() == Image.open(source).tobytes()
    with pytest.raises(FileExistsError): encode_display(source, out, (72.5, 100.1), 'lossless')
