"""Exercise the actual desktop subprocess boundary and committed result recovery."""
from dataclasses import asdict
import json
from pathlib import Path
import subprocess
import sys
import pytest
from ui.jobs import VERSION
from test_mvp_pipeline import document


def request(tmp_path, action='inspect', **fields):
    from pdf_enhancer.pipeline import Options
    source = document(tmp_path/'输入 file.pdf', ('native',))
    session = tmp_path/'session'; session.mkdir()
    data = {'version': VERSION, 'job_id': 'job-123', 'action': action, 'source': str(source),
            'options': asdict(Options(dpi=72)), **fields}
    path = session/'request.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    return path, data


def run_worker(path):
    return subprocess.run([sys.executable,'-B','-m','pdf_enhancer.desktop_worker',str(path)],
                          capture_output=True, text=True, encoding='utf-8', timeout=30)


def test_real_inspection_worker_reports_shared_admission(tmp_path):
    path, data = request(tmp_path)
    p = run_worker(path)
    assert p.returncode == 0, p.stderr
    events = [json.loads(line) for line in p.stdout.splitlines()]
    assert [e['seq'] for e in events] == list(range(1, len(events)+1))
    assert all(e['job_id']=='job-123' and e['version']==VERSION for e in events)
    assert events[-1]['type']=='finished'
    result = json.loads((path.parent/'result.json').read_text(encoding='utf-8'))
    assert result['inspection']['page_count']==1 and result['admission']['allowed']
    assert result['admission']['actions']==['preserve']
    assert result['input_sha256'] and not list(path.parent.glob('*.pdf'))


def test_worker_process_recovers_only_exact_untampered_delivery(tmp_path):
    from pdf_enhancer.cache import sha
    from ui.jobs import reconcile_output
    path, data = request(tmp_path, 'process', output_dir=str(tmp_path/'output'), work_dir=str(tmp_path/'work'))
    data['expected_input_sha256'] = sha(Path(data['source']))
    path.write_text(json.dumps(data), encoding='utf-8')
    p = run_worker(path)
    assert p.returncode == 0, p.stderr
    result = json.loads((path.parent/'result.json').read_text(encoding='utf-8'))
    assert result['status']=='ok'
    report = reconcile_output(data)
    assert report and report['status']=='ok'
    assert Path(report['output_txt']).read_text(encoding='utf-8')=='Native page 1\n'
    altered = {**data, 'expected_input_sha256':'0'*64}
    assert reconcile_output(altered) is None
    Path(report['output_txt']).write_text('corrupt', encoding='utf-8')
    assert reconcile_output(data) is None


@pytest.mark.parametrize('failure', ['changed', 'collision', 'locked', 'invalid'])
def test_worker_failure_is_structured_and_does_not_publish(tmp_path, failure):
    path, data = request(tmp_path, 'process', output_dir=str(tmp_path/'out'), work_dir=str(tmp_path/'work'))
    if failure=='changed': data['expected_input_sha256']='0'*64
    if failure=='collision': (tmp_path/'out').mkdir(); (tmp_path/'out'/'keep').write_text('keep')
    if failure=='locked':
        (tmp_path/'work').mkdir(); (tmp_path/'work'/'running.lock').write_text('existing')
    if failure=='invalid': Path(data['source']).write_text('not PDF')
    path.write_text(json.dumps(data), encoding='utf-8')
    p = run_worker(path)
    assert p.returncode != 0
    result = json.loads((path.parent/'result.json').read_text(encoding='utf-8'))
    assert result['status']=='failed' and result['error']
    assert not list((tmp_path/'out').glob('*.pdf')) and not list((tmp_path/'out').glob('*.txt'))
    if failure=='locked': assert (tmp_path/'work'/'running.lock').read_text()=='existing'
    if failure=='collision': assert (tmp_path/'out'/'keep').read_text()=='keep'


def test_event_decoder_handles_split_utf8_and_rejects_untrusted_streams():
    from ui.jobs import EventStream
    row = {'version':VERSION,'job_id':'a','seq':1,'type':'stage_started','stage':'识别','page_count':3}
    raw = (json.dumps(row,ensure_ascii=False)+'\n').encode('utf-8')
    stream = EventStream('a')
    assert stream.feed(raw[:5])==[]
    assert stream.feed(raw[5:])==[row]
    stream.finish()
    for malformed in [b'garbage\n', (json.dumps({**row,'job_id':'b'})+'\n').encode(),
                      (json.dumps({**row,'seq':2})+'\n').encode(), b'x'*65537]:
        with pytest.raises(ValueError): EventStream('a').feed(malformed)
    stream = EventStream('a');stream.feed(b'{')
    with pytest.raises(ValueError):stream.finish()


@pytest.mark.parametrize('event', [
    {'type':'stage_started'},
    {'type':'page_done','page':'1','stage':'done'},
    {'type':[]},
    {'type':'finished','status':'unknown'},
    {'type':'page_started','page':4,'stage':'start'},
    {'type':'stage_started','stage':'ocr','seq':True},
    {'type':'stage_started','stage':'ocr','version':True},
])
def test_malformed_event_fields_never_reach_qt_slots(event):
    from ui.jobs import EventStream
    row={'version':VERSION,'job_id':'job','seq':1,'page_count':3,**event}
    with pytest.raises(ValueError):EventStream('job').feed((json.dumps(row)+'\n').encode())
