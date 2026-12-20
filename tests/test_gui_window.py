"""Qt interaction tests for the actual single-document window."""
from pathlib import Path
import pytest
pytest.importorskip('PySide6', reason='Install requirements.txt for desktop tests')
from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtTest import QTest
from test_gui_controller import qt_app, until
from test_mvp_pipeline import document, engine


def window(tmp_path):
    from ui.controller import JobController
    from ui.window import MainWindow
    return MainWindow(controller=JobController(session_root=tmp_path/'sessions'), output_root=tmp_path/'results')


def test_mode_and_explicit_dpi_mapping_cannot_make_invalid_options(tmp_path, qt_app):
    w=window(tmp_path)
    options=w.settings.options()
    assert (options.enhance,options.ocr_source,options.render_dpi,options.preset)==('none','original',200,'original')
    w.settings.mode.setCurrentIndex(1)
    assert w.settings.options().enhance=='ai' and w.settings.options().render_dpi==200
    assert '200 DPI' in w.settings.dpi.toolTip() and '缩小或跳过' in w.settings.dpi.toolTip()
    assert w.settings.mode.count()==2
    assert w.settings.options().enhance=='ai' and w.settings.options().ocr_source=='original'
    w.settings.custom_dpi.setChecked(True);w.settings.dpi.setValue(144)
    w.settings.mode.setCurrentIndex(0)
    assert w.settings.options().enhance=='none' and w.settings.options().ocr_source=='original'
    assert w.settings.options().render_dpi==144
    w.close()


def test_no_enhancement_locks_original_images_and_remembers_enhancement_compression(tmp_path,qt_app):
    w=window(tmp_path)
    assert w.settings.options().preset=='original' and not w.settings.preset.isEnabled()
    assert '原始图像' in w.settings.preset.currentText()
    w.settings.mode.setCurrentIndex(1)
    assert w.settings.preset.isEnabled() and w.settings.options().preset=='balanced'
    w.settings.preset.setCurrentIndex(w.settings.preset.findData('compact'))
    w.settings.mode.setCurrentIndex(0)
    assert w.settings.options().preset=='original' and not w.settings.preset.isEnabled()
    w.settings.mode.setCurrentIndex(1)
    assert w.settings.options().preset=='compact' and w.settings.options().ocr_source=='original'
    w.close()


def test_ocr_source_defaults_to_original_and_remembers_enhanced_mode_selection(tmp_path, qt_app):
    from ui import settings
    w = window(tmp_path)
    combo = w.settings.ocr_source
    assert w.settings.form.labelForField(combo).text() == '识别来源'
    assert not combo.isEnabled() and combo.currentData() == 'original'
    assert w.settings.options().ocr_source == 'original'
    w.settings.mode.setCurrentIndex(1)
    assert combo.isEnabled()
    assert combo.currentData() == settings.DEFAULT_AI_OCR_SOURCE == 'original'
    assert '超分图只用于显示' in combo.toolTip()
    combo.setCurrentIndex(combo.findData('enhanced'))
    assert w.settings.options().ocr_source == 'enhanced'
    assert 'AI 可能改变字形' in combo.toolTip()
    w.settings.mode.setCurrentIndex(0)
    assert not combo.isEnabled() and combo.currentData() == w.settings.options().ocr_source == 'original'
    w.settings.mode.setCurrentIndex(1)
    assert combo.isEnabled() and w.settings.options().ocr_source == 'enhanced'
    combo.setCurrentIndex(combo.findData('original'))
    assert w.settings.options().ocr_source == 'original'
    w.close()


def test_mixed_policy_defaults_and_memory_are_independent_by_mode(tmp_path, qt_app):
    from pdf_enhancer.pipeline import Options
    w = window(tmp_path)
    settings = w.settings
    combo = settings.mixed_policy
    assert Options().mixed_policy == 'error'
    assert settings.options().mixed_policy == 'preserve'
    settings.mode.setCurrentIndex(1)
    assert settings.options().mixed_policy == 'redo'
    settings.mode.setCurrentIndex(0)
    assert settings.options().mixed_policy == 'preserve'
    combo.setCurrentIndex(combo.findData('error'))
    settings.mode.setCurrentIndex(1)
    assert settings.options().mixed_policy == 'redo'
    combo.setCurrentIndex(combo.findData('preserve'))
    settings.mode.setCurrentIndex(0)
    assert settings.options().mixed_policy == 'error'
    settings.mode.setCurrentIndex(1)
    assert settings.options().mixed_policy == 'preserve'
    w.close()


@pytest.mark.parametrize('mode,formats,action,text,notice', [
    (0, ('layered', 'txt'), 'preserve', 'Native page 1', 'scanned body may remain unsearchable'),
    (1, ('layered', 'txt'), 'ocr', 'Scanned page 123', 'original vector/text objects are replaced'),
    (1, ('txt',), 'ocr', 'Scanned page 123', 'rasterized for OCR'),
])
def test_mixed_page_completes_with_each_mode_default(tmp_path, qt_app, engine, monkeypatch, mode, formats, action, text, notice):
    from PIL import Image
    def enhance(source, output, config):
        with Image.open(source) as image:
            image.resize((image.width * 4, image.height * 4)).save(output)
        return {'status': 'ok'}

    monkeypatch.setattr(engine, 'enhance_ai', enhance)
    w = window(tmp_path)
    w.settings.mode.setCurrentIndex(mode)
    w.settings.export_formats = formats
    source = document(tmp_path/'mixed.pdf', ('mixed',))
    report = engine.run_document(source, tmp_path/'output', w.settings.options(), work_dir=tmp_path/'work')
    assert report['status'] == 'ok', report.get('error')
    assert report['pages'][0]['action'] == action
    assert Path(report['output_txt']).read_text(encoding='utf-8').strip() == text
    assert any(notice in warning and 'explicit' not in warning for warning in report['warnings'])
    if 'layered' not in formats:
        assert all('objects are replaced' not in warning for warning in report['warnings'])
    w.close()


def test_inspect_process_and_setting_change_never_leave_stale_result_buttons(tmp_path, qt_app):
    w=window(tmp_path);w.show()
    assert not w.start_button.isEnabled() and not w.open_folder.isEnabled()
    w.select_source(document(tmp_path/'原生 file.pdf',('native','native')))
    until(lambda:w.start_button.isEnabled())
    QTest.mouseClick(w.start_button,Qt.MouseButton.LeftButton)
    assert not w.settings.isEnabled()
    until(lambda:not w.queue.busy and w.last_result is not None)
    assert w.last_result['status']=='ok' and w.open_folder.isEnabled()
    assert Path(w.last_result['report']['output_txt']).is_file()
    w.settings.preset.setCurrentIndex(2)
    assert not w.open_folder.isEnabled() and w.last_result is None
    w.select_source(tmp_path/'原生 file.pdf')
    until(lambda:w.start_button.isEnabled())
    w.set_output_root(tmp_path/'other')
    assert not w.open_folder.isEnabled()
    w.close()


def test_mixed_choice_enables_start_but_hard_rejection_does_not(tmp_path, qt_app):
    import pymupdf
    w=window(tmp_path)
    w.settings.mixed_policy.setCurrentIndex(w.settings.mixed_policy.findData('error'))
    source=document(tmp_path/'mixed.pdf',('mixed',))
    w.select_source(source);until(lambda:w.queue.items[0].inspection is not None)
    assert not w.start_button.isEnabled()
    w.settings.mixed_policy.setCurrentIndex(1)
    until(lambda:w.start_button.isEnabled())
    with pymupdf.open(source) as d:
        d[0].set_rotation(90)
        d[0].add_text_annot((40,50),'annotation');d.saveIncr()
    w.select_source(source);until(lambda:w.queue.items[0].inspection is not None)
    assert not w.start_button.isEnabled()
    w.close()


def test_close_after_finish_can_be_revoked_and_does_not_kill_task(tmp_path, qt_app):
    w=window(tmp_path);w.show()
    w.select_source(document(tmp_path/'source.pdf',('native',)))
    until(lambda:w.start_button.isEnabled())
    w.start_button.click()
    w.defer_close()
    assert w.close_when_done and w.controller.busy
    w.revoke_close.click()
    assert not w.close_when_done
    until(lambda:not w.queue.busy and w.last_result is not None)
    assert w.last_result['status']=='ok'
    w.close()


def test_failed_external_open_preserves_success_and_shows_path(tmp_path, qt_app, monkeypatch):
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QMessageBox
    w=window(tmp_path);messages=[]
    monkeypatch.setattr(QDesktopServices,'openUrl',lambda url:False)
    monkeypatch.setattr(QMessageBox,'information',lambda *args:messages.append(args[-1]))
    target=tmp_path/'result.pdf';target.write_bytes(b'PDF')
    w.open_local(target)
    assert str(target) in messages[0]
    w.close()


def test_deferred_close_still_exits_if_task_finished_while_dialog_was_open(tmp_path, qt_app):
    w=window(tmp_path);w.show()
    # A modal close dialog pumps events; its task can finish before the user chooses.
    w.defer_close()
    QTest.qWait(30)
    assert not w.isVisible()


def test_verification_unchanged_field_is_not_reported_as_input_change():
    from ui.window import error_message
    actual_error = "ValueError: Output verification failed; {'visible_pixels_unchanged': True, 'text_matches_ignoring_layout_whitespace': False}"
    message = error_message(actual_error)
    assert '输入文件已变化' not in message
    assert '文字层' in message


@pytest.mark.parametrize('error',[
    'ValueError: Input file changed since inspection; inspect again',
    'RuntimeError: ValueError: Input file changed during processing; output not published',
    'ValueError: Input file changed during inspection; inspect again',
])
def test_genuine_input_change_still_requests_new_inspection(error):
    from ui.window import error_message
    assert error_message(error)=='输入文件已变化，请重新选择并检查。'


@pytest.mark.parametrize('error,expected', [
    ('ValueError: PDF permissions do not allow copying and modification', '该 PDF 禁止复制或修改，无法处理。请提供有权处理的副本。'),
    ('ValueError: PDF has no pages', '该 PDF 没有页面，请选择含页面的 PDF。'),
    ('ValueError: Input must be a PDF', '输入文件不是 PDF，请选择有效的 PDF 文件。'),
    ('ValueError: Encrypted PDFs are not supported in this MVP', '暂不支持加密 PDF，请提供有权处理的未加密副本。'),
    ('PermissionError: [Errno 13] Permission denied', '无法读取或写入文件，请检查路径和权限。'),
])
def test_pdf_rejections_explain_the_specific_reason(error, expected):
    from ui.window import error_message
    assert error_message(error) == expected


def test_second_document_after_success_uses_its_own_inspection_hash(tmp_path,qt_app):
    import pymupdf
    w=window(tmp_path)
    a=document(tmp_path/'first.pdf',('native',))
    b=document(tmp_path/'second.pdf',('native','native'))
    w.select_source(a);until(lambda:w.start_button.isEnabled())
    first_hash=w.queue.items[0].inspection['input_sha256'];w.start_button.click()
    until(lambda:not w.queue.busy and w.last_result is not None)
    assert w.last_result['status']=='ok'
    first_output=Path(w.last_result['report']['output_pdf'])
    w.select_source(b)
    assert w.last_result is None and not w.start_button.isEnabled()
    until(lambda:w.start_button.isEnabled())
    second_hash=w.queue.items[0].inspection['input_sha256']
    assert second_hash!=first_hash
    w.start_button.click()
    assert w.controller.request['expected_input_sha256']==second_hash
    assert w.controller.request['source']==str(b.resolve())
    until(lambda:not w.queue.busy and w.last_result is not None)
    report=w.last_result['report']
    assert w.last_result['status']=='ok' and report['input_sha256']==second_hash
    with pymupdf.open(report['output_pdf']) as doc:assert len(doc)==2
    assert first_output.is_file()
    w.close()
