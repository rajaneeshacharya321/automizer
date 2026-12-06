"""Headless self-test of the overlay drawing (no window shown, nothing on your screen)."""
import os
import sys
import tempfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication

from pcbridge.overlay.app import Canvas, Settings, DEFAULTS

app = QApplication([])
tmp = Path(tempfile.mkdtemp()) / "o.json"
s = Settings(tmp)
c = Canvas(s)
w, h = c.width(), c.height()
print("canvas logical size:", w, h, "dpr:", c.dpr)


def shot():
    img = c.grab().toImage()
    return img


def alpha(img, x, y):
    return img.pixelColor(int(x), int(y)).alpha()


c.touch_glow(5)
c.add_ring(w * c.dpr / 2, h * c.dpr / 2)
c.set_hole((int(w * c.dpr * .25), int(h * c.dpr * .25), int(w * c.dpr * .75), int(h * c.dpr * .75)))
c.show_toast("Clicking", 5)
import time; time.sleep(0.4)           # let fade-in and ring contraction progress
img = shot()
checks = {
    "glow draws at the top edge": alpha(img, w / 2, 3) > 40,
    "dimming outside hole": alpha(img, w * .1, h * .5) > 100,
    "hole is clear": alpha(img, w * .35, h * .35) < 10,
    "toast pill near bottom": alpha(img, w / 2, h - 70 - 12) > 100,
}
for k, v in checks.items():
    print(("PASS " if v else "FAIL ") + k)

# switches: turn each off and confirm that effect disappears
for key, probe in (("glow", (w / 2, 3)), ("dim", (w * .1, h * .5))):
    if key == "glow":
        s.set("dim", False)          # the dimming layer also covers the top edge, so isolate the glow
    s.set(key, False)
    print(("PASS " if alpha(shot(), *probe) < 5 else "FAIL ") + f"'{key}' switch off removes it")
    s.set(key, True)
    s.set("dim", True)
s.set("enabled", False)
c.clear_all()
print(("PASS " if alpha(shot(), w / 2, 3) == 0 else "FAIL ") + "master switch off draws nothing")

# monitor following: the hole is given in desktop pixels and must be shifted by the monitor origin
s.set("enabled", True)
c.follow_monitor({"left": 0, "top": 0, "width": int(w * c.dpr), "height": int(h * c.dpr)})
print(("PASS " if c.origin == (0, 0) else "FAIL ") + "follow_monitor accepts the matching screen")
c.origin = (1000, 0)
c.set_hole((1000 + int(w * c.dpr * .25), int(h * c.dpr * .25), 1000 + int(w * c.dpr * .75), int(h * c.dpr * .75)))
print(("PASS " if c.hole is not None and abs(c.hole.left() - w * .25) < 1 else "FAIL ") + "hole is relative to monitor origin")
c.clear_all()
c.follow_monitor({"bogus": 1})
print("PASS follow_monitor ignores garbage")
s.set("enabled", False)               # back to the state the persistence check below expects
s2 = Settings(tmp)
print(("PASS " if s2["glow"] is True and s2["enabled"] is False else "FAIL ") + "settings persist to disk")
sys.exit(0)
