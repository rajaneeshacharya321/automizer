"""Home page: state, permissions, effects and projects at a glance. Switches press the same actions as the tray."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from .. import reconnect
from .projects_view import StackBar
from .smooth import Smooth


def card(kind="card"):
    frame = QFrame(objectName=kind)
    box = QVBoxLayout(frame)
    box.setContentsMargins(16, 14, 16, 14)
    return frame, box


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
        col.setSpacing(14)
        o = owner

        top = QHBoxLayout()
        self.server, self.server_btn = self.status(top, lambda: o.server_toggle.trigger())
        self.server.parent().layout().addWidget(button("Restart server", o.restart_server))
        self.tunnel, self.tunnel_btn = self.status(top, lambda: o.tunnel_toggle.trigger())
        col.addLayout(top)

        col.addWidget(QLabel("Permissions", objectName="section"))
        self.switch(col, o.allow_all_act, "Allow everything",
                    "Agents delete files and run risky commands without asking you.", "danger")
        self.switch(col, o.real_act, "Real desktop mode", "Agents can control this PC's mouse and keyboard.")
        self.switch(col, o.browser_act, "Automation browser", "Agents use a separate Chromium window.")
        self.switch(col, o.startup_act, "Start with Windows", "Open Automizer when you sign in.")

        col.addWidget(QLabel("Screen effects", objectName="section"))
        chips = QGridLayout()
        for i, action in enumerate(o.checks.values()):
            chip = button(action.text(), action.trigger, "chip")
            chip.setCheckable(True)
            chips.addWidget(chip, i // 4, i % 4)
            self.switches.append((chip, action, None))
        col.addLayout(chips)

        col.addWidget(QLabel("Agent connectors", objectName="section"))
        frame, box = card()
        about = QLabel("Paste the new connector address to replace it in every agent's Claude and ChatGPT. "
                       "Leave the mouse and keyboard alone while it runs.")
        about.setWordWrap(True)
        row = QHBoxLayout()
        self.reconnector = reconnect.Runner()
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://…/mcp")
        self.reconnect_btn = button("Reconnect all agents", self.reconnect_agents, "primary")
        row.addWidget(self.url, 1)
        row.addWidget(self.reconnect_btn)
        self.reconnect_note = QLabel(objectName="muted")
        self.reconnect_note.setWordWrap(True)
        self.reconnect_note.setTextInteractionFlags(Qt.TextSelectableByMouse)
        box.addWidget(about)
        box.addLayout(row)
        box.addWidget(self.reconnect_note)
        col.addWidget(frame)

        col.addWidget(QLabel("Projects", objectName="section"))
        self.grid = QGridLayout()
        col.addLayout(self.grid)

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
        frame, box = card("hero")
        label = QLabel()
        label.setWordWrap(True)
        press = button("", action, "primary")
        box.addWidget(label)
        box.addWidget(press)
        row.addWidget(frame, 1)
        return label, press

    def switch(self, col, action, title, about, kind="card"):
        frame, box = card(kind)
        row = QHBoxLayout()
        text = QLabel(f"<b>{title}</b><br>{about}")
        text.setWordWrap(True)
        toggle = button("Off", action.trigger, "switch")
        toggle.setCheckable(True)
        toggle.setFixedWidth(76)
        row.addWidget(text, 1)
        row.addWidget(toggle)
        box.addLayout(row)
        col.addWidget(frame)
        self.switches.append((toggle, action, "word"))

    def load_projects(self):
        while self.grid.count():
            self.grid.takeAt(0).widget().deleteLater()
        ranked = sorted(self.projects().items(), key=lambda p: -len(p[1]))[:4]
        for i, (name, tasks) in enumerate(ranked):
            frame, box = card()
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
            box.addWidget(QLabel(f"<b>{name}</b>"))
            box.addWidget(bar)
            box.addWidget(QLabel(note, objectName="muted"))
            self.grid.addWidget(frame, i // 2, i % 2)

    def reconnect_agents(self):
        if self.reconnector.busy():
            self.reconnector.stop()           # the agent in progress finishes first
        elif not self.url.text().strip():
            self.reconnect_note.setText("Paste the new address first.")
        else:
            self.reconnector.start(self.url.text().strip(), reconnect.pick())

    def refresh(self):
        o = self.owner
        self.reconnect_btn.setText("Stop" if self.reconnector.busy() else "Reconnect all agents")
        if self.reconnector.total:
            self.reconnect_note.setText(self.reconnector.report())
        self.server.setText(f"{o.server_item.text()}\n{o.status_item.text()}")
        self.tunnel.setText(o.tunnel_item.text())
        for press, action in ((self.server_btn, o.server_toggle), (self.tunnel_btn, o.tunnel_toggle)):
            press.setText(action.text())
            press.setEnabled(action.isEnabled())
        for widget, action, word in self.switches:
            widget.setChecked(action.isChecked())
            widget.setEnabled(action.isEnabled())
            if word:
                widget.setText("On" if action.isChecked() else "Off")
