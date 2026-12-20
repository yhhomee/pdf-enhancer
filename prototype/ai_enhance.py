"""Offline, fingerprint-checked Real-ESRGAN subprocess. Never downloads assets."""

from dataclasses import dataclass, field
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time

from PIL import Image, ImageStat
from pdf_enhancer.runtime import NO_WINDOW, child_stdin, frozen, resource_root


MAX_OUTPUT_PIXELS = 16_000_000
MODEL = "realesrgan-x4plus"
SCALE = 4


@dataclass(frozen=True)
class AIConfig:
    tools_dir: Path = field(default_factory=lambda: resource_root() / "tools")
    tile: int = 64
    timeout: float = 300

    def __post_init__(self):
        if isinstance(self.tile, bool) or not isinstance(self.tile, int) or not 32 <= self.tile <= 512:
            raise ValueError("AI tile must be an integer between 32 and 512")
        if isinstance(self.timeout, bool) or not math.isfinite(self.timeout) or not 1 <= self.timeout <= 3600:
            raise ValueError("AI timeout must be finite and between 1 and 3600 seconds")


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _packaged_path(root: Path, path: Path) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(f"AI asset outside packaged tools directory: {path.name}")
    return resolved


def resolve_tool(config: AIConfig) -> dict:
    root = config.tools_dir.expanduser().resolve()
    data_root = root
    manifest_path = root / "realesrgan-manifest.json"
    if frozen():
        if root != resource_root().resolve() / "tools":
            raise ValueError("AI tools outside packaged resource directory")
        # PyInstaller links data from Frameworks to Resources in the same .app.
        # Keep this boundary lexical so an external symlink cannot redefine it.
        if (sys.platform == "darwin" and root.parts[-3:] == ("Contents", "Frameworks", "tools")
                and manifest_path.is_symlink()):
            data_root = root.parents[1] / "Resources" / "tools"
        manifest_path = _packaged_path(data_root, manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    key = {"darwin": "macos", "win32": "windows"}.get(sys.platform)
    if key is None:
        raise ValueError(f"No locally validated AI tool configured for {sys.platform}")
    if manifest["release"] != "20220424" or manifest["selected_model"] != MODEL:
        raise ValueError("AI tool release/model differs from the selected baseline")
    binary_entry = manifest["binaries"][key]
    # Manifest paths are relative to the project; tools_dir may be outside it.
    binary = root.parent / binary_entry["path"]
    model_dir = root.parent / manifest["model_directory"]
    required = {}
    if frozen():
        # Signing and architecture selection may change the packaged executable.
        binary = _packaged_path(root, binary)
        model_dir = _packaged_path(data_root, model_dir)
        if not binary.is_file():
            raise FileNotFoundError(binary)
        if key == "macos" and not os.access(binary, os.X_OK):
            raise PermissionError(f"AI tool is not executable: {binary}")
        if key == "windows":
            library = _packaged_path(root, binary.parent / "vcomp140.dll")
            if not library.is_file():
                raise FileNotFoundError(library)
    else:
        required[binary] = binary_entry
        if key == "windows":
            required.update({binary.parent / name: entry
                             for name, entry in manifest["windows_libraries"].items()})
    required.update({model_dir / f"{MODEL}.{ext}": manifest["model_files"][f"{MODEL}.{ext}"]
                     for ext in ("bin", "param")})
    fingerprints = {}
    for path, entry in required.items():
        if frozen():
            _packaged_path(data_root, path)
        if path.stat().st_size != entry["bytes"] or file_hash(path) != entry["sha256"]:
            raise ValueError(f"AI asset fingerprint mismatch: {path.name}")
        fingerprints[str(path)] = entry
    return {"release": manifest["release"], "model": MODEL, "native_scale": SCALE,
            "binary": str(binary), "model_dir": str(model_dir), "fingerprints": fingerprints}


class AIError(RuntimeError):
    def __init__(self, report: dict):
        self.report = report
        super().__init__(report["error"])


def enhance_ai(source: Path, output: Path, config: AIConfig) -> dict:
    """Reject over-budget runs before launch; preserve logs on every failure."""
    if output.exists():
        raise FileExistsError(output)
    log = output.with_suffix(".log")
    if log.exists():
        raise FileExistsError(log)
    report = {"status": "running", "model": MODEL, "native_scale": SCALE,
              "tile": config.tile, "timeout_seconds": config.timeout,
              "max_output_pixels": MAX_OUTPUT_PIXELS, "log": str(log),
              "gpu_peak_memory_bytes": None,
              "memory_note": "GPU/VRAM peak not measured; pixel cap is not a hard memory limit"}
    start = time.perf_counter()
    try:
        with Image.open(source) as image:
            expected = (image.width * SCALE, image.height * SCALE)
            report["input_size"] = list(image.size)
            report["expected_output_size"] = list(expected)
            if expected[0] * expected[1] > MAX_OUTPUT_PIXELS:
                raise ValueError("AI native 4x output exceeds 16-million-pixel budget; choose a lower --dpi")
            input_variance = max(ImageStat.Stat(image.convert("RGB")).var)
        report["tool"] = resolve_tool(config)
        tool = report["tool"]
        command = [tool["binary"], "-i", str(source.resolve()), "-o", str(output.resolve()),
                   "-m", tool["model_dir"], "-n", MODEL, "-s", str(SCALE),
                   "-t", str(config.tile), "-j", "1:1:1", "-f", "png"]
        report["command"] = command
        with log.open("xb") as stream:
            # No shell, no implicit model lookup or download, and a bounded lifetime.
            result = subprocess.run(command, cwd=output.parent, stdin=child_stdin(),
                                    stdout=stream, stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
                                    timeout=config.timeout, check=False)
        report["returncode"] = result.returncode
        if result.returncode != 0:
            raise RuntimeError(f"Real-ESRGAN exited with code {result.returncode}; see AI log")
        with Image.open(output) as image:
            if image.size != expected:
                raise ValueError(f"AI output size {image.size} differs from native 4x {expected}")
            image.load()
            stats = ImageStat.Stat(image.convert("RGB"))
            report["output_size"] = list(image.size)
            report["output_channel_variance"] = stats.var
            if input_variance > 1 and max(stats.var) < 1:
                raise ValueError("AI output is unexpectedly flat/black")
        report.update(status="ok", output_sha256=file_hash(output), actual_scale=[SCALE, SCALE],
                      T_output_from_input=[[SCALE, 0, 0], [0, SCALE, 0], [0, 0, 1]])
    except Exception as exc:
        report.update(status="failed", error=f"{type(exc).__name__}: {exc}",
                      timed_out=isinstance(exc, subprocess.TimeoutExpired))
    report["elapsed_seconds"] = time.perf_counter() - start
    if log.exists():
        # GPU name and backend diagnostics stay as raw evidence, without guessing.
        report["backend_log_head"] = log.read_text(encoding="utf-8", errors="replace")[:6000]
    if report["status"] != "ok":
        raise AIError(report)
    return report
