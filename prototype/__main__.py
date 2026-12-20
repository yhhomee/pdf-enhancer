"""Run with python -B -m prototype INPUT.pdf --page 1 [--output-dir DIR]."""

import argparse
from datetime import datetime
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import sys
import time

from .ocr_rapid import LocalOCR
from .pdf_to_image import render_page
from .textlayer import write_searchable


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def write_json(path: Path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def file_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def default_output_dir(source: Path, page: int) -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".local" / "state")))
    name = f"{source.stem}-p{page}-{datetime.now().astimezone():%Y%m%d-%H%M%S-%f}"
    return base / "pdf-enhancer" / "runs" / name


def run(source: Path, output_dir: Path, page: int = 1, dpi: int = 300,
        max_side: int = 2000, det_side: int = 736) -> dict:
    source, output_dir = source.expanduser().resolve(), output_dir.expanduser().resolve()
    if output_dir.is_relative_to(PROJECT_ROOT):
        raise ValueError("Output directory must be outside the shared project folder")
    if not source.is_file():
        raise FileNotFoundError(source)
    output_dir.mkdir(parents=True, exist_ok=False)
    report = {"status": "running", "stage": "render", "input_path": str(source),
              "input_sha256": file_sha256(source),
              "timestamp": datetime.now().astimezone().isoformat(), "page": page,
              "environment": {"os": platform.platform(), "architecture": platform.machine(),
                              "interpreter": sys.executable, "python": sys.version,
                              "packages": {d.metadata["Name"]: d.version for d in metadata.distributions()}},
              "limitations": ["single rendered page", "single-column reading order",
                              "no enhancement or deskew", "near-horizontal lines (+/-15 degrees)",
                              "reader copy/search requires a manual check"]}
    start = time.perf_counter()
    try:
        rendered = render_page(source, page, output_dir / "source.png", dpi)
        report["source_page"] = rendered.source
        report["stage"] = "ocr"
        engine = LocalOCR(max_side=max_side, det_side=det_side)
        ocr = engine.recognize(rendered.image_path)
        write_json(output_dir / "ocr.json", ocr.to_dict())
        if ocr.status == "failed":
            raise RuntimeError(ocr.error)
        report["stage"] = "textlayer"
        output = output_dir / f"{source.stem}_p{page}_searchable.pdf"
        transform, validation = write_searchable(rendered, ocr, output)
        write_json(output_dir / "transform.json", transform)
        write_json(output_dir / "validation.json", validation)
        (output_dir / "text.txt").write_text(validation["extracted_text"], encoding="utf-8")
        count = len(transform["lines"])
        report.update(status="ok" if count else "no_text", stage="done", line_count=count,
                      warnings=transform["warnings"],
                      output_pdf=str(output), validation_passed=validation["passed"],
                      reader_check="pending", original_unchanged=file_sha256(source) == report["input_sha256"])
        if not report["original_unchanged"]:
            raise RuntimeError("Input file changed during processing")
    except Exception as exc:
        report.update(status="failed", error=f"{type(exc).__name__}: {exc}")
    report["elapsed_seconds"] = time.perf_counter() - start
    write_json(output_dir / "report.json", report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="0A: one-page local CPU OCR and hidden Unicode text; source is preserved")
    parser.add_argument("input", type=Path)
    parser.add_argument("--page", type=int, default=1, help="1-based page number (default: 1)")
    parser.add_argument("--output-dir", type=Path, help="new directory outside the shared project")
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--ocr-max-side", type=int, default=2000)
    parser.add_argument("--det-side", type=int, default=736)
    args = parser.parse_args()
    try:
        report = run(args.input, args.output_dir or default_output_dir(args.input, args.page),
                     args.page, args.dpi, args.ocr_max_side, args.det_side)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Error: {exc}\n")
    print(json.dumps({key: report[key] for key in ("status", "stage", "line_count", "output_pdf", "error", "elapsed_seconds")
                      if key in report}, ensure_ascii=False, indent=2))
    return 1 if report["status"] == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
