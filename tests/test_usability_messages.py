from test_gui_controller import qt_app, until
from test_gui_window import window


def test_issue_guidance_and_file_card(tmp_path,qt_app):
    from ui.error_messages import issue_message
    from ui.queue import QueueItem
    from ui.file_card import FileCard
    for code in ('document_forms document_javascript document_attachments_signatures_layers '
                 'named_destinations_subset mixed_pages page_annotations page_widgets page_userunit '
                 'page_size page_scan_links original_mode_replace_text rebuilt_page_references page_pixel_budget').split():
        issue = {'code':code, 'pages':[2]}
        message = issue_message(issue)
        assert code not in message and '第 2 页' in message and '请' in message
    assert '存在暂不支持的内容（new）' in issue_message({'code':'new','pages':[]})
    card = FileCard(QueueItem(tmp_path/'sample.pdf', inspection={'status':'ok',
        'admission':{'allowed':False, 'errors':['inspect report'], 'issues':[issue]}}))
    assert 'DPI' in card.error.text() and 'inspect report' not in card.error.text()


def test_failure_and_degraded_result(tmp_path,qt_app):
    w = window(tmp_path)
    assert w.settings.options().page_failure == 'degrade'
    w._present_result({'status':'failed','error':'All OCR pages failed','diagnostic_directory':'/log'})
    text = w.result_label.text()
    assert text.index('全部') < text.index('技术细节') < text.index('/log')
    sample = tmp_path/'sample.pdf'
    sample.touch()
    w._present_result({'status':'ok','report':{'degraded_pages':[2], 'pages':[
        {'page':2, 'kind':'mixed','action':'preserve','status':'degraded','stage':'textlayer'}],
        'artifacts':[{'path':str(sample),'format':'layered'}], 'elapsed_seconds':1, 'selected_page_count':2}})
    text = w.result_label.text()
    assert '第 2 页' in text and '文字层' in text and '已保留原页面' in text and '已保留混合页' not in text
    w.close()


def test_issues_in_report_replace_raw_preflight_details(tmp_path, qt_app):
    w = window(tmp_path)
    w._present_result({'status':'failed', 'report':{'issues':[{'code':'page_size','pages':[2]}]},
                       'error':'raw size error','diagnostic_directory':'/log'})
    text = w.result_label.text()
    assert '第 2 页' in text and '/log' in text
    assert 'raw size error' not in text and '技术细节' not in text
    w.close()


def test_worker_issues_survive_failed_delivery_reconciliation(tmp_path, qt_app):
    from pdf_enhancer.pipeline import Options
    from pdf_enhancer.cache import sha
    from test_mvp_pipeline import document
    source = document(tmp_path/'mixed.pdf', ('mixed',))
    w = window(tmp_path)
    results = []
    w.controller.completed.connect(results.append)
    w.controller.process(source, Options(dpi=72), sha(source), tmp_path/'out')
    until(lambda: bool(results))
    assert results[0]['status'] == 'failed'
    assert '第 1 页' in w.result_label.text() and '混合页' in w.result_label.text()
    assert '技术细节' not in w.result_label.text()
    w.close()
