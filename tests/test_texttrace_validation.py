"""Validate drawn characters independently of text-page grouping and search."""
import pymupdf
import pytest

from pdf_enhancer.assembler import assemble, render_hashes, validate_document
from pdf_enhancer.exports import export_text_pdf, ocr_record
from prototype.ocr_rapid import OcrLine, OcrResult
from prototype.textlayer import validate_pdf, write_searchable
from test_textlayer import blank_render


@pytest.mark.parametrize('glyph', ['φ', '1', 'word'])
def test_adjacent_identical_lines_validate_in_all_pdf_outputs(tmp_path, glyph):
    rendered = blank_render(tmp_path)
    result = OcrResult('ok', rendered.image_size, [
        OcrLine(glyph, [[x, 40], [x+20, 40], [x+20, 60], [x, 60]], None, i)
        for i, x in enumerate((40, 60))
    ])
    raw = tmp_path/'single.pdf'
    mapping, validation = write_searchable(rendered, result, raw)
    assert validation['passed']
    assert all(row['max_edge_error_pt'] < 1 for row in validation['line_search'])
    with pymupdf.open(raw) as doc:
        assert len(doc[0].search_for(glyph, flags=0)) == 1
        assert len(doc[0].get_texttrace()) == 2
    record = ocr_record(1, rendered.page_size, result, mapping, 'original', 'original')
    assert export_text_pdf([record], tmp_path/'text.pdf')['passed']
    final = tmp_path/'assembled.pdf'
    inspection = {'page_count': 1, 'pages': [{'visible_size_pt': rendered.page_size}]}
    assemble(raw, {0: raw}, final, inspection)
    row = {'action': 'ocr', 'transform': mapping, 'ocr_lines': [glyph, glyph],
           'text_character_count': 2*len(glyph)}
    assert validate_document(final, inspection, [record['text']], render_hashes(raw), [row])['passed']


@pytest.mark.parametrize('text', [' a   b  ', '   '])
def test_half_turn_whitespace_keeps_full_drawn_geometry(tmp_path, text):
    rendered = blank_render(tmp_path)
    line = OcrLine(text, [[60, 60], [540, 60], [540, 86], [60, 86]], None, 0, rotation_cw=180)
    mapping, validation = write_searchable(
        rendered, OcrResult('ok', rendered.image_size, [line]), tmp_path/'spaces.pdf')
    assert validation['passed']
    assert validation['line_search'][0]['max_edge_error_pt'] < 1
    assert validation['line_search'][0]['searchable']
    assert mapping['lines'][0]['spans'][0]['text'] == text


@pytest.mark.parametrize('damage', ['shift', 'height', 'reverse', 'content', 'spaces', 'mode',
                                    'missing_search', 'wrong_search_box'])
def test_independent_checks_reject_damaged_ocr_layer(tmp_path, monkeypatch, damage):
    rendered = blank_render(tmp_path)
    line = OcrLine('a b', [[60, 60], [500, 60], [500, 86], [60, 86]], None, 0)
    result = OcrResult('ok', rendered.image_size, [line])
    pdf = tmp_path/'good.pdf'
    mapping, _ = write_searchable(rendered, result, pdf)
    with pymupdf.open(pdf) as doc:
        reference = doc[0].get_pixmap(dpi=96, alpha=False).samples
        xref = doc[0].get_contents()[-1]
        stream = doc.xref_stream(xref)
        if damage == 'shift':
            doc.update_stream(xref, b'q 1 0 0 1 2 0 cm\n' + stream + b'\nQ')
        elif damage == 'height':
            doc.update_stream(xref, b'q 1 0 0 1.2 0 -31 cm\n' + stream + b'\nQ')
        elif damage == 'reverse':
            center = pymupdf.Rect(mapping['lines'][0]['target']).tl + pymupdf.Rect(mapping['lines'][0]['target']).br
            doc.update_stream(xref, f'q -1 0 0 -1 {center.x} {400-center.y} cm\n'.encode() + stream + b'\nQ')
        elif damage in {'content', 'spaces'}:
            old = b'0042' if damage == 'content' else b'0001'
            new = b'0043' if damage == 'content' else b'00010001'
            assert old in stream
            doc.update_stream(xref, stream.replace(old, new, 1))
        elif damage == 'mode':
            doc.update_stream(xref, stream.replace(b'3 Tr', b'0 Tr'))
            reference = b''  # Geometry and render mode must also be checked independently.
        elif damage == 'missing_search':
            monkeypatch.setattr(pymupdf.Page, 'search_for', lambda *args, **kwargs: [])
        else:
            monkeypatch.setattr(pymupdf.Page, 'search_for',
                                lambda *args, **kwargs: [pymupdf.Rect(20, 30, 60, 43)])
        changed = tmp_path/'changed.pdf'
        doc.save(changed)
    checks = validate_pdf(changed, rendered, result, mapping['lines'], reference)
    assert not checks['passed']
    if damage in {'shift', 'height'}:
        assert checks['line_search'][0]['max_edge_error_pt'] > 1
    if damage in {'missing_search', 'wrong_search_box'}:
        assert checks['checks']['texttrace_alignment']
        assert not checks['checks']['searchable']
