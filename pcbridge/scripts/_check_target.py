"""A tiny window that `live_final_check.py --supervised` clicks and types into. Not for users, not collected by pytest.

    python scripts/_check_target.py <window title> <state file>

After every change and every 100 ms it writes {"text", "window_active", "field_focus"} as JSON to the state file, so the
check can see what arrived and refuses to type unless this window and its field really have the focus.
"""
import json
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QVBoxLayout, QWidget

title, out = sys.argv[1], Path(sys.argv[2])
app = QApplication([])
win = QWidget()
win.setWindowTitle(title)
win.setWindowFlag(Qt.WindowStaysOnTopHint, True)
box = QVBoxLayout(win)
box.addWidget(QLabel("pcbridge live check: this window is clicked and typed into on purpose. Hands off."))
field = QLineEdit()
field.setAccessibleName("check field")          # UI Automation skips unnamed controls
box.addWidget(field)


def dump() -> None:
    try:
        out.write_text(json.dumps({"text": field.text(), "window_active": win.isActiveWindow(),
                                   "field_focus": field.hasFocus()}), encoding="utf-8")
    except OSError:
        pass


field.textChanged.connect(lambda _text: dump())
timer = QTimer()
timer.timeout.connect(dump)
timer.start(100)
win.move(160, 160)
win.resize(600, 130)
win.show()
win.raise_()
win.activateWindow()
sys.exit(app.exec())
