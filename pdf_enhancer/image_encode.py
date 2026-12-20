"""Independent display encoding; never changes OCR input or paper geometry."""
from pathlib import Path
import math
from PIL import Image


def encode_display(source: Path, output: Path, page_size: tuple, preset: str) -> dict:
    if preset not in {'lossless', 'balanced', 'compact'}:
        raise ValueError('Unknown output preset')
    if not all(math.isfinite(x) and x > 0 for x in page_size):
        raise ValueError('Invalid page dimensions')
    with Image.open(source) as original:
        image = original.convert('RGB')
    source_size = image.size
    limit = {'lossless': None, 'balanced': 288, 'compact': 216}[preset]
    if limit:
        scale = min(1.0, page_size[0] * limit / 72 / image.width,
                    page_size[1] * limit / 72 / image.height)
        size = (max(1, math.floor(image.width * scale + 1e-9)),
                max(1, math.floor(image.height * scale + 1e-9)))
        if size != image.size:
            image = image.resize(size, Image.Resampling.LANCZOS)
    with output.open('xb') as stream:
        if preset == 'lossless':
            image.save(stream, format='PNG')
        else:
            image.save(stream, format='JPEG', quality=90, subsampling=0, optimize=True, progressive=False)
    return {'preset': preset, 'source_size_px': list(source_size), 'size_px': list(image.size),
            'page_size_pt': list(page_size), 'effective_dpi': [image.width * 72 / page_size[0], image.height * 72 / page_size[1]],
            'format': 'PNG' if preset == 'lossless' else 'JPEG',
            'quality': None if preset == 'lossless' else 90, 'subsampling': None if preset == 'lossless' else 0,
            'upscaled': False, 'resampling': 'LANCZOS' if source_size != image.size else 'none'}
