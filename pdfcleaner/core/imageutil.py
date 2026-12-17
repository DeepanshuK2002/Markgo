"""Image helpers used to recognise decorative banner images.

OpenCV is used for the pixel heuristics; if it is not installed the
geometry-only fallback still works.
"""
from __future__ import annotations

_CACHE: dict[tuple, bool] = {}

try:  # optional at import time, required by the app specification
    import cv2
    import numpy as np
except Exception:  # pragma: no cover - exercised only without opencv
    cv2 = None
    np = None


def _obj_key(obj) -> tuple:
    try:
        return (int(obj.objgen[0]), int(obj.objgen[1]))
    except Exception:
        return (id(obj), 0)


def _pil_image(obj):
    import pikepdf

    return pikepdf.PdfImage(obj).as_pil_image()


def _pixel_stats(obj) -> tuple[float, float]:
    """Return (dominant colour fraction, saturated colour fraction)."""
    with _pil_image(obj) as im:
        rgba = np.array(im.convert("RGBA")).astype(np.float32)
    alpha = rgba[..., 3:4] / 255.0
    rgb = rgba[..., :3] * alpha + 255.0 * (1.0 - alpha)  # composite over white
    rgb = rgb.astype(np.uint8)
    if rgb.shape[1] > 800:
        scale = 800 / rgb.shape[1]
        rgb = cv2.resize(rgb, (800, max(1, int(rgb.shape[0] * scale))))
    quant = (rgb // 32).astype(np.int32)
    codes = quant[..., 0] * 64 + quant[..., 1] * 8 + quant[..., 2]
    counts = np.bincount(codes.ravel())
    dominant = float(counts.max() / codes.size)
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    saturated = float(((hsv[:, :, 1] > 120) & (hsv[:, :, 2] > 80)).mean())
    return dominant, saturated


def is_banner_like(obj, max_height: int = 160, min_aspect: float = 8.0) -> bool:
    """True when an image looks like a wide decorative strip.

    Geometry alone (very wide, very short) is already a strong signal; when
    OpenCV is available the pixels are checked as well: a banner has one
    dominant background colour and only a little coloured text.
    """
    key = _obj_key(obj)
    if key in _CACHE:
        return _CACHE[key]

    ok = False
    try:
        width = int(obj.get("/Width"))
        height = int(obj.get("/Height"))
        if height and width / height >= min_aspect and height <= max_height:
            ok = True
            if cv2 is not None:
                try:
                    dominant, saturated = _pixel_stats(obj)
                    ok = dominant >= 0.5 and saturated <= 0.5
                except Exception:
                    ok = True
    except Exception:
        ok = False
    _CACHE[key] = ok
    return ok
