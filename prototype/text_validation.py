"""Check drawn OCR spans and search coverage independently."""
import unicodedata

import numpy as np
from pymupdf import Rect
from pymupdf import mupdf


def normalized_content(text: str) -> str:
    # Preserve case, punctuation, spelling, and full/half-width characters.
    return "".join(unicodedata.normalize("NFC", text).split())


def bounds(points):
    points = np.asarray(points).reshape(-1, 2)
    return np.r_[points.min(axis=0), points.max(axis=0)]


class _TextMatrices(mupdf.FzDevice2):
    """Recover the affine matrices discarded by get_texttrace's box calculation.

    MuPDF derives both trace box axes from the horizontal scale. OCR uses
    independent width and height scales and can shear the text. Use the actual
    rendered matrix, including any enclosing Form transform, for both axes.
    """

    def __init__(self):
        super().__init__()
        self.spans = []
        self.use_virtual_fill_text()
        self.use_virtual_ignore_text()

    def fill_text(self, ctx, text, ctm, *args):
        self._collect(text, ctm)

    def ignore_text(self, ctx, text, ctm):
        self._collect(text, ctm)

    def _collect(self, text, ctm):
        span = text.head
        while span:
            wrapped = mupdf.FzTextSpan(span)
            matrix = mupdf.fz_concat(wrapped.trm(), mupdf.FzMatrix(ctm))
            font = wrapped.font()
            glyphs = [wrapped.items(i).gid for i in range(span.len)]
            advances = [mupdf.fz_advance_glyph(font, glyph, span.wmode) if glyph >= 0 else 0
                        for glyph in glyphs]
            self.spans.append((glyphs, advances, (matrix.a, matrix.b), (matrix.c, matrix.d)))
            span = span.next


def _character_boxes(page, traces):
    device = _TextMatrices()
    mupdf.fz_run_page(page.this, device, mupdf.FzMatrix(), mupdf.FzCookie())
    mupdf.fz_close_device(device)
    if len(device.spans) != len(traces):
        return None
    boxes = []
    for span, (glyphs, advances, across, up) in zip(traces, device.spans):
        if glyphs != [char[1] for char in span['chars']]:
            return None
        origins = np.array([char[2] for char in span['chars']])
        ends = origins + np.asarray(advances)[:, None] * np.asarray(across)
        top = np.asarray(up) * span['ascender']
        bottom = np.asarray(up) * span['descender']
        boxes.extend(np.stack([origins + top, ends + top, ends + bottom, origins + bottom], axis=1))
    return boxes


def _covers(hit, box, tolerance):
    return (hit.x0 <= box[0] + tolerance and hit.y0 <= box[1] + tolerance and
            hit.x1 >= box[2] - tolerance and hit.y1 >= box[3] - tolerance)


def _covering_hits(page, text_page, text, box, tolerance, *, segmented):
    stripped = text.strip()
    squashed = " ".join(stripped.split())
    for query in dict.fromkeys((stripped, squashed)):
        hits = page.search_for(query, flags=0, textpage=text_page)
        covered = sum(1 for hit in hits if _covers(hit, box, tolerance))
        if covered:
            return covered
        if segmented:
            # A successful full-string match can produce touching rectangles
            # at font transitions. Join only adjacent pieces at this line.
            padding = (-tolerance, -tolerance, tolerance, tolerance)
            local = Rect(*box) + padding
            groups = []
            for hit in hits:
                if not hit.intersects(local):
                    continue
                group = Rect(hit)
                joined = [other for other in groups if (other + padding).intersects(group)]
                for other in joined:
                    group.include_rect(other)
                    groups.remove(other)
                groups.append(group)
            covered = sum(1 for group in groups if _covers(group, box, tolerance))
            if covered:
                return covered
    return 0


def validate_text_page(page, expected, mappings, *, render_mode, tolerance=1.0):
    """Validate the ordered drawing and each local search hit on a generated page."""
    traces = page.get_texttrace()
    extracted = page.get_text(sort=False)
    text_ok = normalized_content(expected) == normalized_content(extracted)
    mode_ok = all(span['type'] == render_mode for span in traces)
    chars = [char[0] for span in traces for char in span['chars']]
    directions = [span['dir'] for span in traces for _ in span['chars']]
    boxes = _character_boxes(page, traces) if traces else []
    text_page = page.get_textpage(flags=0) if mappings else None
    rows = []
    cursor = 0
    for mapping in mappings:
        spans = mapping['spans']
        text = ''.join(span['text'] for span in spans)
        line_start = cursor
        span_errors = []
        for span in spans:
            segment = span['text']
            end = cursor + len(segment)
            if (boxes is not None and chars[cursor:end] == list(map(ord, segment)) and
                np.allclose(directions[cursor:end], span['direction'], atol=.001, rtol=0)):
                error = np.max(np.abs(bounds(boxes[cursor:end]) - span['target']))
                span_errors.append(float(error))
            cursor = end
        aligned = len(span_errors) == len(spans)
        error = max(span_errors, default=None) if aligned else None
        if aligned:
            error = max(error, float(np.max(np.abs(bounds(boxes[line_start:cursor]) - mapping['target']))))
        hits = 0
        if aligned and text.strip():
            start = line_start + len(text) - len(text.lstrip())
            end = line_start + len(text.rstrip())
            hits = _covering_hits(page, text_page, text, bounds(boxes[start:end]), tolerance,
                                  segmented=len(spans) > 1)
        rows.append({'reading_order': mapping['reading_order'], 'hits': hits,
                     'max_edge_error_pt': error, 'searchable': not text.strip() or hits > 0})
    alignment = (boxes is not None and cursor == len(chars) and
                 all(row['max_edge_error_pt'] is not None and row['max_edge_error_pt'] <= tolerance
                     for row in rows))
    return {'extracted_text': extracted, 'text_matches': text_ok, 'render_mode': mode_ok,
            'texttrace_alignment': alignment, 'searchable': all(row['searchable'] for row in rows),
            'character_count': len(chars), 'text_object_count': len(traces), 'line_search': rows}
