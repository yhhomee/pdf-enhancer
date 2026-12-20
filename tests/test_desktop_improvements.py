"""Exercise current-session history, batch boundaries and machine-local settings."""
import json
import os
from pathlib import Path
import time
from uuid import uuid4

import pytest
from test_gui_controller import qt_app, until
from test_gui_window import window
from test_mvp_pipeline import document


def test_history_handles_missing_outputs_and_recovers(tmp_path, qt_app):
    w = window(tmp_path)
    w.add_sources([document(tmp_path/'a.pdf', ('native',))])
    until(w.start_button.isEnabled)
    w.start_button.click()
    until(lambda: not w.queue.busy)
    report = w.last_result['report']
    txt = Path(report['output_txt'])
    moved = tmp_path/'moved.txt'
    txt.rename(moved)
    w._queue_selection_changed(0)
    assert '已移动或删除' in w.result_label.text() and txt.name in w.result_label.text()
    assert w.open_folder.isEnabled() and w.last_result['status']=='ok'
    folder = txt.parent
    folder.rename(tmp_path/'elsewhere')
    w.open_folder.click()
    assert w.result_label.text().splitlines()[0]=='所选文件：a.pdf'
    assert not w.open_folder.isEnabled()
    w._queue_selection_changed(0)
    assert not w.open_folder.isEnabled()
    (tmp_path/'elsewhere').rename(folder)
    moved.rename(txt)
    w._queue_selection_changed(0)
    assert '已移动或删除' not in w.result_label.text() and w.open_folder.isEnabled()
    w.close()


def test_single_file_reuses_preview_and_rejects_change_before_start(tmp_path, qt_app):
    w = window(tmp_path)
    source = document(tmp_path/'changed.pdf', ('native',))
    w.select_source(source)
    until(w.start_button.isEnabled)
    source.write_bytes(source.read_bytes()+b'\n')
    w.start_button.click()
    until(lambda: not w.controller.busy and not w.queue.busy)
    assert len(w.queue.items)==1 and w.queue.items[0].status=='failed'
    assert 'changed' in w.last_result['error'].lower()
    assert not list((tmp_path/'results').glob('*/*.pdf'))
    w.close()


def test_batch_excludes_previous_failures_and_skips_redundant_inspection(tmp_path, qt_app):
    from ui.queue import QueueItem
    w = window(tmp_path)
    w.queue.items.append(QueueItem(tmp_path/'old.pdf', status='cancelled'))
    w.add_sources([document(tmp_path/name, ('native',)) for name in ('a.pdf','b.pdf')])
    until(w.start_button.isEnabled)
    counts = []
    w.queue.finished.connect(counts.append)
    w.start_button.click()
    initial = w.queue_summary.text()
    until(lambda: not w.queue.busy)
    assert counts == [dict(ok=2,failed=0,cancelled=0,rejected=0)]
    assert '第 1 / 2 份' in initial
    actions = [json.loads(p.read_text(encoding='utf-8'))['action']
               for p in (tmp_path/'sessions').rglob('request.json')]
    assert actions.count('inspect')==2 and actions.count('process')==2
    w.close()


def test_eta_requires_completed_pages_and_hides_during_pause_and_assembly(tmp_path, qt_app):
    w = window(tmp_path)
    w.queue.busy = True
    w._started_at = time.monotonic()-20
    w._event(dict(type='page_done',selected_page_count=6,completed_page_count=1))
    assert '预计' not in w.progress_label.text()
    w._event(dict(type='page_done',selected_page_count=6,completed_page_count=2))
    assert '预计' in w.progress_label.text() and '40 秒' in w.progress_label.text()
    w.queue.paused = True
    w._update_elapsed()
    assert '预计' not in w.progress_label.text()
    w.queue.paused = False
    w._event(dict(type='stage_started',stage='assemble',selected_page_count=6))
    assert '预计' not in w.progress_label.text()
    w.queue.busy = False
    w.close()


def test_preferences_restore_modes_formats_and_valid_destination_only(tmp_path, qt_app):
    from ui.window import MainWindow
    dest = tmp_path/'输出'
    dest.mkdir()
    w = window(tmp_path)
    w.set_output_root(dest)
    s = w.settings
    s.mixed_policy.setCurrentIndex(s.mixed_policy.findData('error'))
    s.mode.setCurrentIndex(1)
    s.ocr_source.setCurrentIndex(s.ocr_source.findData('enhanced'))
    s.preset.setCurrentIndex(s.preset.findData('compact'))
    s.mixed_policy.setCurrentIndex(s.mixed_policy.findData('preserve'))
    s.custom_dpi.setChecked(True)
    s.dpi.setValue(277)
    w.formats['txt'].setChecked(False)
    w.formats['jsonl'].setChecked(True)
    w.close()
    restored = MainWindow()
    assert restored.output_path.text()==str(dest)
    opts = restored.settings.options()
    assert (opts.enhance,opts.ocr_source,opts.preset,opts.mixed_policy)==('ai','enhanced','compact','preserve')
    assert opts.dpi==277 and opts.export_formats==('layered','jsonl')
    restored.settings.mode.setCurrentIndex(0)
    assert restored.settings.options().mixed_policy=='error'
    restored.close()
    dest.rmdir()
    again = MainWindow()
    assert again.output_path.text()!=str(dest) and not again.queue.items
    again.settings.mode.setCurrentIndex(1)
    assert again.settings.options().ocr_source=='enhanced'
    again.close()


def test_expiry_only_removes_old_finished_desktop_sessions(tmp_path, monkeypatch, qt_app):
    from ui import sessions
    from ui.jobs import create_request
    from pdf_enhancer.pipeline import Options
    monkeypatch.setattr(sessions.tempfile,'gettempdir',lambda: str(tmp_path))
    root = tmp_path/'pdf-enhancer'/'desktop'
    def session(parent, *, finished=True, days=32):
        folder = parent/uuid4().hex
        _, request = create_request(folder,'inspect',tmp_path/'a.pdf',Options())
        if finished:
            (folder/'result.json').write_text('{}')
            event = dict(type='finished',job_id=request['job_id'],status='ok')
            (folder/'events.jsonl').write_text(json.dumps(event)+'\n')
        stamp = time.time()-days*86400
        for path in [*folder.iterdir(),folder]:
            os.utime(path,(stamp,stamp))
        return folder
    old, preview = session(root), session(root/'previews')
    active, recent = session(root,finished=False), session(root,days=1)
    unrelated = session(root)
    (unrelated/'keep.pdf').touch()
    outside = session(tmp_path)
    (root/uuid4().hex).symlink_to(outside,target_is_directory=True)
    linked = session(root)
    (linked/'stderr.log').symlink_to(outside/'result.json')
    for folder in [unrelated,linked]:
        os.utime(folder,(1,1))
    sessions.expire_sessions(30)
    assert not old.exists() and not preview.exists()
    assert all((p/'request.json').exists() for p in [active,recent,unrelated,outside,linked])
    assert (unrelated/'keep.pdf').exists() and (outside/'result.json').exists()


@pytest.mark.parametrize('content', ['bad json', '[]', json.dumps({
    'formats':['bogus'], 'custom_dpi':True, 'dpi':900, 'preset':'original',
    'mixed_ai':[], 'mode':3, 'output':123, 'ocr_source':'invalid'})])
def test_corrupt_preferences_restore_safe_defaults(tmp_path, qt_app, content):
    from ui import settings
    path = settings.preferences_path()
    assert path.is_relative_to(tmp_path)
    path.parent.mkdir(exist_ok=True,parents=True)
    path.write_text(content,encoding='utf-8')
    w = window(tmp_path)
    opts = w.settings.options()
    assert opts.dpi is None and opts.export_formats==('layered','txt') and opts.enhance=='none'
    w.settings.mode.setCurrentIndex(1)
    assert w.settings.options().preset=='balanced'
    w.close()


def test_failed_launch_expires_but_redirected_root_is_never_cleaned(tmp_path, monkeypatch, qt_app):
    from ui import sessions
    from pdf_enhancer.pipeline import Options
    monkeypatch.setattr(sessions.tempfile,'gettempdir',lambda: str(tmp_path))
    from ui.controller import JobController
    c = JobController(interpreter=str(tmp_path/'absent'))
    c.inspect(tmp_path/'source.pdf', Options())
    until(lambda: not c.busy)
    root = c.session_root
    folder, = root.iterdir()
    for path in [*folder.iterdir(),folder]:
        os.utime(path,(1,1))
    target = tmp_path/'target'
    root.rename(target)
    root.symlink_to(target,target_is_directory=True)
    sessions.expire_sessions(30)
    assert (folder/'request.json').exists()
    root.unlink()
    target.rename(root)
    sessions.expire_sessions(30)
    assert not folder.exists()


def test_estimate_counts_down_excluding_pause_time(tmp_path, qt_app, monkeypatch):
    from types import SimpleNamespace
    w = window(tmp_path)
    now = 20
    monkeypatch.setattr('ui.window.time', SimpleNamespace(monotonic=lambda: now))
    w.queue.busy = True
    w._started_at = 0
    w._event(dict(type='page_done', selected_page_count=6, completed_page_count=2))
    now = 25
    w.queue.paused = True
    w._update_elapsed()
    now = 100
    w.queue.paused = False
    w._update_elapsed()
    assert '35 秒' in w.progress_label.text()
    now = 150
    w._update_elapsed()
    assert '预计' not in w.progress_label.text()
    w.queue.busy = False
    w.close()


def test_missing_preview_identity_forces_fresh_inspection(tmp_path, qt_app):
    w = window(tmp_path)
    w.add_sources([document(tmp_path/'a.pdf',('native',))])
    until(w.start_button.isEnabled)
    item = w.queue.items[0]
    item.inspection.pop('input_sha256')
    w.queue.start(w.settings.options(),tmp_path/'out')
    until(lambda: not w.queue.busy)
    assert item.status=='ok'
    assert len(list((tmp_path/'sessions').rglob('request.json')))==3
    w.close()


def test_wait_for_controller_to_release_even_after_terminal_event(tmp_path, monkeypatch, qt_app):
    from ui import sessions
    from ui.jobs import create_request
    from pdf_enhancer.pipeline import Options
    monkeypatch.setattr(sessions.tempfile, 'gettempdir', lambda: str(tmp_path))
    folder = sessions.default_session_root()/uuid4().hex
    _, request = create_request(folder, 'inspect', tmp_path/'a.pdf', Options(), requires_close_marker=True)
    (folder/'result.json').write_text('{}')
    (folder/'events.jsonl').write_text(json.dumps(dict(type='finished',job_id=request['job_id'])))
    for path in [*folder.iterdir(),folder]:
        os.utime(path,(1,1))
    sessions.expire_sessions(30)
    assert (folder/'request.json').is_file()
    sessions.mark_closed(folder,request['job_id'])
    sessions.expire_sessions(30)
    assert folder.is_dir()
    for path in [*folder.iterdir(),folder]:
        os.utime(path,(1,1))
    sessions.expire_sessions(30)
    assert not folder.exists()


@pytest.mark.parametrize('days', [0, -1, True])
def test_expiry_rejects_invalid_retention(tmp_path, monkeypatch, days):
    from ui import sessions
    monkeypatch.setattr(sessions.tempfile,'gettempdir',lambda: str(tmp_path))
    with pytest.raises(ValueError):
        sessions.expire_sessions(days)


def test_empty_formats_preserve_last_saved_choice_and_other_edits(tmp_path, qt_app):
    w = window(tmp_path)
    w.formats['txt'].setChecked(False)
    w.close()
    w = window(tmp_path)
    w.formats['layered'].setChecked(False)
    w.settings.custom_dpi.setChecked(True)
    w.settings.dpi.setValue(270)
    assert not any(box.isChecked() for box in w.formats.values())
    w.close()
    restored = window(tmp_path)
    assert restored.settings.options().export_formats == ('layered',)
    assert restored.settings.options().dpi == 270
    restored.close()


def test_long_eta_uses_minutes_and_seconds(tmp_path, qt_app, monkeypatch):
    from types import SimpleNamespace
    w = window(tmp_path)
    now = 450
    monkeypatch.setattr('ui.window.time', SimpleNamespace(monotonic=lambda: now))
    w.queue.busy = True
    w._started_at = 0
    w._event(dict(type='page_done', selected_page_count=6, completed_page_count=2))
    assert w.progress_label.text().endswith('15 分 0 秒')
    for now, expected in [(451,'14 分 59 秒'),(1290,'1 分 0 秒'),(1291,'59 秒')]:
        w._update_elapsed()
        assert w.progress_label.text().endswith(expected)
    w.queue.busy = False
    w.close()


def test_pausing_between_files_keeps_batch_progress(tmp_path, qt_app):
    from ui.queue import QueueItem
    w = window(tmp_path)
    w.queue.items.append(QueueItem(tmp_path/'old.pdf',status='failed'))
    w.add_sources([document(tmp_path/name, ('native',)) for name in ('a.pdf','b.pdf')])
    until(w.start_button.isEnabled)
    def pause_after_first(result):
        if w.queue.position==1 and w.queue.active is None:
            w.queue.pause()
    w.controller.completed.connect(pause_after_first)
    w.start_button.click()
    until(lambda: w.queue.paused)
    summary = w.queue_summary.text()
    w.queue.resume()
    until(lambda: not w.queue.busy)
    assert '本批' in summary and '1 / 2 份' in summary and '待处理 1 份' in summary
    assert w.queue.items[-1].status=='ok'
    w.close()
