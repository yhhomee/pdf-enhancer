"""Render the entire visible canvas, including PDF CropBox and Rotate."""

from dataclasses import dataclass
from pathlib import Path

import pymupdf


@dataclass
class RenderedPage:
    image_path: Path
    image_size: tuple[int, int]
    page_size: tuple[float, float]
    source: dict


def render_page(input_path: Path, page_number: int, image_path: Path, dpi: int = 300) -> RenderedPage:
    if isinstance(dpi, bool) or not 72 <= dpi <= 600:
        raise ValueError("DPI must be between 72 and 600")
    with pymupdf.open(input_path) as doc:
        if doc.needs_pass:
            raise ValueError("Encrypted PDF requires a password; not supported by this prototype")
        if not 1 <= page_number <= len(doc):
            raise ValueError(f"Page must be between 1 and {len(doc)}")
        page = doc[page_number - 1]
        width, height = page.rect.width, page.rect.height
        if width <= 0 or height <= 0 or width * height * (dpi / 72) ** 2 > 40_000_000:
            raise ValueError("Page exceeds the prototype's 40-million-pixel budget")
        pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False, annots=True)
        pix.save(image_path)
        return RenderedPage(
            image_path, (pix.width, pix.height), (width, height),
            {"page_number": page_number, "page_count": len(doc), "dpi": dpi,
             "mediabox": list(page.mediabox), "cropbox": list(page.cropbox),
             "rotation": page.rotation, "visible_rect": list(page.rect),
             "native_text_characters": len(page.get_text()), "image_count": len(page.get_images()),
             "annotations_rendered": True},
        )
