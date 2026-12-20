"""Cooperative controls: never interrupt an operation that owns a child process."""
import threading


class TaskCancelled(Exception):
    """A cancellation observed before the publication boundary."""


class TaskControl:
    def __init__(self, *, require_publish_permission=False):
        self._condition = threading.Condition()
        self._paused = False
        self._cancelled = False
        self._publishing = False
        self._awaiting_permission = False
        self._permission = not require_publish_permission

    def request(self, command: str) -> bool:
        if command not in {'pause', 'resume', 'cancel', 'publish'}:
            raise ValueError('Unknown task control command')
        with self._condition:
            if self._publishing or self._cancelled:
                return False
            if command == 'cancel':
                self._cancelled = True
            elif command == 'publish':
                if not self._awaiting_permission:
                    raise ValueError('Publication permission arrived before the publication boundary')
                self._permission = True
            else:
                self._paused = command == 'pause'
            self._condition.notify_all()
            return True

    def checkpoint(self, notify):
        with self._condition:
            if self._publishing:
                return
            announced = False
            while True:
                if self._cancelled:
                    raise TaskCancelled('Cancelled at a safe boundary; output not published')
                if not self._paused:
                    if announced:
                        notify('running')
                    return
                if not announced:
                    announced = True
                    notify('paused')
                    # A synchronous observer may already have resumed/cancelled.
                    continue
                self._condition.wait()

    def begin_publish(self, notify):
        self.checkpoint(notify)
        with self._condition:
            self._awaiting_permission = True
        notify('publish_ready')
        with self._condition:
            while True:
                self.checkpoint(notify)
                if self._permission:
                    self._publishing = True
                    break
                self._condition.wait()
        notify('publishing')
