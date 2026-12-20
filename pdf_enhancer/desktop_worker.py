"""Private UTF-8 JSONL worker for the desktop app. No Qt imports or shell."""
import contextlib
from dataclasses import asdict
import json
from pathlib import Path
import sys
import threading
from .control import TaskControl, TaskCancelled
from .cache import sha, write_json
from .inspector import inspect_document
from .pipeline import Options, run_document
from .runtime import check_destination
from .preflight import plan_pages
from ui.jobs import VERSION, MAX_EVENT_BYTES, reconcile_output


def read_controls(stream, control, job_id):
    """Read only control state here; business events are emitted by the main thread."""
    sequence = 0
    try:
        while True:
            line = stream.readline(MAX_EVENT_BYTES + 1)
            if not line:
                control.request('cancel')
                return
            if len(line) > MAX_EVENT_BYTES or not line.endswith(b'\n'):
                raise ValueError('Invalid or oversized control command')
            row = json.loads(line.decode('utf-8'))
            if (not isinstance(row, dict) or type(row.get('version')) is not int or row['version'] != VERSION or
                row.get('job_id') != job_id or type(row.get('seq')) is not int or row['seq'] != sequence + 1 or
                not isinstance(row.get('command'), str) or row['command'] not in {'pause','resume','cancel','publish'}):
                raise ValueError('Invalid control identity, sequence or command')
            sequence += 1
            control.request(row['command'])
    except (OSError, ValueError, UnicodeError) as exc:
        control.request('cancel')
        print(f'Control channel closed: {type(exc).__name__}: {exc}', file=sys.stderr, flush=True)


def execute(path: Path, stream, *, command_stream=None) -> int:
    path = Path(path).resolve()
    check_destination(path.parent)
    request = json.loads(path.read_text(encoding='utf-8'))
    job_id = request.get('job_id')
    if request.get('version') != VERSION or not isinstance(job_id, str) or not job_id:
        raise ValueError('Invalid desktop request identity')
    result = {'version': VERSION, 'job_id': job_id, 'action': request.get('action'), 'status': 'failed'}
    seq = 0
    page_count = 0
    def emit(row):
        nonlocal seq
        # The worker emits its terminal event only AFTER result.json is complete.
        if row['type'] == 'finished':
            return
        seq += 1
        value = {**row, 'version': VERSION, 'job_id': job_id, 'seq': seq}
        line = json.dumps(value, ensure_ascii=False, allow_nan=False)+'\n'
        if len(line.encode('utf-8')) > MAX_EVENT_BYTES:
            raise ValueError('Worker event exceeds size limit')
        stream.write(line)
        stream.flush()
    try:
        options = Options(**request['options'])
        result['options'] = asdict(options)
        source = Path(request['source']).expanduser().resolve()
        action = request['action']
        control = None
        if request.get('live_control') is True and action in {'inspect','process'}:
            control = TaskControl(require_publish_permission=action == 'process')
            # FileIO is unbuffered: an idle daemon must not hold stdin's buffered
            # reader lock during interpreter shutdown. QProcess owns the pipe.
            commands = command_stream if command_stream is not None else sys.stdin.buffer.raw
            threading.Thread(target=read_controls, args=(commands, control, job_id), daemon=True).start()
        def checkpoint():
            if control is not None:
                control.checkpoint(lambda state: emit({'type':'control_state', 'state':state, 'page_count':page_count}))
        if action == 'inspect':
            emit({'type':'stage_started', 'stage':'preflight', 'page_count':0})
            checkpoint()
            before = sha(source)
            inspection = inspect_document(source)
            if sha(source) != before:
                raise ValueError('Input file changed during inspection; inspect again')
            page_count = inspection['page_count']
            checkpoint()
            result.update(status='ok', inspection=inspection, input_sha256=before,
                          admission=plan_pages(inspection, options))
            emit({'type':'inspection_ready', 'page_count':page_count})
        elif action in {'process', 'reconcile'}:
            if not isinstance(request.get('expected_input_sha256'), str):
                raise ValueError('Processing requires the inspected input fingerprint')

            def verify_delivery(completed=None):
                verified = reconcile_output(request)
                if verified is None:
                    raise ValueError('No complete verified result for this task')
                if completed is not None:
                    # Cleanup warnings are recorded after the delivery snapshot is written.
                    verified['warnings'] = completed['warnings']
                return verified

            if action == 'process':
                report = run_document(source, Path(request['output_dir']), options,
                                      work_dir=request.get('work_dir'), event_callback=emit,
                                      expected_input_sha256=request['expected_input_sha256'], control=control,
                                      verify_delivery=verify_delivery)
                result['report'] = report
                page_count = report.get('page_count', 0)
                if report['status'] == 'cancelled':
                    raise TaskCancelled(report.get('error', 'Cancelled'))
                if report['status'] != 'ok':
                    raise RuntimeError(report.get('error', 'Processing failed'))
            else:
                report = verify_delivery()
            page_count = report['page_count']
            result.update(status='ok', report=report)
        else:
            raise ValueError('Unknown desktop worker action')
    except TaskCancelled as exc:
        result.update(status='cancelled', error=str(exc))
    except Exception as exc:
        result.update(status='failed', error=f'{type(exc).__name__}: {exc}')
    write_json(path.parent/'result.json', result)
    seq += 1
    # A write failure here cannot undo a completed publication. The GUI reconciles it.
    stream.write(json.dumps({'version':VERSION, 'job_id':job_id, 'seq':seq,
                             'type':'finished', 'page_count':page_count,
                             'status':result['status']}, ensure_ascii=False)+'\n')
    stream.flush()
    return {'ok':0, 'cancelled':2}.get(result['status'], 1)


def main(request: str | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
        wire = sys.stdout
        with contextlib.redirect_stdout(sys.stderr):
            return execute(Path(request if request is not None else sys.argv[1]), wire)
    except Exception as exc:
        print(f'{type(exc).__name__}: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
