import json
from pathlib import Path
import pymupdf
import pytest
from pdf_enhancer.control import TaskCancelled
from test_mvp_pipeline import document, engine


def fail_layer(engine, monkeypatch, error):
    write = engine.write_searchable

    def write_page(rendered, result, path, **kwargs):
        if path.parent.name == '000002':
            raise error
        return write(rendered, result, path, **kwargs)

    monkeypatch.setattr(engine, 'write_searchable', write_page)


def test_preserve_original_and_blank_text_exports_on_page_failure(tmp_path, engine, monkeypatch):
    source = document(tmp_path/'source.pdf', ('scan', 'mixed', 'scan'))
    fail_layer(engine, monkeypatch, ValueError('bad alignment'))
    opts = engine.Options(page_failure='degrade', mixed_policy='redo', dpi=72,
                          export_formats=('layered', 'text', 'txt', 'jsonl'))
    report = engine.run_document(source, tmp_path/'out', opts, work_dir=tmp_path/'work')
    assert report['status'] == 'ok', report.get('error')
    assert report['degraded_pages'] == [2] and report['completed_page_count'] == 3
    row = report['pages'][1]
    assert row['action'] == 'preserve' and row['stage'] == 'textlayer' and 'bad alignment' in row['error']
    assert any('第 2 页' in w for w in report['warnings'])
    with pymupdf.open(report['output_pdf']) as doc:
        assert [p.get_text().strip() for p in doc] == ['Scanned page 123', 'Native page 2', 'Scanned page 123']
    with pymupdf.open(report['output_text_pdf']) as doc:
        assert len(doc) == 3 and not doc[1].get_text() and not doc[1].get_images()
    assert Path(report['output_txt']).read_text().split('\f') == ['Scanned page 123\n', '', 'Scanned page 123\n']
    rows = [json.loads(s) for s in Path(report['output_jsonl']).read_text().splitlines()]
    assert rows[1]['degraded'] and rows[1]['source_page'] == 2 and rows[1]['text'] == '' and not rows[1]['lines']


@pytest.mark.parametrize('error,policy,kinds,status', [
    (ValueError('bad layer'), {}, ('scan', 'scan'), 'failed'),
    (PermissionError('denied'), {'page_failure':'degrade'}, ('scan', 'scan'), 'failed'),
    (TaskCancelled('cancel'), {'page_failure':'degrade'}, ('scan', 'scan'), 'cancelled'),
    (ValueError('bad layer'), {'page_failure':'degrade'}, ('native', 'scan'), 'failed'),
])
def test_fatal_page_errors(tmp_path, engine, monkeypatch, error, policy, kinds, status):
    source = document(tmp_path/'source.pdf', kinds)
    fail_layer(engine, monkeypatch, error)
    report = engine.run_document(source, tmp_path/'out', engine.Options(dpi=72, **policy), work_dir=tmp_path/'work')
    assert report['status'] == status and not (tmp_path/'out').exists()
    if kinds[0] == 'native':
        assert 'All OCR pages failed' in report['error']
    else:
        assert str(error) in report['error'] and not report.get('degraded_pages')


@pytest.mark.parametrize('error', [PermissionError, MemoryError])
def test_ocr_system_error_stops_without_retry_or_publication(tmp_path, monkeypatch, error):
    from types import SimpleNamespace
    from pdf_enhancer import pipeline
    from prototype.ocr_rapid import LocalOCR

    def infer(path):
        if Path(path).parent.name == '000002':
            raise error('system failure')
        return SimpleNamespace(boxes=None, txts=None, scores=None)

    def init(self, **kwargs):
        self.params, self.models = {}, {}
        self.engine = infer
        infer.text_det = infer.text_cls = infer.text_rec = None

    monkeypatch.setattr(LocalOCR, '__init__', init)
    source = document(tmp_path/'source.pdf', ('scan', 'scan'))
    opts = pipeline.Options(page_failure='degrade', retries=1, dpi=72)
    report = pipeline.run_document(source, tmp_path/'out', opts, work_dir=tmp_path/'work')
    assert report['status'] == 'failed' and not (tmp_path/'out').exists()
    assert report['error_pages'] == [2] and not report['degraded_pages']
    assert report['pages'][1]['ocr_attempts'] == 1
    assert report['pages'][1]['error'] == f'{error.__name__}: system failure'


def test_degraded_page_discards_unverified_candidate_and_redo_notice(tmp_path,engine,monkeypatch):
    source = document(tmp_path/'source.pdf',('scan','mixed'))
    write = engine.write_searchable
    def bad_candidate(rendered, result, path, **kwargs):
        if path.parent.name == '000002':
            path.with_name('unencoded.tmp-abc.pdf').touch()
            raise ValueError('candidate did not pass')
        return write(rendered,result,path,**kwargs)
    monkeypatch.setattr(engine,'write_searchable',bad_candidate)
    r = engine.run_document(source,tmp_path/'out',engine.Options(page_failure='degrade',mixed_policy='redo',dpi=72),
                            work_dir=tmp_path/'work')
    assert r['status']=='ok' and r['degraded_pages']==[2]
    assert not list((Path(r['report_path']).parent/'000002').glob('*.pdf'))
    assert 'objects are replaced' not in str(r['warnings'])
