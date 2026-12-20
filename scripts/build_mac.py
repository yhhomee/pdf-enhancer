"""Build the local arm64 desktop app with the separate, preinstalled build tools."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from pdf_enhancer.distribution import build_root, check_dependencies, deliver, make_archive, target


def main():
    project = PROJECT
    base = build_root(project)
    deps = base/'build-deps'
    dest = target(project, 'macos-arm64')
    if deps.is_symlink() or not deps.resolve().is_relative_to(base):
        raise SystemExit(f'构建依赖目录不能通过链接重定向：{deps}')
    if not (deps/'PyInstaller').is_dir():
        raise SystemExit(f'缺少构建依赖，请检查 {deps}')
    check_dependencies(project, deps)
    with TemporaryDirectory(prefix='build-', dir=base) as folder:
        staging = Path(folder)
        env = dict(os.environ, PYTHONPATH=str(deps), PYTHONNOUSERSITE='1',
                   PYTHONDONTWRITEBYTECODE='1', PYINSTALLER_CONFIG_DIR=str(staging/'cache'))
        subprocess.run([sys.executable, '-B', '-m', 'PyInstaller',
                        '--workpath', staging/'work', '--distpath', staging/'dist',
                        project/'scripts/pdf-enhancer-mac.spec'], cwd=project, env=env, check=True)
        app = staging/'dist'/'PDF 处理工具.app'
        subprocess.run(['codesign', '--verify', '--deep', '--strict', app], check=True)
        for path in app.rglob('*'):
            if path.is_symlink() and not path.resolve(strict=True).is_relative_to(app):
                raise ValueError(f'应用内链接指向包外：{path}')
        archive = make_archive(project, app, 'macOS-arm64')
        deliver(staging/'release'/app.name, archive, dest)
    print(f'已生成 {dest}')


if __name__ == '__main__':
    main()
