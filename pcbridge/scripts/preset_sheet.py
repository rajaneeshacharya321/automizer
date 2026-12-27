"""Contact sheet of every overlay preset, drawn by the REAL Canvas class onto a fake desktop (Levi).

Run:  python scripts/preset_sheet.py [seconds]     (default 120; also saves preset_sheet.png in the temp folder)
Nothing is shown over your real screen and no settings are changed (it uses a temporary settings file).
"""
import sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QLabel
from pcbridge.overlay import app as ov

W, H = 1440, 900          # drawn at a realistic logical screen size
TW, TH = 480, 300         # shown 3x smaller, so glow/ring/label proportions are true
qa = QApplication.instance() or QApplication([])
tmp = Path(tempfile.mkdtemp())


def tile(name, preset):
    s = ov.Settings(tmp / f"{name}.json")
    for k, v in preset.items():
        s.set(k, v)
    c = ov.Canvas(s)
    c.resize(W, H)
    c.dpr = 1.0
    now = time.monotonic()
    c.glow_t0, c.glow_until = now - 5, now + 100               # glow fully faded in
    c.rings = [(W * 0.62, H * 0.5, now - 0.3)]
    c.toast = ("Clicking Save", now + 100)
    c.hole, c.hole_until = QRectF(W * 0.3, H * 0.28, W * 0.4, H * 0.44), now + 100
    img = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    g = QLinearGradient(0, 0, W, H)                              # fake desktop: light window on a blue wallpaper
    g.setColorAt(0, QColor(60, 90, 150)); g.setColorAt(1, QColor(30, 40, 80))
    p.fillRect(0, 0, W, H, g)
    p.fillRect(QRectF(W * 0.3, H * 0.28, W * 0.4, H * 0.44), QColor(236, 238, 244))
    p.fillRect(QRectF(W * 0.34, H * 0.62, W * 0.12, H * 0.08), QColor(70, 120, 220))
    p.drawPixmap(0, 0, c.grab())
    p.setPen(QColor(255, 255, 255)); p.setFont(QFont("Segoe UI", 30, QFont.Bold))
    p.drawText(30, 60, name)
    p.end()
    return img.scaled(TW, TH, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


names = list(ov.PRESETS)
cols = 3
rows = (len(names) + cols - 1) // cols
sheet = QImage(cols * TW + (cols + 1) * 8, rows * TH + (rows + 1) * 8, QImage.Format_ARGB32)
sheet.fill(QColor(16, 18, 24))
sp = QPainter(sheet)
for i, n in enumerate(names):
    sp.drawImage(8 + (i % cols) * (TW + 8), 8 + (i // cols) * (TH + 8), tile(n, ov.PRESETS[n]))
sp.end()
out = Path(tempfile.gettempdir()) / "preset_sheet.png"
sheet.save(str(out))
print("saved", out, "presets:", names)
lab = QLabel(); lab.setWindowTitle("Overlay preset sheet (Levi)")
lab.setPixmap(QPixmap.fromImage(sheet)); lab.show()
QTimer.singleShot(int(float(sys.argv[1]) * 1000) if len(sys.argv) > 1 else 120000, qa.quit)
qa.exec()
