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
import re
import sys
import time
from ctypes import wintypes
from pathlib import Path

import websockets
from PySide6.QtCore import QDir, QLockFile, QObject, QPointF, QRectF, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (QAction, QActionGroup, QBrush, QColor, QDesktopServices, QFont, QGuiApplication, QIcon, QLinearGradient,
                           QPainter, QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog,
                                QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit,
                                QFrame, QPushButton, QScrollArea, QSplitter, QSystemTrayIcon, QTextBrowser, QVBoxLayout, QWidget)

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
# Multi-choice options: key -> (menu title, [(value, label), ...]); first value is the default.
CHOICES = {
    "glow_color": ("Glow colour", [("white", "White"), ("blue", "Ocean blue"), ("purple", "Violet"), ("green", "Mint"),
                                   ("amber", "Amber"), ("pink", "Sakura pink"), ("cyan", "Neon cyan"), ("magenta", "Magenta"),
                                   ("gold", "Gold"), ("lime", "Lime"), ("indigo", "Midnight indigo")]),
    "glow_size": ("Glow size", [("normal", "Normal"), ("thin", "Thin"), ("wide", "Wide"), ("huge", "Huge")]),
    "glow_style": ("Glow animation", [("breathing", "Breathing"), ("steady", "Steady"), ("pulse", "Fast pulse")]),
    "dim_level": ("Dim strength", [("normal", "Normal"), ("light", "Light"), ("dark", "Dark")]),
    "toast_pos": ("Label position", [("bottom", "Bottom"), ("top", "Top"), ("center", "Centre")]),
    "toast_size": ("Label size", [("normal", "Normal"), ("small", "Small"), ("large", "Large")]),
    "toast_style": ("Label style", [("dark", "Dark glass"), ("light", "Light"), ("accent", "Glow colour")]),
    "ring_style": ("Ring style", [("classic", "Classic"), ("pulse", "Pulse (double ring)"), ("dot", "Dot"), ("cross", "Crosshair")]),
    "ring_size": ("Ring size", [("normal", "Normal"), ("small", "Small"), ("large", "Large")]),
}
GLOW_COLORS = {"white": (255, 255, 255), "blue": (80, 160, 255), "purple": (170, 110, 255),
               "green": (90, 230, 170), "amber": (255, 190, 70), "pink": (255, 130, 190),
               "cyan": (0, 235, 255), "magenta": (255, 60, 200), "gold": (255, 215, 90),
               "lime": (150, 255, 60), "indigo": (110, 120, 255)}   # red stays reserved for the emergency stop
GLOW_SIZES = {"thin": 28, "normal": GLOW_THICKNESS, "wide": 80, "huge": 120}
DIM_ALPHA = {"light": 90, "normal": 150, "dark": 210}
RING_SCALE = {"small": 0.7, "normal": 1.0, "large": 1.4}
TOAST_FONT = {"small": 9, "normal": 11, "large": 14}
# One-click looks: each sets several CHOICES at once (values must exist in CHOICES).
PRESETS = {
    "Classic":    dict(glow_color="white", glow_size="normal", glow_style="breathing", toast_style="dark", ring_style="classic"),
    "Sakura":     dict(glow_color="pink", glow_size="wide", glow_style="breathing", toast_style="accent", ring_style="pulse"),
    "Neon Tokyo": dict(glow_color="cyan", glow_size="wide", glow_style="pulse", toast_style="dark", ring_style="cross"),
    "Aurora":     dict(glow_color="green", glow_size="huge", glow_style="breathing", toast_style="dark", ring_style="pulse"),
    "Ember":      dict(glow_color="amber", glow_size="normal", glow_style="breathing", toast_style="accent", ring_style="classic"),
    "Matrix":     dict(glow_color="lime", glow_size="thin", glow_style="steady", toast_style="dark", ring_style="cross"),
    "Midnight":   dict(glow_color="indigo", glow_size="wide", glow_style="steady", toast_style="dark", ring_style="dot"),
    "Royal Gold": dict(glow_color="gold", glow_size="normal", glow_style="steady", toast_style="accent", ring_style="pulse"),
    "Calm":       dict(glow_color="blue", glow_size="thin", dim_level="light", ring_style="classic"),
    "Focus":      dict(glow_color="amber", glow_size="wide", dim_level="dark", toast_pos="center", ring_style="classic"),
    "Stealth":    dict(glow_color="white", glow_size="thin", glow_style="steady", dim_level="light", toast_style="dark", toast_size="small", ring_style="dot", ring_size="small"),
}

CHAT_QSS = """
QDialog { background: #14161c; color: #e6e8ee; font-family: "Segoe UI", sans-serif; font-size: 13px; }
QLabel { color: #8b93a7; font-size: 11px; font-weight: 600; letter-spacing: 1px; padding-top: 6px; }
QListWidget, QTextBrowser, QComboBox { background: #1b1e27; border: 1px solid #2a2f3d; border-radius: 10px; padding: 6px; color: #e6e8ee; }
QListWidget::item { padding: 8px; border-radius: 8px; margin: 2px 0; }
QListWidget::item:hover { background: #242938; }
QListWidget::item:selected { background: #3a3f8f; color: #ffffff; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView { background: #1b1e27; selection-background-color: #3a3f8f; border: 1px solid #2a2f3d; }
QLineEdit { background: #1b1e27; border: 1px solid #2a2f3d; border-radius: 16px; padding: 10px 16px; font-size: 14px; color: #e6e8ee; selection-background-color: #5b61e6; }
QTextBrowser { font-size: 15px; padding: 10px; }
QMenu { background: #1b1e27; color: #e6e8ee; border: 1px solid #2f3547; border-radius: 10px; padding: 6px; }
QMenu::item { padding: 9px 22px 9px 14px; border-radius: 6px; }
QMenu::item:selected { background: #3a3f8f; }
QMenu::separator { height: 1px; background: #2a2f3d; margin: 6px 8px; }
QPushButton::menu-indicator { image: none; width: 0; }
QLineEdit:focus { border: 1px solid #6c72ff; }
QPushButton { background: #232838; border: 1px solid #2f3547; border-radius: 9px; padding: 7px 12px; color: #dfe3f0; }
QPushButton:hover { background: #2d3350; border-color: #4a52a8; }
QPushButton:pressed { background: #3a3f8f; }
QPushButton#send { background: #5b61e6; border: none; color: white; font-weight: 600; padding: 8px 18px; border-radius: 16px; }
QPushButton#send:hover { background: #747aff; }
QCheckBox { color: #aab1c5; spacing: 8px; }
QCheckBox::indicator { width: 16px; height: 16px; border-radius: 4px; border: 1px solid #3a4057; background: #1b1e27; }
QCheckBox::indicator:checked { background: #5b61e6; border-color: #5b61e6; }
QSplitter::handle { background: #14161c; width: 6px; }
QScrollArea { background: #14161c; border: none; }
QWidget#leftpane { background: #14161c; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #333a52; border-radius: 4px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
"""

class Settings:
    def __init__(self, path):
        self.path = path
        self.values = dict(DEFAULTS)
        self.values.update({k: opts[0][0] for k, (_t, opts) in CHOICES.items()})
        try:
            saved = json.loads(path.read_text("utf-8"))
            self.values.update({k: bool(v) for k, v in saved.items() if k in DEFAULTS})
            for k, (_t, opts) in CHOICES.items():
                if saved.get(k) in [o[0] for o in opts]:
                    self.values[k] = saved[k]
        except (OSError, ValueError, AttributeError):
            pass

    def __getitem__(self, k):
        return self.values[k]

    def set(self, k, v):
        self.values[k] = v if k in CHOICES else bool(v)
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
            p.fillPath(path, QColor(0, 0, 0, DIM_ALPHA.get(self.s["dim_level"], 150)))   # odd-even fill leaves the hole clear

        if self._glow_on(now):
            fade_in = min(1.0, (now - self.glow_t0) / 0.3)
            fade_out = 1.0 if self.mode == "panic" else min(1.0, (self.glow_until - now) / 0.6)
            style = self.s["glow_style"]
            wave = 1.0 if style == "steady" else (0.7 + 0.3 * math.sin(now * 9.0)) if style == "pulse" else (0.82 + 0.18 * math.sin(now * 3.0))
            alpha = int(210 * fade_in * fade_out * wave)
            col = QColor(255, 70, 70) if self.mode == "panic" else QColor(*GLOW_COLORS.get(self.s["glow_color"], (255, 255, 255)))
            t = GLOW_SIZES.get(self.s["glow_size"], GLOW_THICKNESS)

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
                sc = RING_SCALE.get(self.s["ring_size"], 1.0)
                r = (46 - 30 * (1 - (1 - k) ** 2)) * sc        # ring contracts onto the target
                a = 255 if age < 0.35 else int(255 * max(0.0, 1 - (age - 0.35) / (RING_LIFE - 0.35)))
                p.setBrush(Qt.NoBrush)
                style = self.s["ring_style"]
                gc = QColor(*GLOW_COLORS.get(self.s["glow_color"], (120, 170, 255)))
                if style == "dot":
                    p.setPen(Qt.NoPen)
                    gc.setAlpha(a)
                    p.setBrush(gc)
                    d = (9 + 5 * (1 - k)) * sc
                    p.drawEllipse(QPointF(x, y), d, d)
                    continue
                p.setPen(QPen(QColor(120, 170, 255, int(a * 0.6)) if style == "classic" else QColor(gc.red(), gc.green(), gc.blue(), int(a * 0.6)), 6))
                p.drawEllipse(QPointF(x, y), r + 4, r + 4)
                if style == "cross":
                    p.setPen(QPen(QColor(gc.red(), gc.green(), gc.blue(), int(a * 0.9)), 2))
                    arm = r + 16 * sc
                    p.drawLine(QPointF(x - arm, y), QPointF(x - r * 0.35, y))
                    p.drawLine(QPointF(x + r * 0.35, y), QPointF(x + arm, y))
                    p.drawLine(QPointF(x, y - arm), QPointF(x, y - r * 0.35))
                    p.drawLine(QPointF(x, y + r * 0.35), QPointF(x, y + arm))
                if style == "pulse":
                    p.setPen(QPen(QColor(gc.red(), gc.green(), gc.blue(), int(a * 0.35)), 2))
                    pr = (r + 14 + 22 * min(1.0, age / RING_LIFE)) * 1.0
                    p.drawEllipse(QPointF(x, y), pr, pr)
                p.setPen(QPen(QColor(255, 255, 255, a), 3))
                p.setBrush(QColor(255, 255, 255, int(a * 0.15)))
                p.drawEllipse(QPointF(x, y), r, r)

        text, until = self.toast
        if self.s["toast"] and text and now < until:
            p.setFont(QFont("Segoe UI", TOAST_FONT.get(self.s["toast_size"], 11)))
            fm = p.fontMetrics()
            tw, th = fm.horizontalAdvance(text) + 40, fm.height() + 18
            pos = self.s["toast_pos"]
            ty = 60 if pos == "top" else (h - th) / 2 if pos == "center" else h - th - 70
            rect = QRectF((w - tw) / 2, ty, tw, th)
            tstyle = self.s["toast_style"]
            if self.mode == "panic":
                bg, fg = QColor(150, 20, 20, 235), QColor(255, 255, 255, 250)
            elif tstyle == "light":
                bg, fg = QColor(245, 246, 250, 235), QColor(20, 22, 30, 245)
            elif tstyle == "accent":
                ac = QColor(*GLOW_COLORS.get(self.s["glow_color"], (120, 170, 255)))
                bg = QColor(ac.red(), ac.green(), ac.blue(), 225)
                fg = QColor(15, 15, 20, 245) if (ac.red() * 299 + ac.green() * 587 + ac.blue() * 114) / 1000 > 140 else QColor(255, 255, 255, 245)
            else:
                bg, fg = QColor(20, 20, 24, 215), QColor(255, 255, 255, 240)
            p.setPen(Qt.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(rect, th / 2, th / 2)
            p.setPen(fg)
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


def profile_label(p: dict) -> str:
    """One line for a Chrome profile in pickers: folder · name · email."""
    return f"{p.get('dir')} · {p.get('name')}" + (f" · {p.get('email')}" if p.get("email") else "")


def never_open_message(checked_dirs) -> dict:
    """The websocket message that saves the 'never open a window in these profiles' list (no duplicates, order kept)."""
    seen = []
    for d in checked_dirs:
        if d and d not in seen:
            seen.append(d)
    return {"type": "chat_set_never_open", "profiles": seen}


def agent_icon(name: str, status_rgb, avatar: QPixmap | None = None, size: int = 40) -> QIcon:
    """Round avatar (picture or coloured initial) with a status dot in the corner."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    r = size - 8
    clip = QPainterPath()
    clip.addEllipse(QRectF(0, 0, r, r))
    p.setClipPath(clip)
    if avatar is not None and not avatar.isNull():
        p.drawPixmap(0, 0, avatar.scaled(r, r, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
    else:
        hue = sum(ord(c) for c in str(name)) * 47 % 360
        p.fillRect(QRectF(0, 0, r, r), QColor.fromHsl(hue, 150, 90))
        p.setClipping(False)
        p.setPen(QColor(255, 255, 255))
        f = QFont("Segoe UI", int(r * 0.4))
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(0, 0, r, r), Qt.AlignCenter, (str(name)[:1] or "?").upper())
    p.setClipping(False)
    p.setPen(QPen(QColor(20, 22, 28), 3))
    p.setBrush(QColor(*status_rgb))
    p.drawEllipse(QRectF(size - 15, size - 15, 12, 12))
    p.end()
    return QIcon(pm)


def current_mention(text, cursor=None):
    """(start, prefix) of the @word being typed at the end of `text` (or at `cursor`), else None. Pure, no Qt."""
    cursor = len(text) if cursor is None else cursor
    i = text.rfind("@", 0, cursor)
    if i < 0 or (i > 0 and not text[i - 1].isspace()):
        return None
    word = text[i + 1:cursor]
    if any(ch.isspace() for ch in word):
        return None
    return i, word


def complete_mention(text, name, cursor=None):
    """`text` with the @word being typed replaced by '@name ' (unchanged when no @word is being typed)."""
    cursor = len(text) if cursor is None else cursor
    m = current_mention(text, cursor)
    if not m:
        return text
    return text[:m[0]] + "@" + name + " " + text[cursor:]


def agent_flag(a):
    """'limited', 'stalled' or 'offline' when the owner should be warned about this agent, else None. Pure, no Qt."""
    if a.get("limited"):
        return "limited"
    if a.get("stalled"):
        return "stalled"
    if a.get("effective_status") == "offline" and a.get("status") != "offline":
        return "offline"          # said available/unknown, then went silent (the agent that says 'offline' itself needs no warning)
    return None


def is_inactive(a):
    """True for an account that is not online right now: limited, stalled, said or went offline, or silent for a long time. Pure, no Qt."""
    return bool(a.get("limited") or a.get("stalled") or a.get("status") == "offline"
                or a.get("effective_status") == "offline" or a.get("presence") == "stale")


def split_roster(agents):
    """(online, inactive) for the chat window. Online: busy first, then available, then the rest, by name. Inactive: by name.
    Display only: the agent_roster tool and every other agent-facing call still return every account."""
    rank = {"busy": 0, "available": 1}
    online = sorted((a for a in agents if not is_inactive(a)),
                    key=lambda a: (rank.get(str(a.get("status", "")).lower(), 2), str(a.get("username", "")).casefold()))
    inactive = sorted((a for a in agents if is_inactive(a)), key=lambda a: str(a.get("username", "")).casefold())
    return online, inactive


def flag_message(name, why):
    if why == "limited":
        return f"{name} reported a usage limit; its tasks went back to the queue."
    if why == "offline":
        return f"{name} went offline (no activity for 15+ min). It may have hit its usage limit or closed its chat."
    return f"{name} stopped working while marked busy (it may have hit its limit)."


def chat_toast_text(ev, chat_visible):
    """Toast text for an agent's new chat message, or None (open chat window, or no sender). No message text, only who."""
    sender = str(ev.get("sender") or "").strip()[:40]
    if ev.get("type") != "chat_update" or not sender or chat_visible:
        return None
    return f"{sender} sent a message"


from PySide6.QtWidgets import QCompleter  # noqa: E402


class MentionCompleter(QCompleter):
    """Completes only the @word at the end of a QLineEdit and leaves the rest of the message alone."""

    def splitPath(self, path):
        m = current_mention(path)
        return [m[1]] if m else ["\x00"]          # "\x00" matches nothing, so no popup outside an @word

    def pathFromIndex(self, index):
        return complete_mention(self.widget().text(), str(index.data()))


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


class OverlaySettingsDialog(QDialog):
    """All overlay options in one window; every change applies and previews immediately."""
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setWindowTitle("Automizer — Overlay settings")
        self.setStyleSheet(CHAT_QSS)
        self.resize(420, 560)
        form = QFormLayout()
        self.preset = QComboBox()
        self.preset.addItem("Custom")
        self.preset.addItems(list(PRESETS))
        self.preset.activated.connect(lambda i: i > 0 and self.apply(self.preset.itemText(i)))
        form.addRow("Theme preset", self.preset)
        self.combos = {}
        for key, (title, opts) in CHOICES.items():
            box = QComboBox()
            for value, label in opts:
                box.addItem(label, value)
            box.activated.connect(lambda _i, k=key, b=box: self.change(k, b.currentData()))
            self.combos[key] = box
            form.addRow(title, box)
        self.checks = {}
        for key, text in MENU_ITEMS:
            cb = QCheckBox(text)
            cb.toggled.connect(lambda on, k=key: self.toggled(k, on))
            self.checks[key] = cb
            form.addRow("", cb)
        test = QPushButton("Test effects")
        test.clicked.connect(self.app.test_effects)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(test)
        self.sync()

    def sync(self):
        s = self.app.settings
        for key, box in self.combos.items():
            box.blockSignals(True)
            box.setCurrentIndex(max(0, box.findData(s[key])))
            box.blockSignals(False)
        for key, cb in self.checks.items():
            cb.blockSignals(True)
            cb.setChecked(bool(s[key]))
            cb.blockSignals(False)
        match = next((n for n in PRESETS if all(s[k] == v for k, v in self.app.resolve_preset(n).items())), "Custom")
        self.preset.setCurrentIndex(max(0, self.preset.findText(match)))

    def change(self, key, value):
        self.app.set_choice(key, value)
        self.sync()

    def apply(self, name):
        self.app.apply_preset(name)
        self.sync()

    def toggled(self, key, on):
        act = self.app.checks.get(key)
        if act is not None:
            act.setChecked(on)          # runs the same handler as the tray menu


class AgentChatWindow(QDialog):
    """Owner-visible local chat, roster, topic channels, DMs and delivery/read receipts."""
    def __init__(self, app):
        super().__init__()
        self.app, self.channel = app, "general"
        self.pending_upload = ""
        self.agent_by_username = {}
        self.setWindowTitle("Automizer — Agent Chat")
        self.setStyleSheet(CHAT_QSS)
        self.setWindowFlags(self.windowFlags() | Qt.WindowMinMaxButtonsHint | Qt.WindowSystemMenuHint)
        self.setSizeGripEnabled(True)
        self.setMinimumSize(760, 480)
        self.resize(1120, 720)
        self.channels = QComboBox()
        self.channels.currentIndexChanged.connect(self.change_channel)
        self.roster = QListWidget()
        self.roster.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.roster.setTextElideMode(Qt.ElideRight)
        self.roster.setWordWrap(False)
        self.roster.setIconSize(QSize(40, 40))
        self.roster.itemDoubleClicked.connect(self.open_dm)
        # Inactive accounts (limited, stalled, offline, silent): own list under a toggle. Display only; AIs still see them through agent_roster.
        self.roster_off = QListWidget()
        self.roster_off.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.roster_off.setTextElideMode(Qt.ElideRight)
        self.roster_off.setWordWrap(False)
        self.roster_off.setIconSize(QSize(40, 40))
        self.roster_off.itemDoubleClicked.connect(self.open_dm)
        self.roster.itemSelectionChanged.connect(lambda: self.roster.selectedItems() and self.roster_off.clearSelection())
        self.roster_off.itemSelectionChanged.connect(lambda: self.roster_off.selectedItems() and self.roster.clearSelection())
        self.off_toggle = QPushButton("Inactive accounts (0) ▸")
        self.off_toggle.setCheckable(True)
        self.off_toggle.setToolTip("Accounts that hit a limit, went offline or stopped working. Hidden from the main list; AIs can still see and message them.")
        self.off_toggle.toggled.connect(lambda on: (self.roster_off.setVisible(on), self._set_off_toggle_text()))
        self.roster_off.setVisible(False)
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
        self._never_profiles = []       # profile folders the owner excluded (from the snapshot key never_open_profiles)
        self._never_pending = False     # True while the profile list requested for the exclusion picker is on its way
        self.never_btn = QPushButton("Never open windows in these profiles…")
        self.never_btn.setToolTip("Pick Chrome profiles (for example your own or your college account) where Automizer must never open a window on its own.")
        self.never_btn.clicked.connect(self.pick_never_open)
        self.limit_btn = QPushButton("Mark selected limited…")
        self.limit_btn.clicked.connect(self.mark_limited)
        self.unlimit_btn = QPushButton("Clear limit (agent confirms)")
        self.unlimit_btn.clicked.connect(self.clear_limit)
        self.delete_btn = QPushButton("Delete selected account…")
        self.delete_btn.setToolTip("Permanently deletes the account, revokes its sessions, and releases its unfinished tasks.")
        self.delete_btn.clicked.connect(self.delete_agent)
        self._flagged = None  # agents already announced as limited/stalled; None until the first snapshot
        self.messages = QTextBrowser()
        self.messages.setOpenExternalLinks(True)
        self.compose = QLineEdit()
        self.compose.setPlaceholderText("Message this channel…  (agents can use @username in their tools)")
        self.compose.returnPressed.connect(self.send_message)
        from PySide6.QtCore import QStringListModel
        self.mention_model = QStringListModel(["everyone"], self)
        self.mention_completer = MentionCompleter(self.mention_model, self)
        self.mention_completer.setCaseSensitivity(Qt.CaseInsensitive)
        self.mention_completer.setCompletionMode(QCompleter.PopupCompletion)
        self.compose.setCompleter(self.mention_completer)
        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("send")
        self.send_btn.clicked.connect(self.send_message)
        self.attach_btn = QPushButton("Attach image")
        self.attach_btn.clicked.connect(self.attach_image)
        self.channel_btn = QPushButton("+ Channel")
        self.channel_btn.clicked.connect(self.create_channel)
        self.dm_btn = QPushButton("DM selected")
        self.dm_btn.clicked.connect(self.open_dm)
        self.profile_btn = QPushButton("Edit selected profile")
        self.profile_btn.clicked.connect(self.edit_profile)
        left = QWidget(); left.setObjectName("leftpane"); left_lay = QVBoxLayout(left)
        self.header = QLabel("AGENTS"); self.header.setStyleSheet("font-size:14px;color:#e6e8ee;font-weight:700;letter-spacing:0;")
        left_lay.addWidget(self.header)
        self.channel_filter = QLineEdit(); self.channel_filter.setPlaceholderText("Filter channels…"); self.channel_filter.setClearButtonEnabled(True)
        self.channel_filter.textChanged.connect(lambda _t: self._last and self.render(self._last))
        left_lay.addWidget(QLabel("CHANNELS / DIRECT MESSAGES")); left_lay.addWidget(self.channel_filter); left_lay.addWidget(self.channels)
        pair = QHBoxLayout(); pair.setSpacing(6); pair.addWidget(self.channel_btn); pair.addWidget(self.dm_btn); left_lay.addLayout(pair)
        left_lay.addWidget(QLabel("AGENTS · double-click to DM")); left_lay.addWidget(self.roster, 2)
        left_lay.addWidget(self.off_toggle); left_lay.addWidget(self.roster_off, 1)
        # One dropdown instead of a stack of buttons: everything that manages accounts lives in this menu.
        self.manage_toggle = QPushButton("Manage agents  ▾")
        self.manage_toggle.setToolTip("Edit a profile, register an AI, set Chrome profiles, mark limits, delete an account")
        manage_menu = QMenu(self.manage_toggle)

        def _act(text, fn):
            a = manage_menu.addAction(text)
            a.triggered.connect(lambda _checked=False, f=fn: f())
            return a
        _act("Edit selected profile…", self.edit_profile)
        _act("Register a new AI…", self.register_agent)
        _act("Wake all agents…", self.wake_all_agents)
        manage_menu.addSeparator()
        _act("Set Chrome profile for selected…", self.pick_chrome_profile)
        _act("Never open windows in these profiles…", self.pick_never_open)
        self.auto_open_action = manage_menu.addAction("Open a new Chrome window when an AI hits its limit")
        self.auto_open_action.setCheckable(True)
        self.auto_open_action.toggled.connect(lambda on: self.auto_open.setChecked(bool(on)))
        manage_menu.addSeparator()
        _act("Mark selected as limited…", self.mark_limited)
        _act("Clear limit (agent confirms)", self.clear_limit)
        manage_menu.addSeparator()
        _act("Delete selected account…", self.delete_agent)

        def _sync_auto_open_action():
            was = self.auto_open_action.blockSignals(True)
            self.auto_open_action.setChecked(self.auto_open.isChecked())
            self.auto_open_action.blockSignals(was)
        manage_menu.aboutToShow.connect(_sync_auto_open_action)
        self.manage_toggle.setMenu(manage_menu)
        left_lay.addWidget(self.manage_toggle)
        self.wake_btn = QPushButton("Wake all agents…")
        self.wake_btn.setToolTip("Copy a prompt, click this: a new Chrome window opens in each registered agent's profile, the prompt is pasted and sent.")
        self.wake_btn.clicked.connect(self.wake_all_agents)
        self.wake_btn.setMinimumHeight(32)
        self._wake_running = False
        left_lay.addWidget(self.wake_btn)
        left_lay.addWidget(QLabel("TASK QUEUE · unfinished")); left_lay.addWidget(self.tasks, 1)
        left_lay.addWidget(self.task_btn)
        # Lists keep a usable height and the whole left column scrolls when the window is short.
        self.roster.setMinimumHeight(130); self.roster_off.setMinimumHeight(90); self.tasks.setMinimumHeight(110)
        for w in (self.manage_toggle, self.task_btn, self.channel_btn, self.dm_btn):
            w.setMinimumHeight(32)
        left_scroll = QScrollArea(); left_scroll.setWidgetResizable(True); left_scroll.setFrameShape(QFrame.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); left_scroll.setWidget(left)
        right = QWidget(); right_lay = QVBoxLayout(right)
        self.search = QLineEdit(); self.search.setPlaceholderText("🔎 Search this channel…"); self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _t: self._last and self.render(self._last))
        self._last = None
        right_lay.addWidget(self.search)
        right_lay.addWidget(self.messages, 1)
        compose_row = QHBoxLayout(); compose_row.addWidget(self.attach_btn); compose_row.addWidget(self.compose, 1); compose_row.addWidget(self.send_btn)
        right_lay.addLayout(compose_row)
        split = QSplitter(); split.addWidget(left_scroll); split.addWidget(right); split.setSizes([300, 820])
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
        elif kind == "chat_agent_deleted":
            QMessageBox.information(self, "Account deleted", f"{ev.get('username')} was deleted.\nReleased unfinished tasks: {', '.join(ev.get('released_tasks') or []) or 'none'}.")
            self.refresh()
        elif kind == "chat_chrome_profiles":
            if self._never_pending:
                self._never_pending = False
                self.show_never_choices(ev.get("profiles", []))
            else:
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
            flt = self.channel_filter.text().strip().casefold()
            if flt and flt not in str(room.get("name", "")).casefold() and room.get("id") != current:
                continue                                   # filtered out (the open channel always stays listed)
            label = ("# " if room.get("kind") == "channel" else "✉ ") + room.get("name", "chat")
            n_unread = int((data.get("unread") or {}).get(room.get("id"), 0) or 0)
            if n_unread and room.get("id") != current:
                label += f"  ({n_unread if n_unread < 100 else '99+'})"
            self.channels.addItem(label, room.get("id"))
        idx = self.channels.findData(current)
        self.channels.setCurrentIndex(max(0, idx)); self.channels.blockSignals(old)
        # Preserve the selected username across the 3.5-second snapshot refresh. Clearing
        # either list otherwise drops selection and makes owner actions appear unreliable.
        selected = self._selected_agent_item()
        selected_username = selected.data(Qt.UserRole) if selected else None
        roster_signals = self.roster.blockSignals(True)
        inactive_signals = self.roster_off.blockSignals(True)
        self.roster.clear(); self.roster_off.clear()
        agents = data.get("agents", [])
        self._last = data
        online, inactive = split_roster(agents)
        self.header.setText(f"AGENTS  ·  {len(online)} online of {len(agents)}")
        if "auto_open" in data:
            was = self.auto_open.blockSignals(True)   # showing the saved choice must not send it back
            self.auto_open.setChecked(bool(data["auto_open"]))
            self.auto_open.blockSignals(was)
        if "never_open_profiles" in data:
            self._never_profiles = [str(x) for x in data.get("never_open_profiles") or []]
        by_id = {a.get("id"): a for a in agents}
        self.agent_by_username = {a.get("username"): a for a in agents}
        self.mention_model.setStringList(["everyone"] + sorted((n for n in self.agent_by_username if n), key=str.casefold))
        for agent in online + inactive:
            status = agent.get("status", "unknown").upper()
            hint = ""
            if agent.get("limited"):
                badge = "LIMITED until " + str(agent.get("reset_at")) if agent.get("reset_at") else "LIMITED (reset unknown)"
                if agent.get("limit_reset_passed"):
                    badge, hint = "LIMITED · reset passed", "Its limit reset time has passed; ask it to check in.\n"
                presence = badge
            elif agent.get("effective_status") == "offline" and agent.get("status") != "offline":
                presence = "OFFLINE · no activity %d min" % (int(agent.get("idle_seconds", 0)) // 60)
                hint = (agent.get("effective_note") or "Stopped working.") + "\n"
                if agent.get("stalled"):
                    hint += "It was marked busy, so it may have hit its usage limit; its tasks can be taken over.\n"
            elif agent.get("stalled"):
                presence, hint = "STALLED", "Stopped working while marked busy; it may have hit its limit.\n"
            else:
                presence = status + (" · stale" if agent.get("presence") == "stale" else "")
            model = " · ".join(x for x in (agent.get("provider", ""), agent.get("model", ""), agent.get("plan", "")) if x)
            # Show the profile's display name (what the owner sees in Chrome, e.g. "Rajaneesh 13"), not the folder ("Profile 12").
            pdir = agent.get("chrome_profile_dir") or ""
            pname = agent.get("chrome_profile_name") or pdir
            model += "  |  " + (pname if pdir else "no Chrome profile")
            who = agent.get("chrome_email") or ""
            hint += (f"Chrome profile: {pname}" + (f" ({pdir})" if pdir and pdir != pname else "") + (f" · {who}" if who else "") + "\n" if pdir else "Chrome profile not set.\n")
            if agent.get("limited"):
                dot_rgb = (240, 80, 80)
            elif agent.get("stalled"):
                dot_rgb = (245, 160, 50)
            elif agent.get("presence") != "stale" and status in ("AVAILABLE", "BUSY"):
                dot_rgb = (70, 210, 120)
            else:
                dot_rgb = (130, 136, 150)
            item = QListWidgetItem(f"{agent.get('username')}  ·  {presence}\n{agent.get('activity') or '(no task set)'}\n{model}")
            item.setData(Qt.UserRole, agent.get("username"))
            item.setToolTip(hint + (agent.get("bio") or "No bio") + "\n" + str(agent.get("default_limit_policy", "")))
            pm = None
            avatar = agent.get("avatar")
            if avatar:
                pm = QPixmap(str(self.app.cfg.data_dir / "agents" / "attachments" / avatar))
            item.setIcon(agent_icon(agent.get("username", "?"), dot_rgb, pm))
            (self.roster_off if is_inactive(agent) else self.roster).addItem(item)
        if selected_username:
            for widget in (self.roster, self.roster_off):
                for i in range(widget.count()):
                    row = widget.item(i)
                    if row.data(Qt.UserRole) == selected_username:
                        row.setSelected(True)
                        widget.setCurrentItem(row)
                        break
        self.roster.blockSignals(roster_signals)
        self.roster_off.blockSignals(inactive_signals)
        self._set_off_toggle_text(len(inactive))
        flagged = {a.get("username"): agent_flag(a) for a in agents if agent_flag(a)}
        if self._flagged is not None:
            for name, why in flagged.items():
                if self._flagged.get(name) != why:
                    text = flag_message(name, why)
                    try: self.app.tray.showMessage("Automizer agents", text, QSystemTrayIcon.Warning, 8000)
                    except Exception: pass
        self._flagged = flagged
        self.tasks.clear()
        for t in data.get("tasks", []):
            who = t.get("assignee") or "unclaimed"
            row = QListWidgetItem(f"[{str(t.get('priority', 'normal')).upper()}] {t.get('title', '')}\n{t.get('id', '')} · {t.get('status', 'open')} · {who}")
            row.setToolTip((t.get("details") or "No details") + "".join("\n- " + str(n.get("note", "")) for n in t.get("notes", [])[-3:]))
            row.setForeground(QColor({'high': '#ff9a8a', 'low': '#8b93a7'}.get(str(t.get('priority', 'normal')).lower(), '#e6e8ee')))
            if str(t.get('status', '')) == 'blocked': row.setForeground(QColor('#f5b040'))
            self.tasks.addItem(row)
        lines = []
        last_day = ""
        term = self.search.text().strip().lower()
        for m in data.get("messages", []):
            if term and term not in (str(m.get("from", "")) + " " + str(m.get("body", ""))).lower():
                continue
            sender = html.escape(str(m.get("from", "Agent")))
            body = html.escape(str(m.get("body", ""))).replace("\n", "<br>")
            body = re.sub(r"(@[A-Za-z0-9_.-]+)", r'<span style="color:#8fd0ff;font-weight:600;">\1</span>', body)   # @mentions stand out
            ts = time.localtime(float(m.get("timestamp", 0)))
            day = time.strftime("%A, %d %B %Y", ts)
            if day != last_day:
                last_day = day
                lines.append(f'<p align="center" style="color:#9aa2bb;font-size:13px;margin:14px 0;">— {day} —</p>')
            stamp = time.strftime("%H:%M", ts)
            owner = m.get("from_id") == "owner"
            targets = max(1, len(m.get("to_ids", [])))
            delivered, seen = len(m.get("delivered_to", [])), len(m.get("read_by", []))
            receipt = ""
            if owner:
                tick = "✓✓" if seen >= targets else "✓"
                receipt = f'<br><span style="color:#9aa2bb;font-size:12px;">{tick} Delivered {delivered}/{targets} · Seen {seen}/{targets}</span>'
            hue = sum(ord(c) for c in str(m.get("from", ""))) * 47 % 360
            name_col = "#b3b9ff" if owner else QColor.fromHsl(hue, 200, 190).name()
            chip_bg = "#5b61e6" if owner else QColor.fromHsl(hue, 150, 90).name()
            initial = html.escape(str(m.get("from", "?"))[:1].upper() or "?")
            bg = "#2f3680" if owner else "#252a3a"
            align = "right" if owner else "left"
            chip = f'<td valign="top" bgcolor="{chip_bg}" width="30" align="center" style="color:#ffffff;font-weight:700;font-size:15px;">{initial}</td>'
            lines.append(
                f'<table width="100%" cellspacing="0" cellpadding="0"><tr>'
                f'{"<td width=10%></td>" if owner else ""}'
                f'<td align="{align}"><table cellspacing="0" cellpadding="0"><tr>'
                f'{chip if not owner else ""}'
                f'<td><table cellspacing="0" cellpadding="12" style="background:{bg};"><tr><td>'
                f'<span style="color:{name_col};font-weight:700;font-size:15px;">{sender}</span> '
                f'<span style="color:#9aa2bb;font-size:12px;">&nbsp;{stamp}</span><br>'
                f'<span style="color:#f2f4fa;font-size:15px;line-height:150%;">{body}</span>{receipt}'
                f'</td></tr></table></td>'
                f'{chip if owner else ""}'
                f'</tr></table></td>'
                f'{"" if owner else "<td width=10%></td>"}</tr></table><p style="margin:0;font-size:8px;">&nbsp;</p>')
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

    def wake_all_agents(self):
        """Owner clicks "Wake all agents": confirm the list and the prompt, then open each agent's Chrome profile and paste it."""
        from .. import wake_all
        if self._wake_running:
            QMessageBox.information(self, "Wake all agents", "A wake-up run is already in progress. Use its Stop button first."); return
        agents = (self._last or {}).get("agents", [])
        if not agents:
            QMessageBox.information(self, "Wake all agents", "No registered agents yet."); return
        targets, skipped = wake_all.plan_wake(agents, excluded=self._never_profiles)
        if not targets:
            QMessageBox.information(self, "Wake all agents", "No agent can be woken: set a Chrome profile for them first (Manage agents, Set Chrome profile)."); return
        dlg = QDialog(self)
        dlg.setWindowTitle("Wake all agents")
        dlg.setStyleSheet(CHAT_QSS)
        dlg.resize(560, 620)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("Prompt to send (use {agent} for each agent's own name). It starts from your clipboard:"))
        prompt_box = QPlainTextEdit()
        prompt_box.setPlainText(QGuiApplication.clipboard().text())
        lay.addWidget(prompt_box, 1)
        lay.addWidget(QLabel("Agents to wake (a new Chrome window opens in each one's profile; nothing is closed):"))
        lst = QListWidget()
        for t in targets:
            label = f"{t['username']}  ·  {t['provider']}  ·  {t['profile_name']}" + (f"   ({t['note']})" if t["note"] else "")
            row = QListWidgetItem(label)
            row.setData(Qt.UserRole, t["username"])
            row.setFlags(row.flags() | Qt.ItemIsUserCheckable)
            row.setCheckState(Qt.Checked if t["checked"] else Qt.Unchecked)
            lst.addItem(row)
        lay.addWidget(lst, 1)
        if skipped:
            lay.addWidget(QLabel("Cannot be woken: " + "; ".join(f"{n} ({why})" for n, why in skipped)))
        eta = QLabel(); lay.addWidget(eta)

        def _update():
            n = sum(1 for i in range(lst.count()) if lst.item(i).checkState() == Qt.Checked)
            eta.setText(f"{n} selected, about {wake_all.estimate_seconds(n)} seconds. Don't use the keyboard or mouse while it runs.")
        lst.itemChanged.connect(lambda _i: _update()); _update()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Wake selected")
        buttons.accepted.connect(dlg.accept); buttons.rejected.connect(dlg.reject)
        lay.addWidget(buttons)
        if dlg.exec() != QDialog.Accepted:
            return
        prompt = prompt_box.toPlainText().strip()
        names = {lst.item(i).data(Qt.UserRole) for i in range(lst.count()) if lst.item(i).checkState() == Qt.Checked}
        chosen = [t for t in targets if t["username"] in names]
        if not prompt or not chosen:
            QMessageBox.information(self, "Wake all agents", "Nothing to do: the prompt is empty or no agent is ticked."); return
        self._run_wake(wake_all, chosen, prompt)

    def _run_wake(self, wake_all, chosen, prompt):
        clipboard = QGuiApplication.clipboard()
        ops = wake_all.WindowsOps(lambda text: clipboard.setText(text))
        results, state = [], {"stop": False}
        gen = wake_all.wake_steps(chosen, prompt, ops, results, should_stop=lambda: state["stop"])
        self._wake_running = True
        status = QDialog(self)
        status.setWindowTitle("Waking agents")
        status.setStyleSheet(CHAT_QSS)
        status.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        slay = QVBoxLayout(status)
        label = QLabel(f"Waking {len(chosen)} agent(s)… keep hands off the keyboard and mouse."); slay.addWidget(label)
        stop_btn = QPushButton("Stop"); slay.addWidget(stop_btn)
        stop_btn.clicked.connect(lambda: (state.__setitem__("stop", True), stop_btn.setEnabled(False)))
        status.show()

        def finish():
            self._wake_running = False
            clipboard.setText(prompt)                  # leave the clipboard as the owner had it (the prompt)
            status.close()
            QMessageBox.information(self, "Wake all agents", wake_all.summary(results))
            self.refresh()

        def step():
            try:
                delay = next(gen)
            except StopIteration:
                finish(); return
            except Exception as exc:
                results.append(("(run)", f"stopped by an error: {exc}")); finish(); return
            QTimer.singleShot(int(max(0.0, delay) * 1000), step)
        QTimer.singleShot(200, step)

    def pick_never_open(self):
        self._never_pending = True
        self.app.client.send({"type": "chat_chrome_profiles"})

    def show_never_choices(self, profiles):
        if not profiles:
            QMessageBox.information(self, "Chrome profiles", "No Chrome profiles were found (Chrome's Local State file could not be read)."); return
        dlg = QDialog(self)
        dlg.setWindowTitle("Never open windows in these profiles")
        dlg.setStyleSheet(CHAT_QSS)
        dlg.resize(460, 460)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("When an AI hits its limit, Automizer opens a fresh window in an unused profile.\nTick the profiles it must never use. It never closes any window."))
        lst = QListWidget()
        for p in profiles:
            row = QListWidgetItem(profile_label(p))
            row.setData(Qt.UserRole, p.get("dir"))
            row.setFlags(row.flags() | Qt.ItemIsUserCheckable)
            row.setCheckState(Qt.Checked if p.get("dir") in self._never_profiles else Qt.Unchecked)
            lst.addItem(row)
        lay.addWidget(lst, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addWidget(buttons)
        if dlg.exec() != QDialog.Accepted:
            return
        checked = [lst.item(i).data(Qt.UserRole) for i in range(lst.count()) if lst.item(i).checkState() == Qt.Checked]
        self._never_profiles = checked
        self.app.client.send(never_open_message(checked))

    def _selected_agent_item(self):
        """The selected account, from the online list or the inactive one (only one of them holds a selection)."""
        return self.roster.currentItem() if self.roster.selectedItems() else (self.roster_off.currentItem() if self.roster_off.selectedItems() else None)

    def _set_off_toggle_text(self, count=None):
        if count is not None:
            self._off_count = count
        n = getattr(self, "_off_count", 0)
        self.off_toggle.setText(f"Inactive accounts ({n}) " + ("▾" if self.off_toggle.isChecked() else "▸"))

    def pick_chrome_profile(self):
        item = self._selected_agent_item()
        if not item:
            QMessageBox.information(self, "Chrome profile", "Select an agent in the list first."); return
        self._chrome_for = item.data(Qt.UserRole)
        self.app.client.send({"type": "chat_chrome_profiles"})

    def show_chrome_choices(self, profiles):
        username, self._chrome_for = self._chrome_for, ""
        if not username: return
        clear = "(none: clear the binding)"
        labels = [f"{p.get('name')}" + (f" · {p.get('email')}" if p.get("email") else "") + f" · {p.get('dir')}" for p in profiles]
        if not labels:
            QMessageBox.information(self, "Chrome profile", "No Chrome profiles were found (Chrome's Local State file could not be read)."); return
        choice, ok = QInputDialog.getItem(self, "Chrome profile", f"Which Chrome profile does {username} run in?", labels + [clear], 0, False)
        if not ok: return
        if choice == clear:
            self.app.client.send({"type": "chat_bind_chrome", "username": username, "clear": True})
        else:
            self.app.client.send({"type": "chat_bind_chrome", "username": username, "profile_dir": profiles[labels.index(choice)]["dir"]})

    def mark_limited(self):
        item = self._selected_agent_item()
        if not item:
            QMessageBox.information(self, "Mark limited", "Select an agent in the list first."); return
        username = item.data(Qt.UserRole)
        reset, ok = QInputDialog.getText(self, "Mark limited", f"When does {username}'s limit reset? Use 2026-12-19T19:15 format, or leave empty if unknown:")
        if not ok: return
        self.app.client.send({"type": "chat_set_agent_status", "username": username, "status": "limited", "reset_at": reset.strip(),
                              "reset_note": "Marked by the owner from the provider's limit screen."})

    def clear_limit(self):
        item = self._selected_agent_item()
        if not item: return
        self.app.client.send({"type": "chat_set_agent_status", "username": item.data(Qt.UserRole), "status": "unknown"})

    def delete_agent(self):
        item = self._selected_agent_item()
        if not item:
            QMessageBox.information(self, "Delete account", "Select an agent in the list first."); return
        username = item.data(Qt.UserRole)
        answer = QMessageBox.warning(
            self, "Permanently delete account?",
            f"Delete {username}? This permanently removes the account and revokes its sessions. "
            "Any unfinished tasks assigned to it will be returned to the shared queue. "
            "Existing chat history is retained for context. This cannot be undone.",
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
        if answer == QMessageBox.Yes:
            self.app.client.send({"type": "chat_delete_agent", "username": username})

    def add_task(self):
        title, ok = QInputDialog.getText(self, "New task", "Task for the agents' shared queue:")
        if ok and title.strip():
            self.app.client.send({"type": "chat_add_task", "title": title.strip(), "priority": "normal"})

    def open_dm(self, *_):
        item = self._selected_agent_item()
        if not item: return
        self.app.client.send({"type":"chat_open_dm","username":item.data(Qt.UserRole)})

    def edit_profile(self):
        item = self._selected_agent_item()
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
        menu.addAction("Overlay settings...").triggered.connect(self.show_overlay_settings)
        preset_menu = menu.addMenu("Theme presets")
        for name in PRESETS:
            preset_menu.addAction(name).triggered.connect(lambda _=False, n=name: self.apply_preset(n))
        style_menu = menu.addMenu("Overlay style")
        self.choice_groups = {}
        for key, (title, opts) in CHOICES.items():
            sub = style_menu.addMenu(title)
            group = QActionGroup(sub)
            group.setExclusive(True)
            for value, label in opts:
                a = sub.addAction(label)
                a.setCheckable(True)
                a.setChecked(self.settings[key] == value)
                group.addAction(a)
                a.triggered.connect(lambda _=False, k=key, v=value: self.set_choice(k, v))
            self.choice_groups[key] = group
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

    def resolve_preset(self, name):
        look = {k: opts[0][0] for k, (_t, opts) in CHOICES.items()}      # unspecified options go back to their defaults
        look.update({k: v for k, v in PRESETS.get(name, {}).items() if k in CHOICES and v in [o[0] for o in CHOICES[k][1]]})
        return look

    def apply_preset(self, name):
        for key, value in self.resolve_preset(name).items():
            self.settings.set(key, value)
        for key, group in self.choice_groups.items():          # keep the radio marks in the menu in sync
            for a, (value, _label) in zip(group.actions(), CHOICES[key][1]):
                a.setChecked(self.settings[key] == value)
        self.canvas.show_toast(f"Theme: {name}", 1.8)
        self.canvas.touch_glow(1.8)
        self.canvas.add_ring(self.canvas.width() * self.canvas.dpr / 2, self.canvas.height() * self.canvas.dpr / 2)
        self._sync_dialog()

    def _sync_dialog(self):
        dlg = getattr(self, "overlay_dialog", None)
        if dlg is not None:
            dlg.sync()

    def show_overlay_settings(self):
        if getattr(self, "overlay_dialog", None) is None:
            self.overlay_dialog = OverlaySettingsDialog(self)
        self.overlay_dialog.sync()
        self.overlay_dialog.show()
        self.overlay_dialog.raise_()
        self.overlay_dialog.activateWindow()

    def set_choice(self, key, value):
        self.settings.set(key, value)
        group = self.choice_groups.get(key)
        if group is not None:                                   # the tray radio marks follow changes made in the settings window
            for a, (v, _label) in zip(group.actions(), CHOICES[key][1]):
                a.setChecked(v == value)
        self.canvas.show_toast("Preview: " + dict(CHOICES[key][1]).get(value, value), 1.5)
        self.canvas.touch_glow(1.5)
        self.canvas.add_ring(self.canvas.width() * self.canvas.dpr / 2, self.canvas.height() * self.canvas.dpr / 2)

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
        elif t == "chat_update":
            chat = getattr(self, "_chat_view", None)
            text = chat_toast_text(ev, bool(chat is not None and chat.isVisible()))
            if text:
                c.show_toast(text, 3.0)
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
