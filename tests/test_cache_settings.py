from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import sys
import time

import pytest

from test_gui_controller import qt_app, until
from test_gui_window import window
from test_mvp_pipeline import document, engine


def test_manual_cleanup_removes_recovery_record_but_preserves_outputs(tmp_path, engine):
    from pdf_enhancer.paths import default_job_dir, clean_jobs
    from pdf_enhancer.desktop_worker import execute
    from ui.jobs import create_request, reconcile_output
    source = document(tmp_path/'scan.pdf')
    digest = engine.sha(source)
    work = default_job_dir(digest)
    assert work.is_relative_to(tmp_path) and work.name == digest
    request, data = create_request(tmp_path/'session','process',source,engine.Options(dpi=72),
                                   expected_input_sha256=digest, output_dir=str(tmp_path/'out'))
    assert execute(request, io.StringIO()) == 0
    report = json.loads((request.parent/'result.json').read_text())['report']
    assert Path(report['work_directory']) == work.resolve() and (work/'cache').exists()
    assert reconcile_output(data)['status'] == 'ok'
    outputs = {p:p.read_bytes() for p in (tmp_path/'out').iterdir()}
    assert clean_jobs(0) == (1, [])
    assert not (work/'cache').exists() and not (work/'runs').exists()
    assert reconcile_output(data) is None and engine.sha(source) == digest
    assert outputs and all(p.read_bytes() == content for p,content in outputs.items())


def test_automatic_expiry_respects_locks_links_and_custom_work(tmp_path, engine):
    from pdf_enhancer.paths import default_job_dir, save_retention_days
    save_retention_days(7)
    old, new, locked, linked, foreign = [default_job_dir(c*64) for c in 'abcde']
    for job in (old, new, locked, foreign):
        (job/'cache').mkdir(parents=True)
    (locked/'running.lock').touch()
    (foreign/'cache').rmdir()
    outside = tmp_path/'outside'
    outside.mkdir()
    (outside/'sentinel').touch()
    (foreign/'cache').symlink_to(outside, target_is_directory=True)
    linked.symlink_to(outside, target_is_directory=True)
    past = time.time()-8*86400
    for job in (old,locked,foreign):
        os.utime(job, (past,past))
    source = document(tmp_path/'source.pdf', ('native',))
    engine.run_document(source,tmp_path/'first',engine.Options(),work_dir=tmp_path/'custom')
    assert (old/'cache').is_dir()
    report = engine.run_document(source,tmp_path/'second',engine.Options())
    assert report['status'] == 'ok' and not (old/'cache').exists()
    assert (new/'cache').exists() and (locked/'cache').exists()
    assert (outside/'sentinel').is_file() and linked.is_symlink() and (foreign/'cache').is_symlink()


@pytest.mark.parametrize('change', ['refresh', 'reuse', 'clean', 'link'])
def test_expiry_rechecks_after_another_job_finishes(tmp_path, monkeypatch, change):
    from pdf_enhancer import paths, job_lock
    job = paths.default_job_dir('a'*64)
    cache = job/'cache'
    cache.mkdir(parents=True)
    old = time.time()-40*86400
    os.utime(job, (old,old))
    outside = tmp_path/'outside'
    outside.mkdir()
    (outside/'keep').touch()

    @contextmanager
    def after_other_job(work, **kwargs):
        with job_lock.running_lock(work):
            if change == 'refresh':
                (cache/'fresh').touch()
                (job/'runs').mkdir()
                (job/'runs'/'new-report').touch()
            elif change != 'reuse':
                cache.rmdir()
                if change == 'link':
                    cache.symlink_to(outside, target_is_directory=True)
        with job_lock.running_lock(work, **kwargs) as recovered:
            yield recovered

    monkeypatch.setattr(paths,'running_lock',after_other_job)
    assert paths.clean_jobs(30) == (0, [])
    if change == 'refresh':
        assert (cache/'fresh').exists() and (job/'runs'/'new-report').exists()
    if change == 'link':
        assert cache.is_symlink() and (outside/'keep').is_file()


def test_manual_preview_skips_new_files_in_the_same_cache(tmp_path):
    from pdf_enhancer.paths import cache_stats, clean_jobs, default_job_dir
    cache = default_job_dir('a'*64)/'cache'
    cache.mkdir(parents=True)
    (cache/'old').touch()
    past = time.time()-60
    os.utime(cache, (past,past))
    preview = cache_stats()
    (cache/'new').touch()
    assert clean_jobs(0, preview=preview) == (0, [])
    assert (cache/'old').exists() and (cache/'new').exists()


def test_cleanup_rechecks_targets_while_holding_lock(tmp_path, monkeypatch):
    from pdf_enhancer import paths, job_lock
    job = paths.default_job_dir('a'*64)
    cache = job/'cache'
    cache.mkdir(parents=True)
    outside = tmp_path/'outside'
    (outside/'cache').mkdir(parents=True)
    (outside/'cache'/'keep').touch()

    @contextmanager
    def replaced_job(work, **kwargs):
        original = work.with_name('original')
        with job_lock.running_lock(work, **kwargs):
            work.rename(original)
            work.symlink_to(outside, target_is_directory=True)
            try:
                yield
            finally:
                work.unlink()
                original.rename(work)

    monkeypatch.setattr(paths,'running_lock',replaced_job)
    assert paths.clean_jobs(0) == (0, [])
    assert (outside/'cache'/'keep').is_file()


@pytest.mark.skipif(os.name not in ('posix', 'nt'), reason='No native process probe')
@pytest.mark.parametrize('days', [0, 30])
def test_only_verified_dead_locks_are_eligible(tmp_path, days):
    import subprocess
    import sys
    from pdf_enhancer import paths
    from test_job_lock import write_lock
    dead, live, malformed = [paths.default_job_dir(c*64) for c in 'abc']
    for job in (dead, live, malformed):
        (job/'cache').mkdir(parents=True)
        (job/'cache'/'data').write_bytes(b'abc')
    with subprocess.Popen([sys.executable,'-B','-c','pass']) as process:
        assert process.wait(timeout=5) == 0
    write_lock(dead/'running.lock', process.pid)
    write_lock(live/'running.lock', os.getpid())
    (malformed/'running.lock').write_bytes(b'unknown')
    old = time.time()-40*86400
    for job in (dead, live, malformed):
        os.utime(job, (old,old))
    stats = paths.cache_stats()
    assert (stats.documents,stats.files,stats.size_bytes) == (1,1,3)
    assert (dead/'running.lock').exists() and not (dead/'running.lock.guard').exists()
    assert paths.clean_jobs(days) == (1, [])
    assert not (dead/'running.lock').exists() and not (dead/'cache').exists()
    for job in (live,malformed):
        assert (job/'running.lock').exists() and (job/'cache'/'data').is_file()


def test_cache_controls_persist_and_clear_recent_cache(tmp_path, qt_app):
    from pdf_enhancer.paths import default_job_dir
    w = window(tmp_path)
    assert w.retention_days.value() == 30
    w.retention_days.setValue(5)
    w.close()
    cache = default_job_dir('a'*64)/'cache'
    cache.mkdir(parents=True)
    (cache/'ocr.json').write_bytes(b'x'*1_200_000)
    w = window(tmp_path)
    assert w.retention_days.value() == 5
    until(lambda: w.cache_size.text() == '1.2 MB')
    dialog = w.cleanup_dialog
    # Changes since the main window's last size update must be included.
    (cache/'other.json').write_bytes(b'x'*300_000)
    runs = default_job_dir('b'*64)/'runs'/'run'
    runs.mkdir(parents=True)
    (runs/'report.json').write_bytes(b'{}')
    w.clean_now.click()
    until(lambda: dialog.confirm.isVisible() and dialog.confirm.isEnabled())
    assert all(s in dialog.summary.text() for s in ('2 份文档','3 个文件','1.5 MB'))
    assert '重新识别' in dialog.detail.text() and '原件' in dialog.detail.text()
    dialog.dismiss.click()
    assert not dialog.isVisible() and cache.exists() and runs.exists()
    w.clean_now.click()
    until(lambda: dialog.confirm.isVisible() and dialog.confirm.isEnabled())
    dialog.confirm.click()
    until(lambda: not cache.exists() and not runs.exists() and w.clean_now.isEnabled())
    until(lambda: w.cache_size.text() == '0 B')
    assert dialog.isVisible() and '已清理 2 份文档的缓存' in dialog.summary.text()
    assert w.cleanup_note.isHidden() and not w.cleanup_note.text()
    dialog.dismiss.click()
    w.close()


def test_manual_cleanup_of_delivery_only_job(tmp_path, qt_app):
    from pdf_enhancer.paths import default_job_dir
    job = default_job_dir('a'*64)
    (job/'deliveries').mkdir(parents=True)
    record = job/'deliveries'/('b'*64+'.json')
    record.write_bytes(b'x'*342262)
    (job/'running.lock.guard').touch()
    w = window(tmp_path)
    until(lambda: w.cache_size.text() != '统计中…')
    assert w.cache_size.text() == '342.3 kB'
    assert '保留的交付校验记录' not in w.cache_size.toolTip()
    w.clean_now.click()
    until(lambda: w.cleanup_dialog.confirm.isVisible())
    assert '342.3 kB' in w.cleanup_dialog.summary.text()
    assert '交付校验记录' in w.cleanup_dialog.detail.text()
    w.cleanup_dialog.confirm.click()
    until(lambda: w.cache_size.text() == '0 B')
    assert not record.exists()
    assert not job.exists()
    w.cleanup_dialog.dismiss.click()
    w.close()


def test_delivery_cleanup_respects_age_policy_preview_and_unknown_files(tmp_path):
    from pdf_enhancer import paths
    job = paths.default_job_dir('a'*64)
    records = job/'deliveries'
    records.mkdir(parents=True)
    record = records/('c'*64+'.json')
    record.write_bytes(b'old')
    other = records/'keep.json'
    other.touch()
    old = time.time()-40*86400
    os.utime(job, (old,old))
    assert paths.clean_jobs(30) == (0, [])
    preview = paths.cache_stats()
    assert preview.size_bytes == 3
    record.unlink()
    assert paths.clean_jobs(0, preview=preview) == (0, [])
    assert other.exists()


def test_empty_cleanup_shows_only_a_dialog_message(tmp_path, qt_app):
    w = window(tmp_path)
    dialog = w.cleanup_dialog
    w.clean_now.click()
    until(lambda: '暂无可清理' in dialog.summary.text())
    assert dialog.isVisible() and dialog.confirm.isHidden()
    assert '0 份文档' in dialog.detail.text() and '0 个文件' in dialog.detail.text()
    dialog.dismiss.click()
    assert w.cleanup_note.isHidden() and w.clean_now.isEnabled()
    w.close()


@pytest.fixture
def pending_cache_tasks(monkeypatch):
    from types import SimpleNamespace
    tasks = []
    pool = SimpleNamespace(start=tasks.append)
    monkeypatch.setattr('ui.window.QThreadPool', SimpleNamespace(globalInstance=lambda: pool))
    return tasks


def test_scan_may_finish_after_window_is_destroyed(tmp_path, qt_app, pending_cache_tasks):
    from PySide6.QtCore import QEvent
    from shiboken6 import isValid
    w = window(tmp_path)
    w.deleteLater()
    qt_app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not isValid(w)
    pending_cache_tasks.pop()()  # A late completion must not emit on the deleted window.


def test_repeated_close_during_cleanup_skips_final_scan(tmp_path, qt_app, pending_cache_tasks):
    from pdf_enhancer.paths import default_job_dir
    cache = default_job_dir('a'*64)/'cache'
    cache.mkdir(parents=True)
    w = window(tmp_path)
    w.show()
    pending_cache_tasks.pop()()
    w.clean_now.click()
    pending_cache_tasks.pop()()
    w.cleanup_dialog.confirm.click()
    assert not w.close() and not w.close() and cache.exists()
    pending_cache_tasks.pop()()
    until(lambda: not w.isVisible())
    assert not cache.exists() and not pending_cache_tasks
    assert not w.cleanup_dialog.isVisible()


def test_unreadable_cache_cannot_be_confirmed_as_empty(tmp_path, qt_app):
    from pdf_enhancer.paths import default_jobs_root
    root = default_jobs_root()
    root.parent.mkdir(parents=True)
    root.write_bytes(b'keep')
    w = window(tmp_path)
    dialog = w.cleanup_dialog
    w.clean_now.click()
    until(lambda: '无法统计' in dialog.summary.text())
    assert dialog.confirm.isHidden() and root.read_bytes() == b'keep'
    dialog.dismiss.click()
    assert w.cleanup_note.isHidden()
    w.close()


@pytest.mark.parametrize('error', [FileNotFoundError, PermissionError])
def test_incomplete_scan_only_cleans_previewed_documents(tmp_path, qt_app, monkeypatch, error):
    from pdf_enhancer import paths
    good, bad, late = [paths.default_job_dir(c*64) for c in 'abc']
    for job in (good,bad):
        (job/'cache').mkdir(parents=True)
        (job/'cache'/'data').write_bytes(b'abc')
    nested = bad/'runs'/'one'
    nested.mkdir(parents=True)
    original = os.scandir
    def scan(path):
        if str(path) == str(nested):
            raise error('unavailable')
        return original(path)
    with monkeypatch.context() as patch:
        patch.setattr(os,'scandir',scan)
        w = window(tmp_path)
        dialog = w.cleanup_dialog
        w.clean_now.click()
        until(lambda: '正在统计' not in dialog.summary.text())
        assert dialog.confirm.isVisible()
        assert w.cache_size.text() == '3 B（部分）'
        assert all(t in dialog.summary.text() for t in ('1 份文档','1 个文件','3 B'))
        assert '跳过' in dialog.detail.text()
    (late/'cache').mkdir(parents=True)
    dialog.confirm.click()
    until(lambda: '已清理 1 份文档' in dialog.summary.text())
    assert not (good/'cache').exists()
    assert (bad/'cache'/'data').is_file() and (late/'cache').exists()
    dialog.dismiss.click()
    w.close()


def test_no_confirmation_when_all_documents_are_unreadable(tmp_path, qt_app, monkeypatch):
    from pdf_enhancer import paths
    cache = paths.default_job_dir('a'*64)/'cache'
    cache.mkdir(parents=True)
    scan = os.scandir
    def denied(path):
        if path == cache:
            raise PermissionError('unavailable')
        return scan(path)
    monkeypatch.setattr(os, 'scandir', denied)
    w = window(tmp_path)
    w.clean_now.click()
    until(lambda: '正在统计' not in w.cleanup_dialog.summary.text())
    assert '无法统计' in w.cleanup_dialog.summary.text()
    assert w.cache_size.text() == '无法统计' and w.cleanup_dialog.confirm.isHidden()
    w.cleanup_dialog.dismiss.click()
    w.close()


def test_cleanup_result_accounts_for_new_locks_and_failures(tmp_path, qt_app, monkeypatch):
    from pdf_enhancer import paths
    jobs = [paths.default_job_dir(c*64) for c in 'abc']
    for job in jobs:
        (job/'cache').mkdir(parents=True)
        (job/'cache'/'ocr.json').write_bytes(b'{}')
    w = window(tmp_path)
    dialog = w.cleanup_dialog
    w.clean_now.click()
    until(lambda: dialog.confirm.isEnabled() and '3 份文档' in dialog.summary.text())
    (jobs[0]/'running.lock').touch()
    remove = paths.shutil.rmtree
    def fail_one(path, *args, **kwargs):
        if path == jobs[1]/'cache':
            raise PermissionError('busy')
        return remove(path, *args, **kwargs)
    monkeypatch.setattr(paths.shutil,'rmtree',fail_one)
    dialog.confirm.click()
    until(lambda: '已清理 1 份文档的缓存' in dialog.summary.text())
    assert 'busy' in dialog.detail.text()
    assert (jobs[0]/'cache').exists() and (jobs[1]/'cache').exists() and not (jobs[2]/'cache').exists()
    assert w.cleanup_note.isHidden()
    dialog.dismiss.click()
    w.close()


def test_long_cleanup_warnings_remain_readable(tmp_path, qt_app):
    w = window(tmp_path)
    dialog = w.cleanup_dialog
    w.clean_now.click()
    until(lambda: '暂无可清理' in dialog.summary.text())
    warnings = [f'未能清理缓存 {i:08d}：访问被拒绝 {tmp_path}/{"a"*64}/ocr.json' for i in range(80)]
    w._cleanup_done(0, warnings)
    qt_app.processEvents()
    assert warnings[-1] in dialog.detail.text()
    assert dialog.height() <= dialog.screen().availableGeometry().height()
    assert dialog.detail.height() >= dialog.detail.heightForWidth(dialog.detail.width())
    assert dialog.rect().contains(dialog.dismiss.geometry())
    dialog.dismiss.click()
    w.close()


def test_view_cache_opens_jobs_folder_without_cleaning(tmp_path, qt_app, monkeypatch):
    from PySide6.QtGui import QDesktopServices
    from pdf_enhancer.paths import default_job_dir
    opened = []
    monkeypatch.setattr(QDesktopServices, 'openUrl', lambda url: opened.append(Path(url.toLocalFile())) or True)
    w = window(tmp_path)
    assert w.clean_now.text() == '清理'
    assert w.view_cache.text() == '查看缓存'
    job = default_job_dir('a'*64)
    assert not job.parent.exists()
    w.view_cache.click()
    assert job.parent.is_dir() and opened == [job.parent]
    cache = job/'cache'
    cache.mkdir(parents=True)
    (cache/'ocr.json').write_bytes(b'{}')
    w.view_cache.click()
    assert opened == [job.parent,job.parent] and (cache/'ocr.json').read_bytes() == b'{}'
    w.close()


def test_view_cache_shows_path_if_directory_cannot_be_created(tmp_path, qt_app, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from pdf_enhancer.paths import default_job_dir
    root = default_job_dir('a'*64).parent
    root.parent.mkdir(parents=True)
    root.write_bytes(b'keep')
    messages = []
    monkeypatch.setattr(QMessageBox,'information',lambda *args:messages.append(args[-1]))
    w = window(tmp_path)
    w.view_cache.click()
    assert str(root) in messages[0] and root.read_bytes() == b'keep'
    w.close()


def test_cache_size_counts_only_idle_cleanup_targets(tmp_path):
    from pdf_enhancer.paths import cache_size_bytes, cache_stats, default_job_dir
    job = default_job_dir('a'*64)
    assert cache_size_bytes() == 0 and not job.parent.exists()
    locked = default_job_dir('b'*64)
    for folder in (job/'cache'/'key',job/'runs'/'run',job/'deliveries',locked/'cache',job.parent/'other'/'runs'):
        folder.mkdir(parents=True)
        (folder/'record.json').write_bytes(b'12345')
    (locked/'running.lock').touch()
    (job/'cache'/'external').symlink_to(job/'deliveries',target_is_directory=True)
    (job/'runs'/'external.json').symlink_to(job/'deliveries'/'record.json')
    assert cache_size_bytes() == 10
    stats = cache_stats()
    assert (stats.documents, stats.files, stats.size_bytes) == (1,2,10)
    assert stats.total_bytes == 25
    assert not (job/'running.lock.guard').exists()


def test_cache_size_refreshes_after_queue_processing(tmp_path,qt_app):
    w = window(tmp_path)
    until(lambda: w.cache_size.text() == '0 B')
    w.add_sources([document(tmp_path/'native.pdf',('native',))])
    until(lambda: w.start_button.isEnabled())
    w.start_button.click()
    until(lambda: not w.queue.busy and w.cache_size.text()!='0 B')
    assert w.last_result['status']=='ok'
    assert w.cache_size.text().endswith('B')
    w.close()


def test_size_read_error_recovers_after_single_job(tmp_path,qt_app,monkeypatch):
    from pdf_enhancer.paths import default_job_dir
    def denied():
        raise PermissionError('unreadable')
    with monkeypatch.context() as patch:
        patch.setattr('pdf_enhancer.paths._job_dirs',denied)
        w = window(tmp_path)
        until(lambda: w.cache_size.text()=='无法统计')
    assert w.clean_now.isEnabled()
    cache = default_job_dir('a'*64)/'cache'
    cache.mkdir(parents=True)
    (cache/'data').write_bytes(b'x'*320)
    w._completed({'action':'process','status':'cancelled'})
    until(lambda: w.cache_size.text()=='320 B')
    w.close()


def test_cache_size_fits_small_window_with_maximum_days(tmp_path,qt_app,monkeypatch):
    from types import SimpleNamespace
    from PySide6.QtTest import QTest
    monkeypatch.setattr('ui.window.cache_stats',lambda: SimpleNamespace(skipped=0,total_bytes=987_600_000_000))
    w = window(tmp_path)
    w.resize(960,640)
    w.retention_days.setValue(3650)
    w.show()
    until(lambda: w.cache_size.text()=='987.6 GB')
    w.options_panel.ensureWidgetVisible(w.clean_now)
    QTest.qWait(40)
    assert w.options_panel.widget().width() <= w.options_panel.viewport().width()
    assert w.cache_size.width() >= w.cache_size.fontMetrics().horizontalAdvance(w.cache_size.text())
    assert w.retention_days.geometry().right() < w.cache_size.x()
    assert abs(w.cache_size.geometry().center().y()-w.retention_days.geometry().center().y()) <= 1
    assert w.clean_now.geometry().right() < w.view_cache.x()
    assert w.clean_now.geometry().center().y() == w.view_cache.geometry().center().y()
    for button in (w.clean_now, w.view_cache):
        assert button.width() >= button.minimumSizeHint().width()
        assert w.options_panel.viewport().rect().contains(button.mapTo(w.options_panel.viewport(),button.rect().bottomRight()))
    w.close()


def test_cache_controls_are_visible_at_default_size(tmp_path, qt_app):
    from PySide6.QtTest import QTest
    w = window(tmp_path)
    w.show()
    QTest.qWait(40)
    viewport = w.options_panel.viewport()
    for control in (w.clean_now,w.view_cache,w.retention_days):
        assert viewport.rect().contains(control.mapTo(viewport,control.rect().bottomRight()))
    assert w.clean_now.geometry().right() < w.view_cache.x()
    assert w.clean_now.geometry().center().y() == w.view_cache.geometry().center().y()
    assert w.retention_days.height() == w.settings.dpi.height()
    w.retention_days.setValue(w.retention_days.maximum())
    editor = w.retention_days.lineEdit()
    assert editor.height() >= editor.fontMetrics().height()
    assert editor.width() >= editor.fontMetrics().horizontalAdvance('3650 天')
    w.close()


def test_immediate_cleanup_ignores_age_and_reports_io_failures(tmp_path, monkeypatch):
    from pdf_enhancer import paths
    work = paths.default_job_dir('f'*64)
    (work/'cache').mkdir(parents=True)
    future = time.time()+60
    os.utime(work, (future,future))
    def fail(path):
        raise PermissionError('busy')
    monkeypatch.setattr(paths.shutil,'rmtree',fail)
    count, warnings = paths.clean_jobs(0)
    assert count == 0 and 'busy' in str(warnings)
    assert not (work/'running.lock').exists()


@pytest.mark.parametrize('busy', ['deliveries', 'running.lock.guard', 'job'])
def test_busy_empty_paths_do_not_report_cache_failure(tmp_path, monkeypatch, busy):
    from pdf_enhancer import paths
    job = paths.default_job_dir('a'*64)
    records = job/'deliveries'
    records.mkdir(parents=True)
    record = records/('b'*64+'.json')
    record.write_text('{}')
    target = job if busy == 'job' else job/busy
    method = 'unlink' if busy == 'running.lock.guard' else 'rmdir'
    original = getattr(Path, method)

    def deny(path, *args, **kwargs):
        if path == target:
            raise PermissionError('busy')
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, method, deny)
    assert paths.clean_jobs(0) == (1, [])
    assert not record.exists() and target.exists()


def test_manual_cleanup_handles_finder_and_old_guards_from_dialog(tmp_path, qt_app):
    from pdf_enhancer import paths
    root = paths.default_jobs_root()
    for c in 'ab':
        job = paths.default_job_dir(c*64)
        job.mkdir(parents=True)
        (job/'running.lock.guard').touch()
        (job/'.DS_Store').write_bytes(b'x'*6148)
    (root/'.DS_Store').write_bytes(b'x'*10244)
    (root.parent/'.DS_Store').write_bytes(b'x'*6148)
    assert paths.cache_stats().total_bytes == 0
    assert paths.clean_jobs(30) == (0, [])
    assert (root/'.DS_Store').exists()
    w = window(tmp_path)
    w.clean_now.click()
    until(lambda: '正在统计' not in w.cleanup_dialog.summary.text())
    assert w.cleanup_dialog.confirm.isVisible()
    assert (job/'running.lock.guard').exists()
    w.cleanup_dialog.confirm.click()
    until(lambda: not w._cleaning and w.cache_size.text()=='0 B')
    assert not list(root.parent.iterdir())
    w.cleanup_dialog.dismiss.click()
    w.close()


@pytest.mark.parametrize('kind', ['empty', 'finder', 'guard', 'deliveries', 'cache'])
def test_manual_cleanup_empties_cache_root(tmp_path, kind):
    from pdf_enhancer import paths
    job = paths.default_job_dir('a'*64)
    job.mkdir(parents=True)
    if kind == 'finder':
        (job/'.DS_Store').touch()
    if kind == 'guard':
        (job/'running.lock.guard').touch()
    if kind in ('deliveries','cache'):
        (job/'deliveries').mkdir()
        (job/'deliveries'/'.DS_Store').touch()
    if kind == 'cache':
        (job/'cache').mkdir()
        (job/'.DS_Store').touch()
    preview = paths.cache_stats()
    assert preview.documents == 1
    assert paths.clean_jobs(0, preview=preview) == (1, [])
    assert not list(job.parent.parent.iterdir())


def test_only_finder_metadata_or_empty_jobs_can_be_cleared(tmp_path, qt_app):
    from pdf_enhancer import paths
    root = paths.default_jobs_root()
    root.mkdir(parents=True)
    w = window(tmp_path)
    for folder in (None, root, root.parent):
        if folder:
            folder.mkdir(exist_ok=True)
            (folder/'.DS_Store').write_bytes(b'finder')
        w.clean_now.click()
        until(lambda: '正在统计' not in w.cleanup_dialog.summary.text())
        assert w.cleanup_dialog.confirm.isVisible()
        w.cleanup_dialog.confirm.click()
        until(lambda: not w._cleaning)
        assert not list(root.parent.iterdir())
        w.cleanup_dialog.dismiss.click()
    w.close()


@pytest.mark.parametrize('level', ['jobs','parent'])
def test_cleanup_never_follows_linked_cache_roots(tmp_path, level):
    from pdf_enhancer import paths
    root = paths.default_jobs_root()
    link = root if level == 'jobs' else root.parent
    link.parent.mkdir(parents=True)
    other = tmp_path/'other'
    other.mkdir()
    (other/'.DS_Store').touch()
    link.symlink_to(other, target_is_directory=True)
    assert not paths.cache_stats().remnants
    assert paths.clean_jobs(0) == (0, [])
    assert link.is_symlink() and (other/'.DS_Store').is_file()


def test_cleanup_leaves_unsafe_or_changed_remnants_alone(tmp_path):
    from pdf_enhancer import paths
    busy, other, linked, changed, nonempty = [paths.default_job_dir(c*64) for c in 'abcde']
    for job in (busy, other, linked, changed, nonempty):
        job.mkdir(parents=True)
        (job/'running.lock.guard').touch()
    (busy/'running.lock').touch()
    (other/'note.txt').write_bytes(b'note')
    target = tmp_path/'target'
    target.write_bytes(b'keep')
    (linked/'.DS_Store').symlink_to(target)
    (linked.parent/'.DS_Store').symlink_to(target)
    (nonempty/'running.lock.guard').write_bytes(b'keep')
    preview = paths.cache_stats()
    assert preview.documents == 1
    (changed/'runs').mkdir()
    assert paths.clean_jobs(0, preview=preview) == (0, [])
    assert (changed/'runs').is_dir() and (busy/'running.lock').exists()
    assert (other/'note.txt').read_bytes() == b'note'
    assert (linked/'.DS_Store').is_symlink() and (linked.parent/'.DS_Store').is_symlink()
    assert (nonempty/'running.lock.guard').read_bytes() == target.read_bytes() == b'keep'


@pytest.mark.skipif(sys.platform != 'darwin', reason='macOS cache and settings are separate')
def test_mac_cleanup_preserves_retention_outside_caches(tmp_path):
    from pdf_enhancer import paths
    root = paths.default_jobs_root()
    root.mkdir(parents=True)
    (root.parent/'retention.json').write_text('7')
    assert paths.retention_days() == 7
    assert paths.clean_jobs(0) == (0, [])
    assert not list(root.parent.iterdir()) and paths.retention_days() == 7
    paths.save_retention_days(11)
    assert not list(root.parent.iterdir()) and paths.retention_days() == 11


def test_manual_cleanup_does_not_interrupt_delivery_verification(tmp_path, engine, monkeypatch):
    from pdf_enhancer import desktop_worker, paths
    from ui.jobs import create_request, reconcile_output
    source = document(tmp_path/'scan.pdf')
    request, _ = create_request(tmp_path/'session', 'process', source, engine.Options(dpi=72),
                                expected_input_sha256=engine.sha(source), output_dir=str(tmp_path/'out'))
    attempts = []

    def verify(data):
        attempts.append(paths.clean_jobs(0))
        return reconcile_output(data)

    monkeypatch.setattr(desktop_worker, 'reconcile_output', verify)
    assert desktop_worker.execute(request, io.StringIO()) == 0
    assert attempts == [(0, [])]
    assert paths.clean_jobs(0) == (1, [])


def test_auto_expiry_retains_guard_and_delivery_record(tmp_path):
    from pdf_enhancer import paths
    job = paths.default_job_dir('a'*64)
    (job/'cache').mkdir(parents=True)
    (job/'deliveries').mkdir()
    record = job/'deliveries'/('b'*64+'.json')
    record.write_bytes(b'{}')
    past = time.time()-40*86400
    os.utime(job, (past, past))
    assert paths.clean_jobs(30) == (1, [])
    assert not (job/'cache').exists()
    assert (job/'running.lock.guard').exists() and record.is_file()
