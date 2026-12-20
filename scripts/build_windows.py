"""Build the Windows x64 portable desktop folder with preinstalled tools."""
import os
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from pdf_enhancer.distribution import build_root, check_dependencies, deliver, make_archive, target

NAME = 'PDF 处理工具'


def make_icon(folder):
    from PIL import Image
    from PySide6.QtGui import QImage

    png = folder/'pdf-enhancer.png'
    if not QImage(str(PROJECT/'ui/pdf-enhancer.svg')).save(str(png)):
        raise SystemExit('无法渲染应用图标')
    icon = png.with_suffix('.ico')
    with Image.open(png) as image:
        image.save(icon, sizes=[(n,n) for n in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
    return icon


def main():
    if sys.platform != 'win32' or platform.machine() != 'AMD64' or sys.maxsize <= 2**32 or sys.version_info[:3] != (3,12,12):
        raise SystemExit('请使用 Windows x64 项目环境的 Python 3.12.12')
    base = build_root(PROJECT)
    deps = base/'build-deps'
    if deps.is_symlink() or not deps.resolve().is_relative_to(base):
        raise SystemExit(f'构建依赖目录不能通过链接重定向：{deps}')
    dest = target(PROJECT, 'windows-x64')
    check_dependencies(PROJECT, deps)
    with TemporaryDirectory(prefix='build-', dir=base) as folder:
        staging = Path(folder)
        env = dict(os.environ, PYTHONPATH=str(deps), PYTHONNOUSERSITE='1',
                   PYTHONDONTWRITEBYTECODE='1', PYINSTALLER_CONFIG_DIR=str(staging/'cache'),
                   TEMP=folder, TMP=folder)
        # Direct invocation of Conda's python.exe skips activation of Library/bin.
        libraries = Path(sys.prefix)/'Library/bin'
        if libraries.is_dir():
            env['PATH'] = str(libraries) + os.pathsep + env['PATH']
        subprocess.run([sys.executable, '-B', '-m', 'PyInstaller',
                        '--workpath', staging/'work', '--distpath', staging/'dist',
                        PROJECT/'scripts/pdf-enhancer-windows.spec'], cwd=PROJECT, env=env, check=True)
        app = staging/'dist'/NAME
        for path in app.rglob('*'):
            if path.is_symlink() or path.is_junction():
                raise SystemExit(f'便携目录包含链接：{path}')
        if {p.name for p in app.glob('*.exe')} != {'PDFEnhancer.exe'}:
            raise SystemExit('应用根目录应只有 PDFEnhancer.exe 一个启动程序')
        for name in ('PDFEnhancer.exe', '_internal/pdf-worker.exe', '_internal/code-sha256.json',
                     '_internal/ui/pdf-enhancer.ico'):
            if not (app/name).is_file():
                raise SystemExit(f'应用缺少 {name}')
        archive = make_archive(PROJECT, app, 'Windows-x64')
        deliver(staging/'release'/NAME, archive, dest)
    print(f'已生成 {dest}')


if __name__ == '__main__':
    main()
