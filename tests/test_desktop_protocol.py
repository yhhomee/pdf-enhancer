"""Desktop output recovery validates the requested artifact set, not fixed PDFs."""
from dataclasses import asdict
import json
from pathlib import Path
from pdf_enhancer.delivery import delivery_record_path
import pytest
from test_mvp_pipeline import document, engine
from test_gui_controller import qt_app, until


@pytest.mark.parametrize('formats',[['jsonl'],['txt'],['layered','text','jsonl']])
def test_recovery_accepts_exact_export_set_and_rejects_extra_files(tmp_path,engine,formats):
    from ui.jobs import reconcile_output
    from pdf_enhancer.cache import sha
    source=document(tmp_path/'source.pdf',('native','native','native'))
    options=engine.Options(pages='1,3',naming='desktop',export_formats=formats,output_scope='complete')
    out=tmp_path/'out'
    r=engine.run_document(source,out,options,work_dir=tmp_path/'work');assert r['status']=='ok',r
    request={'source':str(source),'output_dir':str(out),'work_dir':str(tmp_path/'work'),'expected_input_sha256':sha(source),'options':asdict(options)}
    assert reconcile_output(request) is not None
    (out/'unexpected.txt').write_text('unrequested')
    assert reconcile_output(request) is None


def test_recovery_rejects_wrong_source_page_map(tmp_path,engine):
    from ui.jobs import reconcile_output
    from pdf_enhancer.cache import sha
    source=document(tmp_path/'source.pdf',('native','native'))
    options=engine.Options(pages='2',naming='desktop',export_formats=['txt'])
    out=tmp_path/'out';r=engine.run_document(source,out,options,work_dir=tmp_path/'work')
    assert r['status']=='ok',r
    request={'source':str(source),'output_dir':str(out),'work_dir':str(tmp_path/'work'),'expected_input_sha256':sha(source),'options':asdict(options)}
    path=delivery_record_path(tmp_path/'work',out);record=json.loads(path.read_text())
    record['report']['artifacts'][0]['source_pages']=[1];path.write_text(json.dumps(record))
    assert reconcile_output(request) is None


def test_queue_snapshots_per_file_settings(tmp_path,qt_app):
    from ui.queue import QueueController
    from ui.controller import JobController
    from pdf_enhancer.pipeline import Options
    q=QueueController(JobController(session_root=tmp_path/'sessions'))
    q.add([document(tmp_path/'a.pdf',('native','native')),document(tmp_path/'b.pdf',('native','native'))])
    q.items[0].settings={'pages':'1','correct_orientation':False}
    q.items[1].settings={'pages':'2','correct_orientation':True}
    q.start(Options(naming='desktop',export_formats=['jsonl']),tmp_path/'out')
    q.items[1].settings['pages']='1'
    until(lambda:not q.busy)
    assert [i.status for i in q.items]==['ok','ok']
    assert [i.result['report']['selected_pages'] for i in q.items]==[[1],[2]]
    assert q.items[0].result['report']['options']['correct_orientation'] is False


def test_recovery_rejects_result_button_path_not_matching_artifact(tmp_path,engine):
    from ui.jobs import reconcile_output
    from pdf_enhancer.cache import sha
    source=document(tmp_path/'source.pdf',('native',))
    options=engine.Options();out=tmp_path/'out'
    assert engine.run_document(source,out,options,work_dir=tmp_path/'work')['status']=='ok'
    request={'source':str(source),'output_dir':str(out),'work_dir':str(tmp_path/'work'),'expected_input_sha256':sha(source),'options':asdict(options)}
    path=delivery_record_path(tmp_path/'work',out);record=json.loads(path.read_text())
    record['report']['output_txt']=str(tmp_path/'wrong.txt');path.write_text(json.dumps(record))
    assert reconcile_output(request) is None
