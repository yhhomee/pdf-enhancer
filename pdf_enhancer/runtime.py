"""Resource and process boundaries for source runs and onedir installations."""
from pathlib import Path
import subprocess
import sys
from . import worker_entry

PROJECT_ROOT = Path(__file__).resolve().parents[1]
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def frozen():
    return getattr(sys, 'frozen', False)


def child_stdin():
    # AppContainer can deny NUL. run() closes this private pipe without sending data.
    return subprocess.PIPE if sys.platform == 'win32' and frozen() else subprocess.DEVNULL


def resource_root() -> Path:
    return Path(sys._MEIPASS) if frozen() else PROJECT_ROOT


def protected_root() -> Path:
    if not frozen():
        return PROJECT_ROOT
    program = Path(sys.executable).resolve()
    folder = program.parent
    if sys.platform == 'win32' and program.name.lower() == 'pdf-worker.exe' and folder.name.lower() == '_internal':
        return folder.parent
    if sys.platform == 'darwin' and folder.parts[-2:] == ('Contents', 'MacOS'):
        return folder.parent.parent
    return folder


def check_destination(path: Path, *, output=False):
    root = protected_root()
    path = path.resolve()
    if not path.is_relative_to(root):
        return
    if frozen():
        raise ValueError('Choose a directory outside the application installation')
    if not output:
        raise ValueError('Work and session directories must be outside the shared project folder')
    if not path.is_relative_to(root/'outputs'):
        raise ValueError('Project deliverables must be inside outputs; choose an external directory otherwise')


def worker_command(mode: str, path: Path) -> list[str]:
    if frozen():
        if sys.platform == 'win32':
            program = protected_root()/'_internal/pdf-worker.exe'
        else:
            program = Path(sys.executable).resolve()
        return [str(program), mode, str(path)]
    if mode == worker_entry.DESKTOP:
        return [sys.executable, '-B', '-m', 'pdf_enhancer.desktop_worker', str(path)]
    # The CLI may run from a directory where the source package is not importable.
    return [sys.executable, '-B', worker_entry.__file__, mode, str(path)]
