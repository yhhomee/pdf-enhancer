import pytest
pytest.importorskip('PySide6', reason='Install requirements.txt for desktop tests')
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel

from test_gui_controller import qt_app
from test_gui_window import window
from ui.queue import QueueItem


def copy(qt_app, label, expected, *, select=True):
    flags = label.textInteractionFlags()
    assert flags & Qt.TextInteractionFlag.TextSelectableByMouse
    assert flags & Qt.TextInteractionFlag.TextSelectableByKeyboard
    qt_app.clipboard().clear()
    label.setFocus()
    if select:
        QTest.keySequence(label, QKeySequence(QKeySequence.StandardKey.SelectAll))
    QTest.keySequence(label, QKeySequence(QKeySequence.StandardKey.Copy))
    assert qt_app.clipboard().text() == expected


def test_result_status_error_mouse_selection_and_complete_elided_path(tmp_path, qt_app):
    w = window(tmp_path)
    w.show()
    folder = tmp_path/('output-folder-'*12)/('nested-folder-'*12)
    folder.mkdir(parents=True)
    artifact = folder/'result.pdf'
    artifact.write_text('fixture')
    w._present_result({'status': 'ok', 'report': {'warnings': [], 'pages': [],
        'artifacts': [{'path': str(artifact)}], 'elapsed_seconds': 1, 'selected_page_count': 1}})
    QTest.qWait(25)
    assert '…' in w.result_path.text()
    copy(qt_app, w.result_path, str(folder), select=False)
    for label in (w.status, w.progress_label, w.result_label):
        copy(qt_app, label, label.text())
    error = 'output verification failed <diagnostic.pdf>'
    w._present_result({'status': 'failed', 'error': error, 'diagnostic_directory': str(folder)})
    QTest.qWait(25)
    copy(qt_app, w.result_label, 'PDF 文字层或页面校验未通过，请核对显示的页码和原因。\n技术细节：'+error+'\n诊断记录：'+str(folder))
    w.close()


def test_card_labels_copy_and_click_selects_their_queue_result(tmp_path, qt_app):
    w = window(tmp_path)
    filename = '超长文件名'*20+'.pdf'
    w.queue.items = [
        QueueItem(tmp_path/'first.pdf', status='failed',
                  result={'status': 'failed', 'error': 'First failed'}),
        QueueItem(tmp_path/filename, status='failed',
                  result={'status': 'failed', 'error': 'Second failed'}),
    ]
    w.queue.changed.emit()
    w.show()
    QTest.qWait(25)
    card = w.queue_list.itemWidget(w.queue_list.item(1))
    for widget in (card.title, card.status, card.summary, card.error, card):
        w.queue_list.setCurrentRow(0)
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton, pos=QPoint(4, 4))
        assert w.queue_list.currentRow() == 1
        assert 'Second failed' in w.result_label.text()
    assert '…' in card.title.text()
    copy(qt_app, card.title, filename, select=False)
    label = card.error
    start = QPoint(1, label.height()//2)
    end = QPoint(label.fontMetrics().horizontalAdvance(label.text())+4, start.y())
    QTest.mousePress(label, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(label, end)
    QTest.mouseRelease(label, Qt.MouseButton.LeftButton, pos=end)
    assert label.selectedText() == '处理未完成，请根据显示的原因调整后重试。'
    copy(qt_app, label, label.text(), select=False)
    w.close()


def test_file_settings_copy_filename_error_and_explanations(tmp_path, qt_app):
    w = window(tmp_path)
    item = QueueItem(tmp_path/('可复制的文件名'*18+'.pdf'))
    w.queue.items = [item]
    w.queue.changed.emit()
    w.show()
    w._open_file_settings(item)
    editor = w.file_settings
    editor.pages.setText('3-1')
    editor.save_button.click()
    QTest.qWait(25)
    copy(qt_app, editor.filename, item.source.name)
    copy(qt_app, editor.error, editor.error.text())
    w._show_main()
    assert all(label.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse
               for label in w.main_page.findChildren(QLabel) if label.text())
    assert all(label.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse
               for label in editor.findChildren(QLabel) if label.text())
    item.status = 'ok'
    w._open_file_settings(item)
    note = next(label for label in editor.findChildren(QLabel) if label.text().startswith('留空'))
    assert note.isEnabled()
    copy(qt_app, note, note.text())
    assert not editor.pages.isEnabled()
    w.close()
