"""Desktop admission and progress must preserve the original processing contract."""
from pathlib import Path
import pytest
from test_mvp_pipeline import document, engine


def test_shared_plan_requires_mixed_choice_and_keeps_hard_blocks(tmp_path):
    from pdf_enhancer.inspector import inspect_document
    from pdf_enhancer.pipeline import Options
    from pdf_enhancer.preflight import plan_pages
    mixed = inspect_document(document(tmp_path/'mixed.pdf', ('mixed',)))
    assert plan_pages(mixed, Options())['error_pages'] == [1]
    assert plan_pages(mixed, Options(mixed_policy='preserve'))['actions'] == ['preserve']
    assert plan_pages(mixed, Options(mixed_policy='redo'))['actions'] == ['ocr']
    mixed['pages'][0]['codes'].append('page_userunit')
    assert not plan_pages(mixed, Options(mixed_policy='redo'))['allowed']


def test_shared_plan_blocks_rotated_rebuilt_link_targets(tmp_path):
    import pymupdf
    from pdf_enhancer.inspector import inspect_document
    from pdf_enhancer.pipeline import Options
    from pdf_enhancer.preflight import plan_pages
    source = document(tmp_path/'rotated.pdf', ('mixed',), rotated=True)
    with pymupdf.open(source) as doc:
        doc[0].insert_link({'kind': pymupdf.LINK_URI, 'from': pymupdf.Rect(20,20,60,40), 'uri': 'https://example.invalid'})
        doc.saveIncr()
    result = plan_pages(inspect_document(source), Options(mixed_policy='redo'))
    assert not result['allowed'] and result['error_pages'] == [1]


def test_progress_covers_native_and_scan_pages_before_success(tmp_path, engine):
    source = document(tmp_path/'mixed-document.pdf', ('native', 'scan'))
    events = []
    r = engine.run_document(source, tmp_path/'out', engine.Options(dpi=72),
                            work_dir=tmp_path/'work', event_callback=events.append)
    assert r['status'] == 'ok', r
    assert [e['page'] for e in events if e['type']=='page_done'] == [1, 2]
    stages = [e['stage'] for e in events if e['type']=='stage_started']
    assert stages[0:2] == ['preflight', 'source_validation']
    assert stages[-3:] == ['assemble', 'validate', 'publish']
    assert {'render', 'enhancement', 'ocr', 'textlayer', 'encoding'} <= set(stages)
    assert events[-1]['type'] == 'finished' and events[-1]['status'] == 'ok'
    assert all('page_count' in e for e in events)
    assert not any('ocr_lines' in e for e in events)


def test_changed_inspection_fingerprint_rejected_before_job(tmp_path, engine):
    from pdf_enhancer.cache import sha
    source = document(tmp_path/'source.pdf')
    expected = sha(source)
    source.write_bytes(source.read_bytes()+b'\n')
    with pytest.raises(ValueError, match='changed'):
        engine.run_document(source, tmp_path/'out', engine.Options(), work_dir=tmp_path/'work',
                            expected_input_sha256=expected)
    assert not (tmp_path/'out').exists() and not (tmp_path/'work').exists()


def test_progress_failure_before_publish_keeps_diagnostics_and_no_delivery(tmp_path, engine):
    source = document(tmp_path/'source.pdf', ('native',))
    def broken(event):
        if event.get('stage') == 'publish':
            raise OSError('event channel closed')
    r = engine.run_document(source, tmp_path/'out', engine.Options(), work_dir=tmp_path/'work', event_callback=broken)
    assert r['status'] == 'failed' and not (tmp_path/'out').exists()
    assert 'event channel closed' in r['error']
    assert Path(r['report_path']).exists() and not (tmp_path/'work'/'running.lock').exists()


def test_finished_notification_failure_cannot_undo_published_success(tmp_path, engine):
    source = document(tmp_path/'source.pdf', ('native',))
    def broken(event):
        if event['type'] == 'finished':
            raise OSError('last event lost')
    r = engine.run_document(source, tmp_path/'out', engine.Options(), work_dir=tmp_path/'work', event_callback=broken)
    assert r['status'] == 'ok'
    assert Path(r['report_path']).is_file() and not (tmp_path/'out'/'report.json').exists()
    assert Path(r['output_pdf']).exists() and Path(r['output_txt']).exists()
    assert 'last event lost' in r['notification_error']
