"""Missing OCR glyphs must use a measured local font, never alter Unicode."""
from pathlib import Path
import pymupdf
import pytest
from prototype.ocr_rapid import OcrLine, OcrResult
from prototype.textlayer import write_searchable
from test_textlayer import blank_render


def test_local_font_fallback_preserves_superscripts_and_primary_lines(tmp_path):
    rendered=blank_render(tmp_path)
    result=OcrResult('ok',rendered.image_size,[
        OcrLine('中文 Original 123',[[40,40],[540,40],[540,80],[40,80]],None,0),
        OcrLine('Reference 10⁵ and Fe³⁺',[[40,140],[540,140],[540,180],[40,180]],None,1)])
    before=result.to_dict()
    mapping,checks=write_searchable(rendered,result,tmp_path/'fallback.pdf')
    assert checks['passed'] and checks['strict_text_equal']
    assert result.to_dict()==before
    assert mapping['lines'][0]['font_resource']=='OCRFont'
    assert mapping['lines'][1]['font_resource']!='OCRFont'
    assert len(mapping['fonts'])==2
    with pymupdf.open(tmp_path/'fallback.pdf') as doc:
        assert doc[0].get_text()=='中文 Original 123\nReference 10⁵ and Fe³⁺\n'
        assert doc[0].search_for('10⁵') and doc[0].search_for('Fe³⁺')


def test_missing_fallback_reports_exact_unicode_without_replacing_text(tmp_path,monkeypatch):
    import prototype.fonts as fonts
    monkeypatch.setattr(fonts,'local_font_candidates',lambda:[])
    rendered=blank_render(tmp_path)
    result=OcrResult('ok',rendered.image_size,[OcrLine('10⁵',[[40,40],[400,40],[400,80],[40,80]],None,0)])
    with pytest.raises(ValueError,match=r'U\+2075'):
        write_searchable(rendered,result,tmp_path/'missing.pdf')
    assert not (tmp_path/'missing.pdf').exists()
    assert result.lines[0].text=='10⁵'


def test_supported_text_does_not_read_system_fonts(tmp_path,monkeypatch):
    import prototype.fonts as fonts
    def must_not_scan():raise AssertionError('No system font needed')
    monkeypatch.setattr(fonts,'local_font_candidates',must_not_scan)
    rendered=blank_render(tmp_path)
    result=OcrResult('ok',rendered.image_size,[OcrLine('中文123',[[40,40],[400,40],[400,80],[40,80]],None,0)])
    mapping,checks=write_searchable(rendered,result,tmp_path/'primary.pdf')
    assert checks['passed'] and len(mapping['fonts'])==1


def test_unreadable_font_candidate_does_not_mask_available_fallback(tmp_path,monkeypatch):
    import prototype.fonts as fonts
    paths=list(fonts.local_font_candidates())
    usable=next((p for p in paths if p.is_file() and pymupdf.Font(fontfile=str(p)).has_glyph(0x2075)),None)
    if usable is None:pytest.skip('No installed superscript font on this platform')
    invalid=tmp_path/'broken.ttf';invalid.write_bytes(b'not a font')
    monkeypatch.setattr(fonts,'local_font_candidates',lambda:[invalid,usable])
    rendered=blank_render(tmp_path)
    result=OcrResult('ok',rendered.image_size,[OcrLine('10⁵',[[40,40],[400,40],[400,80],[40,80]],None,0)])
    _,checks=write_searchable(rendered,result,tmp_path/'fallback.pdf')
    assert checks['passed']


def test_pipeline_preserves_superscripts_after_font_subsetting(tmp_path,monkeypatch):
    from test_mvp_pipeline import document
    from pdf_enhancer import pipeline
    from PIL import Image
    class CachedOCR:
        def __init__(self,**kwargs):pass
        def recognize(self,path):
            with Image.open(path) as image:size=image.size
            return OcrResult('ok',size,[OcrLine('Reference 10⁵',[[20,20],[200,20],[200,40],[20,40]],None,0)])
    monkeypatch.setattr(pipeline,'LocalOCR',CachedOCR)
    source=document(tmp_path/'source.pdf')
    r=pipeline.run_document(source,tmp_path/'result',pipeline.Options(dpi=72),work_dir=tmp_path/'work')
    assert r['status']=='ok',r
    assert Path(r['output_txt']).read_text(encoding='utf-8')=='Reference 10⁵\n'
    with pymupdf.open(r['output_pdf']) as doc:
        assert doc[0].get_text()=='Reference 10⁵\n'
        assert doc[0].search_for('10⁵')


@pytest.mark.parametrize('angle, pieces', [(0, ('中文', None, '测试')),
                                          (180, ('中文', None, '测试')),
                                          (27, ('中文', None, '测试')),
                                          (27, (None, '中文')),
                                          (65, ('中文', None))])
def test_chinese_and_local_symbol_use_measured_spans_in_all_pdf_stages(tmp_path, monkeypatch, angle, pieces):
    import numpy as np
    from PIL import Image
    from pdf_enhancer import pipeline
    from prototype.fonts import LocalFonts, local_font_candidates
    from test_mvp_pipeline import document

    primary = LocalFonts().primary.font
    installed = [pymupdf.Font(fontfile=str(path)) for path in local_font_candidates() if path.is_file()]
    symbol = next((char for char in '⅀ℽℾℿ⟇⩽⨁' if not primary.has_glyph(ord(char))
                   and any(font.has_glyph(ord(char)) for font in installed)
                   and not any(font.has_glyph(ord(char)) and font.has_glyph(ord('中'))
                               for font in installed)), None)
    if symbol is None:
        pytest.skip('No installed symbol font with exclusive glyph coverage')
    segments = [symbol if piece is None else piece for piece in pieces]
    text = ''.join(segments)
    theta = np.radians(angle if angle != 180 else 0)
    c, s = np.cos(theta), np.sin(theta)
    quad = np.array([[-100, -20], [100, -20], [100, 20], [-100, 20]]) @ np.array([[c, s], [-s, c]]) + [150, 170]
    axis = int(np.floor((angle+45)/90)*90) % 360

    class MixedFontOCR:
        def __init__(self, **kwargs):
            pass

        def recognize(self, path):
            with Image.open(path) as image:
                return OcrResult('ok', image.size,
                                 [OcrLine(text, quad.tolist(), .99, 0, axis)])

    monkeypatch.setattr(pipeline, 'LocalOCR', MixedFontOCR)
    options = pipeline.Options(dpi=72, preset='original', export_formats=('layered', 'text', 'txt'))
    report = pipeline.run_document(document(tmp_path/'source.pdf'), tmp_path/'out', options,
                                   work_dir=tmp_path/'work')
    assert report['status'] == 'ok', report.get('error')
    page = report['pages'][0]
    mapping = page['transform']['lines'][0]
    assert [span['text'] for span in mapping['spans']] == segments
    assert len({tuple(span['baseline_P']) for span in mapping['spans']}) == len(segments)
    assert page['validation']['line_search'][0]['max_edge_error_pt'] < 1
    assert report['validation']['artifacts']['layered']['pages'][0]['texttrace_alignment']
    assert report['validation']['artifacts']['text']['pages'][0]['line_search'][0]['max_edge_error_pt'] < 1
    for key, mode in [('output_pdf', 3), ('output_text_pdf', 0)]:
        with pymupdf.open(report[key]) as doc:
            assert doc[0].get_text().strip() == text
            assert doc[0].search_for(text, flags=0)
            spans = doc[0].get_texttrace()
            assert [span['type'] for span in spans] == [mode] * len(segments)
            assert len({span['font'] for span in spans}) == 2
            start, *others = [np.array(span['chars'][0][2]) for span in spans]
            direction = np.array(spans[0]['dir'])
            assert all(abs(np.linalg.det([direction, point-start])) < .02 for point in others)
