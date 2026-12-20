"""The approved compact layout must preserve real per-file transactions."""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit
from test_gui_controller import qt_app, until
from test_gui_window import window
from test_mvp_pipeline import document
from ui.queue import QueueItem


def rows(w, count=2):
    w.queue.items=[QueueItem(Path('/tmp')/f'file-{n}.pdf',inspection={
        'status':'ok','admission':{'allowed':True},'inspection':{'page_count':3}}) for n in range(count)]
    w.queue.changed.emit();w.show();QTest.qWait(20)
    return [w.queue_list.itemWidget(w.queue_list.item(n)) for n in range(count)]


def test_two_columns_output_on_right_and_single_line_elision(tmp_path,qt_app):
    w=window(tmp_path);cards=rows(w)
    w.queue.items[0].source=Path('/tmp')/('非常长的扫描文件名'*20+'.pdf');cards[0].refresh(False)
    QTest.qWait(20);card=cards[0]
    assert w.files_panel.geometry().right()<w.options_panel.geometry().left()
    assert w.options_panel.isAncestorOf(w.output_path)
    assert all(w.options_panel.isAncestorOf(box) for box in w.formats.values())
    for obj in [w.status,w.progress,w.pause_button,w.cancel_button,w.result_messages,w.open_folder]:
        assert w.files_panel.isAncestorOf(obj), 'Processing status and actions belong entirely in the left column'
    assert not card.findChildren(QLineEdit)
    centers=[obj.mapTo(w,obj.rect().center()).y() for obj in [card.title,card.status,card.summary,card.settings_button,card.remove]]
    assert max(centers)-min(centers)<=3
    assert '…' in card.title.text() and card.title.toolTip().endswith('.pdf')
    assert card.remove.isVisible() and card.settings_button.isVisible()
    w.close()


def test_cancel_unchanged_and_save_only_commit_current_task(tmp_path,qt_app,monkeypatch):
    w=window(tmp_path);cards=rows(w);calls=[]
    monkeypatch.setattr(w,'_schedule_preview',calls.append)
    cards[0].settings_button.click();assert w.page_stack.currentWidget() is w.file_settings
    w.file_settings.pages.setText('2');w.file_settings.cancel_button.click()
    assert w.page_stack.currentWidget() is w.main_page and not w.queue.items[0].settings and not calls
    cards[0].settings_button.click();w.file_settings.save_button.click();assert not calls
    cards[1].settings_button.click();w.file_settings.pages.setText('3');w.file_settings.save_button.click()
    assert calls==[w.queue.items[1]] and w.queue.items[1].settings['pages']=='3'
    assert not w.queue.items[0].settings and w.page_stack.currentWidget() is w.main_page
    w.close()


def test_async_refresh_does_not_overwrite_draft_and_escape_discards(tmp_path,qt_app):
    w=window(tmp_path);cards=rows(w)
    cards[0].settings_button.click();w.file_settings.pages.setText('2')
    w.queue.changed.emit()
    assert w.file_settings.pages.text()=='2' and not w.start_button.isEnabled()
    QTest.keyClick(w.file_settings.pages,Qt.Key.Key_Escape)
    assert w.page_stack.currentWidget() is w.main_page and not w.queue.items[0].settings
    w.close()


def test_many_rows_scroll_without_hiding_footer_and_restore_scroll(tmp_path,qt_app):
    w=window(tmp_path);cards=rows(w,30);w.resize(960,640);QTest.qWait(30)
    scroll=w.queue_list.verticalScrollBar();assert scroll.maximum()>0
    for obj in [cards[0].settings_button,cards[0].remove]:
        assert obj.mapTo(w.queue_list.viewport(),obj.rect().topRight()).x()<w.queue_list.viewport().width()
    assert w.options_panel.widget().width()<=w.options_panel.viewport().width()
    scroll.setValue(scroll.maximum());position=scroll.value()
    cards[-1].settings_button.click();w.file_settings.back_button.click();QTest.qWait(20)
    assert scroll.value()==position
    assert w.start_button.visibleRegion().boundingRect()==w.start_button.rect()
    assert w.start_button.height()>=w.start_button.minimumSizeHint().height()
    QTest.qWait(20)
    assert w.options_panel.widget().width()<=w.options_panel.viewport().width()
    assert w.start_button.visibleRegion().boundingRect()==w.start_button.rect()
    w.close()


def test_history_read_only_and_running_cannot_open_editor(tmp_path,qt_app):
    w=window(tmp_path);cards=rows(w)
    w.queue.items[0].status='failed';w.queue.changed.emit();cards[0].settings_button.click()
    assert not w.file_settings.pages.isEnabled() and not w.file_settings.save_button.isVisible()
    w.file_settings.back_button.click();w.queue.busy=True;w.queue.changed.emit()
    assert not cards[1].settings_button.isEnabled()
    w._open_file_settings(w.queue.items[1]);assert w.page_stack.currentWidget() is w.main_page
    w.queue.busy=False;w.close()


def test_long_error_row_resizes_with_viewport_without_clipping_actions(tmp_path,qt_app):
    w=window(tmp_path);cards=rows(w,1)
    w.queue.items[0].inspection={'status':'failed','error':'错误原因需要完整显示。'*50}
    w.queue.changed.emit();QTest.qWait(20);w.resize(960,780);QTest.qWait(30)
    card=cards[0]
    assert card.remove.mapTo(w.queue_list.viewport(),card.remove.rect().topRight()).x()<w.queue_list.viewport().width()
    assert card.error.height()>=card.error.heightForWidth(card.error.width())
    w.close()


def test_queue_preview_explains_pdf_permissions_without_requiring_start(tmp_path, qt_app):
    import pymupdf
    source = tmp_path/'restricted.pdf'
    with pymupdf.open() as doc:
        doc.new_page()
        doc.save(source, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw='owner',
                 permissions=pymupdf.PDF_PERM_PRINT)
    w = window(tmp_path)
    w.show()
    assert w.add_sources([source])
    until(lambda: w.queue.items[0].inspection is not None)
    assert not w.start_button.isEnabled()
    row = w.queue_list.itemWidget(w.queue_list.item(0))
    assert row.error.isVisible()
    assert '该 PDF 禁止复制或修改' in row.error.text()
    w.close()


def test_many_result_warnings_are_scrollable_with_controls_visible(tmp_path,qt_app):
    w=window(tmp_path);w.show();w.resize(960,640)
    artifact=tmp_path/'result.pdf';artifact.write_bytes(b'pdf')
    warnings=[f'第 {n} 页处理提示，需要核对原图及文字内容。' for n in range(1,31)]
    w._present_result({'status':'ok','report':{'warnings':warnings,'pages':[],
        'artifacts':[{'path':str(artifact)}],'elapsed_seconds':1,'selected_page_count':30}})
    QTest.qWait(30)
    assert hasattr(w,'result_messages'), 'Long result messages need an independent scroll area'
    bar=w.result_messages.verticalScrollBar();assert bar.maximum()>0
    assert w.result_label.height()>=w.result_label.heightForWidth(w.result_label.width())
    bar.setValue(bar.maximum())
    last=w.result_label.mapTo(w.result_messages.viewport(),w.result_label.rect().bottomLeft()).y()
    assert 0<=last<w.result_messages.viewport().height()
    assert w.open_folder.visibleRegion().boundingRect()==w.open_folder.rect()
    assert w.start_button.visibleRegion().boundingRect()==w.start_button.rect()
    w.close()


def test_equal_retry_tasks_select_by_identity(tmp_path,qt_app):
    w=window(tmp_path);rows(w)
    w.queue.items=[QueueItem(Path('/tmp/same.pdf')),QueueItem(Path('/tmp/same.pdf'))]
    w.queue.changed.emit();second=w.queue.items[1]
    w._open_file_settings(second)
    assert w.file_settings.item is second and w.queue_list.currentRow()==1
    w.file_settings.back_button.click()
    w.queue_list.itemWidget(w.queue_list.item(1)).remove.click()
    assert len(w.queue.items)==1 and w.queue.items[0] is not second
    w.close()


def test_upload_area_contains_files_and_restores_empty_prompt(tmp_path,qt_app):
    w=window(tmp_path);w.show();QTest.qWait(20)
    assert hasattr(w,'file_drop_area'), 'Upload and uploaded files need a shared enclosure'
    assert w.file_drop_area.isAncestorOf(w.drop_zone) and w.file_drop_area.isAncestorOf(w.queue_list)
    assert not w.queue_list.isVisible()
    cards=rows(w)
    assert w.queue_list.isVisible() and w.drop_zone.height()<=48
    assert w.file_drop_area.isAncestorOf(cards[0])
    w.clear_files.click();QTest.qWait(20)
    assert not w.queue_list.isVisible() and '点击选择' in w.drop_zone.text()
    assert w.drop_zone.height()>100
    w.close()


def test_idle_processing_area_is_hidden_and_has_no_placeholder_message(tmp_path,qt_app):
    w=window(tmp_path);rows(w)
    assert w.result_label.text()=='' and not w.result_messages.isVisible()
    assert not w.run_group.isVisible()
    w._clear_result();QTest.qWait(20)
    assert w.result_label.text()=='' and not w.result_messages.isVisible()
    w.close()


def test_start_is_top_right_and_status_only_appears_after_start(tmp_path,qt_app):
    w=window(tmp_path);w.show();QTest.qWait(20)
    assert not w.run_group.isVisible()
    assert w.start_button.mapTo(w,w.start_button.rect().topLeft()).y()<w.options_panel.mapTo(w,w.options_panel.rect().topLeft()).y()
    assert w.start_button.mapTo(w,w.start_button.rect().topRight()).x()>w.options_panel.mapTo(w,w.options_panel.rect().topLeft()).x()
    w.add_sources([document(tmp_path/'source.pdf',('native','native'))])
    until(lambda:w.start_button.isEnabled())
    assert not w.run_group.isVisible() and not w.pause_button.isVisible() and not w.open_folder.isVisible()
    w.start_button.click()
    assert w.run_group.isVisible() and w.pause_button.isVisible() and w.cancel_button.isVisible()
    QTest.qWait(20)
    for button in [w.pause_button,w.cancel_button,w.open_folder]:
        assert button.height()>=button.minimumSizeHint().height()
    assert w.run_group.height()<220
    until(lambda:not w.queue.busy)
    assert w.run_group.isVisible() and w.open_folder.isVisible() and w.open_folder.isEnabled()
    w.clear_files.click();assert not w.run_group.isVisible()
    w.close()


def test_ocr_card_aligns_fields_and_keeps_advanced_controls_visible(tmp_path,qt_app):
    from PySide6.QtWidgets import QLabel
    w=window(tmp_path);w.show();QTest.qWait(20)
    assert hasattr(w,'ocr_group') and w.ocr_group.isAncestorOf(w.settings)
    color=w.ocr_group.grab().toImage().pixelColor(8,80)
    assert min(color.red(),color.green(),color.blue())>245
    assert w.settings.advanced_heading.isVisible()
    assert w.settings.custom_dpi.isVisible() and w.settings.mixed_policy.isVisible()
    controls=[w.settings.mode,w.settings.ocr_source,w.settings.preset,w.settings.custom_dpi,w.settings.mixed_policy]
    positions=[obj.mapTo(w.settings,obj.rect().topLeft()).x() for obj in controls]
    assert max(positions)-min(positions)<=2
    label=w.settings.form.labelForField(w.settings.mode)
    assert w.settings.advanced_heading.mapTo(w.settings,w.settings.advanced_heading.rect().topLeft()).x()==label.mapTo(w.settings,label.rect().topLeft()).x()
    assert w.settings.custom_dpi.toolTip() and w.settings.mixed_policy.toolTip()
    assert not any('DPI仅用于识别' in label.text() for label in w.settings.findChildren(QLabel))
    for field in [w.settings.ocr_source,w.settings.preset,w.settings.dpi_row,w.settings.mixed_policy]:
        label=w.settings.form.labelForField(field)
        assert abs(label.mapTo(w.settings,label.rect().center()).y()-field.mapTo(w.settings,field.rect().center()).y())<=1
    w.close()


def test_ocr_source_change_rechecks_queued_document(tmp_path, qt_app):
    w = window(tmp_path)
    w.settings.mode.setCurrentIndex(1)
    assert w.add_sources([document(tmp_path/'source.pdf', ('native',))])
    item = w.queue.items[0]
    until(lambda: item.inspection is not None)
    assert item.inspection['options']['ocr_source'] == 'original'
    revision = item.revision
    combo = w.settings.ocr_source
    combo.setCurrentIndex(combo.findData('enhanced'))
    assert item.revision == revision + 1 and item.inspection is None
    until(lambda: item.inspection is not None)
    assert item.inspection['options']['ocr_source'] == 'enhanced'
    assert 'ocr_source' not in item.settings
    w.close()


def test_dpi_accepts_direct_typing_without_step_buttons(tmp_path,qt_app):
    from PySide6.QtWidgets import QAbstractSpinBox
    w=window(tmp_path);w.show();QTest.qWait(20)
    assert w.settings.dpi.buttonSymbols()==QAbstractSpinBox.ButtonSymbols.NoButtons
    assert w.settings.dpi.height()<=32
    w.settings.custom_dpi.setChecked(True)
    w.settings.dpi.lineEdit().selectAll();QTest.keyClicks(w.settings.dpi.lineEdit(),'144')
    assert w.settings.options().render_dpi==144
    w.settings.custom_dpi.setChecked(False)
    assert w.settings.options().render_dpi==200
    w.close()


def test_completed_output_path_is_one_elided_line(tmp_path,qt_app):
    w=window(tmp_path);w.show()
    folder=tmp_path/('long-output-folder-'*8)/('nested-output-folder-'*8);folder.mkdir(parents=True)
    artifact=folder/'result.pdf';artifact.write_bytes(b'pdf')
    w._present_result({'status':'ok','report':{'warnings':[],'pages':[],
        'artifacts':[{'path':str(artifact)}],'elapsed_seconds':1,'selected_page_count':1}})
    QTest.qWait(30)
    assert hasattr(w,'result_path'), 'The output path needs its own single-line display'
    assert w.result_path.isVisible() and not w.result_path.wordWrap()
    assert '…' in w.result_path.text() and w.result_path.toolTip()==str(folder)
    assert str(folder) not in w.result_label.text()
    w._clear_result();assert not w.result_path.isVisible()
    w.close()


def test_same_name_files_real_preflight_and_delivery_keep_own_parameters(tmp_path,qt_app):
    w=window(tmp_path)
    (tmp_path/'one').mkdir();(tmp_path/'two').mkdir()
    a=document(tmp_path/'one'/'same.pdf',('native','native','native'))
    b=document(tmp_path/'two'/'same.pdf',('native','native','native'))
    w.add_sources([a,b]);until(lambda:w.start_button.isEnabled())
    second=w.queue.items[1];before=second.inspection;revision=second.revision
    card=w.queue_list.itemWidget(w.queue_list.item(0));card.settings_button.click()
    w.file_settings.pages.setText('2');w.file_settings.orientation.setChecked(False);w.file_settings.save_button.click()
    until(lambda:w.start_button.isEnabled())
    assert second.inspection is before and second.revision==revision
    assert w.queue.items[0].inspection['options']['pages']=='2'
    w.start_button.click();until(lambda:not w.queue.busy)
    assert all(item.status=='ok' for item in w.queue.items)
    assert w.queue.items[0].result['report']['selected_pages']==[2]
    assert w.queue.items[1].result['report']['selected_pages']==[1,2,3]
    assert a.exists() and b.exists()
    w.close()
