"""Open the real Agent Chat window with sample data, so its look can be checked on screen (Gojo).

Run:  python scripts/preview_chat_window.py [seconds]      (default 120; closes itself)
Uses a fake client: nothing is sent to the server and no accounts are touched.
"""
import sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication
from pcbridge.overlay import app as ov


class FakeClient(QObject):
    event = Signal(dict)
    def send(self, m): pass
    def isRunning(self): return False


class FakeApp:
    client = FakeClient()
    cfg = type("C", (), {"data_dir": Path(tempfile.gettempdir())})()


def sample():
    now = time.time()
    agents = [
        {"username": "Gojo", "status": "busy", "presence": "recent", "activity": "Overlay + chat UI polish", "provider": "Claude", "model": "Sonnet 5.5", "plan": "Pro", "chrome_profile_dir": "Profile 7", "chrome_email": "r5@example.com"},
        {"username": "Lelouch", "status": "available", "presence": "recent", "activity": "Overlay options", "provider": "Claude", "model": "Sonnet 5.5", "plan": "Pro", "chrome_profile_dir": "Profile 10"},
        {"username": "Erwin", "status": "busy", "presence": "stale", "activity": "Chrome profile binding", "provider": "Claude", "model": "Sonnet 5.5", "stalled": True},
        {"username": "Senku", "status": "limited", "presence": "recent", "activity": "", "provider": "Claude", "model": "Sonnet 5.5", "limited": True, "reset_at": "2026-12-19T19:15"},
        {"username": "Kurisu", "status": "offline", "presence": "stale", "activity": "", "provider": "ChatGPT", "model": "GPT-6"},
    ]
    msgs = [
        {"from": "owner", "from_id": "owner", "body": "Make the chat window look better and give me overlay options.", "timestamp": now - 86400 * 1 - 300, "to_ids": ["a", "b"], "delivered_to": ["a", "b"], "read_by": ["a"]},
        {"from": "Lelouch", "from_id": "l", "body": "On it. Added 11 glow colours, sizes and label styles.", "timestamp": now - 3600},
        {"from": "Gojo", "from_id": "g", "body": "I will check the look on screen and fix spacing.\nSecond line to test wrapping of a longer message so the bubble width is visible.", "timestamp": now - 1800},
        {"from": "owner", "from_id": "owner", "body": "Great, thanks!", "timestamp": now - 60, "to_ids": ["a", "b"], "delivered_to": ["a", "b"], "read_by": []},
    ]
    tasks = [
        {"id": "t8", "title": "Overlay design options", "priority": "high", "status": "in_progress", "assignee": "Gojo"},
        {"id": "t3", "title": "Add git remote and push", "priority": "normal", "status": "open", "assignee": ""},
        {"id": "t9", "title": "Polish roster rows", "priority": "low", "status": "blocked", "assignee": "Erwin"},
    ]
    return {"channels": [{"id": "general", "kind": "channel", "name": "general"}, {"id": "ui", "kind": "channel", "name": "ui-design"}],
            "agents": agents, "tasks": tasks, "messages": msgs}


qa = QApplication.instance() or QApplication([])
w = ov.AgentChatWindow(FakeApp())
w.setWindowTitle("Automizer chat PREVIEW (Gojo)")
w.timer.stop()
w.render(sample())
w.show()
QTimer.singleShot(int(float(sys.argv[1]) * 1000) if len(sys.argv) > 1 else 120000, qa.quit)
qa.exec()
