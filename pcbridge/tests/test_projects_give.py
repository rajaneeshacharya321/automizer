"""The Projects page hands a task to an agent the way the phone app does."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton

from pcbridge.overlay import projects_view


class Chat:
    def __init__(self):
        self.given, self.queued = [], []

    def give_to_agent(self, prompt):
        self.given.append(prompt)

    def add_to_queue(self, title, details):
        self.queued.append((title, details))
        return True


class Owner:
    def __init__(self):
        self.chat = Chat()

    def chat_view(self):
        return self.chat


def test_task_buttons(monkeypatch):
    app = QApplication.instance() or QApplication([])
    task = {"id": "T-001", "title": "Fix it", "steps": [], "done": 0, "group": "Not started", "file": "BACKLOG.md"}
    monkeypatch.setattr(projects_view, "find_projects", lambda: {"Shop": [task]})
    owner = Owner()
    view = projects_view.ProjectsView(owner)
    view.reload()
    buttons = {b.text(): b for b in view.tree.findChildren(QPushButton)}
    buttons["Give to agent"].click()
    buttons["Add to queue"].click()
    prompt = owner.chat.given[0]
    assert "T-001 Fix it (file BACKLOG.md)" in prompt and prompt.count("{agent}") == 2
    assert owner.chat.queued == [("Shop: T-001 Fix it", "File: BACKLOG.md")]
    assert not buttons["Add to queue"].isEnabled()
    app.processEvents()
