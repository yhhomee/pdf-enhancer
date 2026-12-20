"""Machine-local job storage. Only the default tree is eligible for expiry."""
from contextlib import contextmanager
from dataclasses import dataclass
import errno
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time

from .cache import write_json
from .job_lock import lock_available, remove_empty_job, running_lock


def _local_root():
    if sys.platform == 'darwin':
        root = Path.home()/'Library'/'Caches'
    elif sys.platform == 'win32':
        root = Path(os.environ.get('LOCALAPPDATA') or Path.home()/'AppData'/'Local')
    else:
        root = Path.home()/'.cache'
    return root/'pdf-enhancer'


def default_jobs_root() -> Path:
    return _local_root()/'jobs'


def default_job_dir(input_sha256: str) -> Path:
    if not re.fullmatch('[0-9a-f]{64}', input_sha256):
        raise ValueError('Invalid input SHA-256')
    return default_jobs_root()/input_sha256


def _retention_path():
    if sys.platform == 'darwin':
        return Path.home()/'Library'/'Application Support'/'pdf-enhancer'/'retention.json'
    return _local_root()/'retention.json'


def _read_days(path):
    try:
        days = json.loads(path.read_text(encoding='utf-8'))
        if type(days) is int and 1 <= days <= 3650:
            return days
    except (OSError, ValueError):
        pass


def _legacy_days():
    if sys.platform == 'darwin':
        path = _local_root()/'retention.json'
        if not path.is_symlink() and path.is_file():
            return _read_days(path)


def retention_days():
    return _read_days(_retention_path()) or _legacy_days() or 30


def save_retention_days(days):
    if type(days) is not int or not 1 <= days <= 3650:
        raise ValueError('Invalid retention days')
    path = _retention_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, days)


def _job_dirs():
    root = default_jobs_root()
    if any(p.is_symlink() or p.is_junction() for p in (root, root.parent)) or not root.exists():
        return []
    return list(root.iterdir())


def _finder_file(path):
    return path.name == '.DS_Store' and not path.is_symlink() and path.is_file()


def _only_remnants(job):
    """The caller has checked the lock owner or holds running.lock."""
    for path in job.iterdir():
        if path.is_symlink() or path.is_junction():
            return False
        if path.name == 'running.lock' or _finder_file(path):
            continue
        if path.name == 'running.lock.guard' and path.is_file() and path.stat().st_size == 0:
            continue
        if path.name == 'deliveries' and path.is_dir() and all(map(_finder_file, path.iterdir())):
            continue
        return False
    return True


@dataclass(frozen=True)
class _JobSnapshot:
    modified_ns: int
    targets: dict[Path, tuple[int, int, int]]


def _cleanup_snapshot(job, *, manual, locked=False) -> _JobSnapshot | None:
    if (not re.fullmatch('[0-9a-f]{64}', job.name)
            or any(p.is_symlink() or p.is_junction() for p in (job.parent.parent, job.parent, job, job/'running.lock.guard'))
            or not job.is_dir() or (not locked and not lock_available(job))):
        return None
    modified = job.stat().st_mtime_ns
    # Compare the target directories themselves, unaffected by our own lock files.
    targets = {}
    for path in (job/'cache', job/'runs'):
        if not path.is_symlink() and not path.is_junction() and path.is_dir():
            info = path.stat(follow_symlinks=False)
            targets[path] = (info.st_dev, info.st_ino, info.st_mtime_ns)
    records = job/'deliveries'
    if manual and not records.is_symlink() and not records.is_junction() and records.is_dir():
        for path in records.iterdir():
            if re.fullmatch(r'[0-9a-f]{64}\.json', path.name) and not path.is_symlink() and path.is_file():
                info = path.stat(follow_symlinks=False)
                targets[path] = (info.st_dev, info.st_ino, info.st_mtime_ns)
    if targets or (manual and _only_remnants(job)):
        return _JobSnapshot(modified, targets)
    return None


@dataclass(frozen=True)
class CacheStats:
    jobs: dict[str, _JobSnapshot]
    files: int
    size_bytes: int
    total_bytes: int
    skipped: int = 0
    remnants: bool = False

    @property
    def documents(self):
        return len(self.jobs)


def cache_stats() -> CacheStats:
    """Measure regular files under jobs, excluding Finder's folder metadata."""
    jobs = {}
    files = size = total = skipped = 0

    def scan(path, cleanable=False):
        nonlocal job_files, job_size, job_total
        with os.scandir(path) as entries:
            for entry in entries:
                if entry.is_file(follow_symlinks=False):
                    if entry.name == '.DS_Store':
                        continue
                    length = entry.stat(follow_symlinks=False).st_size
                    job_total += length
                    if cleanable or Path(entry.path) in targets:
                        job_size += length
                        job_files += 1
                elif entry.is_dir(follow_symlinks=False) and not entry.is_junction():
                    child = Path(entry.path)
                    scan(child, cleanable or child in targets)

    entries = _job_dirs()
    for job in entries:
        try:
            if job.is_symlink() or job.is_junction() or _finder_file(job):
                continue
            if job.is_file():
                total += job.stat(follow_symlinks=False).st_size
                continue
            if not job.is_dir():
                continue
            snapshot = _cleanup_snapshot(job, manual=True)
            targets = snapshot.targets if snapshot else {}
            job_files = job_size = job_total = 0
            scan(job)
            if snapshot is not None and _cleanup_snapshot(job, manual=True) != snapshot:
                skipped += 1
                continue
        except OSError:
            skipped += 1
            continue
        total += job_total
        if snapshot is None:
            continue
        jobs[job.name] = snapshot
        files += job_files
        size += job_size
    root = default_jobs_root()
    remnants = False
    if not any(p.is_symlink() or p.is_junction() for p in (root, root.parent)):
        remnants = ((root.is_dir() and not entries) or _finder_file(root/'.DS_Store')
                     or _finder_file(root.parent/'.DS_Store') or _legacy_days() is not None)
    return CacheStats(jobs, files, size, total, skipped, remnants)


def cache_size_bytes() -> int:
    return cache_stats().size_bytes


@contextmanager
def _empty_path_cleanup():
    """A busy or repopulated directory does not invalidate data already removed."""
    try:
        yield
    except (FileNotFoundError, PermissionError):
        pass
    except OSError as exc:
        if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST, errno.EBUSY):
            raise


def _remove_finder_file(folder):
    path = folder/'.DS_Store'
    if _finder_file(path):
        path.unlink()


def _clean_root():
    root = default_jobs_root()
    if any(p.is_symlink() or p.is_junction() for p in (root, root.parent)):
        return
    if days := _legacy_days():
        # Keep the old preference until the new settings file is safely stored.
        if not os.path.lexists(_retention_path()):
            save_retention_days(days)
        if not _retention_path().is_symlink() and _read_days(_retention_path()) is not None:
            (root.parent/'retention.json').unlink(missing_ok=True)
    _remove_finder_file(root.parent)
    if root.is_dir():
        _remove_finder_file(root)
        with _empty_path_cleanup():
            root.rmdir()


def clean_jobs(days: int, *, preview: CacheStats | None = None) -> tuple[int, list[str]]:
    """Only explicit manual cleanup (zero days) removes delivery records."""
    if type(days) is not int or days < 0:
        raise ValueError('Invalid retention days')
    cutoff = time.time_ns() - days*86400*1_000_000_000 if days else None
    count, warnings = 0, []
    try:
        jobs = _job_dirs()
    except OSError as exc:
        return 0, [f'无法读取缓存目录：{exc}']
    for job in jobs:
        try:
            snapshot = _cleanup_snapshot(job, manual=days == 0)
            if snapshot is None:
                continue
            if cutoff is not None and snapshot.modified_ns > cutoff:
                continue
            if preview is not None and snapshot != preview.jobs.get(job.name):
                continue
            with running_lock(job, expected_mtime_ns=snapshot.modified_ns):
                current = _cleanup_snapshot(job, manual=days == 0, locked=True)
                if current is None or current.targets != snapshot.targets:
                    continue
                for path in current.targets:
                    if path.parent == job:
                        shutil.rmtree(path)
                    else:
                        path.unlink()
                records = job/'deliveries'
                if days == 0 and not records.is_symlink() and not records.is_junction() and records.is_dir():
                    with _empty_path_cleanup():
                        _remove_finder_file(records)
                        records.rmdir()
                if days == 0:
                    _remove_finder_file(job)
            if days == 0:
                if current.targets:
                    with _empty_path_cleanup():
                        remove_empty_job(job)
                else:
                    remove_empty_job(job)
            count += 1
        except (FileExistsError, FileNotFoundError):
            continue
        except OSError as exc:
            warnings.append(f'未能清理缓存 {job.name[:8]}：{exc}')
    if days == 0:
        try:
            _clean_root()
        except OSError as exc:
            warnings.append(f'未能清理缓存目录：{exc}')
    return count, warnings
