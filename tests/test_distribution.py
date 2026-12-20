"""Exercise delivery with synthetic files outside the actual project."""
import shutil
from zipfile import ZipFile

import pytest


def test_platform_requirements(tmp_path):
    from pdf_enhancer.distribution import requirements
    path = tmp_path/'requirements.txt'
    path.write_text('# lock\n\npackaging==26.3\nignore==1; sys_platform == "other"\n')
    assert [str(r) for r in requirements(path)] == ['packaging==26.3']


def test_target_refuses_redirected_parent(tmp_path):
    from pdf_enhancer.distribution import target
    (tmp_path/'dist').symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(SystemExit, match='路径'):
        target(tmp_path, 'windows-x64')


def test_delivery_rejects_redirected_destination(tmp_path):
    from pdf_enhancer.distribution import deliver
    source = tmp_path/'source'
    source.mkdir()
    (source/'runner.exe').write_bytes(b'test')
    archive = tmp_path/'demo.zip'
    archive.write_bytes(b'zip')
    redirected = tmp_path/'redirected'
    redirected.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(SystemExit, match='重定向'):
        deliver(source, archive, redirected/'target')


def test_delivery_keeps_previous_build_and_rolls_back_partial_copy(tmp_path, monkeypatch):
    from pdf_enhancer.distribution import deliver, target
    folder = tmp_path/'external'
    app = folder/'PDF 处理工具'
    app.mkdir(parents=True)
    (app/'runner.exe').write_bytes(b'test')
    archive = folder/'demo.zip'
    archive.write_bytes(b'zip')
    dest = target(tmp_path, 'windows-x64')
    assert dest == tmp_path/'dist'/'0.1.0'/'windows-x64'
    with monkeypatch.context() as m:
        def fail_copy(*args, **kwargs):
            raise OSError('copy failed')
        m.setattr(shutil, 'copy2', fail_copy)
        with pytest.raises(OSError, match='copy failed'):
            deliver(app, archive, dest)
        assert not dest.exists()
    deliver(app, archive, dest)
    assert (dest/app.name/'runner.exe').read_bytes() == b'test'
    assert (dest/archive.name).read_bytes() == b'zip'
    assert app.exists() and archive.exists()
    with pytest.raises(SystemExit, match='避免覆盖'):
        deliver(app, archive, dest)
    assert (dest/archive.name).read_bytes() == b'zip'


def test_windows_zip_contains_only_release_files(tmp_path):
    from pdf_enhancer.distribution import make_archive
    source = tmp_path/'project'
    source.mkdir()
    (source/'licenses').mkdir()
    (source/'requirements.txt').write_text('')
    for name in ('LICENSE', 'THIRD_PARTY_LICENSES.md', 'licenses/notice.txt'):
        (source/name).write_text('terms')
    stage = tmp_path/'build'
    app = stage/'dist'/'PDF 处理工具'
    app.mkdir(parents=True)
    (app/'PDFEnhancer.exe').write_bytes(b'test')
    (stage/'log.txt').write_text('private')
    archive = make_archive(source, app, 'Windows-x64')
    assert archive.name == 'PDFEnhancer-0.1.0-Windows-x64.zip'
    with ZipFile(archive) as result:
        assert result.read('PDF 处理工具/PDFEnhancer.exe') == b'test'
        assert result.read('LICENSE') == result.read('THIRD_PARTY_LICENSES.md') == b'terms'
        assert result.read('licenses/notice.txt') == b'terms'
        assert 'log.txt' not in result.namelist()
