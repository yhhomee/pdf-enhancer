"""Exercise the desktop entry points without requiring a freezer."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pymupdf
import pytest
from test_gui_worker import request
from test_mvp_pipeline import document


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows packaged staging')
def test_packaged_delivery_inherits_job_permissions_if_private_acl_denied(tmp_path, monkeypatch):
    from pdf_enhancer import pipeline, runtime, worker_entry
    source = document(tmp_path/'source.pdf', ('native',))
    monkeypatch.setattr(runtime, 'frozen', lambda: True)
    monkeypatch.setattr(sys, '_MEIPASS', str(tmp_path/'_internal'), raising=False)
    monkeypatch.setattr(runtime, 'worker_command', lambda mode, path:
                        [sys.executable, '-B', worker_entry.__file__, mode, str(path)])
    mkdir = Path.mkdir
    attempts = []

    def restricted_mkdir(path, mode=0o777, **kwargs):
        if path.name.startswith('delivery-'):
            attempts.append(mode)
            if mode == 0o700:
                raise PermissionError('AppContainer')
        return mkdir(path, mode, **kwargs)

    monkeypatch.setattr(Path, 'mkdir', restricted_mkdir)
    report = pipeline.run_document(source, tmp_path/'out', pipeline.Options(), work_dir=tmp_path/'job')
    assert report['status'] == 'ok'
    assert attempts == [0o700, 0o777]
    assert Path(report['output_pdf']).is_file()
    assert not list((tmp_path/'job').rglob('delivery-*'))


def test_render_entry_is_lightweight_and_preserves_page_order(tmp_path):
    source = document(tmp_path/'输入 file.pdf', ('native','native'))
    with pymupdf.open(source) as doc:
        expected = [hashlib.sha256(doc[i].get_pixmap(dpi=96, colorspace=pymupdf.csRGB, alpha=False).samples).hexdigest()
                    for i in (1,0)]
    code = """import sys
from ui.__main__ import main
assert main() == 0
assert not {'PySide6', 'numpy', 'cv2', 'rapidocr', 'pdf_enhancer.pipeline'} & sys.modules.keys()
"""
    result = subprocess.run([sys.executable, '-B', '-c', code, '--internal-render-hashes', str(source), '[2,1]'],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == expected


@pytest.mark.parametrize('entry', ['ui', 'pdf_enhancer.worker_entry'])
def test_internal_worker_uses_request_argument_and_emits_only_jsonl(tmp_path, entry):
    path, data = request(tmp_path)
    proc = subprocess.run([sys.executable,'-B','-m',entry,'--desktop-worker',str(path)],
                          capture_output=True, text=True, encoding='utf-8', timeout=15)
    assert proc.returncode == 0, proc.stderr
    events = [json.loads(line) for line in proc.stdout.splitlines()]
    assert events[-1]['type'] == 'finished' and events[-1]['status'] == 'ok'
    assert all(row['job_id'] == data['job_id'] for row in events)
    assert json.loads((path.parent/'result.json').read_text(encoding='utf-8'))['status'] == 'ok'


@pytest.mark.parametrize('platform', ['darwin','win32'])
def test_frozen_commands_and_directories(tmp_path, monkeypatch, platform):
    from pdf_enhancer import runtime
    mac = platform == 'darwin'
    app = tmp_path/('处理工具.app' if mac else 'PDF Enhancer')
    exe = app/('Contents/MacOS/PDFEnhancer' if mac else 'PDFEnhancer.exe')
    resources = app/('Contents/Frameworks' if mac else '_internal')
    monkeypatch.setattr(sys, 'platform', platform)
    monkeypatch.setattr(sys, 'executable', str(exe))
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, '_MEIPASS', str(resources), raising=False)
    assert runtime.resource_root() == resources
    assert runtime.protected_root() == app
    program = exe if mac else resources/'pdf-worker.exe'
    for mode in ('--desktop-worker','--internal-render-hashes'):
        assert runtime.worker_command(mode, tmp_path/'a b') == [str(program),mode,str(tmp_path/'a b')]


def test_install_protection_includes_outputs_work_and_sessions(tmp_path, monkeypatch):
    from pdf_enhancer import pipeline, runtime
    from pdf_enhancer.desktop_worker import execute
    from ui.error_messages import error_message
    source = document(tmp_path/'sample.pdf', ('native',))
    app = tmp_path/'app'
    monkeypatch.setattr(runtime, 'protected_root', lambda: app)
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, '_MEIPASS', str(app/'_internal'), raising=False)
    with pytest.raises(ValueError, match='installation') as exc:
        pipeline.run_document(source, app/'outputs'/'out', pipeline.Options(), work_dir=tmp_path/'work')
    assert '安装目录之外' in error_message(str(exc.value))
    with pytest.raises(ValueError, match='installation'):
        pipeline.run_document(source, tmp_path/'out', pipeline.Options(), work_dir=app/'job')
    with pytest.raises(ValueError, match='installation'):
        execute(app/'session'/'request.json', None)
    assert not app.exists() and not (tmp_path/'work').exists()


def test_frozen_code_manifest_is_required_and_isolates_source_cache(tmp_path, monkeypatch):
    from pdf_enhancer import cache
    original = cache.engine_fingerprint()
    hashes = cache.source_code_hashes()
    manifest = tmp_path/'code-sha256.json'
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, '_MEIPASS', str(tmp_path), raising=False)
    with pytest.raises(FileNotFoundError):
        cache.engine_fingerprint()
    for bad in ({}, {**hashes, 'prototype/ai_enhance.py':'bad'}):
        manifest.write_text(json.dumps(bad), encoding='utf-8')
        with pytest.raises(ValueError, match='fingerprint'):
            cache.engine_fingerprint()
    cache.write_json(manifest, hashes)
    frozen = cache.engine_fingerprint()
    assert frozen['code'] == original['code'] and frozen != original
    hashes['prototype/geometry.py'] = '0'*64
    cache.write_json(manifest, hashes)
    assert cache.engine_fingerprint() != frozen


def test_source_outputs_exception_is_for_deliverables_only(tmp_path, monkeypatch):
    from pdf_enhancer import runtime
    monkeypatch.setattr(runtime, 'PROJECT_ROOT', tmp_path)
    runtime.check_destination(tmp_path/'outputs'/'result', output=True)
    with pytest.raises(ValueError):
        runtime.check_destination(tmp_path/'outputs'/'job')
    with pytest.raises(ValueError):
        runtime.check_destination(tmp_path/'outputs'/'..'/'data', output=True)


def test_render_subprocess_isolated_from_worker_controls(tmp_path, monkeypatch):
    from pdf_enhancer import assembler, runtime
    from types import SimpleNamespace
    monkeypatch.setattr(runtime, 'NO_WINDOW', 0x08000000)
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    def run(args, **kwargs):
        assert args[1:] == ['--internal-render-hashes', str(tmp_path/'输入.pdf'), '[2]']
        assert kwargs['creationflags'] == 0x08000000
        assert kwargs['stdin'] == (subprocess.PIPE if sys.platform == 'win32' else subprocess.DEVNULL)
        return SimpleNamespace(stdout='["digest"]')
    monkeypatch.setattr(subprocess, 'run', run)
    assert assembler.render_hashes(tmp_path/'输入.pdf', [2]) == ['digest']


def test_worker_in_real_application_resources(tmp_path, monkeypatch):
    from pdf_enhancer import runtime, worker_entry
    app = tmp_path/'app'
    app.mkdir()
    exe = app/'PDFEnhancer.exe'
    exe.touch()
    link = tmp_path/'launcher.exe'
    link.symlink_to(exe)
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setattr(sys, 'executable', str(link))
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    assert runtime.worker_command(worker_entry.DESKTOP, tmp_path/'request')[0] == str(app/'_internal/pdf-worker.exe')


def test_internal_worker_protects_whole_installation_and_can_render(tmp_path, monkeypatch):
    from pdf_enhancer import runtime, worker_entry
    app = tmp_path/'PDF 处理工具'
    worker = app/'_internal/pdf-worker.exe'
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, 'executable', str(worker))
    monkeypatch.setattr(sys, '_MEIPASS', str(worker.parent), raising=False)
    assert runtime.worker_command(worker_entry.RENDER, tmp_path/'in.pdf')[0] == str(worker)
    with pytest.raises(ValueError, match='installation'):
        runtime.check_destination(app/'out', output=True)
    runtime.check_destination(tmp_path/'out', output=True)


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows desktop icon')
def test_windows_startup_sets_application_and_window_icons():
    code = """from PySide6.QtWidgets import QApplication
from ui.__main__ import main
from ui.window import MainWindow
def check(self):
    for icon in (QApplication.windowIcon(), self.windowIcon()):
        for size in (16, 32):
            assert not icon.pixmap(size, size).isNull()
    print('icons checked')
MainWindow.show = check
QApplication.exec = lambda self: 0
main()
"""
    result = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert b'icons checked' in result.stdout


@pytest.mark.parametrize('content', [None, b'{', b'\xff', b'{}'])
def test_packaged_manifest_errors_have_actionable_messages(tmp_path, monkeypatch, content):
    from pdf_enhancer import cache
    from ui.error_messages import error_message
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, '_MEIPASS', str(tmp_path), raising=False)
    if content is not None:
        (tmp_path/'code-sha256.json').write_bytes(content)
    with pytest.raises((FileNotFoundError, ValueError)) as exc:
        cache.code_hashes()
    guidance = error_message(f'RuntimeError: {exc.type.__name__}: {exc.value}')
    assert '重新获取' in guidance
    assert ('缺失' if content is None else '校验失败') in guidance
