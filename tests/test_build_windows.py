"""Check Windows build safeguards without installing PyInstaller."""
from pathlib import Path
import sys

from PIL import Image
import pytest

from scripts import build_windows as build


def test_icon_from_application_svg(tmp_path):
    with Image.open(build.make_icon(tmp_path)) as icon:
        assert icon.format == 'ICO'
        assert {(16,16), (20,20), (24,24), (32,32), (48,48), (256,256)} <= icon.ico.sizes()


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows build entry')
def test_preflight_protects_project_and_previous_release(tmp_path, monkeypatch):
    project = tmp_path/'project'
    project.mkdir()
    monkeypatch.setattr(build, 'PROJECT', project)
    (project/'requirements.txt').write_text('packaging\n', encoding='utf-8')
    (project/'requirements-build.txt').write_text('pyinstaller\n', encoding='utf-8')
    base = project/'build'
    with pytest.raises(SystemExit, match='构建依赖'):
        build.main()
    assert base.is_dir()
    dest = project/'dist'/'0.1.0'/'windows-x64'/build.NAME
    dest.mkdir(parents=True)
    previous = dest/'PDFEnhancer.exe'
    previous.write_bytes(b'previous')
    with pytest.raises(SystemExit, match='避免覆盖'):
        build.main()
    assert previous.read_bytes() == b'previous'
    redirected = tmp_path/'redirected'
    redirected.mkdir()
    (redirected/'build').symlink_to(tmp_path/'outside', target_is_directory=True)
    monkeypatch.setattr(build, 'PROJECT', redirected)
    with pytest.raises(SystemExit, match='重定向'):
        build.main()


def test_build_root_rejects_redirected_directory(tmp_path):
    project = tmp_path/'project'
    project.mkdir()
    outside = tmp_path/'outside'
    outside.mkdir()
    (project/'build').symlink_to(outside, target_is_directory=True)
    with pytest.raises(SystemExit, match='重定向'):
        build.build_root(project)
