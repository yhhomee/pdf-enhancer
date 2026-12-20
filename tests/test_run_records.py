"""Durable reports and intermediate files across run outcomes."""
from dataclasses import asdict
import io
import json
from pathlib import Path

import pytest
from PIL import Image

from pdf_enhancer.control import TaskControl
from test_mvp_pipeline import document, engine


@pytest.mark.parametrize('state,page_count', [('ok', 18), ('failed', 11), ('cancelled', 11)])
def test_page_checkpoints_are_throttled_but_terminal_report_is_complete(tmp_path, engine, monkeypatch, state, page_count):
    source = document(tmp_path/'source.pdf', ('native',) * 18)
    out = tmp_path/'out'
    work = tmp_path/'work'
    control = TaskControl()
    snapshots = []
    write_json = engine.write_json

    def track_report(path, report):
        if path.name == 'report.json' and path.parent.parent == work/'runs':
            snapshots.append((report['status'], len(report['pages'])))
        write_json(path, report)

    def stop_at_page_eleven(event):
        if event['type'] == 'page_started' and event['page'] == 11:
            if state == 'failed':
                raise ValueError('deliberate page failure')
            if state == 'cancelled':
                control.request('cancel')

    monkeypatch.setattr(engine, 'write_json', track_report)
    report = engine.run_document(source, out, engine.Options(export_formats=('txt',)), work_dir=work,
                                 control=control, event_callback=stop_at_page_eleven)
    assert report['status'] == state and len(report['pages']) == page_count
    persisted = json.loads(Path(report['report_path']).read_text(encoding='utf-8'))
    assert persisted == json.loads(json.dumps(report))
    assert snapshots[0] == ('running', 1) and snapshots[-1] == (state, page_count)
    assert ('running', 8) in snapshots
    assert len(snapshots) < page_count / 2
    assert out.exists() == (state == 'ok')
    if state == 'failed':
        assert persisted['error_pages'] == [11] and 'deliberate page failure' in persisted['error']
    elif state == 'cancelled':
        assert persisted['pages'][-1]['status'] == 'cancelled'


@pytest.mark.parametrize('enhance,preset,formats,expected_intermediates', [
    ('none', 'balanced', ('txt',), {'source.png'}),
    ('traditional', 'lossless', ('layered', 'txt'),
     {'source.png', 'traditional.png', 'display.png', 'unencoded.pdf', 'page.pdf', 'page.reference.pdf'}),
    ('ai', 'balanced', ('layered', 'txt'),
     {'source.png', 'ai-input.png', 'ai.png', 'display.jpg', 'unencoded.pdf', 'page.pdf', 'page.reference.pdf'}),
])
def test_only_current_page_intermediates_are_removed_after_publication(
    tmp_path, engine, monkeypatch, enhance, preset, formats, expected_intermediates
):
    from ui.jobs import reconcile_output

    source = document(tmp_path/'source.pdf')
    source_before = source.read_bytes()
    out, work = tmp_path/'out', tmp_path/'work'
    old_file = work/'runs'/'historical-run'/'000001'/'source.png'
    old_file.parent.mkdir(parents=True)
    old_file.write_bytes(b'old run diagnostic')
    opts = engine.Options(dpi=72, enhance=enhance, preset=preset, export_formats=formats, max_page_pixels=1_000_000)
    publish = engine.publish

    def verify_publication_boundary(staging, destination, *, on_reserved):
        page = staging.parent/'000001'
        assert expected_intermediates <= {item.name for item in page.iterdir()}
        publish(staging, destination, on_reserved=on_reserved)
        assert expected_intermediates <= {item.name for item in page.iterdir()}

    def ai(source, output, config):
        with Image.open(source) as image:
            image.resize((image.width * 4, image.height * 4)).save(output)
        output.with_suffix('.log').write_text('inference diagnostic', encoding='utf-8')
        return {'status': 'ok'}

    monkeypatch.setattr(engine, 'publish', verify_publication_boundary)
    monkeypatch.setattr(engine, 'enhance_ai', ai)
    report = engine.run_document(source, out, opts, work_dir=work)
    assert report['status'] == 'ok', report.get('error')
    report_path = Path(report['report_path'])
    assert json.loads(report_path.read_text(encoding='utf-8'))['status'] == 'ok'
    page = report_path.parent/'000001'
    retained = {'ocr.json'} | ({'status.json'} if 'layered' in formats else set())
    if enhance == 'ai':
        retained.add('ai.log')
    assert {item.name for item in page.iterdir()} == retained
    assert old_file.read_bytes() == b'old run diagnostic' and source.read_bytes() == source_before
    assert (work/'cache'/report['pages'][0]['ocr_cache_key']/'ocr.json').is_file()
    recovered = reconcile_output({'source': str(source), 'output_dir': str(out), 'work_dir': str(work),
                                  'options': asdict(opts), 'expected_input_sha256': report['input_sha256']})
    assert recovered['report_path'] == report['report_path']


@pytest.mark.parametrize('state', ['failed', 'cancelled'])
def test_unpublished_jobs_keep_only_report_and_cache(tmp_path, engine, monkeypatch, state):
    source = document(tmp_path/'source.pdf')
    out, work = tmp_path/'out', tmp_path/'work'
    control = TaskControl(require_publish_permission=state == 'cancelled')

    def fail_publish(*args, **kwargs):
        raise OSError('publication failed before any artifact was delivered')

    def cancel_before_publish(event):
        if state == 'cancelled' and event.get('state') == 'publish_ready':
            assert control.request('cancel')

    monkeypatch.setattr(engine, 'publish', fail_publish)
    report = engine.run_document(source, out, engine.Options(dpi=72), work_dir=work,
                                 control=control, event_callback=cancel_before_publish)
    assert report['status'] == state
    assert not out.exists()
    job = Path(report['report_path']).parent
    assert (job/'report.json').is_file()
    assert list(job.iterdir()) == [job/'report.json']
    assert (work/'cache'/report['pages'][0]['ocr_cache_key']/'ocr.json').is_file()


@pytest.mark.parametrize('entry', ['core', 'desktop'])
def test_cleanup_error_warns_after_report_is_archived_and_keeps_success(tmp_path, engine, monkeypatch, entry):
    source = document(tmp_path/'source.pdf')
    out = tmp_path/'out'
    unlink = Path.unlink

    def denied(path, *args, **kwargs):
        if path.name == 'source.png':
            archived = json.loads((path.parent.parent/'report.json').read_text(encoding='utf-8'))
            assert archived['status'] == 'ok' and Path(archived['output_pdf']).is_file()
            raise PermissionError('cleanup permission denied')
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', denied)
    options = engine.Options(dpi=72)
    work = tmp_path/'work'
    if entry == 'desktop':
        from pdf_enhancer.desktop_worker import execute
        from ui.jobs import create_request

        request, _ = create_request(tmp_path/'session', 'process', source, options, output_dir=str(out),
                                    work_dir=str(work), expected_input_sha256=engine.sha(source))
        assert execute(request, io.StringIO()) == 0
        result = json.loads((request.parent/'result.json').read_text(encoding='utf-8'))
        assert result['status'] == 'ok'
        report = result['report']
    else:
        report = engine.run_document(source, out, options, work_dir=work)
    assert report['status'] == 'ok' and Path(report['output_pdf']).exists()
    assert any('source.png' in warning and 'cleanup permission denied' in warning for warning in report['warnings'])
    report_path = Path(report['report_path'])
    assert json.loads(report_path.read_text(encoding='utf-8'))['warnings'] == report['warnings']
    page = report_path.parent/'000001'
    assert (page/'source.png').is_file() and not (page/'page.pdf').exists()
