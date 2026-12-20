"""Machine-local completion records, separate from user-selected deliverables."""
from pathlib import Path
from .cache import fingerprint


def delivery_record_path(work: Path, destination: Path) -> Path:
    key = fingerprint(str(Path(destination).absolute()))
    return Path(work).expanduser().resolve()/'deliveries'/(key+'.json')


def directory_identity(path: Path) -> dict:
    stat = path.stat()
    return {'device':stat.st_dev,'inode':stat.st_ino}
