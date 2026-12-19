"""Offscreen check: with 'Manage agents' expanded, its buttons keep a readable height (they were squeezed to thin lines).

Run from pcbridge/ with PYTHONPATH set to that folder:  python scripts/manage_group_check.py [out.png]
Prints MANAGE OK or MANAGE FAIL; saves a picture of the window when a path is given.
"""
import os, sys, tempfile, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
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
w.timer.stop()
agents = [{"username": f"Agent{i}", "status": "busy" if i < 2 else "offline", "presence": "recent" if i < 2 else "stale",
           "activity": "work", "provider": "Claude", "model": "Sonnet 5.5"} for i in range(6)]
w.render({"channels": [{"id": "general", "kind": "channel", "name": "general"}], "agents": agents,
          "tasks": [{"id": "t1", "title": "A task", "priority": "normal", "status": "open", "assignee": ""}],
          "messages": [{"from": "Agent0", "from_id": "a", "body": "hello", "timestamp": time.time()}]})
w.resize(1120, 720)
w.show()
w.manage_toggle.setChecked(True)
qa.processEvents()
heights = {b.text(): b.height() for b in (w.profile_btn, w.register_btn, w.chrome_btn, w.never_btn, w.limit_btn, w.unlimit_btn, w.delete_btn)}
ok = all(h >= 28 for h in heights.values())
print("MANAGE OK" if ok else f"MANAGE FAIL {heights}")
if len(sys.argv) > 1:
    w.grab().save(sys.argv[1])
sys.exit(0 if ok else 1)
