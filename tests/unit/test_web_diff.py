from PIL import Image
from io import BytesIO

from rv_agent_web import screenshot_l0_diff


def _png(color: tuple[int, int, int]) -> bytes:
    img = Image.new("RGB", (64, 64), color)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_screenshot_diff_detects_change():
    a = _png((0, 0, 0))
    b = _png((255, 255, 255))
    out = screenshot_l0_diff(a, b, threshold=0.01)
    assert out["changed"] is True


def test_screenshot_diff_same():
    a = _png((10, 10, 10))
    out = screenshot_l0_diff(a, a, threshold=0.01)
    assert out["changed"] is False


def test_l1_bbox_on_change():
    from rv_agent_web import screenshot_l1_bbox

    a = _png((0, 0, 0))
    b = _png((255, 0, 0))
    out = screenshot_l1_bbox(a, b)
    assert out["has_bbox"] is True
    assert out["nw"] is not None
