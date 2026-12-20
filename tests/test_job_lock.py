"""Existing working directories remain exclusive during stale-lock recovery."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
import json
import os
import subprocess
import sys
import threading

import pytest

from pdf_enhancer.pipeline import Options, run_document
from test_mvp_pipeline import document


def write_lock(lock, pid):
    lock.parent.mkdir(exist_ok=True)
    lock.write_text(json.dumps({'pid': pid, 'started': datetime.now(timezone.utc).isoformat()}), encoding='utf-8')


@pytest.mark.skipif(os.name not in ('posix', 'nt'), reason='No native process probe')
def test_dead_process_lock_is_recovered_and_reported(tmp_path):
    work = tmp_path/'work'
    lock = work/'running.lock'
    with subprocess.Popen([sys.executable, '-B', '-c', 'pass']) as process:
        assert process.wait(timeout=10) == 0
        dead_pid = process.pid
    write_lock(lock, dead_pid)
    source = document(tmp_path/'source.pdf', ('native',))

    def inspect_owner(event):
        if event.get('stage') == 'preflight':
            owner = json.loads(lock.read_text(encoding='utf-8'))
            assert owner['pid'] == os.getpid()
            assert datetime.fromisoformat(owner['started']).tzinfo is not None

    report = run_document(source, tmp_path/'out', Options(), work_dir=work, event_callback=inspect_owner)
    assert report['status'] == 'ok', report.get('error')
    assert any('stale running.lock' in warning and str(dead_pid) in warning for warning in report['warnings'])
    assert not lock.exists()


@pytest.mark.skipif(os.name not in ('posix', 'nt'), reason='No native process probe')
def test_active_owner_is_refused_and_given_a_specific_message(tmp_path):
    from ui.window import error_message

    work = tmp_path/'work'
    lock = work/'running.lock'
    write_lock(lock, os.getpid())
    before = lock.read_bytes()
    source = document(tmp_path/'source.pdf', ('native',))
    with pytest.raises(FileExistsError, match='active process') as failure:
        run_document(source, tmp_path/'out', Options(), work_dir=work)
    assert '正在运行' in error_message(str(failure.value))
    assert '正在运行' not in error_message(str(lock))
    assert lock.read_bytes() == before


@pytest.mark.parametrize('contents', [b'existing', b'\xff', b'[]',
    b'{"pid": 0, "started": "2026-12-11T00:00:00+00:00"}',
    b'{"pid": true, "started": "2026-12-11T00:00:00+00:00"}',
    b'{"pid": 42, "started": "not a timestamp"}'])
def test_unrecognized_lock_is_preserved_without_signaling(tmp_path, monkeypatch, contents):
    work = tmp_path/'work'
    work.mkdir()
    lock = work/'running.lock'
    lock.write_bytes(contents)
    source = document(tmp_path/'source.pdf', ('native',))

    def unexpected(*args):
        pytest.fail('An unrecognized lock must not trigger PID probing')

    monkeypatch.setattr(os, 'kill', unexpected)
    with pytest.raises(FileExistsError, match='running.lock'):
        run_document(source, tmp_path/'out', Options(), work_dir=work)
    assert lock.read_bytes() == contents


def test_unsupported_platform_refuses_existing_lock_without_signaling(tmp_path, monkeypatch):
    from pdf_enhancer import job_lock

    work = tmp_path/'work'
    lock = work/'running.lock'
    write_lock(lock, os.getpid())
    before = lock.read_bytes()
    source = document(tmp_path/'source.pdf', ('native',))

    def unexpected(*args):
        pytest.fail('Non-POSIX acquisition must not probe a PID')

    monkeypatch.setattr(job_lock, 'POSIX', False)
    monkeypatch.setattr(job_lock, 'WINDOWS', False)
    monkeypatch.setattr(os, 'kill', unexpected)
    with pytest.raises(FileExistsError, match='running.lock'):
        run_document(source, tmp_path/'out', Options(), work_dir=work)
    assert lock.read_bytes() == before
    assert not (work/'running.lock.guard').exists()


@pytest.mark.skipif(os.name != 'nt', reason='Windows process identity')
def test_windows_reused_pid_is_distinct_from_live_owner(tmp_path):
    from pdf_enhancer.job_lock import running_lock, lock_available

    lock = tmp_path/'running.lock'
    with running_lock(tmp_path):
        owner = json.loads(lock.read_text(encoding='utf-8'))
        assert not lock_available(tmp_path)
    owner['created_100ns'] -= 1
    lock.write_text(json.dumps(owner), encoding='utf-8')
    assert lock_available(tmp_path)
    with running_lock(tmp_path) as recovered:
        assert recovered == os.getpid()
        assert not lock_available(tmp_path)
    assert not lock.exists()


@pytest.mark.skipif(os.name != 'nt', reason='Windows guarded lock creation')
def test_windows_exit_during_lock_write_does_not_block_retry(tmp_path):
    from pdf_enhancer.job_lock import running_lock

    code = """
import json, os, sys
from pathlib import Path
from pdf_enhancer.job_lock import running_lock
def interrupt(owner, stream):
    stream.write('{')
    stream.flush()
    os._exit(47)
json.dump = interrupt
with running_lock(Path(sys.argv[1])):
    raise AssertionError('write was not interrupted')
"""
    result = subprocess.run([sys.executable, '-B', '-c', code, str(tmp_path)], timeout=10)
    assert result.returncode == 47
    with running_lock(tmp_path):
        assert json.loads((tmp_path/'running.lock').read_text(encoding='utf-8'))['pid'] == os.getpid()
    assert {p.name for p in tmp_path.iterdir()} == {'running.lock.guard'}


@pytest.mark.skipif(os.name != 'nt', reason='Windows process access restrictions')
def test_windows_unverifiable_owner_keeps_lock(tmp_path, monkeypatch):
    from pdf_enhancer import job_lock

    lock = tmp_path/'running.lock'
    write_lock(lock, os.getpid())
    before = lock.read_bytes()
    monkeypatch.setattr(job_lock, '_windows_creation_time', lambda pid: None)
    assert not job_lock.lock_available(tmp_path)
    with pytest.raises(FileExistsError):
        with job_lock.running_lock(tmp_path):
            pytest.fail('Unknown owner was replaced')
    assert lock.read_bytes() == before


@pytest.mark.skipif(os.name != 'nt', reason='Windows denies deletion of an open file')
def test_windows_cache_probe_does_not_break_owner_release(tmp_path, monkeypatch):
    from pathlib import Path
    from pdf_enhancer.job_lock import running_lock, lock_available

    opened = threading.Event()
    finish = threading.Event()
    lock = tmp_path/'running.lock'

    def read(path, **kwargs):
        with path.open('r', **kwargs) as stream:
            opened.set()
            assert finish.wait(5)
            return stream.read()

    monkeypatch.setattr(Path, 'read_text', read)
    with ThreadPoolExecutor(1) as pool:
        with running_lock(tmp_path):
            probe = pool.submit(lock_available, tmp_path)
            assert opened.wait(5)
            threading.Timer(0.15, finish.set).start()
        assert not probe.result(timeout=5)
    assert not lock.exists()


@pytest.mark.skipif(os.name != 'nt', reason='Windows process handles and file locks')
def test_windows_killed_owner_and_two_recovery_contenders(tmp_path):
    from pdf_enhancer.job_lock import running_lock, lock_available

    code = """
import sys
from pathlib import Path
from pdf_enhancer.job_lock import running_lock
print('ready', flush=True)
sys.stdin.readline()
try:
    with running_lock(Path(sys.argv[1])) as recovered:
        print(f'won {recovered}', flush=True)
        sys.stdin.readline()
except FileExistsError:
    print('busy', flush=True)
"""
    def start():
        return subprocess.Popen([sys.executable, '-B', '-c', code, str(tmp_path)],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def send(proc):
        proc.stdin.write('go\n')
        proc.stdin.flush()

    lock = tmp_path/'running.lock'
    with start() as owner:
        try:
            send(owner)
            assert owner.stdout.readline().strip() == 'ready'
            assert owner.stdout.readline().strip() == 'won None'
            before = lock.read_bytes()
            with pytest.raises(FileExistsError, match='active process'):
                with running_lock(tmp_path):
                    pytest.fail('Concurrent writer entered')
            assert lock.read_bytes() == before
        finally:
            owner.kill()
            owner.wait(timeout=10)
        assert lock.exists() and lock_available(tmp_path)
        with start() as one, start() as two, ThreadPoolExecutor(2) as pool:
            contenders = (one, two)
            try:
                for proc in contenders:
                    assert proc.stdout.readline().strip() == 'ready'
                for proc in contenders:
                    send(proc)
                results = [pool.submit(p.stdout.readline) for p in contenders]
                messages = [result.result(timeout=10).strip() for result in results]
                assert sorted(messages) == ['busy', f'won {owner.pid}']
                winner = contenders[messages.index(f'won {owner.pid}')]
                assert json.loads(lock.read_text(encoding='utf-8'))['pid'] == winner.pid
                assert not lock_available(tmp_path)
                send(winner)
                assert all(p.wait(timeout=10) == 0 for p in contenders)
            finally:
                for proc in contenders:
                    if proc.poll() is None:
                        proc.kill()
    assert not lock.exists()


@pytest.mark.skipif(os.name != 'posix', reason='flock is POSIX-only')
def test_concurrent_recovery_keeps_the_winners_new_lock(tmp_path, monkeypatch):
    import fcntl

    work = tmp_path/'work'
    lock = work/'running.lock'
    guard = work/'running.lock.guard'
    dead_pid = os.getpid() + 1
    write_lock(lock, dead_pid)
    source = document(tmp_path/'source.pdf', ('native',))
    start = threading.Barrier(3)
    entered = threading.Event()
    finish = threading.Event()
    probes = []
    os_kill = os.kill

    def probe(pid, signal):
        if pid != dead_pid:
            return os_kill(pid, signal)
        probes.append(pid)
        assert signal == 0
        with guard.open('a') as contender:
            with pytest.raises(BlockingIOError):
                fcntl.flock(contender, fcntl.LOCK_EX | fcntl.LOCK_NB)
        raise ProcessLookupError

    monkeypatch.setattr(os, 'kill', probe)

    def hold_winning_job(event):
        if event.get('stage') == 'preflight':
            entered.set()
            assert finish.wait(10)

    def run(name):
        start.wait(timeout=5)
        try:
            return run_document(source, tmp_path/name, Options(), work_dir=work, event_callback=hold_winning_job)
        except FileExistsError as exc:
            return exc

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run, name) for name in ('one', 'two')]
        try:
            start.wait(timeout=5)
            done, pending = wait(futures, timeout=10, return_when=FIRST_COMPLETED)
            assert len(done) == len(pending) == 1
            assert isinstance(next(iter(done)).result(), FileExistsError)
            assert entered.wait(2)
            assert json.loads(lock.read_text(encoding='utf-8'))['pid'] == os.getpid()
            assert probes == [dead_pid]
        finally:
            finish.set()
        assert next(iter(pending)).result(timeout=10)['status'] == 'ok'
    assert not lock.exists()
    assert sum((tmp_path/name).is_dir() for name in ('one', 'two')) == 1


@pytest.mark.skipif(os.name != 'posix', reason='flock is POSIX-only')
def test_worker_reopens_guard_removed_by_manual_cleanup(tmp_path):
    import select
    from pdf_enhancer import paths

    job = paths.default_job_dir('a'*64)
    (job/'cache').mkdir(parents=True)
    # Stop a separate worker after open but before flock, then retire its inode.
    code = """
import fcntl, sys
from pathlib import Path
from pdf_enhancer import job_lock
work = Path(sys.argv[1])
original = fcntl.flock
def wait_before_lock(fd, mode):
    fcntl.flock = original
    print('opened', flush=True)
    assert sys.stdin.readline().strip() == 'resume'
    original(fd, mode)
fcntl.flock = wait_before_lock
with job_lock.running_lock(work):
    assert (work/'running.lock.guard').is_file()
    assert (work/'running.lock').is_file()
"""
    with subprocess.Popen([sys.executable, '-B', '-c', code, str(job)],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        try:
            assert select.select([proc.stdout], [], [], 10)[0]
            assert proc.stdout.readline().strip() == 'opened'
            assert paths.clean_jobs(0) == (1, [])
            assert not job.exists()
            proc.communicate('resume\n', timeout=10)
            assert proc.returncode == 0
        finally:
            if proc.poll() is None:
                proc.kill()
    assert not (job/'running.lock').exists()
