"""Exclusive per-document work lock and conservative stale-owner recovery."""
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
import errno
import json
import os
from pathlib import Path


POSIX = os.name == 'posix'
WINDOWS = os.name == 'nt'


if WINDOWS:
    import ctypes
    from ctypes import wintypes
    import msvcrt

    _kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    _kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _kernel.OpenProcess.restype = wintypes.HANDLE
    _kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    _kernel.WaitForSingleObject.restype = wintypes.DWORD
    _kernel.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    _kernel.CloseHandle.argtypes = (wintypes.HANDLE,)


def _windows_creation_time(pid: int) -> int | None:
    """Return the live process's FILETIME, zero for an exited PID, None if uncertain."""
    if not 0 < pid <= 0xffffffff:
        return None
    # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION. Never signal a Windows PID.
    handle = _kernel.OpenProcess(0x100000 | 0x1000, False, pid)
    if not handle:
        return 0 if ctypes.get_last_error() == 87 else None  # ERROR_INVALID_PARAMETER
    try:
        state = _kernel.WaitForSingleObject(handle, 0)
        if state == 0:  # WAIT_OBJECT_0, including an exited process with open handles
            return 0
        if state != 258:  # WAIT_TIMEOUT
            return None
        times = [wintypes.FILETIME() for _ in range(4)]
        if not _kernel.GetProcessTimes(handle, *times):
            return None
        return (times[0].dwHighDateTime << 32 | times[0].dwLowDateTime) or None
    finally:
        _kernel.CloseHandle(handle)


@contextmanager
def _guard(path: Path, *, probe=False, create_dir=False):
    if not (WINDOWS or POSIX):
        yield
        return
    for _ in range(8):
        if path.parent.is_symlink() or path.parent.is_junction() or path.is_symlink() or path.is_junction():
            raise FileExistsError(errno.EEXIST, 'Unsafe running.lock.guard', path)
        try:
            stream = path.open('rb' if probe else 'a+b')
        except FileNotFoundError:
            # A manual cleanup may remove the directory between mkdir and open.
            if not create_dir:
                raise
            path.parent.mkdir(parents=True, exist_ok=True)
            continue
        with stream:
            if WINDOWS:
                stream.seek(0)
                mode = msvcrt.LK_NBLCK if probe else msvcrt.LK_LOCK
                msvcrt.locking(stream.fileno(), mode, 1)
                try:
                    yield
                finally:
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                return
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX)
            # An open descriptor may refer to a guard retired while we waited.
            try:
                current = path.stat(follow_symlinks=False)
            except FileNotFoundError:
                if create_dir:
                    continue
                raise
            if not os.path.samestat(os.fstat(stream.fileno()), current):
                if create_dir:
                    continue
                raise FileNotFoundError(errno.ENOENT, 'Replaced guard', path)
            yield
            return
    raise FileExistsError(errno.EEXIST, 'Work directory kept changing', path)


def remove_empty_job(work: Path):
    """Only retire a lone, empty guard after successful manual cleanup."""
    guard = work/'running.lock.guard'
    if (not (WINDOWS or POSIX) or work.is_symlink() or work.is_junction()
            or guard.is_symlink() or not guard.is_file()):
        return
    # POSIX waiters recheck the inode. Windows denies unlink of an open guard.
    with _guard(guard, probe=True) if POSIX else nullcontext():
        if list(work.iterdir()) == [guard] and guard.stat().st_size == 0:
            guard.unlink()
            work.rmdir()


def _create_lock(path: Path):
    owner = {'pid': os.getpid(), 'started': datetime.now(timezone.utc).isoformat()}
    if WINDOWS:
        if os.path.lexists(path):
            raise FileExistsError(errno.EEXIST, 'Work directory already locked', path)
        created = _windows_creation_time(owner['pid'])
        if created:
            owner['created_100ns'] = created
        # An interrupted write must not leave a malformed running.lock. On Windows
        # rename is exclusive, so a concurrent legacy writer cannot be overwritten.
        # Only the guard owner writes this staging file. Discard a partial write
        # from a killed predecessor without following or truncating links.
        pending = path.with_name('running.lock.pending')
        if pending.is_symlink() or pending.is_junction():
            raise FileExistsError(errno.EEXIST, 'Unsafe running.lock.pending', pending)
        pending.unlink(missing_ok=True)
        stream = pending.open('x', encoding='utf-8')
        try:
            with stream:
                json.dump(owner, stream)
            pending.rename(path)
        finally:
            pending.unlink(missing_ok=True)
        return
    stream = path.open('x', encoding='utf-8')
    try:
        with stream:
            json.dump(owner, stream)
    except OSError:
        path.unlink(missing_ok=True)
        raise


def _dead_owner(path: Path) -> int | None:
    """Read-only probe. Unknown or unparseable owners are never reclaimed."""
    if not (POSIX or WINDOWS):
        return None
    try:
        if path.is_symlink() or not path.is_file():
            return None
        owner = json.loads(path.read_text(encoding='utf-8'))
        pid = owner.get('pid') if isinstance(owner, dict) else None
        if type(pid) is not int or pid <= 0:
            return None
        datetime.fromisoformat(owner.get('started'))
    except (OSError, ValueError, TypeError):
        return None

    if WINDOWS:
        recorded = owner.get('created_100ns')
        if 'created_100ns' in owner and (type(recorded) is not int or not 0 < recorded < 2**64):
            return None
        created = _windows_creation_time(pid)
        if created is None:
            return None
        if created == 0 or (recorded is not None and recorded != created):
            return pid
        # Legacy locks have no creation time. A live PID must be respected.
        raise FileExistsError(errno.EEXIST, f'active process (PID {pid}) owns running.lock', path)

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return pid
    except PermissionError:
        pass  # The process exists, but the current user cannot signal it.
    except (OSError, OverflowError):
        return None
    raise FileExistsError(errno.EEXIST, f'active process (PID {pid}) owns running.lock', path)


def lock_available(work: Path) -> bool:
    lock = work/'running.lock'
    try:
        if WINDOWS and os.path.lexists(lock) and (work/'running.lock.guard').exists():
            # A Windows reader would otherwise prevent the owner from unlinking.
            # Do not create guards for legacy jobs or wait on a busy guard.
            with _guard(work/'running.lock.guard', probe=True):
                return _dead_owner(lock) is not None
        return not os.path.lexists(lock) or _dead_owner(lock) is not None
    except OSError:
        return False


@contextmanager
def running_lock(work: Path, *, expected_mtime_ns: int | None = None):
    lock = work/'running.lock'
    guard = work/'running.lock.guard'
    recovered_pid = None
    # Creating the first guard changes the directory timestamp itself.
    before_guard = None
    if expected_mtime_ns is not None and (POSIX or WINDOWS) and not guard.exists():
        before_guard = work.stat().st_mtime_ns
    with _guard(guard, create_dir=expected_mtime_ns is None):
        if expected_mtime_ns is not None:
            modified = before_guard if before_guard is not None else work.stat().st_mtime_ns
            if modified != expected_mtime_ns:
                raise FileExistsError('Work directory changed before cleanup')
        try:
            _create_lock(lock)
        except FileExistsError:
            recovered_pid = _dead_owner(lock)
            if recovered_pid is None:
                raise
            lock.unlink()
            _create_lock(lock)
    try:
        yield recovered_pid
    finally:
        with _guard(guard):
            lock.unlink()
