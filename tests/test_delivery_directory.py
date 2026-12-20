"""Only selected files are delivered; completion metadata stays machine-local."""
from dataclasses import asdict
from pathlib import Path
import shutil
import pytest
from test_mvp_pipeline import document, engine
from test_gui_controller import qt_app, until


def request(source,out,work,options):
    from pdf_enhancer.cache import sha
    return {'source':str(source),'output_dir':str(out),'work_dir':str(work),
            'expected_input_sha256':sha(source),'options':asdict(options)}


@pytest.mark.parametrize('formats,names',[
    (['layered'],{'source.layered.pdf'}),(['text'],{'source.text.pdf'}),
    (['txt'],{'source.p.txt'}),(['jsonl'],{'source.jsonl'}),
    (['layered','text','txt','jsonl'],{'source.layered.pdf','source.text.pdf','source.p.txt','source.jsonl'})])
def test_delivery_contains_selected_files_without_report(tmp_path,engine,formats,names):
    from ui.jobs import reconcile_output
    source=document(tmp_path/'source.pdf',('native',));out=tmp_path/'out';work=tmp_path/'work'
    options=engine.Options(naming='desktop',export_formats=formats)
    r=engine.run_document(source,out,options,work_dir=work)
    assert r['status']=='ok',r
    assert {p.name for p in out.iterdir()}==names
    assert Path(r['report_path']).is_relative_to(work) and Path(r['report_path']).is_file()
    assert reconcile_output(request(source,out,work,options)) is not None


def test_recovery_rejects_a_copied_replacement_directory(tmp_path,engine):
    from ui.jobs import reconcile_output
    source=document(tmp_path/'source.pdf',('native',));out=tmp_path/'out';work=tmp_path/'work'
    options=engine.Options()
    r=engine.run_document(source,out,options,work_dir=work);assert r['status']=='ok',r
    out.rename(tmp_path/'original-output');shutil.copytree(tmp_path/'original-output',out)
    assert reconcile_output(request(source,out,work,options)) is None


def test_internal_record_failure_rolls_back_reserved_output(tmp_path,engine,monkeypatch):
    source=document(tmp_path/'source.pdf',('native',));out=tmp_path/'out'
    original=engine.write_json
    def unavailable(path,value):
        if path.parent.name=='deliveries':raise OSError('internal completion record unavailable')
        return original(path,value)
    monkeypatch.setattr(engine,'write_json',unavailable)
    r=engine.run_document(source,out,engine.Options(),work_dir=tmp_path/'work')
    assert r['status']=='failed' and not out.exists()
    assert 'internal completion record unavailable' in r['error']


def test_interrupted_publish_recovers_only_after_all_artifacts_exist(tmp_path,engine,monkeypatch):
    from ui.jobs import reconcile_output
    source=document(tmp_path/'source.pdf',('native',));out=tmp_path/'out';work=tmp_path/'work'
    options=engine.Options();pending=[]
    def interrupted(staging,destination,*,on_reserved=None):
        destination.mkdir();on_reserved()
        files=sorted(staging.iterdir());shutil.copy2(files[0],destination/files[0].name)
        pending.extend(files[1:]);raise SystemExit('process interrupted')
    monkeypatch.setattr(engine,'publish',interrupted)
    with pytest.raises(SystemExit):engine.run_document(source,out,options,work_dir=work)
    data=request(source,out,work,options)
    assert reconcile_output(data) is None
    for path in pending:shutil.copy2(path,out/path.name)
    assert reconcile_output(data) is not None
    assert not (out/'report.json').exists()


def test_controller_recovers_with_custom_work_directory(tmp_path,engine,qt_app):
    from ui.controller import JobController
    source=document(tmp_path/'source.pdf',('native',));out=tmp_path/'out';work=tmp_path/'work'
    options=engine.Options()
    assert engine.run_document(source,out,options,work_dir=work)['status']=='ok'
    controller=JobController(session_root=tmp_path/'sessions');results=[]
    controller.completed.connect(results.append)
    controller.reconcile(request(source,out,work,options),'lost completion event')
    until(lambda:not controller.busy)
    assert results[0]['status']=='ok' and results[0]['recovered']
    assert controller.request['work_dir']==str(work)
