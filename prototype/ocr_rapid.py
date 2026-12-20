"""Pinned RapidOCR 3.10 adapter; explicit, verified local models and CPU only."""

from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
import hashlib
from importlib import metadata
from numbers import Real
import json
from pathlib import Path
import time
from unittest.mock import patch

import numpy as np
from PIL import Image, UnidentifiedImageError

from .geometry import quad_basis


MODEL_HASHES = {
    "Det": ("PP-OCRv6_det_small.onnx", "090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f"),
    "Rec": ("PP-OCRv6_rec_small.onnx", "6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884"),
    "Cls": ("ch_ppocr_mobile_v2.0_cls_mobile.onnx", "e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c"),
}


@dataclass
class OcrLine:
    text: str
    quad_O: list[list[float]]
    score: float | None
    reading_order: int
    rotation_cw: int | None = None
    orientation_score: float | None = None


@dataclass
class OcrResult:
    status: str
    image_size_O: tuple[int, int]
    lines: list[OcrLine] = field(default_factory=list)
    error: str | None = None
    elapsed_seconds: float = 0.0
    engine_version: str = "3.10.0"
    model_id: str = "PP-OCRv6-small-det-rec+PP-OCRv4-mobile-cls"
    effective_params: dict = field(default_factory=dict)
    model_files: dict = field(default_factory=dict)
    providers: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


def parse_result(raw, image_size: tuple[int, int]) -> OcrResult:
    """No exceptions or malformed responses may be mislabeled as a blank page."""
    try:
        if raw is None or not hasattr(raw, "boxes") or not hasattr(raw, "txts"):
            raise ValueError("Unexpected OCR response type")
        boxes, texts, scores = raw.boxes, raw.txts, getattr(raw, "scores", None)
        if texts is not None and isinstance(texts, (str, bytes)):
            raise ValueError("OCR texts must be a sequence of lines")
        if boxes is None:
            if texts is not None and len(texts):
                raise ValueError("Missing boxes for recognized text")
            boxes, texts = [], []
        if texts is None or len(boxes) != len(texts):
            raise ValueError("OCR box/text count mismatch")
        if scores is not None and len(scores) != len(texts):
            raise ValueError("OCR score count mismatch")
        rotations = getattr(raw, 'rotations_cw', None)
        orientation_scores = getattr(raw, 'orientation_scores', None)
        if rotations is not None and len(rotations) != len(texts):
            raise ValueError('OCR direction count mismatch')
        if orientation_scores is not None and len(orientation_scores) != len(texts):
            raise ValueError('OCR orientation confidence count mismatch')
        lines = []
        for i, (box, text) in enumerate(zip(boxes, texts)):
            if not isinstance(text, str) or any(ord(c) < 32 for c in text):
                raise ValueError("OCR must return single-line Unicode strings")
            quad = np.asarray(box, dtype=float)
            if quad.shape != (4, 2) or not np.isfinite(quad).all():
                raise ValueError("OCR quadrilateral must have four finite points")
            if (quad < -1).any() or (quad > np.asarray(image_size) + 1).any():
                raise ValueError("OCR box outside input image coordinate system")
            # Keep degenerate detections for the export stage to report and skip.
            quad_basis(quad)
            score = None if scores is None or scores[i] is None else float(scores[i])
            if score is not None and (not np.isfinite(score) or not 0 <= score <= 1):
                raise ValueError("Invalid OCR confidence")
            rotation = None if rotations is None else rotations[i]
            if rotation is not None and (type(rotation) is not int or rotation not in {0,90,180,270}):
                raise ValueError('Invalid OCR reading rotation')
            orientation_score = None if orientation_scores is None else orientation_scores[i]
            if orientation_score is not None and (isinstance(orientation_score, (bool, np.bool_)) or not isinstance(orientation_score, Real)):
                raise ValueError('Invalid OCR orientation confidence type')
            if (rotation is None) != (orientation_score is None):
                raise ValueError('Incomplete OCR reading direction metadata')
            orientation_score = None if orientation_score is None else float(orientation_score)
            if orientation_score is not None and (not np.isfinite(orientation_score) or not 0 <= orientation_score <= 1):
                raise ValueError('Invalid OCR orientation confidence')
            if text.strip():
                lines.append(OcrLine(text, quad.tolist(), score, len(lines), rotation, orientation_score))
        return OcrResult("ok" if lines else "no_text", image_size, lines)
    except (TypeError, ValueError, AttributeError, IndexError) as exc:
        return OcrResult("failed", image_size, error=str(exc))


@contextmanager
def no_downloads():
    # This pinned library routes model/dictionary/font downloads through this API.
    from rapidocr.utils.download_file import DownloadFile
    with patch.object(DownloadFile, "run", side_effect=RuntimeError("Offline prototype: downloads are disabled")):
        yield


class LocalOCR:
    def __init__(self, max_side: int = 2000, det_side: int = 736, *, correct_orientation=True, language="zh-en"):
        if language != "zh-en" or type(correct_orientation) is not bool:
            raise ValueError("Unsupported local OCR language or orientation option")
        if metadata.version("rapidocr") != "3.10.0":
            raise ValueError("This adapter requires rapidocr==3.10.0")
        if max_side < 64 or det_side < 64:
            raise ValueError("OCR size limits must be at least 64 pixels")
        root = Path(metadata.distribution("rapidocr").locate_file("rapidocr"))
        self.models = {}
        params = {"Global.max_side_len": max_side, "Global.min_side_len": 30,
                  "Global.use_preprocess_img": True, "Global.use_cls": correct_orientation,
                  "Global.return_word_box": False, "Det.limit_side_len": det_side,
                  "Det.limit_type": "min", "EngineConfig.onnxruntime.use_cuda": False,
                  "EngineConfig.onnxruntime.use_dml": False, "EngineConfig.onnxruntime.use_cann": False,
                  "EngineConfig.onnxruntime.use_coreml": False,
                  "EngineConfig.onnxruntime.intra_op_num_threads": 4,
                  "EngineConfig.onnxruntime.inter_op_num_threads": 1}
        for task, (name, expected) in MODEL_HASHES.items():
            path = root / "models" / name
            if not path.is_file():
                raise FileNotFoundError(f"Local OCR model missing: {path}; no download attempted")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest != expected:
                raise ValueError(f"Unexpected model hash: {path}; no download attempted")
            params[f"{task}.model_path"] = str(path)
            self.models[task] = {"name": name, "sha256": digest, "path": str(path)}
        import onnxruntime
        onnxruntime.disable_telemetry_events()
        from .ocr_orientation import OrientedRapidOCR
        from omegaconf import OmegaConf
        with no_downloads():
            self.engine = OrientedRapidOCR(params=params)
        self.params = json.loads(json.dumps(
            OmegaConf.to_container(self.engine.cfg, resolve=True, enum_to_str=True), default=str))

    def recognize(self, image_path: Path) -> OcrResult:
        start = time.perf_counter()
        size = (0, 0)
        try:
            with Image.open(image_path) as image:
                size = image.size
                image.verify()
            with no_downloads():
                raw = self.engine(str(image_path))
            result = parse_result(raw, size)
            result.warnings.extend(getattr(self.engine, 'detection_warnings', []))
            for task in ("det", "cls", "rec"):
                model = getattr(self.engine, f"text_{task}")
                if model is not None:
                    providers = model.session.session.get_providers()
                    result.providers[task] = providers
                    if providers != ["CPUExecutionProvider"]:
                        raise ValueError(f"Expected CPU-only inference, got {providers}")
        except Exception as exc:
            # Pillow classifies an unrecognized image as OSError, even if reading it succeeded.
            if isinstance(exc, (OSError, MemoryError)) and not isinstance(exc, UnidentifiedImageError):
                raise
            result = OcrResult("failed", size, error=f"{type(exc).__name__}: {exc}")
        result.elapsed_seconds = time.perf_counter() - start
        result.effective_params = self.params
        result.model_files = self.models
        return result
