"""Screenshot effect checks for L3 Web Agent."""

from __future__ import annotations

from io import BytesIO
from typing import Any

from PIL import Image, ImageChops


def screenshot_l0_diff(before: bytes, after: bytes, threshold: float = 0.01) -> dict[str, Any]:
    """Downsampled mean absolute diff; identical frames => unchanged."""
    a = Image.open(BytesIO(before)).convert("RGB").resize((160, 100))
    b = Image.open(BytesIO(after)).convert("RGB").resize((160, 100))
    diff = ImageChops.difference(a, b)
    if diff.getbbox() is None:
        return {"changed": False, "diff_score": 0.0, "level": "L0"}

    hist = diff.histogram()
    total = 0.0
    n = 0
    for channel in range(3):
        base = channel * 256
        for i in range(256):
            c = hist[base + i]
            total += i * c
            n += c
    score = (total / max(n, 1)) / 255.0
    return {
        "changed": score >= threshold,
        "diff_score": round(float(score), 4),
        "level": "L0",
    }


def screenshot_l1_bbox(before: bytes, after: bytes, threshold: int = 28) -> dict[str, Any]:
    """Coarse structural bbox of changed region (normalized 0..1)."""
    a = Image.open(BytesIO(before)).convert("RGB").resize((320, 200))
    b = Image.open(BytesIO(after)).convert("RGB").resize((320, 200))
    diff = ImageChops.difference(a, b)
    # threshold per-channel roughly via point
    mask = diff.convert("L").point(lambda p: 255 if p > threshold else 0)
    bbox = mask.getbbox()
    if not bbox:
        return {"has_bbox": False, "nx": None, "ny": None, "nw": None, "nh": None, "level": "L1"}
    x0, y0, x1, y1 = bbox
    w, h = 320, 200
    return {
        "has_bbox": True,
        "nx": round(x0 / w, 4),
        "ny": round(y0 / h, 4),
        "nw": round((x1 - x0) / w, 4),
        "nh": round((y1 - y0) / h, 4),
        "level": "L1",
    }
