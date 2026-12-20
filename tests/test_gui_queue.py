"""Serial batches keep each input, settings snapshot and result independent."""
from pathlib import Path
import pytest
pytest.importorskip('PySide6', reason='Install requirements.txt for desktop tests')
from PySide6.QtCore import QMimeData, QUrl, Qt, QPointF
from PySide6.QtGui import QDropEvent, QDragEnterEvent
from test_gui_controller import qt_app, until
from test_mvp_pipeline import document


def queue(tmp_path):
    from ui.queue import QueueController
    from ui.controller import JobController
    return QueueController(JobController(session_root=tmp_path/'sessions'))


def test_queue_continues_after_rejection_and_delivers_each_input_with_snapshot(tmp_path, qt_app):
    from pdf_enhancer.pipeline import Options
    q = queue(tmp_path)
    a = document(tmp_path/'a.pdf', ('native',))
    blocked = document(tmp_path/'blocked.pdf', ('mixed',))
    b = document(tmp_path/'b.pdf', ('native', 'native'))
    originals = [p.read_bytes() for p in [a, blocked, b]]
    q.add([a, blocked, b]); q.start(Options(dpi=72, preset='compact'), tmp_path/'out')
    until(lambda: not q.busy)
    assert [i.status for i in q.items] == ['ok', 'rejected', 'ok']
    assert [i.result['request']['source'] for i in q.items] == [str(p) for p in [a, blocked, b]]
    for i in [q.items[0], q.items[2]]:
        report = i.result['report']
        assert report['options']['dpi'] == 72 and report['options']['preset'] == 'compact'
        assert Path(report['output_pdf']).is_file() and Path(report['output_txt']).is_file()
    assert q.items[0].result['report']['output_pdf'] != q.items[2].result['report']['output_pdf']
    assert [p.read_bytes() for p in [a, blocked, b]] == originals


def test_pause_blocks_current_and_advancement_and_cancel_settles_all(tmp_path, qt_app):
    from pdf_enhancer.pipeline import Options
    q = queue(tmp_path)
    q.add([document(tmp_path/'a.pdf', ('native',)), document(tmp_path/'b.pdf', ('native',))])
    q.start(Options(dpi=72), tmp_path/'out'); q.pause()
    until(lambda: q.controller.control_state == 'paused')
    assert q.busy and q.items[1].status == 'pending'
    assert q.cancel() and not q.resume()
    until(lambda: not q.busy)
    assert [i.status for i in q.items] == ['cancelled', 'cancelled']
    assert not list((tmp_path/'out').rglob('*.pdf'))


def test_retry_replaces_cancelled_card_and_runs_single_file(tmp_path, qt_app):
    from test_gui_window import window
    w = window(tmp_path)
    w.add_sources([document(tmp_path/'a.pdf', ('native',)), document(tmp_path/'b.pdf', ('native',))])
    until(w.start_button.isEnabled)
    w.start_button.click(); w.cancel_button.click()
    until(lambda: not w.queue.busy)
    first, second = w.queue.items
    assert first.status == second.status == 'cancelled'
    w.queue_list.itemWidget(w.queue_list.item(0)).retry.click()
    until(w.start_button.isEnabled)
    assert w.queue_list.count() == 2 and w.queue.items[1] is second
    retry = w.queue.items[0]
    assert retry.source == first.source and retry.status == 'pending' and retry.result is None
    assert w.queue.retry(first) is None
    w.start_button.click()
    until(lambda: not w.queue.busy)
    assert [i.status for i in w.queue.items] == ['ok', 'cancelled']
    assert Path(retry.result['report']['output_pdf']).parent.parent == Path(w.output_path.text())
    w.close()


def test_queue_deduplicates_paths_allows_same_names_and_only_removes_pending(tmp_path, qt_app):
    q = queue(tmp_path); (tmp_path/'sub').mkdir()
    a = document(tmp_path/'same.pdf', ('native',)); b = document(tmp_path/'sub'/'same.pdf', ('native',))
    assert q.add([a, a, b]) == 2
    assert q.remove(0) and [i.source for i in q.items] == [b]
    assert q.add([a]) == 1
    from pdf_enhancer.pipeline import Options
    q.start(Options(dpi=72), tmp_path/'out')
    assert not q.remove(0)
    until(lambda: not q.busy)
    assert [i.status for i in q.items] == ['ok', 'ok']
    batch, = (tmp_path/'out').iterdir()
    outputs = list(batch.glob('*/*.pdf'))
    assert len(outputs) == 2 and outputs[0].parent != outputs[1].parent
    assert not q.remove(0)


def test_cancel_during_committed_publication_preserves_that_delivery_only(tmp_path, qt_app):
    from pdf_enhancer.pipeline import Options
    q = queue(tmp_path)
    q.add([document(tmp_path/'a.pdf', ('native',)), document(tmp_path/'b.pdf', ('native',))])
    def event(row):
        if row.get('state') == 'publish_ready': q.cancel()
    q.controller.event.connect(event)
    q.start(Options(dpi=72), tmp_path/'out')
    until(lambda: not q.busy)
    assert [i.status for i in q.items] == ['ok', 'cancelled']
    assert Path(q.items[0].result['report']['output_txt']).is_file()
    assert len(list((tmp_path/'out').glob('*/*/*.pdf'))) == 1


def test_window_queue_controls_and_history_never_reuse_another_files_result(tmp_path, qt_app):
    from test_gui_window import window
    w = window(tmp_path); w.show()
    w.add_sources([document(tmp_path/'a.pdf', ('native',)), document(tmp_path/'b.pdf', ('native','native'))])
    until(lambda:w.queue_start.isEnabled())
    assert w.queue_start.isEnabled()
    until(lambda:w.queue_start.isEnabled())
    w.queue_start.click(); w.pause_button.click()
    until(lambda: w.controller.control_state == 'paused')
    assert not w.settings.isEnabled() and not w.open_folder.isEnabled()
    assert w.pause_button.text() == '继续'
    w.pause_button.click()
    until(lambda: not w.queue.busy)
    w.queue_list.setCurrentRow(0)
    assert w.open_folder.isEnabled() and Path(w.last_result['request']['source']) == tmp_path/'a.pdf'
    first = w.last_result['report']['output_pdf']
    w.queue_list.setCurrentRow(1)
    assert w.open_folder.isEnabled() and Path(w.last_result['request']['source']) == tmp_path/'b.pdf'
    assert w.last_result['report']['output_pdf'] != first
    w.close()


def test_window_accepts_only_local_pdf_drops_and_disallows_drop_during_batch(tmp_path, qt_app):
    from test_gui_window import window
    w = window(tmp_path)
    source = document(tmp_path/'drop.pdf', ('native',)); text = tmp_path/'ignore.txt'; text.touch()
    mime = QMimeData(); mime.setUrls([QUrl.fromLocalFile(str(source)), QUrl.fromLocalFile(str(text))])
    drag = QDragEnterEvent(w.rect().center(), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    w.dragEnterEvent(drag)
    assert drag.isAccepted()
    drop = QDropEvent(QPointF(30,30), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    w.dropEvent(drop)
    assert len(w.queue.items) == 1 and w.queue.items[0].source == source
    until(lambda:w.queue_start.isEnabled())
    w.queue_start.click()
    other = QDragEnterEvent(w.rect().center(), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    w.dragEnterEvent(other)
    assert not other.isAccepted()
    w.cancel_button.click(); until(lambda: not w.queue.busy); w.close()


def test_deferred_close_resumes_paused_batch_instead_of_waiting_forever(tmp_path, qt_app):
    from test_gui_window import window
    w = window(tmp_path); w.show()
    w.add_sources([document(tmp_path/'a.pdf', ('native',))]); until(lambda:w.queue_start.isEnabled()); w.queue_start.click(); w.pause_button.click()
    until(lambda: w.controller.control_state == 'paused')
    w.defer_close()
    until(lambda: not w.isVisible())
    assert not w.queue.busy and not w.controller.busy and w.queue.items[0].status == 'ok'


def test_changed_input_failure_does_not_reuse_fingerprint_or_block_next_item(tmp_path, qt_app):
    from pdf_enhancer.pipeline import Options
    q = queue(tmp_path)
    a = document(tmp_path/'changed.pdf', ('native',)); b = document(tmp_path/'good.pdf', ('native',))
    q.add([a, b])
    def change_after_inspection(result):
        if result['action'] == 'inspect' and result['request']['source'] == str(a):
            a.write_bytes(a.read_bytes()+b'\n')
    q.controller.completed.connect(change_after_inspection)
    q.start(Options(dpi=72), tmp_path/'out')
    until(lambda: not q.busy)
    assert [item.status for item in q.items] == ['failed', 'ok']
    assert 'changed' in q.items[0].result['error'].lower()
    assert Path(q.items[1].result['report']['output_txt']).is_file()


def test_cancel_and_close_waits_until_paused_worker_is_reaped(tmp_path, qt_app):
    from test_gui_window import window
    w = window(tmp_path); w.show()
    w.add_sources([document(tmp_path/'a.pdf', ('native',)), document(tmp_path/'b.pdf', ('native',))])
    until(lambda:w.queue_start.isEnabled())
    w.queue_start.click(); w.pause_button.click()
    until(lambda: w.controller.control_state == 'paused')
    w.cancel_and_close()
    assert w.isVisible()
    until(lambda: not w.isVisible())
    assert not w.queue.busy and w.controller._proc is None
    assert [item.status for item in w.queue.items] == ['cancelled', 'cancelled']


def test_choose_pdf_directly_enters_queue_without_second_add(tmp_path, qt_app, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    from test_gui_window import window
    source = document(tmp_path/'selected.pdf', ('native',))
    monkeypatch.setattr(QFileDialog, 'getOpenFileNames', lambda *args: ([str(source)], 'PDF'))
    w = window(tmp_path)
    w.choose_source.click()
    until(lambda:w.queue_start.isEnabled())
    assert [item.source for item in w.queue.items] == [source]
    assert w.queue_start.isEnabled() and not w.controller.busy
    assert str(source) in w.source_path.text()
    assert w.start_button is w.queue_start  # One shared start action in the new layout.
    w.close()


def test_new_batch_clears_successful_rows_but_keeps_rejections_and_files(tmp_path, qt_app):
    from pdf_enhancer.pipeline import Options
    q = queue(tmp_path)
    a = document(tmp_path/'a.pdf', ('native',)); blocked = document(tmp_path/'blocked.pdf', ('mixed',))
    q.add([a, blocked]); q.start(Options(dpi=72), tmp_path/'out')
    until(lambda: not q.busy)
    previous_pdf = Path(q.items[0].result['report']['output_pdf'])
    new = document(tmp_path/'new.pdf', ('native',))
    assert q.add([new]) == 1
    assert [(i.source.name, i.status) for i in q.items] == [('blocked.pdf', 'rejected'), ('new.pdf', 'pending')]
    assert previous_pdf.is_file() and previous_pdf.with_suffix('.txt').is_file()


def test_invalid_new_selection_keeps_history_and_successful_input_can_be_requeued(tmp_path, qt_app):
    from pdf_enhancer.pipeline import Options
    q = queue(tmp_path); source = document(tmp_path/'a.pdf', ('native',))
    q.add([source]); q.start(Options(dpi=72), tmp_path/'out'); until(lambda:not q.busy)
    prior = q.items[0]
    assert q.add([]) == q.add([tmp_path/'missing.pdf']) == q.add([tmp_path/'not-a-pdf.txt']) == 0
    assert q.items == [prior] and prior.status == 'ok'
    assert q.add([source]) == 1
    assert len(q.items) == 1 and q.items[0].status == 'pending' and q.items[0] is not prior


def test_new_batch_clears_previous_completion_progress_and_result(tmp_path,qt_app):
    from test_gui_window import window
    w=window(tmp_path)
    w.add_sources([document(tmp_path/'done.pdf',('native',))]);until(lambda:w.queue_start.isEnabled());w.queue_start.click()
    until(lambda:not w.queue.busy)
    assert w.open_folder.isEnabled()
    w.add_sources([document(tmp_path/'next.pdf',('native',))])
    assert w.queue_list.count()==1 and not w.open_folder.isEnabled() and w.last_result is None
    assert w.progress.value()==0 and '已完成' not in w.progress_label.text()
    assert '等待' in w.status.text()
    w.close()
