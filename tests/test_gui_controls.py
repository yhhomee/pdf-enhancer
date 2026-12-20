"""The actual process and wire protocol own pause/cancel/publication races."""
import json
from pathlib import Path
import subprocess
import sys
import pytest
pytest.importorskip('PySide6', reason='Install requirements.txt for desktop tests')
from test_gui_controller import qt_app, until
from test_mvp_pipeline import document


def launch(tmp_path):
    from ui.controller import JobController
    from pdf_enhancer.pipeline import Options
    from pdf_enhancer.cache import sha
    c = JobController(session_root=tmp_path/'sessions')
    source = document(tmp_path/'source.pdf', ('native', 'native'))
    results = []; c.completed.connect(results.append)
    c.process(source, Options(dpi=72), sha(source), tmp_path/'out', work_dir=tmp_path/'work')
    return c, results


def test_real_process_pauses_before_delivery_and_resumes_same_job(tmp_path, qt_app):
    c, results = launch(tmp_path)
    assert c.pause()
    until(lambda: c.control_state == 'paused')
    request = c.request.copy(); proc = c._proc
    assert not results and c.busy and (tmp_path/'work'/'running.lock').exists()
    assert not Path(request['output_dir']).exists()
    assert c.resume()
    until(lambda: bool(results))
    assert results[0]['status'] == 'ok' and not c.busy
    assert results[0]['request']['job_id'] == request['job_id']
    assert Path(results[0]['report']['output_txt']).read_text(encoding='utf-8') == 'Native page 1\n\fNative page 2\n'


def test_real_process_cancel_is_terminal_and_resume_cannot_override_it(tmp_path, qt_app):
    c, results = launch(tmp_path)
    assert c.pause()
    until(lambda: c.control_state == 'paused')
    assert c.cancel() and not c.resume()
    until(lambda: bool(results))
    assert results[0]['status'] == 'cancelled' and not c.busy
    assert not Path(results[0]['request']['output_dir']).exists()
    assert not (tmp_path/'work'/'running.lock').exists()


def test_owner_channel_eof_cancels_a_paused_worker_and_releases_lock(tmp_path, qt_app):
    c, results = launch(tmp_path); c.pause()
    until(lambda: c.control_state == 'paused')
    c._proc.closeWriteChannel()
    until(lambda: bool(results))
    assert results[0]['status'] == 'cancelled'
    assert not (tmp_path/'work'/'running.lock').exists()
    assert not Path(results[0]['request']['output_dir']).exists()


def test_publication_permission_disables_late_cancellation(tmp_path, qt_app):
    c, results = launch(tmp_path); late = []
    def event(row):
        if row.get('state') == 'publish_ready': late.append(c.cancel())
    c.event.connect(event)
    until(lambda: bool(results))
    assert late == [False] and results[0]['status'] == 'ok'
    assert Path(results[0]['report']['output_pdf']).is_file()


@pytest.mark.parametrize('command', [b'', b'not-json\n',
    b'{"version":1,"job_id":"wrong","seq":1,"command":"publish"}\n',
    b'{"version":1,"job_id":"job","seq":1,"command":"publish"}\n',
    pytest.param(b'x'*65537+b'\n', id='oversized-command')])
def test_broken_control_channel_cannot_authorize_publication(tmp_path, command):
    from ui.jobs import create_request
    from pdf_enhancer.pipeline import Options
    from pdf_enhancer.cache import sha
    source = document(tmp_path/'source.pdf', ('native',))
    path, data = create_request(tmp_path/'session', 'process', source, Options(dpi=72),
        output_dir=str(tmp_path/'out'), work_dir=str(tmp_path/'work'),
        expected_input_sha256=sha(source), live_control=True)
    proc = subprocess.run([sys.executable, '-B', '-m', 'pdf_enhancer.desktop_worker', str(path)],
                          input=command, capture_output=True, timeout=10)
    result = json.loads((path.parent/'result.json').read_text(encoding='utf-8'))
    assert proc.returncode == 2 and result['status'] == 'cancelled', proc.stderr
    assert not (tmp_path/'out').exists() and not (tmp_path/'work'/'running.lock').exists()


def test_worker_control_event_payloads_are_validated():
    from ui.jobs import EventStream
    from ui.jobs import VERSION
    row = {'version':VERSION, 'job_id':'job', 'seq':1, 'page_count':0, 'type':'control_state', 'state':'paused'}
    assert EventStream('job').feed((json.dumps(row)+'\n').encode()) == [row]
    for bad in ['', None, [], 'cancelled', 'garbage']:
        with pytest.raises(ValueError): EventStream('job').feed((json.dumps({**row, 'state':bad})+'\n').encode())


def test_processing_log_failure_cancels_at_boundary_instead_of_waiting_for_publish_forever(tmp_path, qt_app):
    class BrokenLog:
        def write(self, data): raise OSError('session volume full')
        def flush(self): pass
        def close(self): pass
    c, results = launch(tmp_path)
    c._streams['stdout'].close(); c._streams['stdout'] = BrokenLog()
    try:
        until(lambda: not c.busy, seconds=3)
    finally:
        # A RED test must not itself leave a worker stuck at the publication gate.
        if c.busy:
            c._proc.closeWriteChannel()
            until(lambda: not c.busy)
    assert results[0]['status'] == 'failed' and 'session volume full' in results[0]['error']
    assert not (tmp_path/'work'/'running.lock').exists()
    assert not Path(results[0]['request']['output_dir']).exists()
