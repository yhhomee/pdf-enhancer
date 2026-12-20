"""Session-only sequential batches over the existing single-process controller."""
from dataclasses import asdict, dataclass, field, replace
import json
from pathlib import Path
from PySide6.QtCore import QObject, QTimer, Signal
from .jobs import result_directory


@dataclass
class QueueItem:
    source: Path
    status: str = 'pending'
    inspection: dict | None = None
    result: dict | None = None
    settings: dict = field(default_factory=dict)
    options: object | None = None
    revision: int = 0


class QueueController(QObject):
    changed = Signal()
    busy_changed = Signal(bool)
    finished = Signal(dict)

    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.items = []
        self.batch = []
        self.position = 0
        self.busy = False
        self.paused = False
        self.cancelling = False
        self.active = None
        controller.completed.connect(self._completed)

    def add(self, paths):
        if self.busy or self.controller.busy:
            return 0
        retained = [item for item in self.items if item.status != 'ok']
        known = {item.source for item in retained}
        added = []
        for path in paths:
            source = Path(path).expanduser().resolve()
            if source.suffix.lower() == '.pdf' and source.is_file() and source not in known:
                added.append(QueueItem(source))
                known.add(source)
        if added:
            # Queue housekeeping never removes the published files themselves.
            self.items = retained + added
        self.changed.emit()
        return len(added)

    def remove(self, index):
        if self.busy or self.controller.busy or not 0 <= index < len(self.items) or self.items[index].status != 'pending':
            return False
        del self.items[index]
        self.changed.emit()
        return True

    def retry(self,item):
        if self.busy or self.controller.busy or item.status not in {'failed','cancelled','rejected'}:
            return None
        index = next((i for i, current in enumerate(self.items) if current is item), None)
        if index is None:
            return None
        new = QueueItem(item.source, settings=dict(item.settings))
        if item.status == 'cancelled':
            self.items[index] = new
        else:
            self.items.append(new)
        self.changed.emit()
        return new

    def start(self, options, output_root):
        if self.busy or self.controller.busy or not any(item.status == 'pending' for item in self.items):
            return False
        self.options = options
        self.batch = [item for item in self.items if item.status == 'pending']
        self.position = 0
        for item in self.batch:
            item.options = replace(options, **item.settings)
        self.output_root = Path(output_root).expanduser().absolute()
        if len(self.batch) > 1:
            self.output_root = result_directory(self.output_root, Path('批次'))
        self.busy = True
        self.paused = self.cancelling = False
        self.busy_changed.emit(True)
        self._advance()
        return True

    def pause(self):
        if not self.busy or self.cancelling:
            return False
        self.paused = True
        if self.controller.busy:
            self.controller.pause()
        self.changed.emit()
        return True

    def resume(self):
        if not self.busy or self.cancelling:
            return False
        self.paused = False
        if self.controller.busy:
            self.controller.resume()
        elif self.active is not None and self.active.inspection is not None:
            self._process_active()
        else:
            self._advance()
        self.changed.emit()
        return True

    def cancel(self):
        if not self.busy:
            return False
        self.cancelling = True
        self.paused = False
        for item in self.items:
            if item.status == 'pending':
                item.status = 'cancelled'
        if self.controller.busy:
            self.controller.cancel()  # False during committed publish: still wait for it.
        elif self.active is not None:
            self.active.status = 'cancelled'
            self.active = None
        self.changed.emit()
        QTimer.singleShot(0, self._advance)
        return True

    def _advance(self):
        if not self.busy or self.controller.busy or self.active is not None:
            return
        pending = next((item for item in self.batch if item.status == 'pending'), None)
        if pending is None:
            counts = {state:sum(item.status == state for item in self.batch)
                      for state in ['ok','failed','rejected','cancelled']}
            self.batch = []
            self.busy = False
            self.paused = False
            self.changed.emit()
            self.busy_changed.emit(False)
            self.finished.emit(counts)
            return
        if self.paused:
            self.changed.emit()
            return
        self.active = pending
        self.position += 1
        preview = pending.inspection
        # Only reuse this exact preview. The worker checks its SHA-256 before
        # running the core's full inspection and checks the input again at publication.
        if (preview and preview.get('status') == 'ok' and preview.get('admission',{}).get('allowed')
                and preview.get('input_sha256') and preview.get('request',{}).get('source') == str(pending.source)
                and preview.get('options') == json.loads(json.dumps(asdict(pending.options)))):
            self._process_active()
            return
        pending.inspection = None
        pending.status = 'checking'
        self.changed.emit()
        try:
            self.controller.inspect(pending.source, pending.options)
        except (OSError, ValueError) as exc:
            self._local_failure(exc)

    def _process_active(self):
        item = self.active
        item.status = 'processing'
        self.changed.emit()
        try:
            self.controller.process(item.source, item.options, item.inspection['input_sha256'], self.output_root)
        except (OSError, ValueError) as exc:
            self._local_failure(exc)

    def _local_failure(self, exc):
        self._settle({'status':'failed', 'action':'process', 'error':str(exc),
                      'request':{'source':str(self.active.source)}})

    def _completed(self, result):
        if not self.busy or self.active is None:
            return
        if result['action'] == 'inspect' and result['status'] == 'ok' and not self.cancelling:
            if not result['admission']['allowed']:
                self._settle({**result, 'status':'failed', 'error':'; '.join(result['admission']['errors'])}, status='rejected')
                return
            self.active.inspection = result
            if self.paused:
                self.active.status = 'paused'
                self.changed.emit()
            else:
                # Let the controller's completion slots finish before starting
                # another process (busy_changed(False) is not a queue boundary).
                QTimer.singleShot(0, self._continue_inspected)
            return
        if self.cancelling and result['action'] == 'inspect' and result['status'] == 'ok':
            result = {**result, 'status':'cancelled'}
        self._settle(result)

    def _continue_inspected(self):
        if self.busy and self.active is not None and not self.paused and not self.cancelling and not self.controller.busy:
            self._process_active()

    def _settle(self, result, *, status=None):
        self.active.result = result
        self.active.status = status or result['status']
        self.active = None
        self.changed.emit()
        QTimer.singleShot(0, self._advance)
