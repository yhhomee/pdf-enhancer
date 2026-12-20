"""Conservative traditional enhancement without resizing, rotation, or OCR."""

from dataclasses import asdict, dataclass
import math
from pathlib import Path
import time

import cv2
import numpy as np
from PIL import Image


@dataclass(frozen=True)
class EnhanceConfig:
    contrast_blend: float = 0.35
    clahe_clip: float = 2.0
    clahe_grid: int = 8
    sharpen_amount: float = 0.25
    sharpen_sigma: float = 1.0
    color_threshold: int = 24

    def __post_init__(self):
        limits = {"contrast_blend": (0, 1), "clahe_clip": (0.1, 4),
                  "sharpen_amount": (0, 1), "sharpen_sigma": (0.1, 3)}
        for name, (low, high) in limits.items():
            value = getattr(self, name)
            if isinstance(value, bool) or not math.isfinite(value) or not low <= value <= high:
                raise ValueError(f"{name} must be finite and between {low} and {high}")
        for name, low, high in (("clahe_grid", 2, 32), ("color_threshold", 1, 255)):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise ValueError(f"{name} must be an integer between {low} and {high}")


def enhance_image(source: Path, output: Path, config: EnhanceConfig) -> dict:
    """Change luminance on neutral pixels, preserving saturated RGB pixels exactly.

    The simple RGB-range mask is a precaution, not semantic stamp recognition.
    Faint colored content and photos still need visual review. No binarization,
    background removal, denoising, or geometry correction is applied.
    """
    start = time.perf_counter()
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite {output}")
    with Image.open(source) as image:
        if image.width * image.height > 40_000_000:
            raise ValueError("Image exceeds the 40-million-pixel budget")
        rgb = np.array(image.convert("RGB"))
    channels = cv2.cvtColor(rgb, cv2.COLOR_RGB2YCrCb)
    luminance = channels[:, :, 0]
    adjusted = luminance.astype(np.float32)
    if config.contrast_blend:
        local = cv2.createCLAHE(clipLimit=config.clahe_clip,
                               tileGridSize=(config.clahe_grid, config.clahe_grid)).apply(luminance)
        adjusted += config.contrast_blend * (local.astype(np.float32) - adjusted)
    if config.sharpen_amount:
        blurred = cv2.GaussianBlur(adjusted, (0, 0), config.sharpen_sigma)
        adjusted += config.sharpen_amount * (adjusted - blurred)
    delta = np.rint(np.clip(adjusted, 0, 255)).astype(np.int16) - luminance.astype(np.int16)
    # Add the same luminance delta to RGB instead of round-tripping through a
    # color space; zero-strength enhancement is therefore an exact identity.
    protected = np.ptp(rgb, axis=2) >= config.color_threshold
    delta[protected] = 0
    enhanced = np.clip(rgb.astype(np.int16) + delta[:, :, None], 0, 255).astype(np.uint8)
    with output.open("xb") as stream:
        Image.fromarray(enhanced).save(stream, format="PNG")
    absolute = np.abs(enhanced.astype(np.int16) - rgb.astype(np.int16))
    return {"algorithm": "luminance CLAHE blend followed by unsharp mask; RGB-range color protection",
            "config": asdict(config), "opencv_version": cv2.__version__,
            "image_size": [rgb.shape[1], rgb.shape[0]],
            "T_B_from_A": np.eye(3).tolist(), "geometry_changed": False,
            "protected_color_pixels": int(protected.sum()),
            "protected_color_pixels_unchanged": bool(np.array_equal(enhanced[protected], rgb[protected])),
            "changed_pixel_fraction": float(np.any(absolute, axis=2).mean()),
            "mean_absolute_channel_change": float(absolute.mean()),
            "elapsed_seconds_including_png": time.perf_counter() - start,
            "limitations": ["color mask is not semantic protection", "faint strokes require visual review",
                            "pixel changes do not measure readability or OCR accuracy"]}
