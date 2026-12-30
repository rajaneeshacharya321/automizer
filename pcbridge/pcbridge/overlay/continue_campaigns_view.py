"""Graphical owner controls for per-agent Continue campaigns.

All mutations go through the same owner-only chat command route used by the
phone app. Progress is read from CampaignStore's shared, locked state file.
"""
from __future__ import annotations

import re

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
    QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
    QPushButton, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget, QHeaderView,
)

from ..continue_campaigns import CampaignStore, MAX_PROMPTS, MAX_PROMPT_CHARS, MAX_SENDS, MAX_DELAY_SECONDS

_USERNAME = re.compile(r"^[A-Za-z0-9_.-]{1,120}$")


def parse_prompt_sequence(value: str) -> list[str]:
    """Parse multiline prompts separated by a line containing only '---'."""
    raw = str(value or "").strip()
    if not raw:
        return []
    prompts = [part.strip() for part in re.split(r"(?m)^\s*---\s*$", raw) if part.strip()]
    if len(prompts) > MAX_PROMPTS:
        raise ValueError(f"Use at most {MAX_PROMPTS} ordered prompts.")
    for index, prompt in enumerate(prompts, 1):
        if "|||" in prompt:
            raise ValueError("Use a line containing only --- between prompts; ||| is reserved for command serialization.")
        if len(prompt) > MAX_PROMPT_CHARS:
            raise ValueError(f"Prompt {index} cannot exceed {MAX_PROMPT_CHARS} characters.")
    return prompts


def _validate_target(username: str) -> str:
    name = str(username or "").strip()
    if not _USERNAME.fullmatch(name):
        raise ValueError(f"Invalid agent username: {name or '(blank)'}")
    return name


def build_campaign_command(
    username: str, sequence: str, repeat_prompt: str,
    max_sends: int, delay_seconds: int, *, paused: bool = False,
) -> str:
    """Build one validated /campaign command using the established owner-chat syntax."""
    name = _validate_target(username)
    prompts = parse_prompt_sequence(sequence)
    repeat = str(repeat_prompt or "").strip()
    if len(repeat) > MAX_PROMPT_CHARS:
        raise ValueError(f"Repeating prompt cannot exceed {MAX_PROMPT_CHARS} characters.")
    if "|||" in repeat or "\n---\n" in repeat:
        raise ValueError("The repeating prompt cannot contain a prompt separator.")
    if not prompts and not repeat:
        raise ValueError(f"Add at least one prompt for {name}.")
    if type(max_sends) is not int or not 1 <= max_sends <= MAX_SENDS:
        raise ValueError(f"Maximum sends must be between 1 and {MAX_SENDS}.")
    if type(delay_seconds) is not int or not 6 <= delay_seconds <= MAX_DELAY_SECONDS:
        raise ValueError(f"Quiet period must be between 6 and {MAX_DELAY_SECONDS} seconds.")
    parts = prompts + ([f"repeat:{repeat}"] if repeat else [])
    paused_flag = "paused " if paused else ""
    return f"/campaign @{name} {max_sends} {paused_flag}delay:{delay_seconds} " + " ||| ".join(parts)


def build_shared_campaign_command(
    usernames: list[str], sequence: str, repeat_prompt: str,
    max_sends: int, delay_seconds: int, *, paused: bool = False,
) -> str:
    names = [_validate_target(name) for name in usernames]
    if not names:
        raise ValueError("Select at least one agent.")
    if len(set(names)) != len(names):
        raise ValueError("The selected agent list contains duplicates.")
    # Reuse the single-target validator and replace only its leading target.
    command = build_campaign_command(names[0], sequence, repeat_prompt, max_sends, delay_seconds, paused=paused)
    rest = command.split(" ", 2)[2]
    return "/campaign " + " ".join(f"@{name}" for name in names) + " " + rest


def build_control_command(action: str, usernames: list[str] | None = None) -> str:
    if action not in {"pause", "resume", "stop"}:
        raise ValueError("Unsupported campaign action.")
    names = [_validate_target(name) for name in (usernames or [])]
    if not names:
        raise ValueError("Select at least one agent.")
    return f"/campaign {action} " + " ".join(f"@{name}" for name in names)


class ContinueCampaignsDialog(QDialog):
    """Campaign editor and monitor attached to an AgentChatWindow owner session."""

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.setWindowTitle("Automizer — Continue campaigns")
        self.setMinimumSize(920, 650)
        self.resize(1080, 760)
        self._drafts: dict[str, dict] = {}
        self._editing_agent = ""
        self._updating_draft = False

        root = QVBoxLayout(self)
        root.addWidget(QLabel(
            "Create bounded prompt sequences for selected agents. Commands are sent only to Automizer's "
            "owner-control channel; they are never broadcast as agent messages."
        ))

        split = QSplitter(Qt.Horizontal)
        root.addWidget(split, 1)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.addWidget(QLabel("TARGET AGENTS"))
        self.agent_list = QListWidget()
        left_layout.addWidget(self.agent_list, 1)
        pick_row = QHBoxLayout()
        self.select_all_btn = QPushButton("Select all")
        self.clear_btn = QPushButton("Clear")
        self.select_all_btn.clicked.connect(lambda: self._set_all(Qt.Checked))
        self.clear_btn.clicked.connect(lambda: self._set_all(Qt.Unchecked))
        pick_row.addWidget(self.select_all_btn)
        pick_row.addWidget(self.clear_btn)
        left_layout.addLayout(pick_row)
        split.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Settings"))
        self.mode = QComboBox()
        self.mode.addItem("Shared settings for selected agents", "shared")
        self.mode.addItem("Individual settings per agent", "individual")
        self.mode.currentIndexChanged.connect(self._mode_changed)
        mode_row.addWidget(self.mode, 1)
        right_layout.addLayout(mode_row)

        self.agent_editor = QComboBox()
        self.agent_editor.currentIndexChanged.connect(self._editor_agent_changed)
        self.agent_editor.hide()
        right_layout.addWidget(self.agent_editor)

        form_box = QGroupBox("Prompt sequence")
        form = QFormLayout(form_box)
        self.sequence = QPlainTextEdit()
        self.sequence.setPlaceholderText("First prompt\n---\nSecond prompt\n---\nThird prompt")
        self.sequence.setMinimumHeight(105)
        self.repeat = QPlainTextEdit()
        self.repeat.setPlaceholderText("Optional repeating prompt")
        self.repeat.setMaximumHeight(70)
        self.maximum = QSpinBox()
        self.maximum.setRange(1, MAX_SENDS)
        self.maximum.setValue(10)
        self.delay = QSpinBox()
        self.delay.setRange(6, MAX_DELAY_SECONDS)
        self.delay.setValue(30)
        self.sequence.textChanged.connect(self._draft_changed)
        self.repeat.textChanged.connect(self._draft_changed)
        self.maximum.valueChanged.connect(self._draft_changed)
        self.delay.valueChanged.connect(self._draft_changed)
        form.addRow("Ordered prompts (--- separator)", self.sequence)
        form.addRow("Repeat after the sequence", self.repeat)
        limits = QHBoxLayout()
        limits.addWidget(QLabel("Maximum sends per agent"))
        limits.addWidget(self.maximum)
        limits.addSpacing(12)
        limits.addWidget(QLabel("Quiet period (seconds)"))
        limits.addWidget(self.delay)
        limits.addStretch()
        form.addRow("Limits", limits)
        right_layout.addWidget(form_box)

        actions = QHBoxLayout()
        self.start_btn = QPushButton("Start selected")
        self.save_paused_btn = QPushButton("Save paused")
        self.pause_btn = QPushButton("Pause selected")
        self.resume_btn = QPushButton("Resume selected")
        self.stop_btn = QPushButton("Stop selected")
        self.start_btn.clicked.connect(self.start_selected)
        self.save_paused_btn.clicked.connect(lambda: self.start_selected(paused=True))
        self.pause_btn.clicked.connect(lambda: self.control_selected("pause"))
        self.resume_btn.clicked.connect(lambda: self.control_selected("resume"))
        self.stop_btn.clicked.connect(lambda: self.control_selected("stop"))
        for button in (self.start_btn, self.save_paused_btn, self.pause_btn, self.resume_btn, self.stop_btn):
            actions.addWidget(button)
        right_layout.addLayout(actions)

        status_box = QGroupBox("Campaign progress")
        status_layout = QVBoxLayout(status_box)
        self.status_table = QTableWidget(0, 5)
        self.status_table.setHorizontalHeaderLabels(["Agent", "Status", "Sent", "Quiet period", "Details"])
        self.status_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.status_table.setSelectionMode(QTableWidget.SingleSelection)
        self.status_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.status_table.verticalHeader().setVisible(False)
        self.status_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.status_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.status_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.status_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.status_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.status_table.itemSelectionChanged.connect(self._sync_review_buttons)
        status_layout.addWidget(self.status_table, 1)
        review_row = QHBoxLayout()
        self.mark_sent_btn = QPushButton("Mark sent")
        self.mark_not_sent_btn = QPushButton("Mark not sent")
        self.blocker_resolved_btn = QPushButton("Blocker resolved")
        self.stop_all_btn = QPushButton("Stop all campaigns")
        self.mark_sent_btn.clicked.connect(lambda: self._review("review-sent"))
        self.mark_not_sent_btn.clicked.connect(lambda: self._review("review-not-sent"))
        self.blocker_resolved_btn.clicked.connect(lambda: self._review("review-resolved"))
        self.stop_all_btn.clicked.connect(self.stop_all)
        for button in (self.mark_sent_btn, self.mark_not_sent_btn, self.blocker_resolved_btn, self.stop_all_btn):
            review_row.addWidget(button)
        status_layout.addLayout(review_row)
        right_layout.addWidget(status_box, 1)
        split.addWidget(right)
        split.setSizes([260, 760])

        self.hint = QLabel(
            "The first prompt waits for the currently observed response to finish. Every later prompt waits "
            "for its own response. Limits, permission screens and uncertain sends pause safely for review."
        )
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)

        for agent in sorted((owner._last or {}).get("agents", []), key=lambda row: str(row.get("username", "")).casefold()):
            username = str(agent.get("username") or "").strip()
            if not username:
                continue
            state = "limited" if agent.get("limited") else str(agent.get("chat_state") or agent.get("status") or "available")
            item = QListWidgetItem(f"{username}   ·   {state}")
            item.setData(Qt.UserRole, username)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
            item.setCheckState(Qt.Unchecked)
            item.setToolTip(f"{username}\nCampaign targets are independent of the agent's chat status.")
            self.agent_list.addItem(item)
            self.agent_editor.addItem(username, username)
            self._drafts[username] = {
                "sequence": "", "repeat": "", "maximum": 10, "delay": 30,
            }

        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.refresh_status)
        self.timer.start()
        self.refresh_status()
        self._mode_changed()

    def _set_all(self, state):
        for index in range(self.agent_list.count()):
            self.agent_list.item(index).setCheckState(state)

    def _selected_agents(self) -> list[str]:
        return [
            str(self.agent_list.item(index).data(Qt.UserRole))
            for index in range(self.agent_list.count())
            if self.agent_list.item(index).checkState() == Qt.Checked
        ]

    def _mode_changed(self, *_):
        individual = self.mode.currentData() == "individual"
        self.agent_editor.setVisible(individual)
        if individual and self.agent_editor.count() and not self._editing_agent:
            self._load_editor_agent(self.agent_editor.currentData())
        for widget in (self.sequence, self.repeat, self.maximum, self.delay):
            widget.setEnabled(True)
        self.hint.setText(
            "Individual mode stores a separate sequence, send cap and quiet period for each agent. "
            "Select the agent above to edit its settings."
            if individual else
            "The same ordered sequence, repeat prompt, send cap and quiet period will be used for every checked agent."
        )

    def _save_current_draft(self):
        if not self._editing_agent or self.mode.currentData() != "individual":
            return
        self._drafts[self._editing_agent] = {
            "sequence": self.sequence.toPlainText(),
            "repeat": self.repeat.toPlainText(),
            "maximum": self.maximum.value(),
            "delay": self.delay.value(),
        }

    def _draft_changed(self, *_):
        if self._updating_draft or not self._editing_agent or self.mode.currentData() != "individual":
            return
        self._drafts[self._editing_agent] = {
            "sequence": self.sequence.toPlainText(),
            "repeat": self.repeat.toPlainText(),
            "maximum": self.maximum.value(),
            "delay": self.delay.value(),
        }

    def _load_editor_agent(self, username):
        if not username:
            return
        self._save_current_draft()
        draft = self._drafts.get(str(username), {"sequence": "", "repeat": "", "maximum": 10, "delay": 30})
        self._updating_draft = True
        self.sequence.setPlainText(draft["sequence"])
        self.repeat.setPlainText(draft["repeat"])
        self.maximum.setValue(int(draft["maximum"]))
        self.delay.setValue(int(draft["delay"]))
        self._updating_draft = False
        self._editing_agent = str(username)

    def _editor_agent_changed(self, index):
        if index < 0 or self._updating_draft or self.mode.currentData() != "individual":
            return
        self._load_editor_agent(self.agent_editor.itemData(index))

    def _send(self, message: str):
        if not self.owner.app.client.isRunning():
            QMessageBox.warning(self, "Continue campaigns", "Automizer is not connected. Reconnect the PC bridge and try again.")
            return False
        self.owner.app.client.send({"type": "chat_send", "channel": "general", "message": message})
        QTimer.singleShot(150, self.refresh_status)
        return True

    def start_selected(self, paused: bool = False):
        names = self._selected_agents()
        if not names:
            QMessageBox.information(self, "Continue campaigns", "Select at least one agent.")
            return
        try:
            commands = []
            if self.mode.currentData() == "shared":
                commands.append(build_shared_campaign_command(
                    names, self.sequence.toPlainText(), self.repeat.toPlainText(),
                    self.maximum.value(), self.delay.value(), paused=paused,
                ))
            else:
                self._save_current_draft()
                for name in names:
                    draft = self._drafts.get(name, {})
                    commands.append(build_campaign_command(
                        name, draft.get("sequence", ""), draft.get("repeat", ""),
                        int(draft.get("maximum", 10)), int(draft.get("delay", 30)), paused=paused,
                    ))
        except ValueError as exc:
            QMessageBox.warning(self, "Continue campaigns", str(exc))
            return
        for command in commands:
            if not self._send(command):
                break
        self.refresh_status()

    def control_selected(self, action: str):
        names = self._selected_agents()
        if not names:
            QMessageBox.information(self, "Continue campaigns", "Select at least one agent.")
            return
        self._send(build_control_command(action, names))
        self.refresh_status()

    def stop_all(self):
        answer = QMessageBox.question(
            self, "Stop all campaigns",
            "Stop every continuation campaign? Any prompt already being sent will finish safely first.",
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel,
        )
        if answer == QMessageBox.Yes:
            self._send("/campaign stop")
            self.refresh_status()

    def _selected_campaign(self):
        rows = self.status_table.selectionModel().selectedRows()
        if not rows:
            return ""
        return str(self.status_table.item(rows[0].row(), 0).data(Qt.UserRole) or "")

    def _sync_review_buttons(self):
        name = self._selected_campaign()
        target = (CampaignStore().snapshot().get("targets") or {}).get(name, {})
        uncertain = bool(target.get("uncertain_prompt"))
        review = target.get("status") in ("needs_review", "blocked", "limited") and uncertain
        blocked = target.get("status") in ("needs_review", "blocked", "limited") and not uncertain
        self.mark_sent_btn.setEnabled(review)
        self.mark_not_sent_btn.setEnabled(review)
        self.blocker_resolved_btn.setEnabled(blocked)

    def _review(self, action: str):
        name = self._selected_campaign()
        if not name:
            QMessageBox.information(self, "Campaign review", "Select a campaign row first.")
            return
        if action in ("review-sent", "review-not-sent"):
            answer = QMessageBox.question(
                self, "Verify uncertain send",
                f"Have you checked {name}'s chat and confirmed whether the exact uncertain prompt was sent?",
                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel,
            )
            if answer != QMessageBox.Yes:
                return
        self._send(f"/campaign {action} @{name}")
        self.refresh_status()

    def refresh_status(self):
        try:
            targets = CampaignStore().snapshot().get("targets") or {}
        except (OSError, ValueError) as exc:
            self.hint.setText(f"Could not read campaign state: {exc}")
            return
        current = self._selected_campaign()
        self.status_table.setRowCount(len(targets))
        for row, (name, target) in enumerate(sorted(targets.items(), key=lambda item: str(item[0]).casefold())):
            sent = int(target.get("sent", 0) or 0)
            maximum = int(target.get("max_sends", 0) or 0)
            status = str(target.get("status", "unknown"))
            details = " · ".join(value for value in (
                str(target.get("last_error") or ""),
                f"Uncertain prompt: {target.get('uncertain_prompt')}" if target.get("uncertain_prompt") else "",
            ) if value)
            values = [str(name), status, f"{sent}/{maximum}", f"{int(target.get('delay_seconds', 0) or 0)} s", details]
            for column, value in enumerate(values):
                cell = self.status_table.item(row, column) or QTableWidgetItem()
                cell.setText(value)
                if column == 0:
                    cell.setData(Qt.UserRole, str(name))
                self.status_table.setItem(row, column, cell)
                if column == 4:
                    cell.setToolTip(details)
            self.status_table.setRowHeight(row, 30)
            if name == current:
                self.status_table.selectRow(row)
        self._sync_review_buttons()

    def closeEvent(self, event):
        self.timer.stop()
        super().closeEvent(event)
