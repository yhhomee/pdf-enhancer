"""Expire only completed, single-use desktop worker directories."""
import json
from pathlib import Path
import re
import stat
import tempfile
import time

from pdf_enhancer.runtime import protected_root
from .jobs import MAX_EVENT_BYTES, VERSION


def default_session_root():
    return Path(tempfile.gettempdir()).resolve()/'pdf-enhancer'/'desktop'


def mark_closed(folder, job_id):
    # An abnormal exit may leave no terminal event or result.
    try:
        with (folder/'.closed').open('x', encoding='ascii') as stream:
            stream.write(job_id)
    except OSError:
        pass  # Unconfirmed sessions are retained.


def _finished(folder, names):
    request = json.loads((folder/'request.json').read_text(encoding='utf-8'))
    if not isinstance(request, dict) or request.get('version') != VERSION:
        return False
    job_id = request.get('job_id')
    if not isinstance(job_id, str) or not re.fullmatch('[0-9a-f]{32}', job_id):
        return False
    if '.closed' in names:
        return (folder/'.closed').read_text(encoding='ascii') == job_id
    # Previous releases wrote the terminal event after result.json.
    if request.get('requires_close_marker') or not {'result.json','events.jsonl'} <= names:
        return False
    with (folder/'events.jsonl').open('rb') as stream:
        stream.seek(max(0, stream.seek(0, 2)-MAX_EVENT_BYTES))
        lines = stream.read(MAX_EVENT_BYTES).splitlines()
    event = json.loads(lines[-1]) if lines else None
    return isinstance(event, dict) and event.get('type')=='finished' and event.get('job_id')==job_id


def _ordinary_directory(path):
    return not path.is_symlink() and not path.is_junction() and path.is_dir()


def _expire(folder, cutoff):
    if not re.fullmatch('[0-9a-f]{32}', folder.name) or not _ordinary_directory(folder):
        return
    old = folder.stat(follow_symlinks=False)
    if not stat.S_ISDIR(old.st_mode) or old.st_mtime >= cutoff:
        return
    files = list(folder.iterdir())
    names = {p.name for p in files}
    if not names <= {'request.json','events.jsonl','stderr.log','result.json','.closed'}:
        return
    for path in files:
        info = path.stat(follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or path.is_junction() or info.st_mtime >= cutoff:
            return
    if not files:
        folder.rmdir()
        return
    if 'request.json' not in names or not _finished(folder, names):
        return
    current = folder.stat(follow_symlinks=False)
    if old.st_ino != current.st_ino or old.st_mtime_ns != current.st_mtime_ns:
        return
    for path in files:
        path.unlink()
    folder.rmdir()


def expire_sessions(days):
    if type(days) is not int or days < 1:
        raise ValueError('Invalid retention days')
    cutoff = time.time() - days*86400
    root = default_session_root()
    if root.is_relative_to(protected_root()) or not _ordinary_directory(root.parent):
        return
    for parent in (root, root/'previews'):
        try:
            if not _ordinary_directory(root) or not _ordinary_directory(parent):
                continue
            for folder in parent.iterdir():
                try:
                    _expire(folder, cutoff)
                except (OSError, ValueError):
                    continue
        except OSError:
            continue
