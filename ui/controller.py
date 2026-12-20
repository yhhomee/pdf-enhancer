"""Asynchronous process ownership; all PDF work and output hashing stay in workers."""
from dataclasses import asdict
import json
from pathlib import Path
from uuid import uuid4
from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, Signal
from pdf_enhancer import runtime, worker_entry
from pdf_enhancer.pipeline import Options
from .sessions import default_session_root, mark_closed
from .jobs import VERSION, EventStream, create_request, result_directory


class JobController(QObject):
    event = Signal(dict)
    completed = Signal(dict)
    busy_changed = Signal(bool)
    diagnostic = Signal(str)
    control_changed = Signal(str)

    def __init__(self, parent=None, *, session_root=None, interpreter=None):
        super().__init__(parent)
        self.session_root = Path(session_root or default_session_root()).resolve()
        runtime.check_destination(self.session_root)
        self.interpreter = interpreter
        self.busy = False
        self.action = None
        self.request = None
        self._pending = None
        self._obsolete = False
        self._proc = None
        self.control_state = 'idle'
        self._desired = 'resume'
        self._publication_committed = False
        self._publish_waiting = False

    def _set_control_state(self, state):
        self.control_state = state
        self.control_changed.emit(state)

    def _send_control(self, command):
        if self._proc is None:
            return False
        self._control_sequence += 1
        row = {'version':VERSION, 'job_id':self.request['job_id'], 'seq':self._control_sequence, 'command':command}
        raw = (json.dumps(row)+'\n').encode('utf-8')
        if self._proc.write(raw) != len(raw):
            self._protocol_error = 'Unable to write worker control channel'
            self._proc.closeWriteChannel()
            return False
        return True

    def pause(self):
        if not self.busy or self.action not in {'inspect','process'} or self._publication_committed or self._desired == 'cancel':
            return False
        self._desired = 'pause'
        self._set_control_state('pause_requested')
        return self._send_control('pause')

    def resume(self):
        if not self.busy or self.action not in {'inspect','process'} or self._publication_committed or self._desired == 'cancel':
            return False
        self._desired = 'resume'
        self._set_control_state('running')
        sent = self._send_control('resume')
        if sent and self._publish_waiting:
            self._grant_publication()
        return sent

    def cancel(self):
        if not self.busy or self.action not in {'inspect','process'} or self._publication_committed:
            return False
        self._desired = 'cancel'
        self._set_control_state('cancel_requested')
        return self._send_control('cancel')

    def _grant_publication(self):
        if not self._publication_committed and self._send_control('publish'):
            self._publication_committed = True
            self._set_control_state('publishing')

    def _control_event(self, row):
        state = row['state']
        if state == 'publish_ready':
            self._publish_waiting = True
            if self._desired == 'resume':
                self._grant_publication()
        elif state == 'publishing':
            self._publication_committed = True
            self._set_control_state(state)
        elif self._desired != 'cancel':
            self._set_control_state(state)

    def inspect(self, source: Path, options: Options):
        if self.busy:
            if self.action != 'inspect':
                raise ValueError('A document is already processing')
            self._pending = (Path(source), options)
            self._obsolete = True
            return
        self._launch('inspect', source, options)

    def process(self, source: Path, options: Options, expected_hash: str, output_root: Path, *, work_dir=None):
        if self.busy:
            raise ValueError('A document is already processing')
        fields = {'expected_input_sha256': expected_hash,
                  'output_dir': str(result_directory(output_root, source))}
        if work_dir is not None:
            fields['work_dir'] = str(Path(work_dir).resolve())
        self._launch('process', source, options, **fields)

    def reconcile(self, request: dict, reason: str, *, issues=None):
        fields = {key: request[key] for key in ['expected_input_sha256', 'output_dir']}
        if 'work_dir' in request:
            fields['work_dir'] = request['work_dir']
        fields['recovery_reason'] = reason
        if issues:
            fields['recovery_issues'] = issues
        self._launch('reconcile', Path(request['source']), Options(**request['options']), **fields)

    def _launch(self, action, source, options, **fields):
        if action in {'inspect','process'}:
            fields['live_control'] = True
        folder = self.session_root/uuid4().hex
        streams = {}
        request = None
        try:
            path, request = create_request(folder, action, source, options, requires_close_marker=True, **fields)
            streams['stdout'] = (folder/'events.jsonl').open('ab')
            streams['stderr'] = (folder/'stderr.log').open('ab')
        except (OSError, ValueError) as exc:
            for stream in streams.values():
                try:stream.close()
                except OSError:pass
            if request is not None:
                mark_closed(folder, request['job_id'])
            self._pending = None
            self.busy = False
            self.action = None
            self.busy_changed.emit(False)
            self.completed.emit({'status':'failed', 'action':'process' if action=='reconcile' else action,
                                 'options':asdict(options), 'error':f'{type(exc).__name__}: {exc}',
                                 'diagnostic_directory':str(folder),
                                 'request':{'source':str(Path(source).resolve()), 'options':asdict(options)}})
            return
        self.request = request
        self.action = action
        self._folder = folder
        self._decoder = EventStream(request['job_id'])
        self._protocol_error = None
        self._terminal = None
        self._stderr_tail = ''
        self._obsolete = False
        self._desired = 'resume'
        self._publication_committed = False
        self._publish_waiting = False
        self._control_sequence = 0
        self._set_control_state('running' if action in {'inspect','process'} else 'idle')
        self._streams = streams
        proc = QProcess(self)
        self._proc = proc
        proc.setWorkingDirectory(str(folder if runtime.frozen() else runtime.PROJECT_ROOT))
        env = QProcessEnvironment.systemEnvironment()
        env.insert('PYTHONIOENCODING', 'utf-8')
        env.insert('PYTHONDONTWRITEBYTECODE', '1')
        proc.setProcessEnvironment(env)
        proc.readyReadStandardOutput.connect(lambda: self._read(proc, 'stdout'))
        proc.readyReadStandardError.connect(lambda: self._read(proc, 'stderr'))
        proc.finished.connect(lambda code, status: self._finish(proc, code, status))
        proc.errorOccurred.connect(lambda error: self._error(proc, error))
        if not self.busy:
            self.busy = True
            self.busy_changed.emit(True)
        program, *args = runtime.worker_command(worker_entry.DESKTOP, path)
        proc.start(str(self.interpreter or program), args)

    def _read(self, proc, channel):
        if proc is not self._proc:
            return
        raw = bytes(proc.readAllStandardOutput() if channel == 'stdout' else proc.readAllStandardError())
        if not raw:
            return
        try:
            self._streams[channel].write(raw)
            self._streams[channel].flush()
        except OSError as exc:
            # Keep draining the process even if its diagnostic volume is lost.
            self._protocol_error = f'Unable to write session log: {exc}'
            proc.closeWriteChannel()  # Wake a paused worker / publication gate via EOF.
        if channel == 'stderr':
            self._stderr_tail = (self._stderr_tail+raw.decode('utf-8', errors='replace'))[-16384:]
            if raw and not self._obsolete:
                self.diagnostic.emit(raw.decode('utf-8', errors='replace')[-4096:])
            return
        if self._protocol_error:
            return
        try:
            for row in self._decoder.feed(raw):
                if self._terminal is not None:
                    raise ValueError('Worker sent events after completion')
                if row['type'] == 'finished':
                    self._terminal = row
                if row['type'] == 'control_state':
                    self._control_event(row)
                if not self._obsolete:
                    self.event.emit(row)
        except ValueError as exc:
            self._protocol_error = str(exc)
            proc.closeWriteChannel()

    def _error(self, proc, error):
        if proc is self._proc and error == QProcess.ProcessError.FailedToStart:
            self._protocol_error = proc.errorString()
            self._finish(proc, -1, QProcess.ExitStatus.CrashExit)

    def _finish(self, proc, code, exit_status):
        if proc is not self._proc:
            return
        self._read(proc, 'stdout')
        self._read(proc, 'stderr')
        for stream in self._streams.values():
            try:stream.close()
            except OSError as exc:self._protocol_error = f'Unable to close session log: {exc}'
        try:
            self._decoder.finish()
        except ValueError as exc:
            self._protocol_error = str(exc)
        request = self.request
        action = self.action
        folder = self._folder
        self._proc = None
        proc.deleteLater()
        mark_closed(folder, request['job_id'])
        if self._obsolete and self._pending is not None:
            source, options = self._pending
            self._pending = None
            self._launch('inspect', source, options)
            return
        result = None
        try:
            candidate = json.loads((folder/'result.json').read_text(encoding='utf-8'))
            if (candidate['job_id'] != request['job_id'] or candidate['version'] != VERSION or
                candidate['action'] != action or candidate['options'] != json.loads(json.dumps(request['options']))):
                raise ValueError('Worker report does not match this request')
            result = candidate
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self._protocol_error = self._protocol_error or str(exc)
        good_exit = exit_status == QProcess.ExitStatus.NormalExit
        terminal_matches = (self._terminal is not None and result is not None and
                            self._terminal.get('status') == result.get('status'))
        healthy = (not self._protocol_error and good_exit and terminal_matches and
                   result is not None and code == {'ok':0, 'failed':1, 'cancelled':2}.get(result.get('status')))
        if action == 'process' and (not healthy or result.get('status') not in {'ok','cancelled'}):
            reason = self._protocol_error or (result or {}).get('error') or f'Worker exited {code} without a consistent completion message'
            self.event.emit({'type':'stage_started', 'stage':'reconcile', 'page_count':0})
            issues = result.get('report', {}).get('issues') if healthy else None
            self.reconcile(request, reason, issues=issues)
            return
        if not healthy:
            result = {'status':'failed', 'error':self._protocol_error or self._stderr_tail or f'Worker exited {code}'}
        if action == 'reconcile':
            result.update(action='process', recovered=result['status']=='ok')
            result['recovery_reason'] = request['recovery_reason']
            if result['status']!='ok':
                result['error'] = request['recovery_reason']+'; '+result.get('error','')
                if request.get('recovery_issues'):
                    result['report'] = {'issues': request['recovery_issues']}
        else:
            result['action'] = action
        result.update(diagnostic_directory=str(folder), request=request)
        self.busy = False
        self.action = None
        self._set_control_state('idle')
        self.busy_changed.emit(False)
        self.completed.emit(result)
