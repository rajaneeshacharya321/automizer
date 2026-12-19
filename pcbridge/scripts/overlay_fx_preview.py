"""Draws the REAL overlay Canvas (aurora edge, status bar, agent cursor, click effect) onto fake desktops.

Run:  python scripts/overlay_fx_preview.py [seconds]     (default 60; saves overlay_fx_preview.png in the temp folder)
Nothing is shown over your real screen and no settings are changed (temporary settings file).
"""
import sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QLabel
from pcbridge.overlay import app as ov

W, H = 1440, 900
TW, TH = 760, 475
qa = QApplication.instance() or QApplication([])
tmp = Path(tempfile.mkdtemp())

CASES = [
    ("Control frame, cyan, dark desktop", dict(glow_color="cyan", glow_pattern="bezel", ring_style="lock"), False, "Clicking Save", "run"),
    ("Control frame, violet, light window", dict(glow_color="purple", glow_pattern="bezel", ring_style="lock", glow_size="huge"), True, "Typing", "run"),
    ("Control frame, tab at bottom, blocked", dict(glow_color="amber", glow_pattern="bezel", ring_style="lock", hud_pos="bottom"), True, "Blocked", "blocked"),
    ("Emergency stop: hazard frame", dict(glow_color="red", glow_pattern="bezel", ring_style="lock"), False, "Stopped by panic key", "panic"),
]


def tile(title, look, light, action, state):
    s = ov.Settings(tmp / f"{abs(hash(title))}.json")
    for k, v in look.items():
        s.set(k, v)
    s.set("dim", False)
    c = ov.Canvas(s)
    c.resize(W, H)
    c.dpr = 1.0
    now = time.monotonic()
    c.glow_t0, c.glow_until = now - 5, now + 100
    c.hud.update(action=action, state=state, steps=14, t0=now - 151,
                 recent=[("Reading the window", now - 1.0), ("Looking at the screen", now - 3.0), ("Pressing keys", now - 5.0)])
    c.hud_t_in, c.hud_until = now - 5, now + 100
    c.cur, c.cur_to, c.cur_until, c.cur_t_in = [W * 0.60, H * 0.60], (W * 0.62, H * 0.62), now + 100, now - 5
    c.cur_press = now - 0.1
    c.rings = [(W * 0.62, H * 0.62, now - 0.3)]
    img = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    g = QLinearGradient(0, 0, W, H)
    g.setColorAt(0, QColor(60, 90, 150)); g.setColorAt(1, QColor(30, 40, 80))
    p.fillRect(0, 0, W, H, g)
    p.fillRect(QRectF(W * 0.18, H * 0.2, W * 0.64, H * 0.62), QColor(236, 238, 244) if light else QColor(30, 33, 44))
    p.fillRect(QRectF(W * 0.55, H * 0.56, W * 0.12, H * 0.08), QColor(70, 120, 220))
    p.drawPixmap(0, 0, c.grab())
    p.setPen(QColor(255, 255, 255)); p.setFont(QFont("Segoe UI", 22, QFont.Bold))
    p.drawText(30, H - 24, title)
    p.end()
    img.save(str(Path(tempfile.gettempdir()) / f"overlay_tile_{abs(hash(title)) % 1000}.png"))
    return img.scaled(TW, TH, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


cols = 2
rows = (len(CASES) + cols - 1) // cols
sheet = QImage(cols * TW + (cols + 1) * 8, rows * TH + (rows + 1) * 8, QImage.Format_ARGB32)
sheet.fill(QColor(16, 18, 24))
sp = QPainter(sheet)
for i, case in enumerate(CASES):
    sp.drawImage(8 + (i % cols) * (TW + 8), 8 + (i // cols) * (TH + 8), tile(*case))
sp.end()
out = Path(tempfile.gettempdir()) / "overlay_fx_preview.png"
sheet.save(str(out))
print("saved", out)
lab = QLabel(); lab.setWindowTitle("Overlay fx preview")
_pm = QPixmap.fromImage(sheet)
if len(sys.argv) > 2:                      # show one tile at a time: argv[2] = tile number
    _i = int(sys.argv[2])
    _pm = QPixmap.fromImage(sheet.copy(8 + (_i % cols) * (TW + 8), 8 + (_i // cols) * (TH + 8), TW, TH))
_av = qa.primaryScreen().availableGeometry()
if _pm.width() > _av.width() - 20 or _pm.height() > _av.height() - 60:
    _pm = _pm.scaled(_av.width() - 20, _av.height() - 60, Qt.KeepAspectRatio, Qt.SmoothTransformation)
lab.setPixmap(_pm); lab.show(); lab.move(0, 0)
QTimer.singleShot(int(float(sys.argv[1]) * 1000) if len(sys.argv) > 1 else 60000, qa.quit)
qa.exec()

