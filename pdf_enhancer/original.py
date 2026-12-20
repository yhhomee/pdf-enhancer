"""Fingerprints of native PDF image and mask streams; never decode/re-encode."""
import hashlib
from pathlib import Path
import pymupdf


def image_stream_records(doc, page_index):
    records = {}
    for item in doc[page_index].get_images(full=True):
        xref, mask, width, height, bits = item[:5]
        raw = doc.xref_stream_raw(xref)
        mask_raw = doc.xref_stream_raw(mask) if mask else None
        row = {'width':width, 'height':height, 'bits_per_component':bits,
               'sha256':hashlib.sha256(raw).hexdigest(), 'bytes':len(raw),
               'mask_sha256':hashlib.sha256(mask_raw).hexdigest() if mask_raw is not None else None}
        key = (width, height, bits, row['sha256'], row['mask_sha256'] or '')
        records[key] = row
    return [records[key] for key in sorted(records)]


def verify_original_images(source: Path, output: Path, source_page=0, output_page=0):
    with pymupdf.open(source) as before, pymupdf.open(output) as after:
        original = image_stream_records(before, source_page)
        if image_stream_records(after, output_page) != original:
            raise ValueError(f'Original PDF image streams changed on page {source_page+1}')
    return original


def finalize_original_page(raw: Path, output: Path):
    with pymupdf.open(raw) as doc:
        doc.subset_fonts(fallback=False)
        # deflate=True would also compress originally uncompressed image streams.
        doc.save(output, garbage=4, deflate=False, deflate_images=False, deflate_fonts=True, use_objstms=1)
