"""Build-time dependency checks and delivery for the two desktop packages."""
from importlib import metadata
import os
from pathlib import Path
import shutil
import subprocess
import sys

from packaging.requirements import Requirement


VERSION = '0.1.0'


def requirements(path):
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if line and not line.startswith('#'):
            req = Requirement(line)
            if req.marker is None or req.marker.evaluate():
                yield req


def check_dependencies(project, deps):
    for req in requirements(project/'requirements.txt'):
        if metadata.version(req.name) not in req.specifier:
            raise SystemExit(f'项目环境需要 {req}')
    for req in requirements(project/'requirements-build.txt'):
        dist = next(metadata.distributions(name=req.name, path=[str(deps)]), None)
        if not dist or dist.version not in req.specifier:
            raise SystemExit(f'请检查构建依赖 {req}：{deps}')


def build_root(project):
    """Create and return the project-local, non-redirected build directory."""
    root = Path(project).resolve() / 'build'
    if root.is_symlink() or (root.exists() and root.resolve() != root):
        raise SystemExit(f'构建目录不能通过链接重定向：{root}')
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


def ensure_build_path(project, path):
    """Require a PyInstaller path to stay below the project-local build root."""
    root = build_root(project)
    candidate = Path(path)
    if candidate.is_symlink() or not candidate.resolve().is_relative_to(root):
        raise SystemExit(f'构建路径必须位于项目 build/ 目录内：{candidate}')


def runtime_metadata(project):
    excluded = {'pytest', 'pluggy', 'iniconfig', 'pygments', 'setuptools'}
    return [req.name for req in requirements(project/'requirements.txt')
            if req.name.lower() not in excluded]


def target(project, platform):
    dest = project/'dist'/VERSION/platform
    for path in (project/'dist', dest.parent, dest):
        if path.is_symlink() or path.is_junction() or path.resolve() != path:
            raise SystemExit(f'不允许重定向成品路径：{path}')
    if os.path.lexists(dest):
        raise SystemExit(f'请先移走已有成品，避免覆盖：{dest}')
    return dest


def copy_notices(project, folder):
    shutil.copytree(project/'licenses', folder)
    prefix = Path(sys.base_prefix)
    python_license = next(p for p in (prefix/'LICENSE_PYTHON.txt', prefix/'LICENSE.txt',
                                      Path(os.__file__).parent/'LICENSE.txt') if p.is_file())
    shutil.copyfile(python_license, folder/'Python.txt')
    for name in runtime_metadata(project):
        dist = metadata.distribution(name)
        for entry in dist.files or ():
            if not entry.parts[0].endswith('.dist-info') and entry.parts[0] not in {'onnxruntime', 'cv2'}:
                continue
            if not entry.name.lower().startswith(('license', 'licence', 'notice', 'thirdparty',
                                                   'model_licenses', 'copying', 'copyright')):
                continue
            dest = folder/name/entry
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(dist.locate_file(entry), dest)


def make_archive(project, app, platform):
    # Only the app and notices enter the archive, never the PyInstaller work tree.
    root = app.parent.parent/'release'
    root.mkdir()
    app.rename(root/app.name)
    for name in ('LICENSE', 'THIRD_PARTY_LICENSES.md'):
        shutil.copyfile(project/name, root/name)
    copy_notices(project, root/'licenses')
    archive = root.parent/f'PDFEnhancer-{VERSION}-{platform}.zip'
    if platform == 'macOS-arm64':
        subprocess.run(['ditto', '-c', '-k', '--sequesterRsrc', root, archive], check=True)
    else:
        shutil.make_archive(str(archive.with_suffix('')), 'zip', root)
    return archive


def deliver(app, archive, dest):
    # Staging and the project can be on different drives.
    for path in (dest.parent.parent, dest.parent, dest):
        if path.is_symlink() or path.is_junction():
            raise SystemExit(f'不允许重定向成品路径：{path}')
    if os.path.lexists(dest):
        raise SystemExit(f'请先移走已有成品，避免覆盖：{dest}')
    dest.mkdir(parents=True)
    try:
        placed = shutil.copytree(app, dest/app.name, symlinks=True)
        if app.suffix == '.app':
            subprocess.run(['codesign', '--verify', '--deep', '--strict', placed], check=True)
        shutil.copy2(archive, dest/archive.name)
    except BaseException:
        if dest.is_dir() and not dest.is_symlink() and not dest.is_junction():
            shutil.rmtree(dest)
        raise
