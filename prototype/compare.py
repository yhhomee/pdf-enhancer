"""Image-only A/B preview, optionally with offline GAN and interpolation. No OCR."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime
import hashlib
import io
from importlib import metadata
import json
import math
import os
from pathlib import Path
import platform
import shutil
import sys
import time
from typing import TYPE_CHECKING

import pymupdf
from PIL import Image

from .ai_enhance import AIConfig, AIError, MAX_OUTPUT_PIXELS, enhance_ai
from .pdf_to_image import render_page

if TYPE_CHECKING:
    from .enhance import EnhanceConfig


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path: Path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def process_peak_memory() -> dict:
    try:
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return {"bytes": int(peak if sys.platform == "darwin" else peak * 1024),
                "scope": "Python process lifetime including imports and all variants; excludes AI child/GPU"}
    except ImportError:
        return {"bytes": None, "scope": "unavailable on this platform with the installed tools"}


def image_pdf(image: Path, page_size: tuple[float, float], output: Path):
    if output.exists():
        raise FileExistsError(output)
    with pymupdf.open() as doc:
        page = doc.new_page(width=page_size[0], height=page_size[1])
        page.insert_image(page.rect, filename=str(image), keep_proportion=False)
        doc.save(output, deflate=True)


def comparison_pdf(original: Path, enhanced: Path, page_size: tuple[float, float], output: Path):
    if output.exists():
        raise FileExistsError(output)
    width, height = page_size
    with pymupdf.open() as doc:
        page = doc.new_page(width=width * 2, height=height + 28)
        for i, (label, image) in enumerate((("A - Original", original), ("B - Traditional enhancement", enhanced))):
            left = i * width
            page.insert_text((left + 8, 18), label, fontsize=11)
            page.insert_image(pymupdf.Rect(left, 28, left + width, height + 28),
                              filename=str(image), keep_proportion=False)
        doc.save(output, deflate=True)


def validate_image_pdf(pdf: Path, image: Path, page_size: tuple[float, float]) -> dict:
    # A separate image-only page is the reference, with no text-layer machinery.
    with pymupdf.open() as ref, pymupdf.open(pdf) as doc:
        page = ref.new_page(width=page_size[0], height=page_size[1])
        page.insert_image(page.rect, filename=str(image), keep_proportion=False)
        checks = {"one_page": len(doc) == 1, "rotation_zero": doc[0].rotation == 0,
                  "page_size": all(abs(a - b) < 0.001 for a, b in
                                   zip((doc[0].rect.width, doc[0].rect.height), page_size)),
                  "no_text_layer": not doc[0].get_texttrace(),
                  "render_matches_image": doc[0].get_pixmap(dpi=96, alpha=False).samples ==
                                          page.get_pixmap(dpi=96, alpha=False).samples}
    return {"passed": all(checks.values()), "checks": checks}


def grid_comparison(items: list[tuple[str, Path]], page_size: tuple[float, float], output: Path,
                    detail: bool = False):
    """Same page extent for each variant; optional normalized detail strips."""
    if output.exists():
        raise FileExistsError(output)
    regions = [(0.08, y, 0.92, y + 0.18) for y in (0.10, 0.36, 0.62)] if detail else [(0, 0, 1, 1)]
    with pymupdf.open() as doc:
        for region in regions:
            x0, y0, x1, y1 = region
            width, height = page_size[0] * (x1 - x0), page_size[1] * (y1 - y0)
            rows = (len(items) + 1) // 2
            page = doc.new_page(width=width * 2, height=(height + 28) * rows)
            for i, (label, path) in enumerate(items):
                left, top = (i % 2) * width, (i // 2) * (height + 28)
                page.insert_text((left + 8, top + 18), label, fontsize=10)
                rect = pymupdf.Rect(left, top + 28, left + width, top + height + 28)
                if detail:
                    with Image.open(path) as image:
                        box = (round(x0 * image.width), round(y0 * image.height),
                               round(x1 * image.width), round(y1 * image.height))
                        crop = image.crop(box)
                        encoded = io.BytesIO()
                        crop.save(encoded, format="PNG")
                    page.insert_image(rect, stream=encoded.getvalue(), keep_proportion=False)
                else:
                    page.insert_image(rect, filename=str(path), keep_proportion=False)
        doc.save(output, deflate=True)


def run(source: Path, output_dir: Path, page: int = 1, dpi: int = 300,
        config: EnhanceConfig | None = None, ai: AIConfig | None = None) -> dict:
    source, output_dir = source.expanduser().resolve(), output_dir.expanduser().resolve()
    if output_dir.is_relative_to(PROJECT_ROOT):
        raise ValueError("Run directory must be outside the shared project folder")
    if not source.is_file():
        raise FileNotFoundError(source)
    if not ai:
        from .enhance import EnhanceConfig, enhance_image
        config = config or EnhanceConfig()
    output_dir.mkdir(parents=True, exist_ok=False)
    report = {"status": "running", "stage": "render", "experiment": "0B image-only A/B preview",
              "input_path": str(source), "input_sha256": sha256(source), "page": page,
              "timestamp": datetime.now().astimezone().isoformat(), "run_dir": str(output_dir),
              "ocr_executed": False, "cer": None,
              "environment": {"os": platform.platform(), "architecture": platform.machine(),
                              "interpreter": sys.executable, "python": sys.version,
                              "packages": {d.metadata["Name"]: d.version for d in metadata.distributions()}},
              "config": None if ai else asdict(config),
              "traditional_enhancement_executed": not bool(ai), "timings_seconds": {},
              "limitations": ["single page; no OCR or accuracy comparison",
                              "GAN may change character strokes; visual review required" if ai else "no AI or upsampling",
                              "visual acceptance pending; does not complete milestone 0B"]}
    start = time.perf_counter()
    try:
        if ai:
            # Check the whole-page budget before rendering or enhancing anything.
            report["stage"] = "ai_preflight"
            with pymupdf.open(source) as doc:
                if doc.needs_pass or not 1 <= page <= len(doc):
                    raise ValueError("AI preview requires an unencrypted PDF and valid page number")
                rect = doc[page - 1].rect
                pixels = math.ceil(rect.width * dpi / 72) * math.ceil(rect.height * dpi / 72) * 16
                if pixels > MAX_OUTPUT_PIXELS:
                    raise ValueError("AI native 4x output exceeds 16-million-pixel budget; choose a lower --dpi")
            report["stage"] = "render"
        tick = time.perf_counter()
        rendered = render_page(source, page, output_dir / "source.png", dpi)
        report["timings_seconds"]["render"] = time.perf_counter() - tick
        report["source_page"] = rendered.source
        report["image_size"] = list(rendered.image_size)
        report["page_size_pt"] = list(rendered.page_size)
        variants = [("A_original", "A - Original", rendered.image_path)]
        if not ai:
            report["stage"] = "enhance"
            enhanced = output_dir / "enhanced.png"
            report["enhancement"] = enhance_image(rendered.image_path, enhanced, config)
            report["timings_seconds"]["enhance_including_png"] = report["enhancement"]["elapsed_seconds_including_png"]
            variants.append(("B_traditional", "B - Traditional", enhanced))
        if ai:
            report["experiment"] = "0B image-only original/interpolation/direct-AI preview"
            report["stage"] = "upsample"
            tick = time.perf_counter()
            interpolated = output_dir / "upsampled.png"
            with Image.open(rendered.image_path) as image:
                target_size = (image.width * 4, image.height * 4)
                image.resize(target_size, Image.Resampling.LANCZOS).save(interpolated)
            report["interpolation"] = {"method": "Pillow LANCZOS", "input": "A_original",
                                       "output_size": list(target_size), "scale": [4, 4],
                                       "T_upsample_from_A": [[4, 0, 0], [0, 4, 0], [0, 0, 1]]}
            report["timings_seconds"]["upsample_including_png"] = time.perf_counter() - tick
            variants.append(("A_upsample", "A-upsample - Lanczos 4x", interpolated))
            report["stage"] = "ai"
            try:
                report["ai"] = enhance_ai(rendered.image_path, output_dir / "ai.png", ai)
                variants.append(("C_ai", "C - Real-ESRGAN GAN 4x", output_dir / "ai.png"))
            except AIError as exc:
                report["ai"] = dict(exc.report, fallback="A_original",
                                    fallback_note="C unavailable; baseline artifacts only")
            report["timings_seconds"]["ai"] = report["ai"]["elapsed_seconds"]
        report["stage"] = "write_and_validate"
        tick = time.perf_counter()
        report["variants"] = {}
        for name, label, image in variants:
            output = output_dir / f"{name}.pdf"
            image_pdf(image, rendered.page_size, output)
            checks = validate_image_pdf(output, image, rendered.page_size)
            with Image.open(image) as opened:
                image_size = list(opened.size)
            report["variants"][name] = {"pdf": str(output), "pdf_bytes": output.stat().st_size,
                                        "image_size": image_size,
                                        "T_variant_from_A": [[image_size[0] / rendered.image_size[0], 0, 0],
                                                             [0, image_size[1] / rendered.image_size[1], 0],
                                                             [0, 0, 1]],
                                        "image_sha256": sha256(image), "validation": checks}
            if not checks["passed"]:
                raise ValueError(f"Image PDF validation failed: {name}")
        if ai:
            items = [(label, image) for _, label, image in variants]
            grid_comparison(items, rendered.page_size, output_dir / "comparison.pdf")
            grid_comparison(items, rendered.page_size, output_dir / "details.pdf", detail=True)
            report["detail_regions_normalized"] = [[0.08, y, 0.92, y + 0.18] for y in (0.10, 0.36, 0.62)]
        else:
            comparison_pdf(rendered.image_path, enhanced, rendered.page_size, output_dir / "comparison.pdf")
        with pymupdf.open(output_dir / "comparison.pdf") as doc:
            # Preview only; full-resolution images remain embedded in the PDFs.
            scale = min(1600 / doc[0].rect.width, 1600 / doc[0].rect.height)
            doc[0].get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False).save(output_dir / "comparison.png")
        report["timings_seconds"]["pdf_write_validation_preview"] = time.perf_counter() - tick
        report.update(status="ok", stage="done", visual_review="pending")
        report["artifacts"] = [f"{name}.pdf" for name, _, _ in variants] + ["comparison.pdf", "comparison.png"]
        if ai:
            report["artifacts"].append("details.pdf")
            report["ai_completed"] = report["ai"]["status"] == "ok"
            if not report["ai_completed"]:
                report["visual_review"] = "AI failed; review baselines only"
    except Exception as exc:
        report.update(status="failed", error=f"{type(exc).__name__}: {exc}")
    report["original_unchanged"] = source.is_file() and sha256(source) == report["input_sha256"]
    if not report["original_unchanged"]:
        report.update(status="failed", error="Input file changed during processing")
    report["timings_seconds"]["total"] = time.perf_counter() - start
    report["process_peak_memory"] = process_peak_memory()
    write_json(output_dir / "report.json", report)
    return report


def publish(report: dict, destination: Path) -> Path:
    """Copy only finished review artifacts; never publish a failed run or overwrite."""
    if report["status"] != "ok":
        raise ValueError("Cannot publish a failed comparison")
    destination = destination.expanduser().resolve()
    if destination.is_relative_to(PROJECT_ROOT) and not destination.is_relative_to(PROJECT_ROOT / "outputs"):
        raise ValueError("Project deliverables must be under outputs/")
    destination.mkdir(parents=True, exist_ok=False)
    run_dir = Path(report["run_dir"])
    names = report["artifacts"]
    for name in names:
        with (run_dir / name).open("rb") as source, (destination / name).open("xb") as target:
            shutil.copyfileobj(source, target)
    published = dict(report, published_dir=str(destination),
                     published_sha256={name: sha256(destination / name) for name in names})
    if "ai" in report and Path(report["ai"].get("log", "")).is_file():
        shutil.copyfile(report["ai"]["log"], destination / "ai.log")
        published["published_sha256"]["ai.log"] = sha256(destination / "ai.log")
    write_json(destination / "report.json", published)
    return destination


def main() -> int:
    parser = argparse.ArgumentParser(description="0B: image-only comparison with optional offline GAN, no OCR")
    parser.add_argument("input", type=Path)
    parser.add_argument("--page", type=int, default=1)
    parser.add_argument("--dpi", type=int, help="default: 300 for A/B, 72 with --ai")
    parser.add_argument("--ai", action="store_true", help="add Lanczos 4x and local GAN 4x groups")
    parser.add_argument("--ai-tile", type=int, default=64)
    parser.add_argument("--ai-timeout", type=float, default=300, help="seconds; no automatic retry")
    parser.add_argument("--output-dir", type=Path, help="new run directory outside the shared project")
    parser.add_argument("--publish-dir", type=Path, help="new review directory; default: outputs/<unique run name>")
    parser.add_argument("--contrast", type=float, default=0.35, help="A/B only: CLAHE blend from 0 to 1")
    parser.add_argument("--sharpen", type=float, default=0.25, help="A/B only: unsharp amount from 0 to 1")
    args = parser.parse_args()
    groups = "A-upsample-C" if args.ai else "AB"
    name = f"{args.input.stem}-p{args.page}-{groups}-{datetime.now().astimezone():%Y%m%d-%H%M%S-%f}"
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".local" / "state")))
    try:
        ai = AIConfig(tile=args.ai_tile, timeout=args.ai_timeout) if args.ai else None
        config = None
        if not ai:
            from .enhance import EnhanceConfig
            config = EnhanceConfig(contrast_blend=args.contrast, sharpen_amount=args.sharpen)
        destination = args.publish_dir or PROJECT_ROOT / "outputs" / name
        # Detect accidental reuse before doing image processing.
        if destination.expanduser().resolve().exists():
            raise FileExistsError(f"Refusing to overwrite {destination}")
        report = run(args.input, args.output_dir or base / "pdf-enhancer" / "runs" / name,
                     args.page, args.dpi if args.dpi is not None else (72 if ai else 300), config, ai)
        if report["status"] == "ok":
            report["published_dir"] = str(publish(report, destination))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Error: {exc}\n")
    print(json.dumps({key: report[key] for key in ("status", "stage", "ai_completed", "published_dir", "run_dir", "error")
                      if key in report}, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "ok" and report.get("ai_completed", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
