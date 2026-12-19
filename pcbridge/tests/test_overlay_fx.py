import time

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("websockets")

from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from pcbridge.overlay import fx  # noqa: E402

W, H = 800, 500
_qa = QApplication.instance() or QApplication([])  # fonts need a Qt application


def _paint(fn):
    img = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    out = fn(p)
    p.end()
    return img, out


def _hud(state="run", action="Clicking Save", steps=5):
    return {"name": "Claude", "action": action, "steps": steps, "state": state, "t0": time.monotonic() - 70}


def test_bezel_is_solid_on_every_edge_and_returns_the_tab():
    img, rect = _paint(lambda p: fx.paint_bezel(p, W, H, 1.0, QColor("#00d8ff"), 1.0, 8.0, 1.0, _hud()))
    for x, y in ((3, H // 2), (W - 4, H // 2), (W // 4, 3), (W // 4, H - 4)):
        assert img.pixelColor(x, y).alpha() == 255          # opaque: a frame, not a glow
    assert img.pixelColor(W // 2, H // 2).alpha() == 0     # screen interior untouched
    assert rect is not None and rect.width() > 100 and rect.top() == 0


def test_bezel_tab_can_sit_at_the_bottom_and_can_be_hidden():
    _img, rect = _paint(lambda p: fx.paint_bezel(p, W, H, 1.0, QColor("#ffffff"), 1.0, 8.0, 1.0, _hud(), pos="bottom"))
    assert rect is not None and rect.bottom() == H
    _img, rect = _paint(lambda p: fx.paint_bezel(p, W, H, 1.0, QColor("#ffffff"), 1.0, 8.0, 1.0, _hud(), show_tab=False))
    assert rect is None


def test_bezel_invisible_when_faded_out():
    img, rect = _paint(lambda p: fx.paint_bezel(p, W, H, 1.0, QColor("#00d8ff"), 0.0, 8.0, 1.0, _hud()))
    assert rect is None and img.pixelColor(3, H // 2).alpha() == 0


@pytest.mark.parametrize("state", ["run", "blocked", "error", "panic"])
def test_bezel_changes_colour_with_state(state):
    img, _ = _paint(lambda p: fx.paint_bezel(p, W, H, 1.0, QColor("#00d8ff"), 1.0, 8.0, 1.0, _hud(state)))
    c = img.pixelColor(3, H // 2)
    assert c.alpha() == 255
    if state == "blocked":
        assert c.red() > c.blue()                          # amber, not the cyan accent
    if state == "panic":
        assert c.red() > c.green()                         # red hazard colours


def test_other_painters_run_without_errors():
    col = QColor("#8a6cff")
    _paint(lambda p: fx.paint_aurora(p, W, H, 2.0, col, 1.0, 40.0))
    _img, extra = _paint(lambda p: fx.paint_hud(p, W, H, 2.0, dict(_hud(), recent=[("Reading", time.monotonic())]), col))
    assert extra is not None
    _paint(lambda p: fx.paint_cursor(p, 100, 100, 1.0, col, "Claude", press=0.5))
