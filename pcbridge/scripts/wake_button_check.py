"""Offscreen check of the "Wake all agents" button: it is visible and tall enough, it is in the Manage menu, and clicking it builds the
confirmation dialog from the roster (agents without a Chrome profile are left out, limited ones start unticked) without waking anything.

Run from pcbridge/ with PYTHONPATH set to that folder:  python scripts/wake_button_check.py
Prints WAKE OK or WAKE FAIL.
"""
import os, sys, tempfile, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QDialog, QListWidget, QPlainTextEdit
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
agents = [
    {"username": "Ann", "provider": "Claude", "status": "busy", "presence": "recent", "chrome_profile_dir": "Profile 1", "chrome_profile_name": "Ann P"},
    {"username": "Bo", "provider": "ChatGPT", "status": "busy", "presence": "recent", "chrome_profile_dir": "Profile 2", "limited": True},
    {"username": "NoProfile", "provider": "Claude", "status": "offline", "presence": "stale"},
]
w.render({"channels": [{"id": "general", "kind": "channel", "name": "general"}], "agents": agents, "tasks": [], "messages": []})
w.resize(1120, 720); w.show(); qa.processEvents()

seen = {}
orig_exec = QDialog.exec


def fake_exec(self):
    if self.windowTitle() == "Wake all agents":
        lst = self.findChild(QListWidget)
        seen["rows"] = [(lst.item(i).data(ov.Qt.UserRole), lst.item(i).checkState() == ov.Qt.Checked) for i in range(lst.count())]
        seen["has_prompt_box"] = self.findChild(QPlainTextEdit) is not None
        return QDialog.Rejected
    return orig_exec(self)


QDialog.exec = fake_exec
w.wake_btn.click(); qa.processEvents()
labels = [a.text() for a in w.manage_toggle.menu().actions() if not a.isSeparator()]
ok = (w.wake_btn.isVisibleTo(w) and w.wake_btn.height() >= 28 and "Wake all agents…" in labels
      and seen.get("rows") == [("Ann", True), ("Bo", False)] and seen.get("has_prompt_box") and not w._wake_running)
print("WAKE OK" if ok else f"WAKE FAIL height={w.wake_btn.height()} menu={labels} seen={seen}")
sys.exit(0 if ok else 1)
