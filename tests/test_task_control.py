"""Control only stops at safe boundaries and cannot undo committed publication."""
import json
from pathlib import Path
import subprocess
import sys
import threading
import pytest
from test_mvp_pipeline import document, engine


def test_pause_acknowledges_boundary_and_cancel_wakes_without_resume():
    from pdf_enhancer.control import TaskControl, TaskCancelled
    control = TaskControl()
    control.request('pause')
    paused = threading.Event(); done = threading.Event(); outcome = []
    def notify(state):
        if state == 'paused': paused.set()
    def run():
        try: control.checkpoint(notify)
        except TaskCancelled: outcome.append('cancelled')
        finally: done.set()
    thread = threading.Thread(target=run, daemon=True); thread.start()
    assert paused.wait(2) and not done.is_set()
    control.request('cancel'); control.request('resume')
    assert done.wait(2)
    thread.join()
    assert outcome == ['cancelled']


def test_resume_continues_the_same_checkpoint():
    from pdf_enhancer.control import TaskControl
    control = TaskControl(); control.request('pause')
    paused = threading.Event(); done = threading.Event(); states = []
    def notify(state):
        states.append(state)
        if state == 'paused': paused.set()
    def run():
        control.checkpoint(notify); done.set()
    thread = threading.Thread(target=run, daemon=True); thread.start()
    assert paused.wait(2) and not done.is_set()
    control.request('resume')
    assert done.wait(2); thread.join()
    assert states == ['paused', 'running']


def test_publication_waits_for_permission_and_cancellation_wins_before_it():
    from pdf_enhancer.control import TaskControl, TaskCancelled
    control = TaskControl(require_publish_permission=True)
    states = []
    def notify(state):
        states.append(state)
        if state == 'publish_ready':
            control.request('cancel'); control.request('publish')
    with pytest.raises(TaskCancelled): control.begin_publish(notify)
    assert states == ['publish_ready']


def test_committed_publication_ignores_late_cancel_pause_and_disconnect():
    from pdf_enhancer.control import TaskControl
    control = TaskControl(require_publish_permission=True); states = []
    def notify(state):
        states.append(state)
        if state == 'publish_ready': control.request('publish')
    control.begin_publish(notify)
    control.request('pause'); control.request('cancel')
    control.checkpoint(states.append)
    assert states == ['publish_ready', 'publishing']


@pytest.mark.parametrize('stage', ['preflight', 'source_validation', 'assemble', 'validate', 'publish_ready'])
def test_cancellation_never_publishes_and_releases_only_its_lock(tmp_path, stage):
    from pdf_enhancer.pipeline import run_document, Options
    from pdf_enhancer.control import TaskControl
    control = TaskControl(require_publish_permission=stage == 'publish_ready')
    source = document(tmp_path/'source.pdf', ('native',)); original = source.read_bytes()
    def event(row):
        if row.get('stage') == stage or row.get('state') == stage: control.request('cancel')
    report = run_document(source, tmp_path/'out', Options(dpi=72), work_dir=tmp_path/'work',
                          control=control, event_callback=event)
    assert report['status'] == 'cancelled' and not (tmp_path/'out').exists()
    assert not (tmp_path/'work'/'running.lock').exists()
    assert Path(report['report_path']).is_file() and source.read_bytes() == original
    if stage == 'publish_ready':
        assert 'failed_candidate_directory' not in report
        assert list(Path(report['report_path']).parent.iterdir()) == [Path(report['report_path'])]


def test_cancel_during_ocr_does_not_retry_or_mark_page_failed(tmp_path, engine, monkeypatch):
    from pdf_enhancer.control import TaskControl
    control = TaskControl()
    class CancelOCR:
        def __init__(self, **kwargs): pass
        def recognize(self, path):
            control.request('cancel')
            raise RuntimeError('OCR stopped returning at this boundary')
    monkeypatch.setattr(engine, 'LocalOCR', CancelOCR)
    report = engine.run_document(document(tmp_path/'source.pdf'), tmp_path/'out',
                                 engine.Options(dpi=72, retries=2), work_dir=tmp_path/'work', control=control)
    assert report['status'] == 'cancelled' and report['pages'][0]['ocr_attempts'] == 1
    assert report['pages'][0]['status'] == 'cancelled' and report['error_pages'] == []
    assert not (tmp_path/'out').exists() and not (tmp_path/'work'/'running.lock').exists()


def test_cancel_waits_for_enhancement_child_to_finish_before_unlock(tmp_path, engine, monkeypatch):
    from pdf_enhancer.control import TaskControl
    control = TaskControl(); marker = tmp_path/'child-finished'
    def enhancement(source, output, config):
        child = subprocess.Popen([sys.executable, '-B', '-c',
                                  'import pathlib,sys,time;time.sleep(.1);pathlib.Path(sys.argv[1]).touch()', str(marker)])
        control.request('cancel')
        assert (tmp_path/'work'/'running.lock').exists()
        child.wait(timeout=5)
        from prototype.ai_enhance import AIError
        raise AIError({'status':'failed', 'error':'child finished'})
    monkeypatch.setattr(engine, 'enhance_ai', enhancement)
    report = engine.run_document(document(tmp_path/'source.pdf'), tmp_path/'out',
                                 engine.Options(dpi=72, enhance='ai'), work_dir=tmp_path/'work', control=control)
    assert marker.exists() and report['status'] == 'cancelled'
    assert not (tmp_path/'work'/'running.lock').exists() and not (tmp_path/'out').exists()


def test_pause_between_stages_holds_job_and_resume_delivers(tmp_path):
    from pdf_enhancer.pipeline import run_document, Options
    from pdf_enhancer.control import TaskControl
    control = TaskControl(); observed = []
    def event(row):
        if row.get('stage') == 'assemble': control.request('pause')
        if row.get('state') == 'paused':
            observed.append((tmp_path/'work'/'running.lock').exists() and not (tmp_path/'out').exists())
            control.request('resume')
    report = run_document(document(tmp_path/'source.pdf', ('native',)), tmp_path/'out', Options(dpi=72),
                          work_dir=tmp_path/'work', control=control, event_callback=event)
    assert observed == [True] and report['status'] == 'ok'
    assert Path(report['output_txt']).read_text(encoding='utf-8') == 'Native page 1\n'
