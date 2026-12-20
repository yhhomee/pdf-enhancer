"""New desktop controls must drive real per-file requests and safe outputs."""
from pathlib import Path
from test_gui_controller import qt_app, until
from test_gui_window import window
from test_mvp_pipeline import document


def test_two_modes_and_txt_can_be_unchecked_with_pdf(tmp_path,qt_app):
    w=window(tmp_path)
    assert w.settings.mode.count()==2
    assert w.settings.options().naming=='desktop'
    w.settings.mode.setCurrentIndex(1)
    assert w.settings.options().enhance=='ai' and w.settings.options().ocr_source=='original'
    assert w.formats['txt'].isChecked() and w.formats['txt'].isEnabled()
    w.formats['txt'].setChecked(False);w.formats['text'].setChecked(True)
    assert not w.formats['txt'].isChecked() and w.formats['txt'].isEnabled()
    assert w.settings.options().export_formats==('layered','text')
    w.formats['layered'].setChecked(False);w.formats['layered'].setChecked(True)
    assert not w.formats['txt'].isChecked()
    w.close()


def test_file_parameters_invalidate_only_their_preview_and_clear_preserves_inputs(tmp_path,qt_app):
    w=window(tmp_path)
    a=document(tmp_path/'a.pdf',('native','native'));b=document(tmp_path/'b.pdf',('native','native'))
    w.add_sources([a,b])
    until(lambda:all(i.inspection is not None for i in w.queue.items))
    before=w.queue.items[1].inspection
    card=w.queue_list.itemWidget(w.queue_list.item(0))
    card.settings_button.click();w.file_settings.pages.setText('1');w.file_settings.pages.setText('2')
    w.file_settings.save_button.click()
    until(lambda:w.queue.items[0].inspection is not None)
    assert w.queue.items[0].inspection['options']['pages']=='2'
    assert w.queue.items[1].inspection is before
    assert w.start_button.isEnabled()
    card.settings_button.click();w.file_settings.pages.setText('9');w.file_settings.save_button.click()
    assert not w.file_settings.error.isHidden()
    assert w.queue.items[0].inspection['status']=='ok'
    assert not w.start_button.isEnabled()
    w.file_settings.cancel_button.click()
    w.clear_files.click()
    assert not w.queue.items and w.queue_list.count()==0
    assert a.is_file() and b.is_file()
    w.close()


def test_jsonl_only_window_delivery_has_no_pdf_assumption(tmp_path,qt_app):
    w=window(tmp_path);w.show()
    w.formats['layered'].setChecked(False);w.formats['txt'].setChecked(False);w.formats['jsonl'].setChecked(True)
    w.add_sources([document(tmp_path/'source.pdf',('native','native'))])
    until(lambda:w.start_button.isEnabled())
    card=w.queue_list.itemWidget(w.queue_list.item(0));card.settings_button.click()
    w.file_settings.pages.setText('2');w.file_settings.save_button.click()
    until(lambda:w.start_button.isEnabled())
    w.start_button.click()
    assert not card.settings_button.isEnabled() and not w.clear_files.isEnabled()
    until(lambda:not w.queue.busy)
    assert w.last_result['status']=='ok',w.last_result
    report=w.last_result['report']
    assert report['selected_pages']==[2]
    assert Path(report['output_jsonl']).is_file()
    assert w.open_folder.isEnabled()
    w.close()


def test_clear_after_success_resets_view_without_deleting_delivery(tmp_path,qt_app):
    w=window(tmp_path)
    w.add_sources([document(tmp_path/'source.pdf',('native',))])
    until(lambda:w.start_button.isEnabled());w.start_button.click();until(lambda:not w.queue.busy)
    delivered=Path(w.last_result['report']['output_pdf']);assert delivered.is_file()
    w.clear_files.click()
    assert not w.queue.items and w.last_result is None
    assert w.progress.value()==0 and w.progress_label.text()=='尚未开始'
    assert delivered.is_file()
    w.close()


def test_result_actions_only_open_the_output_folder(tmp_path,qt_app,monkeypatch):
    from PySide6.QtWidgets import QPushButton
    from PySide6.QtGui import QDesktopServices
    w=window(tmp_path);opened=[]
    monkeypatch.setattr(QDesktopServices,'openUrl',lambda url:opened.append(Path(url.toLocalFile())) or True)
    assert [b.text() for b in w.result_actions.findChildren(QPushButton)]==['文件夹']
    assert not w.open_folder.isEnabled()
    w.add_sources([document(tmp_path/'source.pdf',('native',))])
    until(lambda:w.start_button.isEnabled());w.start_button.click();until(lambda:not w.queue.busy)
    w.open_folder.click()
    assert opened==[Path(w.last_result['report']['output_pdf']).parent]
    assert not (opened[0]/'report.json').exists()
    w.close()
