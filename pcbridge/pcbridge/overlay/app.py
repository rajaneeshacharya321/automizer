"""pcbridge overlay: edge glow, target ring, dimming while you type, action label, tray menu.

Run:  python -m pcbridge.overlay        (from the project folder, next to the server)

Every effect has its own switch in the tray menu; choices are saved in <data_dir>/overlay.json.
All overlay windows are click-through, never take focus, and are hidden from screen capture,
so Claude's screenshots never contain the glow or the dimming.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import html
import ctypes
import json
import math
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path

import websockets
from PySide6.QtCore import QDir, QLockFile, QObject, QPointF, QRectF, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (QAction, QBrush, QColor, QDesktopServices, QFont, QGuiApplication, QIcon, QLinearGradient,
                           QPainter, QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog,
                                QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit,
                                QPushButton, QSplitter, QSystemTrayIcon, QTextBrowser, QVBoxLayout, QWidget)

from .. import admin, config
from ..hotkey_spec import resolve
from ..launcher import ServerProcess, TunnelProcess
from ..monitors import match_screen, relative_rect

ROOT = Path(__file__).resolve().parents[2]      # project folder (holds pcbridge.toml)

RING_LIFE = 0.9
GLOW_LINGER = 2.5          # glow stays this long after the last agent action
GLOW_THICKNESS = 48
LABELS = {
    "mouse_move": "Moving the mouse", "mouse_click": "Clicking", "mouse_drag": "Dragging",
    "mouse_scroll": "Scrolling", "key_type": "Typing", "key_press": "Pressing keys",
    "screenshot": "Looking at the screen", "shell_run": "Running a command", "run_tests": "Running tests",
    "run_command": "Running a command", "run_command_risky": "Running a command", "start_process": "Starting a process",
    "stop_process": "Stopping a process", "git_init": "Setting up git", "git_add": "Staging files", "git_commit": "Committing",
    "git_checkout": "Switching branch", "get_diagnostics": "Checking for errors", "git_status": "Checking git", "git_diff": "Checking git", "git_log": "Checking git",
    "window_controls": "Reading the window", "browser_open": "Opening a web page", "browser_snapshot": "Reading the page",
    "browser_click": "Clicking in the browser", "browser_type": "Typing in the browser", "browser_press": "Pressing a key in the browser",
    "browser_select": "Choosing an option",
    "browser_back": "Going back", "browser_screenshot": "Looking at the page",
    "git_push": "Pushing to a remote", "git_pull": "Pulling from a remote", "git_merge": "Merging a branch",
    "http_request_remote": "Calling a web address",
    "review_record": "Recording a site", "review_walk": "Walking a site", "review_snapshot": "Recording the page",
}
DEFAULTS = {"enabled": True, "glow": True, "ring": True, "dim": True, "toast": True,
            "dry_run": True,      # dry_run only matters when the overlay launches the server (--serve)
            "browser": False}     # pass --browser to the server it launches (automation browser tools)
MENU_ITEMS = [("enabled", "Overlay on"), ("glow", "Edge glow"), ("ring", "Target ring"),
              ("dim", "Dim while I type a prompt"), ("toast", "Action label")]


class Settings:
    def __init__(self, path):
        self.path = path
        self.values = dict(DEFAULTS)
        try:
            self.values.update({k: bool(v) for k, v in json.loads(path.read_text("utf-8")).items() if k in DEFAULTS})
        except (OSError, ValueError):
            pass

    def __getitem__(self, k):
        return self.values[k]

    def set(self, k, v):
        self.values[k] = bool(v)
        try:
            self.path.write_text(json.dumps(self.values, indent=2), "utf-8")
        except OSError:
            pass


# ---- websocket client (own thread, reconnects forever) --------------------------------
class Client(QThread):
    event = Signal(dict)
    status = Signal(bool)

    def __init__(self, url):
        super().__init__()
        self.url, self._loop, self._out, self._task = url, None, None, None

    def run(self):
        try:
            asyncio.run(self._main())
        except asyncio.CancelledError:
            pass

    async def _main(self):
        self._loop, self._out = asyncio.get_running_loop(), asyncio.Queue()
        self._task = asyncio.current_task()
        while True:
            try:
                async with websockets.connect(self.url, max_size=10 * 1024 * 1024) as ws:
                    self.status.emit(True)
                    sender = asyncio.create_task(self._sender(ws))
                    try:
                        async for raw in ws:
                            self.event.emit(json.loads(raw))
                    finally:
                        sender.cancel()
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            self.status.emit(False)
            await asyncio.sleep(1.5)

    async def _sender(self, ws):
        while True:
            await ws.send(json.dumps(await self._out.get()))

    def send(self, msg: dict):
        if self._loop and self._out:
            self._loop.call_soon_threadsafe(self._out.put_nowait, msg)

    def shutdown(self):
        if self._loop and self._task:
            self._loop.call_soon_threadsafe(self._task.cancel)
        self.wait(1500)


# ---- the one transparent, click-through, full-screen drawing window --------------------
class Canvas(QWidget):
    def __init__(self, settings: Settings):
        super().__init__()
        self.s = settings
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                            | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        scr = QGuiApplication.primaryScreen()
        self.dpr = scr.devicePixelRatio()
        self.origin = (0, 0)                    # top-left of the controlled monitor, physical desktop pixels
        self.setGeometry(scr.geometry())
        self.mode = "idle"                      # idle | panic
        self.glow_t0 = self.glow_until = 0.0
        self.rings: list[tuple[float, float, float]] = []
        self.hole: QRectF | None = None
        self.hole_until = 0.0
        self.toast = ("", 0.0)
        self.reset_hint = "Ctrl+Alt+Shift+Insert"      # App sets the real one from hotkeys.reset
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._tick)

    # -- public API (all respect the switches) --
    def touch_glow(self, secs=GLOW_LINGER):
        if not (self.s["enabled"] and self.s["glow"]):
            return
        now = time.monotonic()
        if now > self.glow_until:
            self.glow_t0 = now
        self.glow_until = max(self.glow_until, now + secs)
        self._wake()

    def add_ring(self, px, py):
        if not (self.s["enabled"] and self.s["ring"]):
            return
        self.rings.append((px / self.dpr, py / self.dpr, time.monotonic()))
        self._wake()

    def show_toast(self, text, secs=2.0):
        if not (self.s["enabled"] and self.s["toast"]):
            return
        self.toast = (text, time.monotonic() + secs)
        self._wake()

    def set_hole(self, rect_px):
        """Dim the screen except this rectangle (physical desktop pixels; shifted to this monitor)."""
        if not (self.s["enabled"] and self.s["dim"]) or rect_px is None:
            return
        l, t, r, b = (v / self.dpr for v in relative_rect(rect_px, self.origin))
        self.hole, self.hole_until = QRectF(l, t, r - l, b - t), time.monotonic() + 300
        self._wake()

    def follow_monitor(self, info: dict):
        """Move the drawing window onto the monitor the server controls."""
        try:
            rect = (int(info["left"]), int(info["top"]), int(info["width"]), int(info["height"]))
        except (KeyError, TypeError, ValueError):
            return
        screens = QGuiApplication.screens()
        cands = []
        for s in screens:
            g, d = s.geometry(), s.devicePixelRatio()
            cands.append((g.x() * d, g.y() * d, g.width() * d, g.height() * d))
        i = match_screen(cands, rect)
        if i is None:
            return
        scr = screens[i]
        self.origin = (rect[0], rect[1])
        self.dpr = scr.devicePixelRatio()
        self.clear_hole()
        was_visible = self.isVisible()
        if was_visible:
            self.hide()
        self.setGeometry(scr.geometry())
        if was_visible:
            self.show()

    def clear_hole(self):
        self.hole = None

    def set_mode(self, mode):
        self.mode = mode
        if mode == "panic":
            self.glow_t0 = time.monotonic()
            self.glow_until = 0.0
            self.show_toast(f"Emergency stop. {self.reset_hint} to reset", 6.0)
            self._wake()
        else:
            self.glow_until = 0.0

    def clear_all(self):
        self.rings, self.hole, self.toast, self.glow_until = [], None, ("", 0.0), 0.0
        self.mode = "idle"

    # -- internals --
    def _glow_on(self, now):
        return self.s["enabled"] and self.s["glow"] and (self.mode == "panic" or now < self.glow_until)

    def _active(self, now):
        if not self.s["enabled"]:
            return False
        return (self._glow_on(now) or (self.s["dim"] and self.hole is not None)
                or (self.s["ring"] and bool(self.rings)) or (self.s["toast"] and now < self.toast[1]))

    def _wake(self):
        if not self.isVisible():
            self.show()
        if not self.timer.isActive():
            self.timer.start()

    def _tick(self):
        now = time.monotonic()
        self.rings = [r for r in self.rings if now - r[2] < RING_LIFE]
        if self.hole is not None and now > self.hole_until:
            self.hole = None
        if not self._active(now):
            self.timer.stop()
            self.hide()
            return
        self.update()

    def showEvent(self, e):
        super().showEvent(e)
        try:   # WDA_EXCLUDEFROMCAPTURE: invisible to screenshots (Windows 10 2004+)
            f = ctypes.windll.user32.SetWindowDisplayAffinity
            f.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            f(int(self.winId()), 0x11)
        except Exception:
            pass

    def paintEvent(self, _):
        now = time.monotonic()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.transparent)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        w, h = self.width(), self.height()

        if self.s["dim"] and self.hole is not None:
            path = QPainterPath()
            path.addRect(QRectF(0, 0, w, h))
            path.addRect(self.hole)
            p.fillPath(path, QColor(0, 0, 0, 150))          # odd-even fill leaves the hole clear

        if self._glow_on(now):
            fade_in = min(1.0, (now - self.glow_t0) / 0.3)
            fade_out = 1.0 if self.mode == "panic" else min(1.0, (self.glow_until - now) / 0.6)
            alpha = int(210 * fade_in * fade_out * (0.82 + 0.18 * math.sin(now * 3.0)))
            col = QColor(255, 70, 70) if self.mode == "panic" else QColor(255, 255, 255)
            t = GLOW_THICKNESS

            def band(rect, a, b):
                g = QLinearGradient(a, b)
                c1, c0 = QColor(col), QColor(col)
                c1.setAlpha(max(0, alpha))
                c0.setAlpha(0)
                g.setColorAt(0, c1)
                g.setColorAt(1, c0)
                p.fillRect(rect, QBrush(g))

            band(QRectF(0, 0, w, t), QPointF(0, 0), QPointF(0, t))
            band(QRectF(0, h - t, w, t), QPointF(0, h), QPointF(0, h - t))
            band(QRectF(0, 0, t, h), QPointF(0, 0), QPointF(t, 0))
            band(QRectF(w - t, 0, t, h), QPointF(w, 0), QPointF(w - t, 0))

        if self.s["ring"]:
            for x, y, t0 in self.rings:
                age = now - t0
                k = min(1.0, age / 0.25)
                r = 46 - 30 * (1 - (1 - k) ** 2)               # ring contracts onto the target
                a = 255 if age < 0.35 else int(255 * max(0.0, 1 - (age - 0.35) / (RING_LIFE - 0.35)))
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(120, 170, 255, int(a * 0.6)), 6))
                p.drawEllipse(QPointF(x, y), r + 4, r + 4)
                p.setPen(QPen(QColor(255, 255, 255, a), 3))
                p.setBrush(QColor(255, 255, 255, int(a * 0.15)))
                p.drawEllipse(QPointF(x, y), r, r)

        text, until = self.toast
        if self.s["toast"] and text and now < until:
            p.setFont(QFont("Segoe UI", 11))
            fm = p.fontMetrics()
            tw, th = fm.horizontalAdvance(text) + 40, fm.height() + 18
            rect = QRectF((w - tw) / 2, h - th - 70, tw, th)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(20, 20, 24, 215))
            p.drawRoundedRect(rect, th / 2, th / 2)
            p.setPen(QColor(255, 255, 255, 240))
            p.drawText(rect, Qt.AlignCenter, text)
        p.end()


# ---- helpers -----------------------------------------------------------------------
def window_rect(hwnd):
    """Visible bounds of a window in physical pixels, or None if minimized/off-screen."""
    r = wintypes.RECT()
    hw = wintypes.HWND(hwnd)
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(hw, 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:
        ctypes.windll.user32.GetWindowRect(hw, ctypes.byref(r))
    if r.right - r.left < 50 or r.left <= -30000:
        return None
    return r.left, r.top, r.right, r.bottom


def make_icon():
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(255, 255, 255), 5))
    p.setBrush(QColor(30, 30, 34))
    p.drawEllipse(8, 8, 48, 48)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255))
    p.drawEllipse(26, 26, 12, 12)
    p.end()
    return QIcon(pm)


def label_for(ev):
    tool = ev.get("tool", "")
    return LABELS.get(tool, tool.replace("_", " ").capitalize())


class LogViewer(QDialog):
    """Read-only view of the last actions in audit.jsonl (typed text is never in there unless log_typed_text is on)."""

    def __init__(self, path):
        super().__init__()
        self.path = path
        self.setWindowTitle("pcbridge: action log")
        self.resize(900, 460)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.view.setFont(QFont("Consolas", 10))
        btn = QPushButton("Refresh")
        btn.clicked.connect(self.reload)
        lay = QVBoxLayout(self)
        lay.addWidget(self.view)
        lay.addWidget(btn)

    def reload(self):
        rows = admin.read_audit(self.path, 300)
        self.view.setPlainText("\n".join(rows) if rows else "No actions logged yet.")
        self.view.verticalScrollBar().setValue(self.view.verticalScrollBar().maximum())


class AgentChatWindow(QDialog):
    """Owner-visible local chat, roster, topic channels, DMs and delivery/read receipts."""
    def __init__(self, app):
        super().__init__()
        self.app, self.channel = app, "general"
        self.pending_upload = ""
        self.agent_by_username = {}
        self.setWindowTitle("Automizer — Agent Chat")
        self.resize(1120, 720)
        self.channels = QComboBox()
        self.channels.currentIndexChanged.connect(self.change_channel)
        self.roster = QListWidget()
        self.roster.itemDoubleClicked.connect(self.open_dm)
        self.tasks = QListWidget()
        self.task_btn = QPushButton("+ Task")
        self.task_btn.clicked.connect(self.add_task)
        self.register_btn = QPushButton("+ Register AI")
        self.register_btn.clicked.connect(self.register_agent)
        self.chrome_btn = QPushButton("Set Chrome profile for selected…")
        self.chrome_btn.clicked.connect(self.pick_chrome_profile)
        self._chrome_for = ""
        self.auto_open = QCheckBox("Open a new Chrome window when an AI hits its limit")
        self.auto_open.setToolTip("Opens a fresh window in a signed-in Chrome profile that no AI uses yet.\nAutomizer never closes any window: your other work and tabs stay as they are.")
        self.auto_open.setChecked(True)
        self.auto_open.toggled.connect(lambda on: self.app.client.send({"type": "chat_set_auto_open", "on": bool(on)}))
        self.limit_btn = QPushButton("Mark selected limited…")
        self.limit_btn.clicked.connect(self.mark_limited)
        self.unlimit_btn = QPushButton("Clear limit (agent confirms)")
        self.unlimit_btn.clicked.connect(self.clear_limit)
        self._flagged = None  # agents already announced as limited/stalled; None until the first snapshot
        self.messages = QTextBrowser()
        self.messages.setOpenExternalLinks(True)
        self.compose = QLineEdit()
        self.compose.setPlaceholderText("Message this channel…  (agents can use @username in their tools)")
        self.compose.returnPressed.connect(self.send_message)
        self.send_btn = QPushButton("Send")
        self.send_btn.clicked.connect(self.send_message)
        self.attach_btn = QPushButton("Attach image")
        self.attach_btn.clicked.connect(self.attach_image)
        self.channel_btn = QPushButton("+ Channel")
        self.channel_btn.clicked.connect(self.create_channel)
        self.dm_btn = QPushButton("DM selected")
        self.dm_btn.clicked.connect(self.open_dm)
        self.profile_btn = QPushButton("Edit selected profile")
        self.profile_btn.clicked.connect(self.edit_profile)
        left = QWidget(); left_lay = QVBoxLayout(left)
        left_lay.addWidget(QLabel("CHANNELS / DIRECT MESSAGES")); left_lay.addWidget(self.channels)
        left_lay.addWidget(self.channel_btn); left_lay.addWidget(self.dm_btn)
        left_lay.addWidget(QLabel("AGENTS · double-click to DM")); left_lay.addWidget(self.roster, 2)
        left_lay.addWidget(self.profile_btn)
        left_lay.addWidget(self.register_btn)
        left_lay.addWidget(self.chrome_btn)
        left_lay.addWidget(self.auto_open)
        left_lay.addWidget(self.limit_btn); left_lay.addWidget(self.unlimit_btn)
        left_lay.addWidget(QLabel("TASK QUEUE · unfinished")); left_lay.addWidget(self.tasks, 1)
        left_lay.addWidget(self.task_btn)
        right = QWidget(); right_lay = QVBoxLayout(right)
        right_lay.addWidget(self.messages, 1)
        compose_row = QHBoxLayout(); compose_row.addWidget(self.attach_btn); compose_row.addWidget(self.compose, 1); compose_row.addWidget(self.send_btn)
        right_lay.addLayout(compose_row)
        split = QSplitter(); split.addWidget(left); split.addWidget(right); split.setSizes([270, 850])
        layout = QVBoxLayout(self); layout.addWidget(split)
        self.timer = QTimer(self); self.timer.setInterval(3500); self.timer.timeout.connect(self.refresh)
        self.app.client.event.connect(self.on_event)
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event); self.timer.start(); self.refresh()

    def hideEvent(self, event):
        self.timer.stop(); super().hideEvent(event)

    def closeEvent(self, event):
        self.timer.stop(); super().closeEvent(event)

    def request(self):
        self.app.client.send({"type":"chat_snapshot", "channel":self.channel, "request_id":"owner-ui"})

    def refresh(self):
        if self.isVisible() and self.app.client.isRunning(): self.request()

    def change_channel(self, index):
        data = self.channels.itemData(index)
        if data:
            self.channel = data; self.refresh()

    def on_event(self, ev):
        kind = ev.get("type")
        if kind == "chat_snapshot": self.render(ev)
        elif kind in ("chat_update", "limit_switch"): self.refresh()
        elif kind == "chat_dm_opened":
            self.channel = ev.get("channel", "general")
            i = self.channels.findData(self.channel)
            if i >= 0: self.channels.setCurrentIndex(i)
            self.refresh()
        elif kind == "chat_uploaded":
            self.pending_upload = ev.get("filename", "")
            self.compose.setPlaceholderText("Image attached: " + self.pending_upload)
        elif kind == "chat_agent_registered":
            QMessageBox.information(
                self, "AI registered",
                f"Profile created for {ev.get('username')}.\n\nUsername: {ev.get('username')}\nPassword: {ev.get('password')}\n\n"
                "This password is shown once and is not stored anywhere readable. Give it to that AI now "
                "(it logs in with agent_login). If it is lost, register the AI again under a new name.")
            self.refresh()
        elif kind == "chat_chrome_profiles":
            self.show_chrome_choices(ev.get("profiles", []))
        elif kind == "chat_error":
            QMessageBox.warning(self, "Agent Chat", str(ev.get("message", "Chat request failed")))

    def render(self, data):
        bar = self.messages.verticalScrollBar()
        stay_bottom = bar.value() >= bar.maximum() - 8
        old = self.channels.blockSignals(True)
        current = self.channel
        self.channels.clear()
        for room in data.get("channels", []):
            if room.get("kind") == "dm" and "owner" not in room.get("members", []) and not room.get("owner_dm"):
                # Still visible to the owner for transparency, even when agents created the DM.
                pass
            label = ("# " if room.get("kind") == "channel" else "✉ ") + room.get("name", "chat")
            self.channels.addItem(label, room.get("id"))
        idx = self.channels.findData(current)
        self.channels.setCurrentIndex(max(0, idx)); self.channels.blockSignals(old)
        self.roster.clear()
        agents = data.get("agents", [])
        if "auto_open" in data:
            was = self.auto_open.blockSignals(True)   # showing the saved choice must not send it back
            self.auto_open.setChecked(bool(data["auto_open"]))
            self.auto_open.blockSignals(was)
        by_id = {a.get("id"): a for a in agents}
        self.agent_by_username = {a.get("username"): a for a in agents}
        for agent in agents:
            status = agent.get("status", "unknown").upper()
            if agent.get("limited"):
                until = f" until {agent.get('reset_at')}" if agent.get("reset_at") else " (reset time unknown)"
                presence = "LIMITED" + until + (" · reset passed, ask it to check in" if agent.get("limit_reset_passed") else "")
            elif agent.get("stalled"):
                presence = "STALLED · stopped working, may have hit its limit"
            else:
                presence = "STALE" if agent.get("presence") == "stale" else "online"
            model = " · ".join(x for x in (agent.get("provider", ""), agent.get("model", ""), agent.get("plan", "")) if x)
            if agent.get("chrome_profile_dir"):
                who = agent.get("chrome_email") or agent.get("chrome_profile_name") or ""
                model += f"\nChrome: {agent['chrome_profile_dir']}" + (f" · {who}" if who else "")
            else:
                model += "\nChrome profile: not set"
            item = QListWidgetItem(f"{agent.get('username')}  ·  {status} · {presence}\n{agent.get('activity','')}\n{model}")
            item.setData(Qt.UserRole, agent.get("username"))
            item.setToolTip((agent.get("bio") or "No bio") + "\n" + str(agent.get("default_limit_policy", "")))
            avatar = agent.get("avatar")
            if avatar:
                path = self.app.cfg.data_dir / "agents" / "attachments" / avatar
                pm = QPixmap(str(path))
                if not pm.isNull(): item.setIcon(QIcon(pm.scaled(36,36,Qt.KeepAspectRatio,Qt.SmoothTransformation)))
            self.roster.addItem(item)
        flagged = {a.get("username"): ("limited" if a.get("limited") else "stalled") for a in agents if a.get("limited") or a.get("stalled")}
        if self._flagged is not None:
            for name, why in flagged.items():
                if self._flagged.get(name) != why:
                    text = f"{name} reported a usage limit; its tasks went back to the queue." if why == "limited" else f"{name} stopped working while marked busy (it may have hit its limit)."
                    try: self.app.tray.showMessage("Automizer agents", text, QSystemTrayIcon.Warning, 8000)
                    except Exception: pass
        self._flagged = flagged
        self.tasks.clear()
        for t in data.get("tasks", []):
            who = t.get("assignee") or "unclaimed"
            row = QListWidgetItem(f"[{str(t.get('priority', 'normal')).upper()}] {t.get('title', '')}\n{t.get('id', '')} · {t.get('status', 'open')} · {who}")
            row.setToolTip((t.get("details") or "No details") + "".join("\n- " + str(n.get("note", "")) for n in t.get("notes", [])[-3:]))
            self.tasks.addItem(row)
        lines = []
        for m in data.get("messages", []):
            sender = html.escape(str(m.get("from", "Agent")))
            body = html.escape(str(m.get("body", ""))).replace("\n", "<br>")
            stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(m.get("timestamp", 0))))
            if m.get("from_id") == "owner":
                delivered = len(m.get("delivered_to", [])); seen = len(m.get("read_by", []))
                targets = max(1, len(m.get("to_ids", [])))
                receipt = f" · Sent · Delivered {delivered}/{targets} · Seen {seen}/{targets}"
            else:
                delivered = len(m.get("delivered_to", [])); seen = len(m.get("read_by", [])); targets = max(1, len(m.get("to_ids", [])))
                receipt = f" · Sent · Delivered {delivered}/{targets} · Seen {seen}/{targets}"
            lines.append(f"<p><b>{sender}</b> <small>{stamp}{html.escape(receipt)}</small><br>{body}</p>")
            attachment = m.get("attachment")
            if attachment:
                path = self.app.cfg.data_dir / "agents" / "attachments" / attachment
                if path.is_file():
                    lines.append(f'<p><img src="{path.as_uri()}" width="260"></p>')
        self.messages.setHtml("".join(lines) or "<p><i>No messages yet. Start the conversation.</i></p>")
        if stay_bottom: self.messages.verticalScrollBar().setValue(self.messages.verticalScrollBar().maximum())

    def send_message(self):
        body = self.compose.text().strip(); attachment = self.pending_upload
        if not body and not attachment: return
        self.app.client.send({"type":"chat_send","channel":self.channel,"message":body,"attachment":attachment})
        self.compose.clear(); self.pending_upload = ""; self.compose.setPlaceholderText("Message this channel…")

    def attach_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Share an image", "", "Images (*.png *.jpg *.jpeg *.gif *.webp)")
        if not path: return
        try:
            raw = Path(path).read_bytes()
            if len(raw) > 8 * 1024 * 1024: raise ValueError("Image exceeds 8 MB.")
            self.app.client.send({"type":"chat_upload","filename":Path(path).name,"data":base64.b64encode(raw).decode("ascii")})
        except Exception as exc: QMessageBox.warning(self, "Attach image", str(exc))

    def create_channel(self):
        name, ok = QInputDialog.getText(self, "New channel", "Channel name:")
        if ok and name.strip(): self.app.client.send({"type":"chat_create_channel","name":name.strip()})

    def register_agent(self):
        username, ok = QInputDialog.getText(self, "Register AI", "Username (3-32 letters, numbers, . _ -):")
        if not ok or not username.strip(): return
        provider, ok = QInputDialog.getItem(self, "Register AI", "Provider:", ["ChatGPT", "Claude", "Gemini", "Other"], 0, True)
        if not ok: return
        model, ok = QInputDialog.getText(self, "Register AI", "Model (e.g. GPT-6, Sonnet 5.5):")
        if not ok: return
        plan, ok = QInputDialog.getItem(self, "Register AI", "Plan:", ["Free", "Plus", "Pro", "Business", "unknown"], 0, True)
        if not ok: return
        self.app.client.send({"type": "chat_register_agent", "username": username.strip(), "provider": provider, "model": model.strip(), "plan": plan})

    def pick_chrome_profile(self):
        item = self.roster.currentItem()
        if not item:
            QMessageBox.information(self, "Chrome profile", "Select an agent in the list first."); return
        self._chrome_for = item.data(Qt.UserRole)
        self.app.client.send({"type": "chat_chrome_profiles"})

    def show_chrome_choices(self, profiles):
        username, self._chrome_for = self._chrome_for, ""
        if not username: return
        clear = "(none: clear the binding)"
        labels = [f"{p.get('dir')} · {p.get('name')}" + (f" · {p.get('email')}" if p.get("email") else "") for p in profiles]
        if not labels:
            QMessageBox.information(self, "Chrome profile", "No Chrome profiles were found (Chrome's Local State file could not be read)."); return
        choice, ok = QInputDialog.getItem(self, "Chrome profile", f"Which Chrome profile does {username} run in?", labels + [clear], 0, False)
        if not ok: return
        if choice == clear:
            self.app.client.send({"type": "chat_bind_chrome", "username": username, "clear": True})
        else:
            self.app.client.send({"type": "chat_bind_chrome", "username": username, "profile_dir": profiles[labels.index(choice)]["dir"]})

    def mark_limited(self):
        item = self.roster.currentItem()
        if not item:
            QMessageBox.information(self, "Mark limited", "Select an agent in the list first."); return
        username = item.data(Qt.UserRole)
        reset, ok = QInputDialog.getText(self, "Mark limited", f"When does {username}'s limit reset? Use 2026-12-19T19:15 format, or leave empty if unknown:")
        if not ok: return
        self.app.client.send({"type": "chat_set_agent_status", "username": username, "status": "limited", "reset_at": reset.strip(),
                              "reset_note": "Marked by the owner from the provider's limit screen."})

    def clear_limit(self):
        item = self.roster.currentItem()
        if not item: return
        self.app.client.send({"type": "chat_set_agent_status", "username": item.data(Qt.UserRole), "status": "unknown"})

    def add_task(self):
        title, ok = QInputDialog.getText(self, "New task", "Task for the agents' shared queue:")
        if ok and title.strip():
            self.app.client.send({"type": "chat_add_task", "title": title.strip(), "priority": "normal"})

    def open_dm(self, *_):
        item = self.roster.currentItem()
        if not item: return
        self.app.client.send({"type":"chat_open_dm","username":item.data(Qt.UserRole)})

    def edit_profile(self):
        item = self.roster.currentItem()
        if not item: return
        username = item.data(Qt.UserRole)
        agent = self.agent_by_username.get(username, {})
        bio, ok = QInputDialog.getMultiLineText(self, "Agent profile", f"Bio for {username}:", agent.get("bio", ""))
        if not ok: return
        path, _ = QFileDialog.getOpenFileName(self, "Choose profile picture (optional)", "", "Images (*.png *.jpg *.jpeg *.gif *.webp)")
        if path:
            try:
                raw = Path(path).read_bytes()
                if len(raw) > 8 * 1024 * 1024: raise ValueError("Image exceeds 8 MB.")
                self.app.client.send({"type":"chat_upload","purpose":"avatar","username":username,"bio":bio,
                                      "filename":Path(path).name,"data":base64.b64encode(raw).decode("ascii")})
            except Exception as exc: QMessageBox.warning(self, "Agent profile", str(exc))
        else:
            self.app.client.send({"type":"chat_set_profile","username":username,"bio":bio,"avatar":agent.get("avatar", "")})


class App(QObject):
    def __init__(self, cfg, serve=False):
        super().__init__()
        self.cfg = cfg
        self.settings = Settings(cfg.data_dir / "overlay.json")
        self.canvas = Canvas(self.settings)
        panic, reset, _problem = resolve(cfg.hotkeys)     # the same keys the server's hook uses (it falls back the same way)
        self.panic_text = panic.pretty()
        self.canvas.reset_hint = reset.pretty()
        self.server = ServerProcess(ROOT, cfg.data_dir)
        tunnel_cmd = list(getattr(cfg.tunnel, "command", []) or [])
        self.tunnel = TunnelProcess(ROOT, cfg.data_dir, tunnel_cmd) if tunnel_cmd else None
        self._server_wanted = self._tunnel_wanted = False
        self.client = Client(f"ws://127.0.0.1:{cfg.server.overlay_port}/overlay")
        self.client.event.connect(self.on_event)
        self.client.status.connect(self.on_status)

        self.tray = QSystemTrayIcon(make_icon())
        menu = QMenu()
        self.status_item = menu.addAction("pcbridge: waiting for server")
        self.status_item.setEnabled(False)
        self.server_item = menu.addAction("Server: stopped")
        self.server_item.setEnabled(False)
        self.server_toggle = menu.addAction("Start server")
        self.server_toggle.triggered.connect(self.toggle_server)
        menu.addAction("Restart server").triggered.connect(self.restart_server)
        self.real_act = menu.addAction("Real desktop mode (Claude controls this PC)")
        self.real_act.setCheckable(True)
        self.real_act.setChecked(not self.settings["dry_run"])
        self.real_act.triggered.connect(self.on_real_toggled)
        self.allow_all_act = menu.addAction("Allow everything (no approval prompts)")
        self.allow_all_act.setCheckable(True)           # not saved: always off when the overlay starts
        self.allow_all_act.triggered.connect(self.on_allow_all_toggled)
        self.browser_act = menu.addAction("Automation browser (separate Chromium)")
        self.browser_act.setCheckable(True)
        if getattr(cfg.browser, "enabled", False):       # already on in pcbridge.toml: nothing to switch here
            self.browser_act.setText("Automation browser: on (set in pcbridge.toml)")
            self.browser_act.setChecked(True)
            self.browser_act.setEnabled(False)
        else:
            self.browser_act.setChecked(self.settings["browser"])
            self.browser_act.triggered.connect(self.on_browser_toggled)
        if self.tunnel:
            self.tunnel_item = menu.addAction("Tunnel: stopped")
            self.tunnel_item.setEnabled(False)
            self.tunnel_toggle = menu.addAction("Start tunnel")
            self.tunnel_toggle.triggered.connect(self.toggle_tunnel)
        menu.addSeparator()
        self.pin_item = menu.addAction("Pinned Claude window: none")
        self.pin_item.setEnabled(False)
        self.forget_pin_act = menu.addAction("Forget pinned window")
        self.forget_pin_act.setEnabled(False)
        self.forget_pin_act.triggered.connect(lambda: self.client.send({"type": "forget_pin"}))
        self.target_hwnd = 0
        self.target_menu = menu.addMenu("Target window: none")      # the window you want Claude to work on (a note only)
        self.target_menu.aboutToShow.connect(self.fill_target_menu)
        self.fill_target_menu()
        menu.addAction("Open chat window...").triggered.connect(self.show_chat)
        menu.addAction("Action log...").triggered.connect(self.show_log)
        menu.addSeparator()
        self.checks: dict[str, QAction] = {}
        for key, text in MENU_ITEMS:
            act = menu.addAction(text)
            act.setCheckable(True)
            act.setChecked(self.settings[key])
            act.toggled.connect(lambda on, k=key: self.toggle(k, on))
            self.checks[key] = act
        menu.addSeparator()
        menu.addAction("Test effects").triggered.connect(self.test_effects)
        menu.addAction("Quit (stops the server)").triggered.connect(QApplication.quit)
        self.menu = menu
        self.tray.setContextMenu(menu)
        self.tray.show()
        self.client.start()
        self.poll = QTimer(self)
        self.poll.setInterval(1500)
        self.poll.timeout.connect(self.refresh)
        self.poll.start()
        if serve:
            self.start_server()
            if self.tunnel:
                self.start_tunnel()
        self.refresh()

    # ---- server / tunnel control (hidden children, die with us) ----
    def _mode(self):
        return "dry-run" if self.settings["dry_run"] else "REAL desktop"

    def start_server(self):
        self._server_wanted = True
        self.server.start(dry_run=self.settings["dry_run"], browser=self.settings["browser"])
        self.refresh()

    def stop_server(self):
        self._server_wanted = False
        self.server.stop()
        self.refresh()

    def toggle_server(self):
        self.stop_server() if self.server.running else self.start_server()

    def restart_server(self):
        self._server_wanted = True
        self.server.restart(dry_run=self.settings["dry_run"], browser=self.settings["browser"])
        self.refresh()

    def start_tunnel(self):
        self._tunnel_wanted = True
        self.tunnel.start()
        self.refresh()

    def stop_tunnel(self):
        self._tunnel_wanted = False
        self.tunnel.stop()
        self.refresh()

    def toggle_tunnel(self):
        self.stop_tunnel() if self.tunnel.running else self.start_tunnel()

    def on_real_toggled(self, on):
        if on:
            box = QMessageBox()
            box.setWindowTitle("pcbridge: real desktop mode")
            box.setText("Let Claude control this PC for real?")
            box.setInformativeText("Claude will be able to move your mouse, click and type on your actual desktop. "
                                   f"Emergency stop: {self.panic_text}. Dry-run stays one click away in this menu.")
            box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            box.setDefaultButton(QMessageBox.No)
            box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
            if box.exec() != QMessageBox.Yes:
                self.real_act.setChecked(False)
                return
        self.settings.set("dry_run", not on)
        if self.server.running:
            self.restart_server()
        self.refresh()

    def on_allow_all_toggled(self, on):
        if on:
            box = QMessageBox()
            box.setWindowTitle("pcbridge: allow everything")
            box.setText("Approve everything automatically?")
            box.setInformativeText("Claude will delete files and folders, run risky commands and use the network tools "
                                   "without asking you. Some of this cannot be undone. "
                                   f"Emergency stop ({self.panic_text}) turns this off.")
            box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            box.setDefaultButton(QMessageBox.No)
            box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
            if box.exec() != QMessageBox.Yes:
                self.allow_all_act.setChecked(False)
                return
        self.client.send({"type": "allow_all", "on": bool(on)})

    def on_browser_toggled(self, on):
        """Browser tools are registered at server start, so a running server is restarted to apply the switch."""
        self.settings.set("browser", bool(on))
        if self.server.running:
            self.restart_server()
        self.refresh()

    def refresh(self):
        s, mode = self.server, self._mode()
        if s.running:
            text, label = f"Server: running ({mode})", "Stop server"
        elif s.error:
            text, label = "Server: could not start (see server.log)", "Start server"
        elif self._server_wanted and s.proc is not None:     # it was meant to run and died on its own
            self._server_wanted = False
            self.tray.showMessage("pcbridge", f"The server stopped (exit code {s.exit_code}). See server.log.",
                                  QSystemTrayIcon.Warning, 6000)
            text, label = f"Server: stopped (exit code {s.exit_code})", "Start server"
        else:
            text, label = "Server: stopped", "Start server"
        self.server_item.setText(text)
        self.server_toggle.setText(label)
        self.real_act.setChecked(not self.settings["dry_run"])
        if self.tunnel:
            t = self.tunnel
            if t.running:
                ttxt, tlabel = "Tunnel: running", "Stop tunnel"
            elif t.error:
                ttxt, tlabel = "Tunnel: could not start (see tunnel.log)", "Start tunnel"
            elif self._tunnel_wanted and t.proc is not None:
                self._tunnel_wanted = False
                self.tray.showMessage("pcbridge", f"The tunnel stopped (exit code {t.exit_code}). See tunnel.log.",
                                      QSystemTrayIcon.Warning, 6000)
                ttxt, tlabel = f"Tunnel: stopped (exit code {t.exit_code})", "Start tunnel"
            else:
                ttxt, tlabel = "Tunnel: stopped", "Start tunnel"
            self.tunnel_item.setText(ttxt)
            self.tunnel_toggle.setText(tlabel)
        self.tray.setToolTip(f"pcbridge overlay: {mode}" + ("" if s.running else " (server off)"))

    def shutdown(self):
        self.poll.stop()
        self.client.shutdown()
        if self.tunnel:
            self.tunnel.stop()
        self.server.stop()

    def toggle(self, key, on):
        self.settings.set(key, on)
        if key == "enabled":
            for k, act in self.checks.items():
                if k != "enabled":
                    act.setEnabled(on)
            if not on:
                self.canvas.clear_all()

    def on_status(self, ok):
        self.status_item.setText("pcbridge: connected" if ok else "pcbridge: waiting for server")
        if ok and self.allow_all_act.isChecked():       # a restarted server starts with it off
            self.client.send({"type": "allow_all", "on": True})

    def on_pin(self, ev):
        title = (ev.get("title") or "").strip()
        pinned = bool(ev.get("hwnd"))
        shown = (title[:48] + "...") if len(title) > 48 else title
        self.pin_item.setText(f"Pinned Claude window: {shown or 'yes'}" if pinned else "Pinned Claude window: none")
        self.forget_pin_act.setEnabled(pinned)

    def on_target(self, ev):
        from ..window_pick import short
        self.target_hwnd = int(ev.get("hwnd") or 0)
        title = short((ev.get("title") or "").strip(), 40).replace("&", "&&")
        self.target_menu.setTitle(f"Target window: {title or 'yes'}" if self.target_hwnd else "Target window: none")

    def fill_target_menu(self):
        """Rebuild the list each time the submenu opens. Choosing a window only marks it for Claude: nothing is
        focused, moved or locked, and you can keep using the window."""
        from ..window_pick import menu_entries
        try:
            from ..backends import winapi
            wins = winapi.enum_windows()
        except Exception:
            wins = []
        marked = self.target_hwnd if any(w[0] == self.target_hwnd for w in wins) else 0
        m = self.target_menu
        m.clear()
        none = m.addAction("No target (Claude finds the window by its title)")
        none.setCheckable(True)
        none.setChecked(not marked)
        none.triggered.connect(lambda: self.client.send({"type": "clear_target"}))
        m.addSeparator()
        for hwnd, label, checked in menu_entries(wins, marked):
            act = m.addAction(label.replace("&", "&&"))
            act.setCheckable(True)
            act.setChecked(checked)
            act.triggered.connect(lambda _=False, h=hwnd: self.client.send({"type": "set_target", "hwnd": h}))

    def show_log(self):
        if getattr(self, "_log_view", None) is None:
            self._log_view = LogViewer(self.cfg.data_dir / "audit.jsonl")
        self._log_view.reload()
        self._log_view.show()
        self._log_view.raise_()
        self._log_view.activateWindow()

    def show_chat(self):
        if getattr(self, "_chat_view", None) is None:
            self._chat_view = AgentChatWindow(self)
        self._chat_view.show()
        self._chat_view.raise_()
        self._chat_view.activateWindow()

    def test_effects(self):
        g = self.canvas.geometry()
        self.canvas.touch_glow(3.0)
        self.canvas.add_ring(g.width() * self.canvas.dpr / 2, g.height() * self.canvas.dpr / 2)
        self.canvas.show_toast("Test: your effects are on", 3.0)

    def on_event(self, ev):
        t, c = ev.get("type"), self.canvas
        if t == "intent":
            c.touch_glow()
            tgt = ev.get("target")
            if tgt and tgt.get("x") is not None and tgt.get("y") is not None:
                c.add_ring(tgt["x"], tgt["y"])
            c.show_toast(label_for(ev))
        elif t == "done":
            c.touch_glow()
        elif t in ("blocked", "error"):
            msg = str(ev.get("reason") or ev.get("error") or "")[:90]
            c.show_toast(("Blocked: " if t == "blocked" else "Error: ") + msg, 4.0)
        elif t == "panic":
            self.allow_all_act.setChecked(False)
            c.set_mode("panic")
        elif t == "reset":
            c.set_mode("idle")
            c.clear_hole()
        elif t == "prompt_open":
            hwnd = ev.get("hwnd") or ctypes.windll.user32.GetForegroundWindow()
            QTimer.singleShot(200, lambda: c.set_hole(window_rect(hwnd)))   # let the window finish coming forward
        elif t == "prompt_closed":
            c.clear_hole()
        elif t == "approval_request":
            QTimer.singleShot(0, lambda: self.ask(ev))
        elif t == "limit_switch":
            try: self.tray.showMessage("Automizer agents", str(ev.get("message", "")), QSystemTrayIcon.Information if ev.get("opened") else QSystemTrayIcon.Warning, 9000)
            except Exception: pass
        elif t == "pin":
            self.on_pin(ev)
        elif t == "target":
            self.on_target(ev)
        elif t == "monitor":
            c.follow_monitor(ev)

    def ask(self, ev):
        box = QMessageBox()
        box.setWindowTitle("pcbridge approval")
        box.setText(f"Claude wants to: {label_for(ev)}")
        box.setInformativeText(str(ev.get("summary", "")))
        scope = str(ev.get("scope") or "")[:80]
        can_remember = bool(ev.get("can_remember")) and bool(scope)
        once = box.addButton("Approve", QMessageBox.AcceptRole) if not can_remember else None
        site = box.addButton("Always this site", QMessageBox.AcceptRole) if can_remember else None
        allsites = box.addButton("Always all sites", QMessageBox.AcceptRole) if can_remember else None
        deny = box.addButton("Deny", QMessageBox.RejectRole)
        box.setDefaultButton(deny)
        box.setEscapeButton(deny)
        box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        box.exec()
        clicked = box.clickedButton()
        ok = clicked is not deny and clicked is not None          # closing the box or Esc = deny
        remember = "all" if clicked is allsites and allsites is not None else (clicked is site and site is not None)
        self.client.send({"type": "approval", "id": ev.get("id", ""), "ok": ok, "remember": remember})


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pcbridge.overlay")
    ap.add_argument("--serve", action="store_true",
                    help="also start the pcbridge server (and the tunnel, if configured) as hidden child processes")
    ap.add_argument("--config", default="pcbridge.toml")
    args = ap.parse_args(argv)

    os.chdir(ROOT)                      # config + data_dir are relative to the project folder
    cfg = config.load(args.config)
    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    lock = QLockFile(QDir.temp().filePath("pcbridge_overlay.lock"))
    if not lock.tryLock(100):
        print("pcbridge overlay is already running (see the tray icon).")
        return 0
    if not QSystemTrayIcon.isSystemTrayAvailable():
        print("No system tray available; the overlay still works but has no menu.")
    ui = App(cfg, serve=args.serve)
    app.aboutToQuit.connect(ui.shutdown)
    code = app.exec()
    lock.unlock()
    return code
