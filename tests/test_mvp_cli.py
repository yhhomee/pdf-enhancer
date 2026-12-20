"""The public command must provide actionable preflight and honest exit status."""
import json
import os
import subprocess
import sys
import pymupdf


def command(*args):
    return subprocess.run([sys.executable,'-B','-m','pdf_enhancer',*map(str,args)],capture_output=True,text=True,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})


def test_help_and_preflight_do_not_create_outputs(tmp_path):
    r=command('--help');assert r.returncode==0,r.stderr
    help_text = ' '.join(r.stdout.split())
    assert 'default 200; AI input is scaled or skipped' in help_text
    source=tmp_path/'native.pdf'
    with pymupdf.open() as d:
        p=d.new_page();p.insert_text((20,30),'Native document');d.save(source)
    r=command(source,'--inspect')
    assert r.returncode==0,r.stderr
    assert json.loads(r.stdout)['pages'][0]['kind']=='native_text'
    assert sorted(p.name for p in tmp_path.iterdir())==['native.pdf']


def test_command_processes_all_pages_and_returns_nonzero_on_collision(tmp_path):
    source=tmp_path/'native.pdf'
    with pymupdf.open() as d:
        for i in range(2):p=d.new_page();p.insert_text((20,30),f'Page {i+1}')
        d.save(source)
    args=[source,'--output-dir',tmp_path/'out','--work-dir',tmp_path/'work']
    r=command(*args);assert r.returncode==0,r.stderr+r.stdout
    summary=json.loads(r.stdout);assert summary['page_count']==2
    assert (tmp_path/'out'/'native_searchable.txt').read_text()=='Page 1\n\fPage 2\n'
    r=command(*args);assert r.returncode!=0
    assert (tmp_path/'out'/'native_searchable.txt').read_text()=='Page 1\n\fPage 2\n'


def test_invalid_pdf_leaves_diagnostic_and_no_final_output(tmp_path):
    source=tmp_path/'broken.pdf';source.write_bytes(b'broken PDF')
    r=command(source,'--output-dir',tmp_path/'out','--work-dir',tmp_path/'work')
    assert r.returncode==1
    summary=json.loads(r.stdout);assert summary['status']=='failed'
    assert summary['report_path']
    assert not (tmp_path/'out').exists()
