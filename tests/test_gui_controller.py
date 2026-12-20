"""The real Qt event loop must remain responsive while Python workers run."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from pathlib import Path
import time
from dataclasses import asdict
import pytest
pytest.importorskip('PySide6', reason='Install requirements.txt for desktop tests')
from PySide6.QtCore import QCoreApplication, QTimer
from PySide6.QtTest import QTest
from test_mvp_pipeline import document


@pytest.fixture(scope='session')
def qt_app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def until(predicate, seconds=20):
    deadline = time.monotonic()+seconds
    while not predicate() and time.monotonic()<deadline:
        QTest.qWait(10)
    assert predicate(), 'Qt operation did not finish'


def test_real_controller_inspection_and_native_delivery_keep_event_loop_alive(tmp_path, qt_app):
    from pdf_enhancer.pipeline import Options
    from ui.controller import JobController
    source = document(tmp_path/'输入.pdf', ('native', 'native'))
    c = JobController(session_root=tmp_path/'sessions')
    results=[];events=[];ticks=[]
    c.completed.connect(results.append);c.event.connect(events.append)
    timer=QTimer();timer.setInterval(5);timer.timeout.connect(lambda:ticks.append(1));timer.start()
    c.inspect(source, Options(dpi=72))
    until(lambda:len(results)==1)
    inspected=results[0]
    assert inspected['status']=='ok' and inspected['admission']['allowed']
    c.process(source,Options(dpi=72),inspected['input_sha256'],tmp_path/'results',work_dir=tmp_path/'work')
    until(lambda:len(results)==2)
    timer.stop()
    assert results[1]['status']=='ok' and not c.busy
    assert Path(results[1]['report']['output_pdf']).is_file()
    assert len(ticks)>5
    assert [e['page'] for e in events if e['type']=='page_done']==[1,2]


def test_only_latest_inspection_can_reach_window(tmp_path, qt_app):
    from pdf_enhancer.pipeline import Options
    from ui.controller import JobController
    a=document(tmp_path/'a.pdf',('native',));b=document(tmp_path/'b.pdf',('native','native'))
    c=JobController(session_root=tmp_path/'sessions');results=[]
    c.completed.connect(results.append)
    c.inspect(a,Options());c.inspect(b,Options(dpi=144))
    until(lambda:not c.busy)
    assert len(results)==1 and results[0]['inspection']['page_count']==2
    assert results[0]['options']['dpi']==144


def test_failed_start_clears_busy_and_preserves_diagnostics(tmp_path, qt_app):
    from pdf_enhancer.pipeline import Options
    from ui.controller import JobController
    c=JobController(session_root=tmp_path/'sessions',interpreter='/nonexistent/python')
    results=[];c.completed.connect(results.append)
    c.inspect(document(tmp_path/'source.pdf',('native',)),Options())
    until(lambda:bool(results))
    assert results[0]['status']=='failed' and not c.busy
    assert Path(results[0]['diagnostic_directory']).is_dir()


def test_reconciliation_worker_can_recover_completed_output(tmp_path, qt_app):
    from pdf_enhancer.pipeline import Options,run_document
    from pdf_enhancer.cache import sha
    from ui.controller import JobController
    source=document(tmp_path/'source.pdf',('native',));out=tmp_path/'out'
    r=run_document(source,out,Options(dpi=72),work_dir=tmp_path/'work');assert r['status']=='ok'
    c=JobController(session_root=tmp_path/'sessions');results=[];c.completed.connect(results.append)
    c.reconcile({'source':str(source),'options':asdict(Options(dpi=72)),
                 'output_dir':str(out),'work_dir':str(tmp_path/'work'),'expected_input_sha256':sha(source)},'lost final event')
    until(lambda:bool(results))
    assert results[0]['status']=='ok' and results[0]['recovered']
    assert results[0]['action']=='process'


def test_consistent_failure_after_publication_is_reconciled(tmp_path, qt_app, monkeypatch):
    from pdf_enhancer.desktop_worker import execute
    from pdf_enhancer.cache import sha,write_json
    import pdf_enhancer.pipeline as pipeline
    from ui.controller import JobController
    from ui.jobs import create_request
    import io
    source=document(tmp_path/'source.pdf',('native',));out=tmp_path/'out'
    opts=pipeline.Options(dpi=72)
    path,request=create_request(tmp_path/'fault-session','process',source,opts,
                                output_dir=str(out),work_dir=str(tmp_path/'work'),expected_input_sha256=sha(source))
    def fail_final_work_record(path, value):
        if out.exists() and Path(path).name=='report.json':raise OSError('final work report unavailable')
        write_json(path,value)
    monkeypatch.setattr(pipeline,'write_json',fail_final_work_record)
    wire=io.StringIO()
    assert execute(path,wire)==1
    assert (out/'source_searchable.pdf').exists() and not (out/'report.json').exists()
    c=JobController(session_root=tmp_path/'sessions');results=[];c.completed.connect(results.append)
    c._launch('process',source,opts,output_dir=str(out),work_dir=str(tmp_path/'work'),expected_input_sha256=sha(source))
    # Real worker consistently fails on collision; the requested delivery is already valid.
    until(lambda:bool(results))
    assert results[0]['status']=='ok' and results[0]['recovered']


def test_log_write_failure_does_not_leave_busy_forever(tmp_path, qt_app):
    from pdf_enhancer.pipeline import Options
    from ui.controller import JobController
    class BrokenLog:
        def write(self, data):raise OSError('session volume full')
        def flush(self):pass
        def close(self):pass
    c=JobController(session_root=tmp_path/'sessions');results=[];c.completed.connect(results.append)
    c.inspect(document(tmp_path/'source.pdf',('native',)),Options())
    c._streams['stdout'].close();c._streams['stdout']=BrokenLog()
    until(lambda:not c.busy,seconds=2)
    assert results[0]['status']=='failed' and 'session volume full' in results[0]['error']


def test_pending_inspection_session_failure_becomes_terminal_result(tmp_path, qt_app, monkeypatch):
    from pdf_enhancer.pipeline import Options
    import ui.controller as module
    c=module.JobController(session_root=tmp_path/'sessions');results=[];c.completed.connect(results.append)
    a=document(tmp_path/'a.pdf',('native',));b=document(tmp_path/'b.pdf',('native',))
    c.inspect(a,Options());c.inspect(b,Options())
    def cannot_create(*args,**kwargs):raise OSError('session directory inaccessible')
    monkeypatch.setattr(module,'create_request',cannot_create)
    until(lambda:not c.busy,seconds=2)
    assert results[0]['status']=='failed' and 'session directory inaccessible' in results[0]['error']
