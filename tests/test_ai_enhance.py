import builtins
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
from PIL import Image
import pymupdf
import pytest

from prototype import ai_enhance
from prototype.ai_enhance import AIConfig, AIError, enhance_ai, resolve_tool
from prototype.compare import publish, run


def source_image(path):
    pixels = np.full((20, 30, 3), 240, dtype=np.uint8)
    pixels[4:16, 8:11] = 50
    Image.fromarray(pixels).save(path)


def fake_process(monkeypatch, behavior="ok"):
    real_run = ai_enhance.subprocess.run
    monkeypatch.setattr(ai_enhance, "resolve_tool", lambda config: {
        "binary": "local tool", "model_dir": "local models", "release": "test double"})

    def execute(command, **kwargs):
        if command[0] != "local tool":
            return real_run(command, **kwargs)
        assert isinstance(command, list) and "shell" not in kwargs
        assert kwargs.get("stdin") == subprocess.DEVNULL, "AI must not inherit desktop controls"
        assert kwargs["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)
        assert kwargs["timeout"] == 300
        kwargs["stdout"].write(b"test GPU backend\n")
        if behavior == "timeout":
            raise subprocess.TimeoutExpired(command, 300)
        if behavior == "exit":
            return SimpleNamespace(returncode=7)
        if behavior != "missing":
            source = Path(command[command.index("-i") + 1])
            target = Path(command[command.index("-o") + 1])
            with Image.open(source) as image:
                size = (image.width * 4, image.height * 4)
                if behavior == "size":
                    size = (size[0] - 1, size[1])
                result = image.resize(size, Image.Resampling.LANCZOS)
                if behavior == "black":
                    result = Image.new("RGB", size)
                result.save(target)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(ai_enhance.subprocess, "run", execute)


@pytest.mark.parametrize("behavior", ["timeout", "exit", "missing", "size", "black"])
def test_ai_failures_keep_diagnostics(tmp_path, monkeypatch, behavior):
    source = tmp_path / "source.png"
    source_image(source)
    fake_process(monkeypatch, behavior)
    with pytest.raises(AIError) as error:
        enhance_ai(source, tmp_path / "out.png", AIConfig())
    report = error.value.report
    assert report["status"] == "failed"
    assert report["timed_out"] == (behavior == "timeout")
    assert Path(report["log"]).read_text(encoding="utf-8") == "test GPU backend\n"
    assert report["elapsed_seconds"] >= 0


def test_budget_rejected_before_tool_launch_and_output_not_overwritten(tmp_path, monkeypatch):
    source = tmp_path / "source.png"
    source_image(source)
    monkeypatch.setattr(ai_enhance, "MAX_OUTPUT_PIXELS", 100)
    monkeypatch.setattr(ai_enhance, "resolve_tool", lambda _: pytest.fail("should not load tool"))
    with pytest.raises(AIError, match="pixel budget"):
        enhance_ai(source, tmp_path / "out.png", AIConfig())
    output = tmp_path / "out.png"
    output.write_bytes(b"preserved")
    with pytest.raises(FileExistsError):
        enhance_ai(source, output, AIConfig())
    assert output.read_bytes() == b"preserved"


def test_manifest_mismatch_blocks_execution(tmp_path):
    root = tmp_path / "tools"
    root.mkdir()
    original = json.loads((AIConfig().tools_dir / "realesrgan-manifest.json").read_text(encoding="utf-8"))
    for entry in original["binaries"].values():
        path = tmp_path / entry["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"changed")
    (root / "realesrgan-manifest.json").write_text(json.dumps(original), encoding="utf-8")
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        resolve_tool(AIConfig(tools_dir=root))


@pytest.mark.parametrize("rotation", [0, 90, 270])
def test_direct_ai_pipeline_geometry_publication_and_no_preprocessing(tmp_path, monkeypatch, rotation):
    fake_process(monkeypatch)
    source = tmp_path / "中文 空格.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page(width=120, height=160)
        page.draw_rect(pymupdf.Rect(30, 40, 70, 110), color=None, fill=(0.3, 0.1, 0.2))
        page.set_cropbox(pymupdf.Rect(10, 20, 110, 150))
        page.set_rotation(rotation)
        expected_size = [page.rect.width, page.rect.height]
        doc.save(source)
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    original_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name.startswith(("rapidocr", "onnxruntime", "prototype.enhance")) or name in ("enhance", "cv2") or "ocr_rapid" in name:
            pytest.fail(f"Unexpected preprocessing/OCR import {name}")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    report = run(source, tmp_path / "run", dpi=72, ai=AIConfig())
    assert report["status"] == "ok", report.get("error")
    assert report["ai_completed"] and not report["ocr_executed"]
    assert report["page_size_pt"] == expected_size
    assert list(report["variants"]) == ["A_original", "A_upsample", "C_ai"]
    assert not report["traditional_enhancement_executed"] and report["config"] is None
    assert not (tmp_path / "run" / "enhanced.png").exists()
    assert Path(report["ai"]["command"][2]) == tmp_path / "run" / "source.png"
    variants = report["variants"]
    assert variants["A_upsample"]["image_size"] == variants["C_ai"]["image_size"]
    assert variants["C_ai"]["image_size"] == [x * 4 for x in report["image_size"]]
    assert variants["C_ai"]["T_variant_from_A"] == [[4, 0, 0], [0, 4, 0], [0, 0, 1]]
    assert all(v["validation"]["passed"] for v in variants.values())
    with pymupdf.open(tmp_path / "run" / "details.pdf") as doc:
        assert len(doc) == 3
        assert all(len(page.get_images()) == 3 for page in doc)
    result = publish(report, tmp_path / "review")
    saved = json.loads((result / "report.json").read_text(encoding="utf-8"))
    assert len(saved["published_sha256"]) == 7
    for name, digest in saved["published_sha256"].items():
        assert hashlib.sha256((result / name).read_bytes()).hexdigest() == digest
    assert source_hash == hashlib.sha256(source.read_bytes()).hexdigest()


def test_failed_ai_publishes_only_named_baselines(tmp_path, monkeypatch):
    fake_process(monkeypatch, "timeout")
    source = tmp_path / "source.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page(width=100, height=150)
        page.draw_rect(pymupdf.Rect(20, 20, 50, 80), color=None, fill=(0, 0, 0))
        doc.save(source)
    report = run(source, tmp_path / "run", dpi=72, ai=AIConfig())
    assert report["status"] == "ok" and not report["ai_completed"]
    assert report["ai"]["status"] == "failed"
    assert report["ai"]["fallback"] == "A_original"
    assert "C_ai" not in report["variants"]
    result = publish(report, tmp_path / "review")
    assert (result / "A_original.pdf").exists()
    assert not (result / "B_traditional.pdf").exists()
    assert not (result / "C_ai.pdf").exists()
    assert "AI failed" in json.loads((result / "report.json").read_text(encoding="utf-8"))["visual_review"]


def test_whole_page_budget_checked_before_rendering(tmp_path, monkeypatch):
    source = tmp_path / "source.pdf"
    with pymupdf.open() as doc:
        doc.new_page(width=595, height=842)
        doc.save(source)
    report = run(source, tmp_path / "run", dpi=300, ai=AIConfig())
    assert report["status"] == "failed" and report["stage"] == "ai_preflight"
    assert "pixel budget" in report["error"]
    assert not (tmp_path / "run" / "source.png").exists()


@pytest.mark.parametrize("kwargs", [{"tile": 0}, {"tile": True}, {"timeout": float("nan")}, {"timeout": 0}])
def test_invalid_ai_configuration(kwargs):
    with pytest.raises(ValueError):
        AIConfig(**kwargs)


def packaged_tool(tmp_path, monkeypatch, platform):
    manifest = json.loads((AIConfig().tools_dir/'realesrgan-manifest.json').read_text(encoding='utf-8'))
    resources = tmp_path/'应用 资源'
    root = resources/'tools'
    entry = manifest['binaries']['windows' if platform == 'win32' else 'macos']
    binary = resources/entry['path']
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b'resigned')
    binary.chmod(0o755)
    if platform == 'win32':
        (binary.parent/'vcomp140.dll').write_bytes(b'runtime')
    models = resources/manifest['model_directory']
    models.mkdir()
    for name, item in manifest['model_files'].items():
        data = name.encode()
        (models/name).write_bytes(data)
        item.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
    (root/'realesrgan-manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    monkeypatch.setattr(sys, 'platform', platform)
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, '_MEIPASS', str(resources), raising=False)
    return root, binary, models


@pytest.mark.parametrize('platform', ['darwin', 'win32'])
def test_packaged_ai_only_hashes_and_reports_models(tmp_path, monkeypatch, platform):
    root, binary, models = packaged_tool(tmp_path, monkeypatch, platform)
    assert AIConfig().tools_dir == root
    checked = []
    digest = ai_enhance.file_hash
    def track(path):
        checked.append(path)
        return digest(path)
    monkeypatch.setattr(ai_enhance, 'file_hash', track)
    tool = resolve_tool(AIConfig())
    assert tool['binary'] == str(binary) and tool['model_dir'] == str(models)
    assert set(checked) == set(models.iterdir())
    assert set(tool['fingerprints']) == {str(p) for p in checked}
    model = models/'realesrgan-x4plus.bin'
    model.write_bytes(b'x'*model.stat().st_size)
    with pytest.raises(ValueError, match='fingerprint mismatch'):
        resolve_tool(AIConfig())


@pytest.mark.parametrize('asset', ['binary', 'dll', 'models', 'model_file', 'manifest'])
def test_packaged_ai_rejects_links_outside_tools(tmp_path, monkeypatch, asset):
    root, binary, models = packaged_tool(tmp_path, monkeypatch, 'win32')
    target = {'binary': binary, 'dll': binary.parent/'vcomp140.dll', 'models': models,
              'model_file': models/'realesrgan-x4plus.param', 'manifest': root/'realesrgan-manifest.json'}[asset]
    outside = tmp_path/target.name
    target.rename(outside)
    target.symlink_to(outside, target_is_directory=outside.is_dir())
    with pytest.raises(ValueError, match='outside'):
        resolve_tool(AIConfig(tools_dir=root))


def test_packaged_ai_requires_binary_and_release_dll(tmp_path, monkeypatch):
    root, binary, _ = packaged_tool(tmp_path, monkeypatch, 'win32')
    config = AIConfig(tools_dir=root)
    dll = binary.parent/'vcomp140.dll'
    dll.rename(binary.parent/'vcomp140d.dll')
    with pytest.raises(FileNotFoundError, match='vcomp140.dll'):
        resolve_tool(config)
    binary.rename(binary.with_suffix('.old'))
    binary.mkdir()
    with pytest.raises(FileNotFoundError, match='vulkan.exe'):
        resolve_tool(config)


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX executable bit')
def test_packaged_mac_ai_requires_executable_permission(tmp_path, monkeypatch):
    root, binary, _ = packaged_tool(tmp_path, monkeypatch, 'darwin')
    binary.chmod(0o644)
    with pytest.raises(PermissionError):
        resolve_tool(AIConfig(tools_dir=root))


def test_packaged_ai_cannot_override_resource_root(tmp_path, monkeypatch):
    root, _, _ = packaged_tool(tmp_path, monkeypatch, 'win32')
    external = root.rename(tmp_path/'tools')
    with pytest.raises(ValueError, match='outside'):
        resolve_tool(AIConfig(tools_dir=external))


def test_source_windows_checks_release_dll(tmp_path, monkeypatch):
    root, binary, _ = packaged_tool(tmp_path, monkeypatch, 'win32')
    monkeypatch.setattr(sys, 'frozen', False)
    manifest = root/'realesrgan-manifest.json'
    data = json.loads(manifest.read_text(encoding='utf-8'))
    data['binaries']['windows'].update(bytes=binary.stat().st_size, sha256=ai_enhance.file_hash(binary))
    path = binary.parent/'vcomp140.dll'
    path.write_bytes(b'original')
    data['windows_libraries']['vcomp140.dll'].update(bytes=8, sha256=ai_enhance.file_hash(path))
    manifest.write_text(json.dumps(data), encoding='utf-8')
    path.write_bytes(b'modified')
    with pytest.raises(ValueError, match='fingerprint mismatch: vcomp140.dll'):
        resolve_tool(AIConfig(tools_dir=root))


@pytest.mark.skipif(sys.platform != 'darwin', reason='macOS app bundle layout')
def test_mac_bundle_separates_signed_tool_and_resources(tmp_path, monkeypatch):
    contents = tmp_path/'PDF 处理工具.app'/'Contents'
    root, binary, models = packaged_tool(tmp_path, monkeypatch, 'darwin')
    frameworks = contents/'Frameworks'
    resources = contents/'Resources'/'tools'
    resources.mkdir(parents=True)
    root.parent.rename(frameworks)
    monkeypatch.setattr(sys, '_MEIPASS', str(frameworks))
    tools = frameworks/'tools'
    for name in ('realesrgan-manifest.json', 'models'):
        (tools/name).rename(resources/name)
        (tools/name).symlink_to(Path('../../Resources/tools')/name)
    tool = resolve_tool(AIConfig())
    assert Path(tool['binary']) == tools/binary.parent.name/binary.name
    assert Path(tool['model_dir']) == resources/models.name
    assert all(Path(p).is_relative_to(resources/'models') for p in tool['fingerprints'])

    # Resolving Resources/tools itself must not grant access to an external tree.
    external = resources.rename(tmp_path/'outside')
    resources.symlink_to(external, target_is_directory=True)
    with pytest.raises(ValueError, match='outside'):
        resolve_tool(AIConfig())
