import json
from pathlib import Path
from types import SimpleNamespace

from PIL import Image
import pymupdf
import pytest

from pdf_enhancer import pipeline
from prototype.ocr_rapid import parse_result
from test_mvp_pipeline import document


BODY = [[20, 20], [200, 20], [200, 44], [20, 44]]
TRAPEZOID = [[20, 65], [200, 65], [190, 89], [20, 89]]
NOISE = [[20, 120], [50, 120], [60, 120], [30, 120]]
POINT = [[20, 120]] * 4
THIN = [[20, 120], [40, 120], [40, 120.00000001], [20, 120.00000001]]


def test_detector_skips_degenerate_crops_before_opencv():
    import numpy as np
    from prototype.ocr_orientation import OrientedRapidOCR

    engine = OrientedRapidOCR.__new__(OrientedRapidOCR)
    engine.cfg = SimpleNamespace(Global=SimpleNamespace(use_vertical_padding=False))
    engine._load_det_model = lambda: lambda image: SimpleNamespace(
        boxes=np.array([BODY, POINT, TRAPEZOID], dtype=np.float32))
    crops, result = engine.detect_and_crop(np.zeros((180, 240, 3), dtype=np.uint8), {})
    assert len(crops) == 2
    assert result.boxes.tolist() == [BODY, TRAPEZOID]
    assert engine.detection_warnings == ['OCR detection 2: skipped degenerate box before recognition']


@pytest.mark.parametrize('quad, expected_status, expected_count, warning',
                         [(TRAPEZOID, 'ok', 1, 'affine'), (POINT, 'no_text', 0, 'degenerate')])
def test_single_page_prototype_reports_written_lines_and_geometry_warning(
        tmp_path, monkeypatch, quad, expected_status, expected_count, warning):
    import prototype.__main__ as prototype

    class SampleOCR:
        def __init__(self, **kwargs):
            pass

        def recognize(self, path):
            with Image.open(path) as image:
                return parse_result(SimpleNamespace(boxes=[quad], txts=['Sample'], scores=[.9]), image.size)

    monkeypatch.setattr(prototype, 'LocalOCR', SampleOCR)
    run_folder = tmp_path/'run'
    report = prototype.run(document(tmp_path/'source.pdf'), run_folder, dpi=72)
    assert report['status'] == expected_status
    assert report['line_count'] == expected_count
    assert any(warning in text for text in report['warnings'])
    assert (run_folder/'text.txt').read_text(encoding='utf-8') == ('Sample\n' if expected_count else '')


def test_noise_only_page_reports_no_text_and_keeps_blank_pdf(tmp_path, monkeypatch):
    class NoiseOCR:
        def __init__(self, **kwargs):
            pass

        def recognize(self, path):
            with Image.open(path) as image:
                return parse_result(SimpleNamespace(boxes=[POINT], txts=['Artifact'], scores=[.3]), image.size)

    monkeypatch.setattr(pipeline, 'LocalOCR', NoiseOCR)
    source = document(tmp_path/'source.pdf')
    options = pipeline.Options(dpi=72, preset='original', export_formats=('layered', 'text', 'txt', 'jsonl'))
    report = pipeline.run_document(source, tmp_path/'out', options, work_dir=tmp_path/'work')
    assert report['status'] == 'ok', report.get('error')
    assert report['pages'][0]['ocr_status'] == 'no_text'
    assert report['pages'][0]['ocr_lines'] == []
    assert Path(report['output_txt']).read_text(encoding='utf-8') == ''
    with pymupdf.open(report['output_pdf']) as doc:
        assert doc[0].get_texttrace() == []


@pytest.mark.parametrize('quad', [NOISE, POINT, THIN])
@pytest.mark.parametrize('formats', [('layered', 'text', 'txt', 'jsonl'), ('txt', 'jsonl')])
def test_ocr_quad_noise_is_skipped_and_trapezoid_fitted_across_exports(tmp_path, monkeypatch, quad, formats):
    class SampleOCR:
        def __init__(self, **kwargs):
            pass

        def recognize(self, path):
            with Image.open(path) as image:
                return parse_result(SimpleNamespace(boxes=[BODY, quad, TRAPEZOID],
                                                    txts=['First line', 'Noise', 'Last line'],
                                                    scores=[.99, .25, .95]), image.size)

    monkeypatch.setattr(pipeline, 'LocalOCR', SampleOCR)
    source = document(tmp_path/'source.pdf')
    options = pipeline.Options(dpi=72, preset='original', export_formats=formats)
    report = pipeline.run_document(source, tmp_path/'out', options, work_dir=tmp_path/'work')
    assert report['status'] == 'ok', report.get('error')
    page = report['pages'][0]
    assert any('degenerate' in warning.lower() for warning in page['warnings'])
    assert any('affine' in warning.lower() for warning in page['warnings'])
    text = 'First line\nLast line\n'
    assert Path(report['output_txt']).read_text(encoding='utf-8') == text
    record = json.loads(Path(report['output_jsonl']).read_text(encoding='utf-8'))
    assert record['text'] == text
    assert [line['reading_order'] for line in record['lines']] == [0, 2]
    assert record['lines'][1]['quad_ocr_px'] == TRAPEZOID
    assert 2 < record['lines'][1]['affine_fit_residual_pt'] < 3
    if 'layered' in formats:
        mapping = page['transform']['lines'][1]
        assert mapping['affine_fit_residual_pt'] == record['lines'][1]['affine_fit_residual_pt']
        assert mapping['fitted_quad_P'] != mapping['quad_P']
        assert page['validation']['line_search'][1]['max_edge_error_pt'] < 1
        for key in ('output_pdf', 'output_text_pdf'):
            with pymupdf.open(report[key]) as doc:
                assert doc[0].get_text() == text
                assert doc[0].search_for('Last line')
                assert not doc[0].search_for('Noise')


@pytest.mark.parametrize('quad', [BODY[::-1], [BODY[i] for i in (0, 2, 1, 3)],
                                  [[20, 65], [200, 65], [110, 89], [109, 89]]])
def test_malformed_or_excessively_distorted_geometry_is_rejected(tmp_path, quad):
    from prototype.ocr_rapid import OcrLine, OcrResult
    from prototype.textlayer import write_searchable
    from test_textlayer import blank_render

    rendered = blank_render(tmp_path)
    output = tmp_path/'rejected.pdf'
    with pytest.raises(ValueError, match='quadrilateral|Perspective'):
        write_searchable(rendered, OcrResult('ok', rendered.image_size, [
            OcrLine('Unusable placement', quad, .9, 0)]), output)
    assert not output.exists()
