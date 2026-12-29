"""Home page: state, permissions, effects and projects at a glance. Switches press the same actions as the tray."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from .. import reconnect
from .projects_view import StackBar
from .smooth import Smooth


def card(kind="card", margins=(16, 14, 16, 14)):
    frame = QFrame(objectName=kind)
    box = QVBoxLayout(frame)
    box.setContentsMargins(*margins)
    return frame, box


def rows_card():
    """A white card holding list rows with a 1px line between them."""
    return card(margins=(6, 4, 6, 4))


def add_row(box, row):
    if box.count():
        line = QFrame(objectName="rule")
        line.setFixedHeight(1)
        box.addWidget(line)
    box.addWidget(row)


def label(text="", kind=""):
    made = QLabel(text, objectName=kind)
    made.setWordWrap(True)
    return made


def button(text, action, kind=""):
    made = QPushButton(text, objectName=kind)
    made.clicked.connect(lambda _=False: action())
    return made


class HomePage(QScrollArea):
    def __init__(self, owner, projects):
        super().__init__()
        self.owner, self.projects, self.switches = owner, projects, []
        Smooth(self)
        self.setWidgetResizable(True)
        page = QWidget(objectName="home")
        self.setWidget(page)
        col = QVBoxLayout(page)
        col.setContentsMargins(20, 18, 20, 18)
        col.setSpacing(10)
        o = owner

        col.addWidget(QLabel("Home", objectName="title"))
        top = QHBoxLayout()
        top.setSpacing(10)
        self.server, self.server_note, self.server_btn, presses = self.status(top, lambda: o.server_toggle.trigger())
        presses.insertWidget(1, button("Restart server", o.restart_server))
        self.tunnel, note, self.tunnel_btn, _ = self.status(top, lambda: o.tunnel_toggle.trigger())
        note.setText("The address agents use to reach this PC.")
        col.addLayout(top)

        col.addWidget(QLabel("Permissions", objectName="section"))
        frame, box = rows_card()
        self.switch(box, o.allow_all_act, "Allow everything",
                    "Agents delete files and run risky commands without asking you.", "danger")
        self.switch(box, o.real_act, "Real desktop mode", "Agents can control this PC's mouse and keyboard.")
        self.switch(box, o.browser_act, "Automation browser", "Agents use a separate Chromium window.")
        self.switch(box, o.startup_act, "Start with Windows", "Open Automizer when you sign in.")
        col.addWidget(frame)

        col.addWidget(QLabel("Screen effects", objectName="section"))
        frame, box = card()
        chips = QGridLayout()
        for i, action in enumerate(o.checks.values()):
            chip = button(action.text(), action.trigger, "chip")
            chip.setCheckable(True)
            chips.addWidget(chip, i // 4, i % 4)
            self.switches.append((chip, action, None))
        box.addLayout(chips)
        col.addWidget(frame)

        col.addWidget(QLabel("Agent connectors", objectName="section"))
        frame, box = card()
        about = label("Paste the new connector address to replace it in every agent's Claude and ChatGPT. "
                      "Leave the mouse and keyboard alone while it runs.", "rowNote")
        row = QHBoxLayout()
        self.reconnector = reconnect.Runner()
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://…/mcp")
        self.reconnect_btn = button("Reconnect all agents", self.reconnect_agents, "primary")
        row.addWidget(self.url, 1)
        row.addWidget(self.reconnect_btn)
        self.reconnect_note = label(kind="rowNote")
        self.reconnect_note.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.reconnect_note.hide()    # shown once there is something to say
        box.addWidget(about)
        box.addLayout(row)
        box.addWidget(self.reconnect_note)
        col.addWidget(frame)

        col.addWidget(QLabel("Projects", objectName="section"))
        frame, self.rows = rows_card()
        col.addWidget(frame)

        tools = QHBoxLayout()
        for text, action in (("Agent chat", o.show_chat), ("Action log", o.show_log),
                             ("Overlay settings", o.show_overlay_settings)):
            tools.addWidget(button(text, action))
        col.addLayout(tools)
        col.addStretch()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1000)

    def status(self, row, action):
        frame, box = card()
        title, note = label(kind="rowTitle"), label(kind="rowNote")
        press = button("", action)
        presses = QHBoxLayout()
        presses.addWidget(press)
        presses.addStretch()
        box.addWidget(title)
        box.addWidget(note)
        box.addStretch()
        box.addLayout(presses)
        row.addWidget(frame, 1)
        return title, note, press, presses

    def switch(self, box, action, title, about, kind="row"):
        frame, inner = card(kind, (10, 9, 10, 9))
        row = QHBoxLayout()
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(label(title, "rowTitle"))
        text.addWidget(label(about, "rowNote"))
        toggle = button("Off", action.trigger, "switch")
        toggle.setCheckable(True)
        toggle.setFixedWidth(76)
        row.addLayout(text, 1)
        row.addWidget(toggle)
        inner.addLayout(row)
        add_row(box, frame)
        self.switches.append((toggle, action, "word"))

    def load_projects(self):
        while self.rows.count():
            self.rows.takeAt(0).widget().deleteLater()
        ranked = sorted(self.projects().items(), key=lambda p: -len(p[1]))[:4]
        for name, tasks in ranked:
            frame, box = card("row", (10, 9, 10, 9))
            bar = StackBar()
            for task in tasks:
                bar.counts[task["group"]] = bar.counts.get(task["group"], 0) + 1
            done = bar.counts.get("Done", 0)
            stuck = bar.counts.get("Blocked", 0)
            steps = sum(len(t["steps"]) for t in tasks)
            if steps:
                note = f"{sum(t['done'] for t in tasks)} of {steps} steps done"
            else:
                note = f"{done} of {len(tasks)} tasks done" + (f", {stuck} blocked" if stuck else "")
            box.addWidget(label(name, "rowTitle"))
            box.addWidget(label(note, "rowNote"))
            box.addWidget(bar)
            add_row(self.rows, frame)

    def reconnect_agents(self):
        if self.reconnector.busy():
            self.reconnector.stop()           # the agent in progress finishes first
        elif not self.url.text().strip():
            self.reconnect_note.setText("Paste the new address first.")
            self.reconnect_note.show()
        else:
            self.reconnector.start(self.url.text().strip(), reconnect.pick())

    def refresh(self):
        o = self.owner
        self.reconnect_btn.setText("Stop" if self.reconnector.busy() else "Reconnect all agents")
        if self.reconnector.total:
            self.reconnect_note.setText(self.reconnector.report())
            self.reconnect_note.show()
        self.server.setText(o.server_item.text())
        self.server_note.setText(o.status_item.text())
        self.tunnel.setText(o.tunnel_item.text())
        for press, action in ((self.server_btn, o.server_toggle), (self.tunnel_btn, o.tunnel_toggle)):
            press.setText(action.text())
            press.setEnabled(action.isEnabled())
        for widget, action, word in self.switches:
            widget.setChecked(action.isChecked())
            widget.setEnabled(action.isEnabled())
            if word:
                widget.setText("On" if action.isChecked() else "Off")
