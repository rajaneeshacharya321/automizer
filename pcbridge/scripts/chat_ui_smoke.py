"""Offscreen smoke test for the redesigned chat window (Lelouch)."""
import os, sys, tempfile, time
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
from pcbridge.overlay import app as ov


class FakeClient(QObject):
    event = Signal(dict)
    def send(self, m): pass
    def isRunning(self): return False


class FakeApp:
    client = FakeClient()
    cfg = type("C", (), {"data_dir": Path(tempfile.gettempdir())})()


qa = QApplication.instance() or QApplication([])
w = ov.AgentChatWindow(FakeApp())
now = time.time()
w.render({"channels": [{"id": "general", "kind": "channel", "name": "general"}],
          "agents": [{"username": "Lelouch", "status": "busy", "presence": "recent", "activity": "UI", "provider": "Claude"}],
          "tasks": [],
          "messages": [{"from": "owner", "from_id": "owner", "body": "hi <b>", "timestamp": now, "to_ids": ["a"], "delivered_to": ["a"], "read_by": ["a"]},
                       {"from": "Lelouch", "from_id": "x", "body": "hello", "timestamp": now + 5}]})
html = w.messages.toPlainText()
assert "Lelouch" in html and "hello" in html, html
assert "Seen 1/1" in html, html
assert w.manage_toggle.menu() is not None and len(w.manage_toggle.menu().actions()) >= 7   # Manage agents is one dropdown menu
for key in ("glow_style", "toast_size", "toast_style", "ring_size"):
    assert key in ov.CHOICES
for name, preset in ov.PRESETS.items():
    for k, v in preset.items():
        assert k in ov.CHOICES and v in [o[0] for o in ov.CHOICES[k][1]], (name, k, v)
print("PASS presets only use valid options")

import types
class Canvas:
    dpr = 1.0
    def width(self): return 800
    def height(self): return 600
    def show_toast(self, *a): pass
    def touch_glow(self, *a): pass
    def add_ring(self, *a): pass
fake = types.SimpleNamespace(settings=ov.Settings(Path(tempfile.gettempdir()) / "ov_smoke.json"), checks={}, choice_groups={},
                             canvas=Canvas(), test_effects=lambda: None)
for name in ("resolve_preset", "apply_preset", "set_choice", "_sync_dialog"):
    setattr(fake, name, types.MethodType(getattr(ov.App, name), fake))
dlg = ov.OverlaySettingsDialog(fake)
fake.overlay_dialog = dlg
fake.apply_preset("Neon Tokyo")
assert fake.settings["glow_color"] == "cyan" and dlg.preset.currentText() == "Neon Tokyo", dlg.preset.currentText()
fake.apply_preset("Stealth"); fake.apply_preset("Classic")
assert fake.settings["dim_level"] == "normal", "preset must reset options it does not name"
dlg.change("glow_color", "gold")
assert dlg.preset.currentText() == "Custom" and fake.settings["glow_color"] == "gold"
print("PASS overlay settings dialog: presets, reset-to-default, custom detection")
print("PASS chat window renders; manage section toggles; new overlay choices registered")
