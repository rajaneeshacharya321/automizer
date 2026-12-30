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
from PySide6.QtGui import (QAction, QActionGroup, QBrush, QColor, QCursor, QDesktopServices, QFont, QGuiApplication, QIcon, QLinearGradient,
                           QPainter, QPainterPath, QPalette, QPen, QPixmap)
from PySide6.QtWidgets import (QTabWidget, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog,
                                QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit,
                                QFrame, QPushButton, QScrollArea, QSplitter, QSystemTrayIcon, QTextBrowser, QVBoxLayout, QWidget,
                                QTabWidget, QTabBar, QSlider, QColorDialog, QGroupBox, QGridLayout, QStyle, QStyleOptionButton)

from .. import admin, config
from .owner_lists import TaskQueue, TextDialog
from . import fx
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
            "hud": True,          # status bar: agent name, current action, step count, elapsed time
            "agent_cursor": True,  # named pointer that glides to each target
            "dry_run": True,      # dry_run only matters when the overlay launches the server (--serve)
            "browser": False,     # pass --browser to the server it launches (automation browser tools)
            "allow_all": False}   # tray "Allow everything": kept across restarts until the owner or emergency stop turns it off
MENU_ITEMS = [("enabled", "Overlay on"), ("glow", "Edge glow"), ("ring", "Target ring"),
              ("hud", "Status bar"), ("agent_cursor", "Agent cursor"),
              ("dim", "Dim while I type a prompt"), ("toast", "Action label")]
DESIGN_VERSION = 3          # bump to apply AURORA_LOOK once to saved settings made by an older design
AURORA_LOOK = {"glow_pattern": "bezel", "ring_style": "lock", "hud": True, "agent_cursor": True}
CLICK_TOOLS = {"mouse_click", "mouse_drag", "browser_click"}
# Multi-choice options: key -> (menu title, [(value, label), ...]); first value is the default.
CHOICES = {
    "glow_color": ("Glow colour", [("white", "White"), ("blue", "Ocean blue"), ("purple", "Violet"), ("green", "Mint"),
                                   ("amber", "Amber"), ("pink", "Sakura pink"), ("cyan", "Neon cyan"), ("magenta", "Magenta"),
                                   ("gold", "Gold"), ("lime", "Lime"), ("indigo", "Midnight indigo")]),
    "glow_size": ("Glow size", [("normal", "Normal"), ("thin", "Thin"), ("wide", "Wide"), ("huge", "Huge")]),
    "glow_pattern": ("Edge design", [("bezel", "Control frame (solid, status tab built in)"), ("aurora", "Aurora (soft bloom + travelling light)"), ("frame", "Full frame"), ("corners", "Corner brackets"), ("rails", "Side rails"), ("dashed", "Dashed perimeter"), ("flow", "Animated dotted circuit"), ("comet", "Comet perimeter")]),
    "glow_style": ("Glow animation", [("breathing", "Breathing"), ("steady", "Steady"), ("pulse", "Fast pulse"), ("scan", "Scanning light")]),
    "dim_level": ("Dim strength", [("normal", "Normal"), ("light", "Light"), ("dark", "Dark")]),
    "toast_pos": ("Label position", [("bottom", "Bottom"), ("top", "Top"), ("center", "Centre")]),
    "hud_pos": ("Status bar position", [("top", "Top"), ("bottom", "Bottom")]),
    "toast_size": ("Label size", [("normal", "Normal"), ("small", "Small"), ("large", "Large")]),
    "toast_style": ("Label style", [("dark", "Dark glass"), ("light", "Light"), ("accent", "Glow colour"), ("hud", "HUD outline")]),
    "toast_shape": ("Label shape", [("pill", "Pill"), ("rounded", "Rounded"), ("square", "Sharp corners")]),
    "ring_style": ("Click effect", [("lock", "Target lock-on (brackets + coordinates)"), ("classic", "Classic ripple"), ("pulse", "Expanding pulse"), ("dot", "Solid dot"), ("cross", "Crosshair"),
                                    ("square", "Square lock-on"), ("diamond", "Diamond"), ("orbit", "Orbiting markers"), ("brackets", "Four brackets"),
                                    ("burst", "Particle burst"), ("shockwave", "Double shockwave"), ("radar", "Radar ping")]),
    "ring_size": ("Ring size", [("normal", "Normal"), ("small", "Small"), ("large", "Large")]),
    "ring_color": ("Click effect colour", [("match", "Match edge glow"), ("white", "White"), ("blue", "Ocean blue"), ("purple", "Violet"),
                                           ("green", "Mint"), ("amber", "Amber"), ("pink", "Sakura pink"), ("cyan", "Neon cyan"),
                                           ("magenta", "Magenta"), ("gold", "Gold"), ("lime", "Lime"), ("indigo", "Midnight indigo")]),
    "toast_font": ("Notification typography", [("modern", "Modern sans"), ("mono", "Monospace"), ("serif", "Editorial serif"), ("condensed", "Condensed")]),
    "toast_motion": ("Notification entrance", [("fade", "Soft fade"), ("slide", "Slide in"), ("zoom", "Pop / zoom"), ("snap", "Quick snap")]),
    "trail_style": ("Cursor trail", [("off", "Off"), ("comet", "Comet tail"), ("sparkle", "Sparkles"), ("ribbon", "Light ribbon")]),
}
GLOW_COLORS = {"white": (255, 255, 255), "blue": (80, 160, 255), "purple": (170, 110, 255),
               "green": (90, 230, 170), "amber": (255, 190, 70), "pink": (255, 130, 190),
               "cyan": (0, 235, 255), "magenta": (255, 60, 200), "gold": (255, 215, 90),
               "lime": (150, 255, 60), "indigo": (110, 120, 255)}   # red stays reserved for the emergency stop
CUSTOM_DEFAULTS = {"custom_color": "", "glow_intensity": 80, "toast_opacity": 88, "animation_speed": 100}
GLOW_SIZES = {"thin": 28, "normal": GLOW_THICKNESS, "wide": 80, "huge": 120}
DIM_ALPHA = {"light": 90, "normal": 150, "dark": 210}
RING_SCALE = {"small": 0.7, "normal": 1.0, "large": 1.4}
TOAST_FONT = {"small": 9, "normal": 11, "large": 14}
# One-click looks: each sets several CHOICES at once (values must exist in CHOICES).
PRESETS = {
    "Control Frame": dict(glow_color="cyan", glow_size="normal", glow_pattern="bezel", toast_style="hud", toast_shape="square", toast_motion="snap", ring_style="lock", trail_style="comet"),
    "Aurora": dict(glow_color="cyan", glow_size="wide", glow_style="breathing", glow_pattern="aurora", toast_style="dark", toast_shape="pill", toast_motion="fade", ring_style="shockwave", trail_style="comet"),
    "Arc Reactor": dict(glow_color="cyan", glow_size="wide", glow_style="pulse", glow_pattern="comet", toast_style="hud", toast_shape="square", toast_motion="snap", ring_style="shockwave", trail_style="comet"),
    "Ghost Glass": dict(glow_color="blue", glow_size="thin", glow_style="breathing", glow_pattern="corners", toast_style="light", toast_shape="rounded", toast_motion="fade", ring_style="orbit", trail_style="off"),
    "Synthwave": dict(glow_color="magenta", glow_size="wide", glow_style="pulse", glow_pattern="rails", toast_style="accent", toast_shape="pill", toast_motion="zoom", ring_style="burst", trail_style="ribbon"),
    "Tactical Radar": dict(glow_color="green", glow_size="thin", glow_style="scan", glow_pattern="flow", toast_style="hud", toast_shape="square", toast_motion="slide", ring_style="radar", trail_style="comet"),
    "Stardust": dict(glow_color="purple", glow_size="normal", glow_style="breathing", glow_pattern="corners", toast_style="dark", toast_shape="rounded", toast_motion="fade", ring_style="burst", trail_style="sparkle"),
    "Paper Focus": dict(glow_color="amber", glow_size="thin", glow_style="steady", glow_pattern="rails", toast_style="light", toast_shape="square", toast_motion="snap", ring_style="classic", trail_style="off", dim_level="light"),
}
PRESET_DESCRIPTIONS = {
    "Control Frame": "Solid frame with built-in status tab · action ticks · target lock-on",
    "Aurora": "Soft edge bloom · travelling light · status bar + named cursor",
    "Arc Reactor": "Charged perimeter · twin comets · shockwave clicks",
    "Ghost Glass": "Quiet glass frame · orbit markers · soft labels",
    "Synthwave": "Neon side rails · ribbon trail · particle bursts",
    "Tactical Radar": "Scanning circuit · radar sweep · tracking trail",
    "Stardust": "Breathing corners · sparkles · particle bursts",
    "Paper Focus": "Minimal rails · restrained labels · subtle ripple",
}

from .theme import BLUE, BLUE_DARK, BORDER, HOVER, INK, LINE, MUTED, PAGE, PICKED, SHARED_QSS, WHITE

# Colours come from theme.py. SHARED_QSS is added last, so it wins for the controls it names.
CHAT_QSS = f"""
QDialog {{ background: {WHITE}; color: {INK}; font-family: "Segoe UI"; font-size: 13px; }}
QLabel {{ color: {MUTED}; font-size: 12px; }}
QLabel#count {{ color: {INK}; font-size: 15px; font-weight: 700; }}
QWidget#side {{ background: {WHITE}; border-left: 1px solid {LINE}; }}
QWidget#chatHead, QWidget#composer {{ background: {WHITE}; }}
QListWidget {{ background: {WHITE}; border: none; color: {INK}; outline: 0; }}
QListWidget::item {{ padding: 7px; border-bottom: 1px solid {LINE}; }}
QListWidget#agents::item {{ padding: 0; border: none; }}
QListWidget#picker {{ border: 1px solid {BORDER}; border-radius: 8px; padding: 4px; }}
QTextBrowser {{ border: none; border-top: 1px solid {LINE}; border-bottom: 1px solid {LINE}; color: {INK}; font-size: 14px; padding: 16px 24px; }}
QPlainTextEdit {{ font-size: 13px; }}
QComboBox {{ background: {WHITE}; border: 1px solid {BORDER}; border-radius: 8px; color: {INK}; padding: 6px 10px; }}
QComboBox:hover, QComboBox:focus {{ border: 1px solid {BLUE}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox#channelTitle {{ background: transparent; border: 1px solid transparent; font-size: 22px; font-weight: 700; padding: 4px; }}
QComboBox#channelTitle:hover, QComboBox#channelTitle:focus {{ border: 1px solid {BORDER}; }}
QComboBox QAbstractItemView {{ background: {WHITE}; color: {INK}; font-size: 14px; selection-background-color: {PICKED}; selection-color: {INK}; }}
QLineEdit {{ font-size: 14px; }}
QPushButton::menu-indicator {{ image: none; width: 0; }}
QPushButton#primary:disabled {{ background:{PAGE}; border-color:{BORDER}; color:{MUTED}; }}
QInputDialog QPushButton:default, QMessageBox QPushButton:default {{ background: {BLUE}; border-color: {BLUE}; color: {WHITE}; }}
QInputDialog QPushButton:default:hover, QMessageBox QPushButton:default:hover {{ background: {BLUE_DARK}; }}
QTabWidget::pane {{ border: none; }}
QTabBar {{ qproperty-drawBase: 0; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 9px 16px; border: none; border-bottom: 2px solid transparent; font-weight: 600; }}
QTabBar::tab:selected {{ color: {INK}; border-bottom: 2px solid {BLUE}; }}
QTabBar::tab:hover:!selected {{ background: {HOVER}; color: {BLUE}; }}
QTabBar#providerTabs::tab {{ padding: 9px 10px; min-width: 64px; }}
QCheckBox {{ color: {INK}; }}
QSplitter::handle {{ background: {LINE}; width: 1px; }}
""" + SHARED_QSS

class Settings:
    def __init__(self, path):
        self.path = path
        self.values = dict(DEFAULTS)
        self.values.update({k: opts[0][0] for k, (_t, opts) in CHOICES.items()})
        self.values.update(CUSTOM_DEFAULTS)
        self.values["design_version"] = DESIGN_VERSION
        migrate = False
        try:
            saved = json.loads(path.read_text("utf-8"))
            self.values.update({k: bool(v) for k, v in saved.items() if k in DEFAULTS})
            for k, (_t, opts) in CHOICES.items():
                if saved.get(k) in [o[0] for o in opts]:
                    self.values[k] = saved[k]
            for k, default in CUSTOM_DEFAULTS.items():
                value = saved.get(k, default)
                if k == "custom_color" and isinstance(value, str) and (not value or re.fullmatch(r"#[0-9a-fA-F]{6}", value)):
                    self.values[k] = value
                elif k != "custom_color" and isinstance(value, int):
                    self.values[k] = max(10, min(200 if k == "animation_speed" else 100, value))
            if isinstance(saved, dict) and saved.get("design_version") != DESIGN_VERSION:
                self.values.update(AURORA_LOOK)         # settings from an older design get the new look once; colours stay
                migrate = True
        except (OSError, ValueError, AttributeError):
            pass
        if migrate:
            self._save()

    def _save(self):
        try:
            self.path.write_text(json.dumps(self.values, indent=2), "utf-8")
        except OSError:
            pass

    def __getitem__(self, k):
        return self.values[k]

    def set(self, k, v):
        if k in CUSTOM_DEFAULTS and k != "custom_color":
            v = max(10, min(200 if k == "animation_speed" else 100, int(v)))
        self.values[k] = v if k in CHOICES or k in CUSTOM_DEFAULTS else bool(v)
        self._save()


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
        self.setGeometry(scr.geometry().adjusted(0, 0, 0, -1))   # 1 px short: a full-screen topmost window hides the taskbar
        self.mode = "idle"                      # idle | panic
        self.glow_t0 = self.glow_until = 0.0
        self.rings: list[tuple[float, float, float]] = []
        self.trail: list[tuple[float, float, float]] = []
        self.hole: QRectF | None = None
        self.hole_until = 0.0
        self.toast = ("", 0.0)
        self.toast_started = 0.0
        self.reset_hint = "Ctrl+Alt+Shift+Insert"      # App sets the real one from hotkeys.reset
        self.hud = {"name": "Claude", "action": "", "tool": "", "steps": 0, "t0": 0.0, "state": "run", "recent": []}
        self.hud_until = 0.0                    # status bar stays up until this time (pushed out while an action runs)
        self.hud_t_in = 0.0
        self.cur: list[float] | None = None     # gliding agent cursor: where it is drawn now ...
        self.cur_to: tuple[float, float] | None = None     # ... and where it is heading (logical px)
        self.cur_until = 0.0
        self.cur_t_in = 0.0
        self.cur_press = -10.0
        self._last_tick = time.monotonic()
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

    def add_trail_point(self, px, py):
        if not (self.s["enabled"] and self.s["trail_style"] != "off"):
            return
        self.trail.append((px / self.dpr, py / self.dpr, time.monotonic()))
        self.trail = self.trail[-28:]
        self._wake()

    def show_toast(self, text, secs=2.0):
        if not (self.s["enabled"] and self.s["toast"]):
            return
        self.toast = (text, time.monotonic() + secs)
        self.toast_started = time.monotonic()
        self._wake()

    def note_action(self, label, tool="", state="run", hold=120.0):
        """Status bar: show what the agent is doing now. The bar stays up while the action runs (up to `hold`
        seconds; end_action() shortens it). Returns False when the bar is off, so the caller can fall back to a toast."""
        if not (self.s["enabled"] and self.s["hud"]):
            return False
        now = time.monotonic()
        h = self.hud
        if now > self.hud_until:                    # a new burst of work: fresh step count, timer and history
            h.update(steps=0, t0=now, recent=[], action="")
            self.hud_t_in = now
        elif h["action"] and label != h["action"]:
            h["recent"] = ([(h["action"], now)] + list(h["recent"]))[:4]
        h.update(action=str(label), tool=tool, state=state)
        if state == "run":
            h["steps"] += 1
        self.hud_until = now + hold
        self._wake()
        return True

    def end_action(self, linger=2.5):
        now = time.monotonic()
        if self.mode != "panic":
            self.hud_until = min(self.hud_until, now + linger)

    def glide_cursor(self, px, py, click=False):
        """Send the agent cursor to a target (physical desktop pixels). It starts from the real pointer, so the
        eye can follow the jump the real pointer makes instantly."""
        if not (self.s["enabled"] and self.s["agent_cursor"]):
            return
        x, y = px / self.dpr, py / self.dpr
        now = time.monotonic()
        if self.cur is None or now > self.cur_until + 0.6:
            try:
                here = self.mapFromGlobal(QCursor.pos())
                self.cur = [float(here.x()), float(here.y())]
            except Exception:
                self.cur = [x, y]
            self.cur_t_in = now
        self.cur_to = (x, y)
        self.cur_until = now + 3.0
        if click:
            self.cur_press = now + 0.12                 # the squash lands as the glide arrives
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
        self.setGeometry(scr.geometry().adjusted(0, 0, 0, -1))   # see __init__
        if was_visible:
            self.show()

    def clear_hole(self):
        self.hole = None

    def set_mode(self, mode):
        self.mode = mode
        if mode == "panic":
            now = time.monotonic()
            self.glow_t0 = now
            self.glow_until = 0.0
            if self.hud_until < now:
                self.hud.update(steps=0, t0=now, recent=[])
                self.hud_t_in = now
            self.hud.update(action="Emergency stop", state="panic")
            self.hud_until = now + 1e9                  # stays until reset
            self.show_toast(f"Emergency stop. {self.reset_hint} to reset", 6.0)
            self._wake()
        else:
            self.glow_until = 0.0
            self.hud_until = 0.0
            self.hud["state"] = "run"

    def clear_all(self):
        self.rings, self.trail, self.hole, self.toast, self.glow_until = [], [], None, ("", 0.0), 0.0
        self.hud_until, self.cur, self.cur_to = 0.0, None, None
        self.mode = "idle"

    # -- internals --
    def _glow_on(self, now):
        return self.s["enabled"] and self.s["glow"] and (self.mode == "panic" or now < self.glow_until)

    def _hud_on(self, now):
        return self.s["enabled"] and self.s["hud"] and now < self.hud_until and bool(self.hud["action"])

    def _cursor_on(self, now):
        return (self.s["enabled"] and self.s["agent_cursor"] and self.cur is not None and self.cur_to is not None
                and now < self.cur_until)

    def _accent(self):
        c = QColor(self.s["custom_color"])
        return c if c.isValid() else QColor(*GLOW_COLORS.get(self.s["glow_color"], (120, 170, 255)))

    def _active(self, now):
        if not self.s["enabled"]:
            return False
        return (self._glow_on(now) or (self.s["dim"] and self.hole is not None) or self._hud_on(now) or self._cursor_on(now)
                or (self.s["ring"] and bool(self.rings)) or bool(self.trail) or (self.s["toast"] and now < self.toast[1]))

    def _wake(self):
        if not self.isVisible():
            self.show()
        if not self.timer.isActive():
            self._last_tick = time.monotonic()
            self.timer.start()

    def _tick(self):
        now = time.monotonic()
        dt, self._last_tick = min(0.1, now - self._last_tick), now
        self.rings = [r for r in self.rings if now - r[2] < RING_LIFE]
        self.trail = [r for r in self.trail if now - r[2] < 0.65]
        if self.cur is not None and self.cur_to is not None:      # ease the agent cursor toward its target
            k = 1.0 - math.exp(-dt * 11.0)
            self.cur[0] += (self.cur_to[0] - self.cur[0]) * k
            self.cur[1] += (self.cur_to[1] - self.cur[1]) * k
            if now > self.cur_until:
                self.cur = self.cur_to = None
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

        if self.trail and self.s["trail_style"] != "off":
            tc = QColor(self.s["custom_color"])
            if not tc.isValid():
                tc = QColor(*GLOW_COLORS.get(self.s["glow_color"], (0, 235, 255)))
            for i in range(1, len(self.trail)):
                x1, y1, _ = self.trail[i - 1]
                x2, y2, stamp = self.trail[i]
                alpha = max(0, int(220 * (1 - (now - stamp) / 0.65) * i / len(self.trail)))
                if self.s["trail_style"] == "sparkle":
                    p.setPen(QPen(QColor(tc.red(), tc.green(), tc.blue(), alpha), 2.2))
                    p.drawLine(QPointF(x2 - 4, y2 - 4), QPointF(x2 + 4, y2 + 4))
                    p.drawLine(QPointF(x2 + 4, y2 - 4), QPointF(x2 - 4, y2 + 4))
                else:
                    width = 2.0 if self.s["trail_style"] == "comet" else 5.0
                    p.setPen(QPen(QColor(tc.red(), tc.green(), tc.blue(), alpha), width, Qt.SolidLine, Qt.RoundCap))
                    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

        if self._glow_on(now):
            fade_in = min(1.0, (now - self.glow_t0) / 0.3)
            fade_out = 1.0 if self.mode == "panic" else min(1.0, (self.glow_until - now) / 0.6)
            style = self.s["glow_style"]
            speed = self.s["animation_speed"] / 100.0
            wave = 1.0 if style == "steady" else (0.7 + 0.3 * math.sin(now * 9.0 * speed)) if style == "pulse" else (0.82 + 0.18 * math.sin(now * 3.0 * speed))
            if style == "scan":
                wave = 0.58 + 0.42 * (0.5 + 0.5 * math.sin(now * 2.2 * speed))
            alpha = int(210 * fade_in * fade_out * wave * self.s["glow_intensity"] / 100)
            custom = QColor(self.s["custom_color"])
            col = QColor(255, 70, 70) if self.mode == "panic" else (custom if custom.isValid() else QColor(*GLOW_COLORS.get(self.s["glow_color"], (255, 255, 255))))
            t = GLOW_SIZES.get(self.s["glow_size"], GLOW_THICKNESS)

            def band(rect, a, b):
                g = QLinearGradient(a, b)
                c1, c0 = QColor(col), QColor(col)
                c1.setAlpha(max(0, alpha))
                c0.setAlpha(0)
                g.setColorAt(0, c1)
                g.setColorAt(1, c0)
                p.fillRect(rect, QBrush(g))

            pattern = self.s["glow_pattern"]
            if pattern == "aurora":
                fx.paint_aurora(p, w, h, now, col, alpha / 210.0, t, speed)
            elif pattern == "bezel":
                pass                                    # drawn below: it also stays up while an action runs
            elif pattern == "rails":
                band(QRectF(0, 0, t, h), QPointF(0, 0), QPointF(t, 0))
                band(QRectF(w - t, 0, t, h), QPointF(w, 0), QPointF(w - t, 0))
            elif pattern == "corners":
                length = max(90, min(w, h) * 0.16)
                for x, y, sx, sy in ((0, 0, 1, 1), (w, 0, -1, 1), (0, h, 1, -1), (w, h, -1, -1)):
                    band(QRectF(x if sx > 0 else x-t, y if sy > 0 else y-t, length, t), QPointF(x, y), QPointF(x, y+sy*t))
                    band(QRectF(x if sx > 0 else x-t, y if sy > 0 else y-t, t, length), QPointF(x, y), QPointF(x+sx*t, y))
            elif pattern == "dashed":
                p.save()
                pen = QPen(QColor(col.red(), col.green(), col.blue(), alpha), max(2, t * 0.12), Qt.DashLine, Qt.RoundCap)
                pen.setDashPattern([2.5, 1.7])
                p.setPen(pen)
                p.drawRect(QRectF(t/2, t/2, w-t, h-t))
                p.restore()
            elif pattern in ("flow", "comet"):
                p.save()
                p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), int(alpha * 0.25)), max(2, t * 0.10)))
                p.drawRoundedRect(QRectF(t/2, t/2, w-t, h-t), 16, 16)
                perimeter = max(1.0, 2 * ((w - t) + (h - t)))
                count = 24 if pattern == "flow" else 2
                for index in range(count):
                    q = (now * (260 if pattern == "comet" else 110) * speed + index * perimeter / count) % perimeter
                    seg = 38 if pattern == "comet" else 5
                    if q < w-t:
                        a1, a2 = QPointF(t+q, t/2), QPointF(min(w-t, t+q+seg), t/2)
                    elif q < w-t+h-t:
                        v = q-(w-t); a1, a2 = QPointF(w-t/2, t+v), QPointF(w-t/2, min(h-t, t+v+seg))
                    elif q < 2*(w-t)+h-t:
                        v = q-(w-t+h-t); a1, a2 = QPointF(w-t-v, h-t/2), QPointF(max(t, w-t-v-seg), h-t/2)
                    else:
                        v = q-(2*(w-t)+h-t); a1, a2 = QPointF(t/2, h-t-v), QPointF(t/2, max(t, h-t-v-seg))
                    p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), alpha), max(2, t * (0.16 if pattern == "comet" else 0.09)), Qt.SolidLine, Qt.RoundCap))
                    p.drawLine(a1, a2)
                p.restore()
            else:
                band(QRectF(0, 0, w, t), QPointF(0, 0), QPointF(0, t))
                band(QRectF(0, h - t, w, t), QPointF(0, h), QPointF(0, h - t))
                band(QRectF(0, 0, t, h), QPointF(0, 0), QPointF(t, 0))
                band(QRectF(w - t, 0, t, h), QPointF(w, 0), QPointF(w - t, 0))

        bezel_rect = None
        if (self.s["glow_pattern"] == "bezel" and self.s["enabled"] and self.s["glow"]
                and (self._glow_on(now) or self._hud_on(now))):
            on_glow = self._glow_on(now)
            t0 = self.glow_t0 if on_glow else self.hud_t_in
            until = max(self.glow_until if self.mode != "panic" else now + 9, self.hud_until)
            lvl = (min(1.0, (now - t0) / 0.3) * min(1.0, max(0.0, (until - now) / 0.5))
                   * (0.55 + 0.45 * self.s["glow_intensity"] / 100.0))
            bezel_rect = fx.paint_bezel(p, w, h, now, self._accent(), lvl, GLOW_SIZES.get(self.s["glow_size"], GLOW_THICKNESS) * 0.18,
                                        self.s["animation_speed"] / 100.0, self.hud, self.s["hud_pos"], self.s["hud"])

        if self.s["ring"]:
            for x, y, t0 in self.rings:
                age = now - t0
                k = min(1.0, age / 0.25)
                sc = RING_SCALE.get(self.s["ring_size"], 1.0)
                r = (46 - 30 * (1 - (1 - k) ** 2)) * sc        # ring contracts onto the target
                a = 255 if age < 0.35 else int(255 * max(0.0, 1 - (age - 0.35) / (RING_LIFE - 0.35)))
                p.setBrush(Qt.NoBrush)
                style = self.s["ring_style"]
                if self.s["ring_color"] == "match":
                    gc = QColor(self.s["custom_color"])
                    if not gc.isValid():
                        gc = QColor(*GLOW_COLORS.get(self.s["glow_color"], (120, 170, 255)))
                else:
                    gc = QColor(*GLOW_COLORS.get(self.s["ring_color"], (120, 170, 255)))
                if style == "lock":
                    ease = 1 - (1 - min(1.0, age / 0.30)) ** 3
                    rr = (58 - 38 * ease) * sc                        # four brackets snap onto the target
                    arm = 13 * sc
                    ca = int(a * 0.98)
                    for pen in (QPen(QColor(0, 0, 0, int(ca * 0.45)), 7, Qt.SolidLine, Qt.SquareCap),
                                QPen(QColor(gc.red(), gc.green(), gc.blue(), ca), 3.2, Qt.SolidLine, Qt.SquareCap)):
                        p.setPen(pen)                                 # dark underlay first, so it reads on light windows
                        for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                            bx, by = x + sx * rr, y + sy * rr
                            p.drawLine(QPointF(bx, by), QPointF(bx - sx * arm, by))
                            p.drawLine(QPointF(bx, by), QPointF(bx, by - sy * arm))
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(gc.red(), gc.green(), gc.blue(), ca))
                    p.drawEllipse(QPointF(x, y), 3.4, 3.4)
                    if age > 0.12:                                    # coordinate tag, like a targeting readout
                        tag_font = QFont("Consolas", 8)
                        tag_font.setBold(True)
                        p.setFont(tag_font)
                        label = f"{int(x * self.dpr)}, {int(y * self.dpr)}"
                        tw = p.fontMetrics().horizontalAdvance(label) + 12
                        tag = QRectF(x + rr + 6, y - rr - 20, tw, 17)
                        p.setBrush(QColor(gc.red(), gc.green(), gc.blue(), int(ca * 0.95)))
                        p.drawRoundedRect(tag, 2, 2)
                        p.setPen(QColor(14, 16, 24, ca) if (gc.red() * 299 + gc.green() * 587 + gc.blue() * 114) / 1000 > 150 else QColor(255, 255, 255, ca))
                        p.drawText(tag, Qt.AlignCenter, label)
                    continue
                if style == "burst":
                    p.setPen(QPen(QColor(gc.red(), gc.green(), gc.blue(), int(a * 0.9)), 2.2, Qt.SolidLine, Qt.RoundCap))
                    spread = 14 + 42 * min(1.0, age / 0.55)
                    for j in range(12):
                        angle = j * math.tau / 12 + 0.12
                        inner = spread * 0.52
                        outer = spread + (8 if j % 2 == 0 else 0)
                        p.drawLine(QPointF(x + math.cos(angle)*inner, y + math.sin(angle)*inner),
                                   QPointF(x + math.cos(angle)*outer, y + math.sin(angle)*outer))
                        p.setBrush(QColor(gc.red(), gc.green(), gc.blue(), int(a * 0.8)))
                        p.setPen(Qt.NoPen)
                        p.drawEllipse(QPointF(x + math.cos(angle)*outer, y + math.sin(angle)*outer), 2.5, 2.5)
                    continue
                if style == "shockwave":
                    p.setBrush(Qt.NoBrush)
                    for offset, opacity in ((0, 0.95), (22, 0.55)):
                        rr = (12 + age * 135 + offset) * sc
                        p.setPen(QPen(QColor(gc.red(), gc.green(), gc.blue(), int(a * opacity)), 2.5))
                        p.drawEllipse(QPointF(x, y), rr, rr)
                    continue
                if style == "radar":
                    p.setBrush(Qt.NoBrush)
                    rr = (22 + 18 * k) * sc
                    p.setPen(QPen(QColor(gc.red(), gc.green(), gc.blue(), int(a * 0.85)), 2))
                    p.drawEllipse(QPointF(x, y), rr, rr)
                    p.setPen(QPen(QColor(gc.red(), gc.green(), gc.blue(), int(a * 0.9)), 2.5))
                    p.drawLine(QPointF(x, y), QPointF(x + math.cos(now * 8) * rr, y + math.sin(now * 8) * rr))
                    for mark in range(4):
                        ang = mark * math.pi / 2
                        p.drawLine(QPointF(x + math.cos(ang)*(rr-4), y + math.sin(ang)*(rr-4)), QPointF(x + math.cos(ang)*(rr+4), y + math.sin(ang)*(rr+4)))
                    continue
                if style == "dot":
                    p.setPen(Qt.NoPen)
                    gc.setAlpha(a)
                    p.setBrush(gc)
                    d = (9 + 5 * (1 - k)) * sc
                    p.drawEllipse(QPointF(x, y), d, d)
                    continue
                p.setPen(QPen(QColor(0, 0, 0, int(a * 0.40)), 10))           # dark halo: keeps the ring visible on white windows
                p.drawEllipse(QPointF(x, y), r + 4, r + 4)
                p.setPen(QPen(QColor(120, 170, 255, int(a * 0.85)) if style == "classic" else QColor(gc.red(), gc.green(), gc.blue(), int(a * 0.85)), 6))
                p.drawEllipse(QPointF(x, y), r + 4, r + 4)
                if style == "cross":
                    arm = r + 16 * sc
                    arms = ((QPointF(x - arm, y), QPointF(x - r * 0.35, y)), (QPointF(x + r * 0.35, y), QPointF(x + arm, y)),
                            (QPointF(x, y - arm), QPointF(x, y - r * 0.35)), (QPointF(x, y + r * 0.35), QPointF(x, y + arm)))
                    for pen in (QPen(QColor(0, 0, 0, int(a * 0.40)), 6), QPen(QColor(gc.red(), gc.green(), gc.blue(), int(a * 0.95)), 3)):
                        p.setPen(pen)                                           # dark halo first, then the colour on top
                        for start, end in arms:
                            p.drawLine(start, end)
                elif style == "square":
                    p.setPen(QPen(QColor(gc.red(), gc.green(), gc.blue(), int(a * 0.95)), 3))
                    p.drawRect(QRectF(x-r, y-r, 2*r, 2*r))
                elif style == "diamond":
                    diamond = QPainterPath()
                    diamond.moveTo(x, y-r-7)
                    diamond.lineTo(x+r+7, y)
                    diamond.lineTo(x, y+r+7)
                    diamond.lineTo(x-r-7, y)
                    diamond.closeSubpath()
                    p.setPen(QPen(QColor(gc.red(), gc.green(), gc.blue(), int(a * 0.95)), 2.5))
                    p.drawPath(diamond)
                elif style == "orbit":
                    p.setPen(QPen(QColor(gc.red(), gc.green(), gc.blue(), int(a * 0.95)), 2.5))
                    orbit_r = r + 12 * sc
                    for angle in (now * 2.8, now * 2.8 + 2.094, now * 2.8 + 4.188):
                        ox, oy = x + math.cos(angle) * orbit_r, y + math.sin(angle) * orbit_r
                        p.setBrush(QColor(gc.red(), gc.green(), gc.blue(), a))
                        p.drawEllipse(QPointF(ox, oy), 3.5 * sc, 3.5 * sc)
                    p.setBrush(Qt.NoBrush)
                elif style == "brackets":
                    p.setPen(QPen(QColor(gc.red(), gc.green(), gc.blue(), int(a * 0.95)), 3, Qt.SolidLine, Qt.RoundCap))
                    arm = 12 * sc
                    for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                        bx, by = x + sx * (r + 5), y + sy * (r + 5)
                        p.drawLine(QPointF(bx, by), QPointF(bx - sx * arm, by))
                        p.drawLine(QPointF(bx, by), QPointF(bx, by - sy * arm))
                if style == "pulse":
                    p.setPen(QPen(QColor(gc.red(), gc.green(), gc.blue(), int(a * 0.35)), 2))
                    pr = (r + 14 + 22 * min(1.0, age / RING_LIFE)) * 1.0
                    p.drawEllipse(QPointF(x, y), pr, pr)
                p.setPen(QPen(QColor(255, 255, 255, a), 3))
                p.setBrush(QColor(255, 255, 255, int(a * 0.15)))
                p.drawEllipse(QPointF(x, y), r, r)

        hud_rect, hud_extra = bezel_rect, 0.0
        if self._hud_on(now) and self.s["glow_pattern"] != "bezel":      # with the control frame the tab IS the status bar
            appear = min(1.0, (now - self.hud_t_in) / 0.35) * min(1.0, max(0.0, (self.hud_until - now) / 0.45))
            hud_rect, hud_extra = fx.paint_hud(p, w, h, now, self.hud, self._accent(), self.s["hud_pos"], appear,
                                               self.s["toast_opacity"] / 100.0)
        if self._cursor_on(now):
            lvl = min(1.0, (now - self.cur_t_in) / 0.18) * min(1.0, max(0.0, (self.cur_until - now) / 0.5))
            press = max(0.0, min(1.0, 1.0 - (now - self.cur_press) / 0.32))
            fx.paint_cursor(p, self.cur[0], self.cur[1], now, self._accent(), self.hud.get("name") or "Claude", press, lvl)

        text, until = self.toast
        if self.s["toast"] and text and now < until:
            family = {"modern": "Segoe UI", "mono": "Consolas", "serif": "Georgia", "condensed": "Bahnschrift SemiCondensed"}.get(self.s["toast_font"], "Segoe UI")
            p.setFont(QFont(family, TOAST_FONT.get(self.s["toast_size"], 11)))
            fm = p.fontMetrics()
            tw, th = fm.horizontalAdvance(text) + 40, fm.height() + 18
            pos = self.s["toast_pos"]
            ty = 60 if pos == "top" else (h - th) / 2 if pos == "center" else h - th - 70
            if hud_rect is not None and pos == self.s["hud_pos"]:        # keep clear of the status bar and its history
                ty += (hud_rect.height() + hud_extra + 18) * (1 if pos == "top" else -1)
            rect = QRectF((w - tw) / 2, ty, tw, th)
            motion = self.s["toast_motion"]
            elapsed = max(0.0, now - self.toast_started)
            remaining = max(0.0, until - now)
            entrance = min(1.0, elapsed / (0.28 if motion == "snap" else 0.42))
            exit_alpha = min(1.0, remaining / 0.22)
            if motion == "slide":
                rect.translate(0, (1.0 - entrance) * 34)
            elif motion == "zoom":
                scale = 0.82 + 0.18 * entrance
                rect = QRectF(rect.center().x() - rect.width()*scale/2, rect.center().y() - rect.height()*scale/2, rect.width()*scale, rect.height()*scale)
            elif motion == "snap":
                rect.translate(0, (1.0 - entrance) * 10)
            tstyle = self.s["toast_style"]
            if self.mode == "panic":
                bg, fg = QColor(150, 20, 20, 235), QColor(255, 255, 255, 250)
            elif tstyle == "light":
                bg, fg = QColor(245, 246, 250, int(235 * self.s["toast_opacity"] / 100)), QColor(20, 22, 30, 245)
            elif tstyle == "accent":
                ac = QColor(self.s["custom_color"])
                if not ac.isValid():
                    ac = QColor(*GLOW_COLORS.get(self.s["glow_color"], (120, 170, 255)))
                bg = QColor(ac.red(), ac.green(), ac.blue(), int(225 * self.s["toast_opacity"] / 100))
                fg = QColor(15, 15, 20, 245) if (ac.red() * 299 + ac.green() * 587 + ac.blue() * 114) / 1000 > 140 else QColor(255, 255, 255, 245)
            elif tstyle == "hud":
                ac = QColor(self.s["custom_color"])
                if not ac.isValid():
                    ac = QColor(*GLOW_COLORS.get(self.s["glow_color"], (120, 170, 255)))
                bg, fg = QColor(10, 16, 25, int(225 * self.s["toast_opacity"] / 100)), QColor(225, 240, 250, 245)
            else:
                bg, fg = QColor(20, 20, 24, int(215 * self.s["toast_opacity"] / 100)), QColor(255, 255, 255, 240)
            if motion == "fade":
                entrance_alpha = min(1.0, elapsed / 0.35)
            else:
                entrance_alpha = entrance
            bg.setAlpha(int(bg.alpha() * entrance_alpha * exit_alpha))
            fg.setAlpha(int(fg.alpha() * entrance_alpha * exit_alpha))
            if tstyle == "hud":
                p.setPen(QPen(QColor(ac.red(), ac.green(), ac.blue(), 230), 1.4))
            else:
                p.setPen(Qt.NoPen)
            p.setBrush(bg)
            shape = self.s["toast_shape"]
            radius = 2 if shape == "square" else 8 if shape == "rounded" else th / 2
            p.drawRoundedRect(rect, radius, radius)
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


def never_open_item_label(profile: dict, checked: bool) -> str:
    """Visible state marker for a profile checkbox (some Windows styles hide QListWidget indicators)."""
    return ("☑ " if checked else "☐ ") + profile_label(profile)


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
    p.setPen(QPen(QColor(255, 255, 255), 2))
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
    """Only a confirmed usage limit needs a status alert. Quiet/offline are not provider states."""
    if a.get("limited"):
        return "limited"
    return None


def is_inactive(a):
    """All accounts stay in one roster; Free is a usable state, not an inactive bucket."""
    return False


def split_roster(agents):
    """One roster, ordered Working, Approval needed, Free, Near limit, Limit reached."""
    from .roster_view import row_for
    rank = {"working": 0, "approval": 1, "free": 2, "near": 3, "limited": 4}
    online = sorted(agents, key=lambda a: (rank[row_for(a)["state"]], str(a.get("username", "")).casefold()))
    return online, []


def flag_message(name, why):
    if why == "limited":
        return f"{name} reached its usage limit; its tasks went back to the queue."
    return ""


def chat_toast_text(ev, chat_visible):
    """Toast text for an agent's new chat message, or None (open chat window, or no sender). No message text, only who."""
    sender = str(ev.get("sender") or "").strip()[:40]
    if ev.get("type") != "chat_update" or not sender or chat_visible:
        return None
    return f"{sender} sent a message"


from PySide6.QtWidgets import QCompleter  # noqa: E402

from .roster_view import ROW_ROLE, STATES, AgentRowDelegate, account_sort_key, provider_for, row_for  # noqa: E402


class ChatAgentDelegate(AgentRowDelegate):
    """The shared agent row plus the 1px line between rows."""

    def paint(self, p, option, index):
        super().paint(p, option, index)
        r = option.rect
        p.fillRect(r.left() + 8, r.bottom(), r.width() - 16, 1, QColor(LINE))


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
        self.setStyleSheet(CHAT_QSS)
        self.resize(900, 460)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.view.setFont(QFont("Consolas", 10))
        btn = QPushButton("Refresh")
        btn.setObjectName("primary")
        btn.clicked.connect(self.reload)
        lay = QVBoxLayout(self)
        lay.addWidget(self.view)
        lay.addWidget(btn, 0, Qt.AlignRight)

    def reload(self):
        rows = admin.read_audit(self.path, 300)
        self.view.setPlainText("\n".join(rows) if rows else "No actions logged yet.")
        self.view.verticalScrollBar().setValue(self.view.verticalScrollBar().maximum())


class PresetPreviewCard(QFrame):
    """Clickable preset tile with a miniature rendered desktop/effect preview."""
    def __init__(self, name, look, callback):
        super().__init__()
        self.name, self.look, self.callback = name, look, callback
        self.setObjectName("presetCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumSize(190, 142)
        self.setToolTip(PRESET_DESCRIPTIONS.get(name, "Apply this complete overlay look"))
        self.setStyleSheet(f"QFrame#presetCard {{ background:{WHITE}; border:1px solid {LINE}; border-radius:10px; }} "
                           f"QFrame#presetCard:hover {{ background:{HOVER}; border:1px solid {BLUE}; }} "
                           f"QFrame#presetCard[picked=\"true\"] {{ background:{PICKED}; border:1px solid {BLUE}; }}")

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.callback(self.name)
        super().mousePressEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(8, 8, -8, -8)
        rgb = GLOW_COLORS.get(self.look.get("glow_color", "cyan"), GLOW_COLORS["cyan"])
        c = QColor(*rgb)
        # Miniature desktop stage
        stage = QRectF(r.left(), r.top(), r.width(), 88)
        p.setPen(Qt.NoPen)                      # the stage stays dark so white and pale glows can be seen
        p.setBrush(QColor(INK))
        p.drawRoundedRect(stage, 8, 8)
        inner = stage.adjusted(5, 5, -5, -5)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(c.red(), c.green(), c.blue(), 170), 2.2))
        pattern = self.look.get("glow_pattern", "frame")
        if pattern == "corners":
            for x, sx in ((inner.left()+3, 1), (inner.right()-3, -1)):
                for y, sy in ((inner.top()+3, 1), (inner.bottom()-3, -1)):
                    p.drawLine(QPointF(x, y), QPointF(x+sx*18, y))
                    p.drawLine(QPointF(x, y), QPointF(x, y+sy*15))
        elif pattern == "rails":
            p.drawLine(QPointF(inner.left()+4, inner.top()+3), QPointF(inner.left()+4, inner.bottom()-3))
            p.drawLine(QPointF(inner.right()-4, inner.top()+3), QPointF(inner.right()-4, inner.bottom()-3))
        elif pattern in ("flow", "comet"):
            for i in range(12 if pattern == "flow" else 3):
                x = inner.left()+10+i*(inner.width()-20)/(11 if pattern == "flow" else 2)
                p.drawPoint(QPointF(x, inner.top()+3))
            if pattern == "comet":
                p.setPen(QPen(c, 4, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(inner.left()+12, inner.top()+3), QPointF(inner.left()+48, inner.top()+3))
        elif pattern == "aurora":
            p.setBrush(Qt.NoBrush)
            for i in range(6):                                   # soft bloom: wide faint strokes down to a bright rim
                k = i / 5
                p.setPen(QPen(QColor(c.red(), c.green(), c.blue(), int(14 + 120 * k * k)), 1.2 + 9 * (1 - k) ** 1.5))
                p.drawRoundedRect(inner.adjusted(1, 1, -1, -1), 5, 5)
        else:
            p.drawRoundedRect(inner.adjusted(2, 2, -2, -2), 4, 4)
        # Distinct click-effect glyph
        cx, cy = inner.center().x(), inner.center().y()+2
        style = self.look.get("ring_style", "classic")
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(c.red(), c.green(), c.blue(), 230), 1.7))
        if style in ("shockwave", "pulse", "classic", "radar"):
            p.drawEllipse(QPointF(cx, cy), 10, 10)
            if style in ("shockwave", "radar"):
                p.drawEllipse(QPointF(cx, cy), 16, 16)
        elif style == "burst":
            for i in range(8):
                a = i * math.tau / 8
                p.drawLine(QPointF(cx+5*math.cos(a), cy+5*math.sin(a)), QPointF(cx+15*math.cos(a), cy+15*math.sin(a)))
        elif style == "orbit":
            p.drawEllipse(QPointF(cx, cy), 12, 7)
            p.drawEllipse(QPointF(cx+12, cy), 2, 2)
        else:
            p.drawLine(QPointF(cx-9, cy), QPointF(cx+9, cy))
            p.drawLine(QPointF(cx, cy-9), QPointF(cx, cy+9))
        # Small notification sample
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c.red(), c.green(), c.blue(), 38))
        toast = QRectF(inner.left()+inner.width()*0.57, inner.bottom()-18, inner.width()*0.34, 10)
        p.drawRoundedRect(toast, 3, 3)
        p.setPen(QColor(INK))
        p.setFont(QFont("Segoe UI", 9, QFont.DemiBold))
        p.drawText(QRectF(r.left()+2, stage.bottom()+6, r.width()-4, 17), Qt.AlignLeft | Qt.AlignVCenter, self.name)
        p.setPen(QColor(MUTED))
        p.setFont(QFont("Segoe UI", 7))
        p.drawText(QRectF(r.left()+2, stage.bottom()+23, r.width()-4, 22), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, PRESET_DESCRIPTIONS.get(self.name, ""))


class TickBox(QCheckBox):
    """A check box whose box is painted in theme colours. The Windows style draws it dark in dark mode,
    and a style sheet on the parent overrides both the palette and a per-widget style."""

    def paintEvent(self, event):
        super().paintEvent(event)
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        box = QRectF(self.style().subElementRect(QStyle.SE_CheckBoxIndicator, opt, self))
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(box, QColor(WHITE))                      # hide the native box
        on = self.isChecked()
        inner = box.adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(BLUE if on or self.hasFocus() else MUTED), 1))
        p.setBrush(QColor(BLUE if on else WHITE))
        p.drawRoundedRect(inner, 4, 4)
        if on:
            w, h = inner.width(), inner.height()
            tick = QPainterPath(QPointF(inner.left() + w * .22, inner.top() + h * .52))
            tick.lineTo(inner.left() + w * .43, inner.top() + h * .72)
            tick.lineTo(inner.left() + w * .78, inner.top() + h * .30)
            p.setPen(QPen(QColor(WHITE), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(tick)


class OverlaySettingsDialog(QDialog):
    """Visual overlay studio; settings apply immediately and the preview mirrors the current choices."""
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setWindowTitle("Automizer — Overlay settings")
        self.setObjectName("overlayStudio")
        pal = self.palette()                          # ticks and sliders in our blue, not the Windows accent
        for role in (QPalette.Accent, QPalette.Highlight):
            pal.setColor(role, QColor(BLUE))
        self.setPalette(pal)
        self.setStyleSheet(CHAT_QSS + """
        QDialog#overlayStudio QScrollArea, QDialog#overlayStudio QScrollArea > QWidget > QWidget { background: transparent; }
        QDialog#overlayStudio QTabBar::tab { padding: 9px 10px; }
        QDialog#overlayStudio QComboBox { min-height: 22px; }
        QDialog#overlayStudio QCheckBox { padding: 5px 2px; }
        """ + f"""
        QSlider::groove:horizontal {{ height:4px; border-radius:2px; background:{LINE}; }}
        QSlider::sub-page:horizontal {{ border-radius:2px; background:{BLUE}; }}
        QSlider::handle:horizontal {{ width:14px; margin:-6px 0; border-radius:8px; border:1px solid {BLUE}; background:{WHITE}; }}
        """)
        self.resize(720, 760)
        self.setMinimumSize(620, 650)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 20)
        root.setSpacing(12)
        heading = QLabel("Overlay studio")
        heading.setObjectName("title")
        subtitle = QLabel("Shape the way Automizer appears on your desktop. Changes preview as you make them.")
        subtitle.setObjectName("muted")
        root.addWidget(heading)
        root.addWidget(subtitle)

        top = QHBoxLayout()
        top.addWidget(QLabel("Theme preset"))
        self.preset = QComboBox()
        self.preset.addItem("Custom")
        self.preset.addItems(list(PRESETS))
        self.preset.activated.connect(lambda i: i > 0 and self.apply(self.preset.itemText(i)))
        self.preset.setMinimumWidth(180)
        top.addWidget(self.preset)
        save_btn = QPushButton("Save my look")
        save_btn.clicked.connect(self.save_theme)
        top.addWidget(save_btn)
        top.addStretch(1)
        test = QPushButton("Preview on desktop")
        test.setObjectName("primary")
        test.clicked.connect(self.app.test_effects)
        top.addWidget(test)
        root.addLayout(top)

        self.preview = OverlayPreview(self.app.settings)
        root.addWidget(self.preview)

        switches = QGridLayout()
        switches.setSpacing(7)
        self.checks = {}
        for i, (key, label) in enumerate(MENU_ITEMS):
            cb = TickBox(label)
            cb.toggled.connect(lambda on, k=key: self.toggled(k, on))
            self.checks[key] = cb
            switches.addWidget(cb, i // 4, i % 4)
        root.addLayout(switches)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)
        self.combos = {}
        self._add_gallery_tab()
        self._add_tab("Edge glow", ["glow_color", "glow_pattern", "glow_size", "glow_style"])
        self._add_tab("Click effects", ["ring_style", "ring_size", "ring_color"])
        self._add_tab("Action label", ["toast_style", "toast_shape", "toast_size", "toast_pos", "toast_font", "toast_motion"])
        self._add_tab("Status bar", ["hud_pos"])
        self._add_tab("Cursor trail", ["trail_style"])
        self._add_tab("Screen dim", ["dim_level"])
        self._add_fine_tab()
        saved_row = QHBoxLayout()
        saved_row.addWidget(QLabel("Your saved looks"))
        self.saved = QComboBox()
        self.saved.setMinimumWidth(190)
        saved_row.addWidget(self.saved)
        load_btn = QPushButton("Load")
        load_btn.clicked.connect(self.load_theme)
        delete_btn = QPushButton("Delete")
        delete_btn.clicked.connect(self.delete_theme)
        saved_row.addWidget(load_btn)
        saved_row.addWidget(delete_btn)
        root.addLayout(saved_row)
        self.refresh_saved()
        self.sync()

    def _add_gallery_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        intro = QLabel("Select a preview to apply the full effect setup.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(2, 4, 8, 4)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        for index, name in enumerate(PRESETS):
            card = PresetPreviewCard(name, PRESETS[name], self.apply)
            grid.addWidget(card, index // 2, index % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        self.tabs.addTab(page, "Theme gallery")

    def _add_fine_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(14)
        self.sliders = {}
        for key, title, tip in (("glow_intensity", "Glow intensity", "Controls the brightness of the edge effect."),
                                ("toast_opacity", "Notification opacity", "Adjusts how transparent notification cards appear."),
                                ("animation_speed", "Animation speed", "Slow down or accelerate pulsing and breathing.")):
            row = QHBoxLayout()
            label = QLabel(title)
            label.setMinimumWidth(155)
            slider = QSlider(Qt.Horizontal)
            slider.setRange(10, 200 if key == "animation_speed" else 100)
            value = QLabel()
            value.setMinimumWidth(48)
            slider.valueChanged.connect(lambda v, k=key, out=value: self.slider_changed(k, v, out))
            row.addWidget(label)
            row.addWidget(slider, 1)
            row.addWidget(value)
            layout.addLayout(row)
            note = QLabel(tip)
            layout.addWidget(note)
            self.sliders[key] = (slider, value)
        color_row = QHBoxLayout()
        self.color_button = QPushButton("Choose custom glow colour…")
        self.color_button.clicked.connect(self.choose_color)
        self.reset_color = QPushButton("Use palette colour")
        self.reset_color.clicked.connect(lambda: self.set_custom_color(""))
        color_row.addWidget(self.color_button)
        color_row.addWidget(self.reset_color)
        layout.addLayout(color_row)
        info = QLabel("Fine tuning applies on top of any preset. Pick a custom colour to use a colour outside the built-in palette.")
        info.setWordWrap(True)
        layout.addWidget(info)
        layout.addStretch(1)
        self.tabs.addTab(page, "Fine tuning")

    def slider_changed(self, key, value, label):
        label.setText(f"{value}%" if key != "animation_speed" else f"{value}%")
        self.app.settings.set(key, value)
        self.preview.update()

    def choose_color(self):
        initial = QColor(self.app.settings["custom_color"] or GLOW_COLORS.get(self.app.settings["glow_color"], (98, 234, 255)))
        color = QColorDialog.getColor(initial, self, "Choose overlay glow colour", QColorDialog.ShowAlphaChannel)
        if color.isValid():
            self.set_custom_color(color.name())

    def set_custom_color(self, value):
        self.app.settings.set("custom_color", value)
        self.color_button.setText(f"Custom glow: {value}" if value else "Choose custom glow colour…")
        self.preview.update()

    def _theme_path(self):
        return self.app.settings.path.with_name("overlay_themes.json")

    def _read_themes(self):
        try:
            data = json.loads(self._theme_path().read_text("utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def refresh_saved(self):
        if not hasattr(self, "saved"):
            return
        current = self.saved.currentText()
        self.saved.clear()
        self.saved.addItems(sorted(self._read_themes()))
        if current:
            self.saved.setCurrentText(current)

    def save_theme(self):
        name, ok = QInputDialog.getText(self, "Save overlay look", "Give this look a name:")
        name = name.strip()
        if not ok or not name:
            return
        data = self._read_themes()
        data[name] = {key: self.app.settings[key] for key in list(CHOICES) + list(CUSTOM_DEFAULTS)}
        try:
            self._theme_path().write_text(json.dumps(data, indent=2), "utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "Could not save look", str(exc))
            return
        self.refresh_saved()
        self.saved.setCurrentText(name)

    def load_theme(self):
        name = self.saved.currentText()
        values = self._read_themes().get(name)
        if not isinstance(values, dict):
            return
        for key in list(CHOICES) + list(CUSTOM_DEFAULTS):
            if key in values:
                self.app.settings.set(key, values[key])
        self.sync()

    def delete_theme(self):
        name = self.saved.currentText()
        if not name:
            return
        data = self._read_themes()
        data.pop(name, None)
        try:
            self._theme_path().write_text(json.dumps(data, indent=2), "utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "Could not delete look", str(exc))
            return
        self.refresh_saved()

    def _add_tab(self, name, keys):
        page = QWidget()
        page.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(14)
        form = QFormLayout()
        form.setHorizontalSpacing(22)
        form.setVerticalSpacing(13)
        for key in keys:
            title, opts = CHOICES[key]
            box = QComboBox()
            for value, label in opts:
                box.addItem(label, value)
            box.activated.connect(lambda _i, k=key, b=box: self.change(k, b.currentData()))
            self.combos[key] = box
            form.addRow(title, box)
        layout.addLayout(form)
        note = QLabel({"Edge glow": "Choose the frame treatment, colour and motion used while Automizer is active.",
                       "Click effects": "Choose the geometry, scale and independent colour of click feedback.",
                       "Action label": "Customize the small status notification shown during an action, including its entrance motion.",
                       "Cursor trail": "Add a short-lived comet, sparkle or ribbon trail to mouse movement. This is independent of click effects.",
                       "Screen dim": "Control how strongly the desktop is dimmed around a focused window."}.get(name, ""))
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)
        self.tabs.addTab(page, name)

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
        for card in self.findChildren(PresetPreviewCard):
            card.setProperty("picked", "true" if card.name == match else "false")
            card.style().unpolish(card); card.style().polish(card)
        for key, (slider, label) in getattr(self, "sliders", {}).items():
            slider.blockSignals(True)
            slider.setValue(self.app.settings[key])
            slider.blockSignals(False)
            label.setText(f"{self.app.settings[key]}%")
        if hasattr(self, "color_button"):
            value = self.app.settings["custom_color"]
            self.color_button.setText(f"Custom glow: {value}" if value else "Choose custom glow colour…")
        self.preview.update()

    def change(self, key, value):
        self.app.set_choice(key, value)
        if key == "glow_color":
            self.app.settings.set("custom_color", "")
        self.sync()

    def apply(self, name):
        self.app.apply_preset(name)
        self.app.settings.set("custom_color", "")
        self.sync()

    def toggled(self, key, on):
        act = self.app.checks.get(key)
        if act is not None:
            act.setChecked(on)          # runs the same handler as the tray menu
        self.preview.update()


class OverlayPreview(QWidget):
    """Compact, non-interactive mock desktop that reflects the selected overlay appearance."""
    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.setMinimumHeight(176)
        self.setMaximumHeight(196)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(LINE), 1))
        p.setBrush(QColor(WHITE))
        p.drawRoundedRect(r, 10, 10)
        inner = r.adjusted(12, 12, -12, -12)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(INK))
        p.drawRoundedRect(inner, 8, 8)
        p.setPen(QColor(BORDER))
        p.setFont(QFont("Segoe UI", 8))
        p.drawText(inner.adjusted(10, 7, -8, -5), Qt.AlignTop | Qt.AlignLeft, "AUTOMIZER  /  LIVE PREVIEW")
        if self.settings["enabled"]:
            custom = QColor(self.settings["custom_color"])
            color = custom if custom.isValid() else QColor(*GLOW_COLORS.get(self.settings["glow_color"], (0, 235, 255)))
            color.setAlpha(int(220 * self.settings["glow_intensity"] / 100))
            thickness = {"thin": 2, "normal": 4, "wide": 6, "huge": 8}.get(self.settings["glow_size"], 4)
            left, top, right, bottom = inner.left() + 5, inner.top() + 5, inner.right() - 5, inner.bottom() - 5
            p.setPen(QPen(color, thickness, Qt.SolidLine, Qt.RoundCap))
            pattern = self.settings["glow_pattern"]
            if self.settings["glow"]:
                if pattern == "aurora":
                    p.setBrush(Qt.NoBrush)
                    for i in range(7):
                        k = i / 6
                        bloom = QColor(color)
                        bloom.setAlpha(int(color.alpha() * (0.06 + 0.7 * k * k)))
                        p.setPen(QPen(bloom, thickness * 3.2 * (1 - k) ** 1.6 + 1.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                        p.drawRoundedRect(QRectF(left, top, right-left, bottom-top), 6, 6)
                elif pattern == "frame":
                    p.drawRoundedRect(QRectF(left, top, right-left, bottom-top), 5, 5)
                elif pattern == "rails":
                    p.drawLine(QPointF(left, top+8), QPointF(left, bottom-8))
                    p.drawLine(QPointF(right, top+8), QPointF(right, bottom-8))
                else:
                    length = min(48, (right-left) * .22)
                    for x1, x2 in ((left, left+length), (right-length, right)):
                        p.drawLine(QPointF(x1, top), QPointF(x2, top))
                        p.drawLine(QPointF(x1, bottom), QPointF(x2, bottom))
                    length_y = min(28, (bottom-top) * .25)
                    for y1, y2 in ((top, top+length_y), (bottom-length_y, bottom)):
                        p.drawLine(QPointF(left, y1), QPointF(left, y2))
                        p.drawLine(QPointF(right, y1), QPointF(right, y2))
            if self.settings["ring"]:
                cx, cy = inner.center().x(), inner.center().y() + 5
                scale = {"small": .72, "normal": 1, "large": 1.3}.get(self.settings["ring_size"], 1)
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(color, 2))
                radius = 15 * scale
                p.drawEllipse(QPointF(cx, cy), radius, radius)
                if self.settings["ring_style"] == "cross":
                    p.drawLine(QPointF(cx-radius-9, cy), QPointF(cx-radius/2, cy))
                    p.drawLine(QPointF(cx+radius/2, cy), QPointF(cx+radius+9, cy))
                    p.drawLine(QPointF(cx, cy-radius-9), QPointF(cx, cy-radius/2))
                    p.drawLine(QPointF(cx, cy+radius/2), QPointF(cx, cy+radius+9))
                elif self.settings["ring_style"] == "pulse":
                    p.drawEllipse(QPointF(cx, cy), radius+9, radius+9)
                elif self.settings["ring_style"] == "dot":
                    p.setBrush(color)
                    p.drawEllipse(QPointF(cx, cy), 4, 4)
            if self.settings["toast"]:
                label = QRectF(inner.center().x()-82, inner.bottom()-39, 164, 24)
                style = self.settings["toast_style"]
                bg = QColor(INK) if style in ("dark", "hud") else QColor(PAGE) if style == "light" else QColor(color)
                fg = QColor(WHITE) if style in ("dark", "hud") or style == "accent" and color.lightness() < 145 else QColor(INK)
                p.setBrush(bg)
                p.setPen(QPen(color, 1) if style == "hud" else QPen(QColor(MUTED), 1) if style == "dark" else Qt.NoPen)
                radius = 3 if self.settings["toast_shape"] == "square" else 7 if self.settings["toast_shape"] == "rounded" else 12
                p.drawRoundedRect(label, radius, radius)
                p.setPen(fg)
                p.setFont(QFont("Segoe UI", 8, QFont.DemiBold))
                p.drawText(label, Qt.AlignCenter, "Clicking target")
        p.end()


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
        self.provider_tabs = QTabBar()
        self.provider_tabs.setObjectName("providerTabs")
        self.provider_tabs.addTab("All")
        self.provider_tabs.addTab("ChatGPT")
        self.provider_tabs.addTab("Claude")
        self.provider_tabs.currentChanged.connect(lambda _i: self._last and self.render(self._last))
        # Compatibility widget retained internally; all accounts now appear in one roster.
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
        self.off_toggle.hide()
        for listing in (self.roster, self.roster_off):
            listing.setObjectName("agents")
            listing.setItemDelegate(ChatAgentDelegate(listing))
            listing.setMouseTracking(True)
        self.tasks = TaskQueue(lambda message: self.app.client.send(message))
        self.task_btn = QPushButton("Add task")
        self.task_btn.clicked.connect(self.add_task)
        self.register_btn = QPushButton("+ Register AI")
        self.register_btn.clicked.connect(self.register_agent)
        self.chrome_btn = QPushButton("Set Chrome profile for selected…")
        self.chrome_btn.clicked.connect(self.pick_chrome_profile)
        self._chrome_for = ""
        self.auto_open = TickBox("Open a new Chrome window when an AI hits its limit")
        self.auto_open.setToolTip("Opens a fresh window in a signed-in Chrome profile that no AI uses yet.\nAutomizer never closes any window: your other work and tabs stay as they are.")
        self.auto_open.setChecked(True)
        self.auto_open.toggled.connect(lambda on: self.app.client.send({"type": "chat_set_auto_open", "on": bool(on)}))
        self._never_profiles = []       # profile folders the owner excluded (from the snapshot key never_open_profiles)
        self._never_pending = False     # True while the profile list requested for the exclusion picker is on its way
        self._give_prompt = ""          # set while "Give to agent" waits for a fresh agent list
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
        self.channel_btn = QPushButton("New channel")
        self.channel_btn.clicked.connect(self.create_channel)
        self.dm_btn = QPushButton("Message agent")
        self.dm_btn.clicked.connect(self.open_dm)
        self.profile_btn = QPushButton("Edit selected profile")
        self.profile_btn.clicked.connect(self.edit_profile)
        left = QWidget(); left.setObjectName("leftpane"); left_lay = QVBoxLayout(left)
        self.header = QLabel("AGENTS")
        self.manage_toggle = QPushButton("Manage")
        self.wake_btn = QPushButton("Wake all agents")
        self.header.setObjectName("count")
        self.channel_filter = QLineEdit(); self.channel_filter.setPlaceholderText("Filter channels\u2026"); self.channel_filter.setClearButtonEnabled(True)
        self.channel_filter.textChanged.connect(lambda _t: self._last and self.render(self._last))
        self.roster.setToolTip("Double-click an agent to message it")
        # One dropdown instead of a stack of buttons: everything that manages accounts lives in this menu.
        self.dm_btn.hide()
        self.manage_toggle.setToolTip("Edit a profile, register an AI, set Chrome profiles, mark limits, delete an account")
        manage_menu = QMenu(self.manage_toggle)

        def _act(text, fn):
            a = manage_menu.addAction(text)
            a.triggered.connect(lambda _checked=False, f=fn: f())
            return a
        _act("Message selected agent", self.open_dm)
        _act("Wake selected agent…", self.wake_selected_agent)
        _act("Continue campaigns...", self.open_continue_campaigns)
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
        self.wake_btn.setToolTip("Copy a prompt, click this: a new Chrome window opens in each registered agent's profile, the prompt is pasted and sent.")
        self.wake_btn.clicked.connect(self.wake_all_agents)
        self.wake_btn.setMinimumHeight(32)
        self._wake_running = False
        self.channel_btn.setText("New channel"); self.task_btn.setText("Add task")
        self.search = QLineEdit(); self.search.setPlaceholderText("Search"); self.search.setClearButtonEnabled(True); self.search.setFixedWidth(220)
        self.search.textChanged.connect(lambda _t: self._last and self.render(self._last))
        self._last = None
        self.channels.setMinimumWidth(260); self.channels.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.channels.setObjectName("channelTitle")
        # White header and composer bars around the grey message page. Send is the only filled button on this view.
        chat = QWidget(); chat_lay = QVBoxLayout(chat); chat_lay.setContentsMargins(0, 0, 0, 0); chat_lay.setSpacing(0)
        head_bar = QWidget(objectName="chatHead"); head_bar.setAttribute(Qt.WA_StyledBackground)
        head = QHBoxLayout(head_bar); head.setContentsMargins(20, 10, 16, 10); head.setSpacing(8)
        self.channel_filter.setFixedWidth(160)
        for w in (self.channels, self.channel_btn): head.addWidget(w)
        head.addStretch(); head.addWidget(self.channel_filter); head.addWidget(self.search)
        chat_lay.addWidget(head_bar); chat_lay.addWidget(self.messages, 1)
        composer = QWidget(objectName="composer"); composer.setAttribute(Qt.WA_StyledBackground)
        compose_row = QHBoxLayout(composer); compose_row.setContentsMargins(20, 12, 16, 12); compose_row.setSpacing(8)
        compose_row.addWidget(self.compose, 1); compose_row.addWidget(self.attach_btn); compose_row.addWidget(self.send_btn)
        chat_lay.addWidget(composer)
        left_lay.setContentsMargins(8, 8, 8, 8)
        self.agent_more = QPushButton("Actions \u25be")
        self.agent_more.setToolTip("Actions for the selected agent")
        self.agent_none = QPushButton("Unselect")
        show_menu = lambda pos: manage_menu.exec(pos)
        self.agent_more.clicked.connect(lambda _=False: show_menu(self.agent_more.mapToGlobal(self.agent_more.rect().bottomLeft())))
        self.agent_none.clicked.connect(lambda _=False: (self.roster.clearSelection(), self.roster_off.clearSelection()))

        def _sync_agent_dots():
            chosen = bool(self.roster.selectedItems() or self.roster_off.selectedItems())
            self.agent_more.setVisible(chosen); self.agent_none.setVisible(chosen); self.manage_toggle.setVisible(not chosen)
        self._sync_agent_dots = _sync_agent_dots
        for listing in (self.roster, self.roster_off):
            listing.itemSelectionChanged.connect(_sync_agent_dots)
            listing.setContextMenuPolicy(Qt.CustomContextMenu)
            listing.customContextMenuRequested.connect(
                lambda point, w=listing: w.itemAt(point) and (w.setCurrentItem(w.itemAt(point)), show_menu(w.viewport().mapToGlobal(point))))
        _sync_agent_dots()
        top = QHBoxLayout(); top.addWidget(self.header, 1); top.addWidget(self.agent_none); top.addWidget(self.agent_more); top.addWidget(self.manage_toggle); left_lay.addLayout(top)
        left_lay.addWidget(self.provider_tabs); left_lay.addWidget(self.roster, 2); left_lay.addWidget(self.off_toggle); left_lay.addWidget(self.roster_off, 1)
        check_btn = QPushButton("Scan chats")
        keep_tabs = manage_menu.addAction("Keep tabs open after a status check")
        keep_tabs.setCheckable(True)
        check_btn.clicked.connect(lambda: self.app.client.send(
            {"type": "chat_send", "channel": self.channel, "message": "/check keep" if keep_tabs.isChecked() else "/check"}))
        self.wake_btn.setText("Wake all")
        actions = QHBoxLayout(); actions.addWidget(self.wake_btn, 1); actions.addWidget(check_btn, 1); left_lay.addLayout(actions)
        work = QWidget(); work_lay = QVBoxLayout(work); work_lay.addWidget(self.tasks, 1); work_lay.addWidget(self.task_btn)
        left.setObjectName("side"); work.setObjectName("side")
        tabs = QTabWidget(); tabs.addTab(left, "Agents"); tabs.addTab(work, "Tasks"); tabs.setMinimumWidth(320)
        split = QSplitter(); split.addWidget(chat); split.addWidget(tabs); split.setStretchFactor(0, 1); split.setSizes([760, 340])
        layout = QVBoxLayout(self); layout.setContentsMargins(0, 0, 0, 0); layout.addWidget(split)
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
        if kind == "chat_snapshot":
            self.render(ev)
            prompt, self._give_prompt = self._give_prompt, ""
            if prompt: QTimer.singleShot(0, lambda: self.wake_all_agents(prompt=prompt, pick_none=True))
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
            if not ev.get("password"):
                QMessageBox.information(
                    self, "AI registered",
                    f"Profile created for {ev.get('username')}.\n\nNo password is needed: the AI logs in with "
                    f"agent_login using the username {ev.get('username')} only.")
            else:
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
        self.channel_filter.hide()
        idx = self.channels.findData(current)
        self.channels.setCurrentIndex(max(0, idx)); self.channels.blockSignals(old)
        # Preserve the selected username across the 3.5-second snapshot refresh. Clearing
        # either list otherwise drops selection and makes owner actions appear unreliable.
        places = [(w, w.verticalScrollBar().value()) for w in (self.roster, self.roster_off)]
        selected = self._selected_agent_item()
        selected_username = selected.data(Qt.UserRole) if selected else None
        roster_signals = self.roster.blockSignals(True)
        inactive_signals = self.roster_off.blockSignals(True)
        self.roster.clear(); self.roster_off.clear()
        agents = data.get("agents", [])
        self._last = data
        online, inactive = split_roster(agents)
        ordered = sorted(online + inactive, key=account_sort_key)
        counts = {"all": len(ordered), "chatgpt": 0, "claude": 0}
        for agent in ordered:
            provider = provider_for(agent)
            if provider in counts:
                counts[provider] += 1
        for i, (key, label) in enumerate((("all", "All"), ("chatgpt", "ChatGPT"), ("claude", "Claude"))):
            self.provider_tabs.setTabText(i, f"{label}  {counts[key]}")
        selected_provider = ("all", "chatgpt", "claude")[self.provider_tabs.currentIndex()]
        visible_agents = [a for a in ordered if selected_provider == "all" or provider_for(a) == selected_provider]
        self.header.setText(f"Agents: {len(agents)}")
        if "auto_open" in data:
            was = self.auto_open.blockSignals(True)   # showing the saved choice must not send it back
            self.auto_open.setChecked(bool(data["auto_open"]))
            self.auto_open.blockSignals(was)
        if "never_open_profiles" in data:
            self._never_profiles = [str(x) for x in data.get("never_open_profiles") or []]
        by_id = {a.get("id"): a for a in agents}
        self.agent_by_username = {a.get("username"): a for a in agents}
        self.mention_model.setStringList(["everyone"] + sorted((n for n in self.agent_by_username if n), key=str.casefold))
        for agent in visible_agents:
            row = row_for(agent)
            pdir = agent.get("chrome_profile_dir") or ""
            pname = agent.get("chrome_profile_name") or pdir       # "Rajaneesh 13", not the folder "Profile 12"
            item = QListWidgetItem(f"{agent.get('username')}\n{STATES[row['state']][0]} \u00b7 {row['detail']}")
            item.setData(Qt.UserRole, agent.get("username"))
            item.setData(ROW_ROLE, row)
            tip = [f"{agent.get('username')}: {STATES[row['state']][0]}", row["detail"],
                   " \u00b7 ".join(x for x in (agent.get("model", ""), agent.get("plan", "")) if x and x != "unknown"),
                   "Chrome profile: " + (pname if pdir else "not set"), agent.get("chrome_email") or "",
                   agent.get("bio") or ""]
            item.setToolTip("\n".join(x for x in tip if x))
            pm = None
            avatar = agent.get("avatar")
            if avatar:
                pm = QPixmap(str(self.app.cfg.data_dir / "agents" / "attachments" / avatar))
            item.setIcon(agent_icon(row["title"], STATES[row["state"]][3], pm))
            self.roster.addItem(item)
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
        self._sync_agent_dots()
        self._set_off_toggle_text(0)
        self.roster.setVisible(True)
        if inactive and not online and not getattr(self, "_auto_shown", False):
            self._auto_shown = True
            self.off_toggle.setChecked(True)
        flagged = {a.get("username"): agent_flag(a) for a in agents if agent_flag(a)}
        if self._flagged is not None:
            for name, why in flagged.items():
                if self._flagged.get(name) != why:
                    text = flag_message(name, why)
                    try: self.app.tray.showMessage("Automizer agents", text, QSystemTrayIcon.Warning, 8000)
                    except Exception: pass
        self._flagged = flagged
        self.tasks.set_tasks(data.get("tasks", []))
        for w, place in places:
            w.doItemsLayout(); w.verticalScrollBar().setValue(place)
        lines = []
        last_day = ""
        term = self.search.text().strip().lower()
        for m in data.get("messages", []):
            if term and term not in (str(m.get("from", "")) + " " + str(m.get("body", ""))).lower():
                continue
            sender = html.escape(str(m.get("from", "Agent")))
            body = html.escape(str(m.get("body", ""))).replace("\n", "<br>")
            body = re.sub(r"(@[A-Za-z0-9_.-]+)", rf'<span style="color:{BLUE};font-weight:600;">\1</span>', body)   # @mentions stand out
            ts = time.localtime(float(m.get("timestamp", 0)))
            day = time.strftime("%A, %d %B %Y", ts)
            if day != last_day:
                last_day = day
                lines.append(f'<p align="center" style="color:{MUTED};font-size:12px;margin:14px 0;">{day}</p>')
            stamp = time.strftime("%H:%M", ts)
            owner = m.get("from_id") == "owner"
            targets = max(1, len(m.get("to_ids", [])))
            delivered, seen = len(m.get("delivered_to", [])), len(m.get("read_by", []))
            receipt = ""
            if owner:
                tick = "✓✓" if seen >= targets else "✓"
                receipt = f'<br><span style="color:{MUTED};font-size:12px;">{tick} Delivered {delivered}/{targets} · Seen {seen}/{targets}</span>'
            who = str(m.get("from", "Agent"))
            body = re.sub(r"^" + re.escape(html.escape(who)) + r"(\s*\([^)<]*\))?:\s*", "", body)
            name_col = BLUE if owner else INK
            card = PICKED if owner else WHITE
            lines.append(f'<table width="100%" cellspacing="0" cellpadding="12"><tr><td bgcolor="{card}">'
                         f'<span style="color:{name_col};font-weight:700;font-size:15px;">{sender}</span>'
                         f'<span style="color:{MUTED};font-size:12px;">&nbsp;&nbsp;{stamp}</span><br>'
                         f'<span style="line-height:140%;">{body}</span>{receipt}</td></tr></table>'
                         '<p style="margin:0;font-size:10px;">&nbsp;</p>')
            attachment = m.get("attachment")
            if attachment:
                path = self.app.cfg.data_dir / "agents" / "attachments" / attachment
                if path.is_file():
                    lines.append(f'<p><img src="{path.as_uri()}" width="260"></p>')
        if not lines:
            lines.append(f'<p align="center" style="color:{MUTED};margin-top:120px;">' + ("No messages match your search." if term else "No messages here yet. Type below to start.") + "</p>")
        page = "".join(lines)
        shown = getattr(self, "_shown", None)
        if shown != (self.channel, page):    # redrawing an unchanged page would move the reader
            place = bar.value()
            self.messages.setHtml(page)
            jump = stay_bottom or shown is None or shown[0] != self.channel
            bar.setValue(bar.maximum() if jump else place)
            if jump: QTimer.singleShot(0, lambda: bar.setValue(bar.maximum()))    # after the text is laid out
            self._shown = (self.channel, page)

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

    def give_to_agent(self, prompt):
        """The Projects page's "Give to agent": fetch the agents first (the chat may never have been shown), then ask which."""
        if not self.app.client.isRunning():
            QMessageBox.information(self, "Give to agent", "Not connected to the Automizer server. Try again in a moment.")
            return
        self._give_prompt = prompt
        self.request()

    def add_to_queue(self, title, details):
        if not self.app.client.isRunning():
            QMessageBox.information(self, "Add to queue", "Not connected to the Automizer server. Try again in a moment.")
            return False
        self.app.client.send({"type": "chat_add_task", "title": title, "details": details, "priority": "normal"})
        return True

    def open_continue_campaigns(self):
        """Open the graphical campaign builder, which uses the owner-only chat command path."""
        if not self.app.client.isRunning():
            QMessageBox.information(self, "Continue campaigns", "Not connected to the Automizer server. Try again in a moment.")
            return
        from .continue_campaigns_view import ContinueCampaignsDialog
        ContinueCampaignsDialog(self).exec()

    def wake_selected_agent(self, *_, prompt=None):
        """Open the wake dialog scoped to the account currently selected in the roster."""
        item = self._selected_agent_item()
        if item is None:
            QMessageBox.information(self, "Wake selected agent", "Select an agent in the list first.")
            return
        username = str(item.data(Qt.UserRole) or "").strip()
        if not username:
            QMessageBox.information(self, "Wake selected agent", "The selected row has no agent username.")
            return
        self.wake_all_agents(prompt=prompt, selected_usernames={username})

    def wake_all_agents(self, *_, prompt=None, pick_none=False, selected_usernames=None):
        """Confirm the prompt and chosen targets, then open each selected agent's Chrome profile and paste it.
        selected_usernames scopes the picker to the sidebar selection; pick_none is used by Give to agent."""
        from .. import wake_all
        if self._wake_running:
            QMessageBox.information(self, "Wake all agents", "A wake-up run is already in progress. Use its Stop button first."); return
        agents = (self._last or {}).get("agents", [])
        if not agents:
            QMessageBox.information(self, "Wake all agents", "No registered agents yet."); return
        targets, skipped = wake_all.plan_wake(agents, excluded=self._never_profiles)
        if selected_usernames is not None:
            wanted = {str(name).casefold() for name in selected_usernames}
            targets = [target for target in targets if target["username"].casefold() in wanted]
            skipped = [entry for entry in skipped if entry[0].casefold() in wanted]
        if not targets:
            QMessageBox.information(self, "Wake all agents", "No agent can be woken: set a Chrome profile for them first (Manage agents, Set Chrome profile)."); return
        dlg = QDialog(self)
        dlg.setWindowTitle("Give to agent" if pick_none else ("Wake selected agent" if selected_usernames is not None else "Wake all agents"))
        dlg.setStyleSheet(CHAT_QSS)
        dlg.resize(720, 740)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("Prompt to send (use {agent} for each agent's own name). It starts from your clipboard:"))
        prompt_box = QPlainTextEdit()
        prompt_box.setPlainText(prompt or QGuiApplication.clipboard().text())
        lay.addWidget(prompt_box, 1)
        from .. import watch
        context_by_agent = {}
        by_name = {a.get("username"): a for a in agents}
        for target in targets:
            saved = watch.latest_context(self.app.cfg.data_dir, by_name.get(target["username"], {}))
            if saved and saved.get("context"):
                context_by_agent[target["username"]] = saved
        resume_box = QCheckBox(f"Include each agent's latest chat context and link ({len(context_by_agent)} available)")
        resume_box.setChecked(bool(context_by_agent))
        resume_box.setEnabled(bool(context_by_agent))
        lay.addWidget(resume_box)

        # Provider defaults and account-specific overrides are saved locally, without credentials.
        mode_path = self.app.cfg.data_dir / "provider_modes.json"
        try:
            saved_modes = json.loads(mode_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            saved_modes = {}
        saved_defaults = saved_modes.get("defaults") if isinstance(saved_modes.get("defaults"), dict) else {}
        saved_agents = saved_modes.get("agents") if isinstance(saved_modes.get("agents"), dict) else {}
        allowed_modes = {
            "claude": {"auto", "low", "medium", "high", "extra", "max"},
            "chatgpt": {"auto", "think", "standard"},
        }
        def valid_mode(provider, value, fallback="auto"):
            key = str(provider or "").casefold().replace(" ", "")
            value = str(value or "").casefold()
            return value if value in allowed_modes.get(key, {"auto"}) else fallback

        defaults_group = QGroupBox("Provider defaults")
        defaults_layout = QHBoxLayout(defaults_group)
        claude_default = QComboBox()
        for label, value in (("Auto (leave as-is)", "auto"), ("Low", "low"), ("Medium", "medium"),
                             ("High", "high"), ("Extra", "extra"), ("Max", "max")):
            claude_default.addItem(label, value)
        chatgpt_default = QComboBox()
        for label, value in (("Auto (leave as-is)", "auto"), ("Think", "think"), ("Standard", "standard")):
            chatgpt_default.addItem(label, value)
        claude_default.setCurrentIndex(max(0, claude_default.findData(valid_mode("claude", saved_defaults.get("claude")))))
        chatgpt_default.setCurrentIndex(max(0, chatgpt_default.findData(valid_mode("chatgpt", saved_defaults.get("chatgpt")))))
        defaults_layout.addWidget(QLabel("Claude effort"))
        defaults_layout.addWidget(claude_default, 1)
        defaults_layout.addWidget(QLabel("ChatGPT"))
        defaults_layout.addWidget(chatgpt_default, 1)
        lay.addWidget(defaults_group)
        lay.addWidget(QLabel("Per-agent override: Provider default inherits the setting above. Auto leaves the provider's current setting untouched."))

        lay.addWidget(QLabel("Agents to wake (a new Chrome window opens in each one's profile; nothing is closed):"))
        lst = QListWidget()
        lst.setObjectName("picker")
        selection_boxes = {}
        override_boxes = {}
        for t in targets:
            username = t["username"]
            provider = str(t.get("provider") or "")
            label_text = f"{username}  ·  {provider}  ·  {t['profile_name']}" + (f"   ({t['note']})" if t["note"] else "")
            row = QListWidgetItem()
            row.setData(Qt.UserRole, username)
            row_widget = QWidget()
            row_layout = QHBoxLayout(row_widget)
            row_layout.setContentsMargins(8, 2, 8, 2)
            row_layout.setSpacing(8)
            check = QCheckBox()
            check.setChecked(bool(t["checked"] and not pick_none))
            name_label = QLabel(label_text)
            name_label.setToolTip(label_text)
            name_label.setMinimumWidth(180)
            name_label.setWordWrap(False)
            override = QComboBox()
            override.addItem("Provider default", None)
            provider_key = provider.casefold().replace(" ", "")
            options = {
                "claude": (("Auto", "auto"), ("Low", "low"), ("Medium", "medium"),
                           ("High", "high"), ("Extra", "extra"), ("Max", "max")),
                "chatgpt": (("Auto", "auto"), ("Think", "think"), ("Standard", "standard")),
            }.get(provider_key, ())
            for option_label, option_value in options:
                override.addItem(option_label, option_value)
            if not options:
                override.addItem("Unsupported", None)
                override.setEnabled(False)
            stored_override = saved_agents.get(username)
            if stored_override is not None:
                valid_override = valid_mode(provider, stored_override, "")
                if valid_override:
                    index = override.findData(valid_override)
                    if index >= 0:
                        override.setCurrentIndex(index)
            override.setFixedWidth(150)
            override.setToolTip("Override the provider default for this agent only.")
            row_layout.addWidget(check)
            row_layout.addWidget(name_label, 1)
            row_layout.addWidget(override)
            row.setSizeHint(QSize(660, 38))
            lst.addItem(row)
            lst.setItemWidget(row, row_widget)
            selection_boxes[username] = check
            override_boxes[username] = override
        lay.addWidget(lst, 1)
        if skipped:
            lay.addWidget(QLabel("Cannot be woken: " + "; ".join(f"{n} ({why})" for n, why in skipped)))
        eta = QLabel(); lay.addWidget(eta)

        def _update():
            n = sum(1 for check in selection_boxes.values() if check.isChecked())
            eta.setText(f"{n} selected, about {wake_all.estimate_seconds(n)} seconds. Don't use the keyboard or mouse while it runs."
                        if n else "Tick at least one agent to continue.")
            buttons.button(QDialogButtonBox.Ok).setEnabled(bool(n and prompt_box.toPlainText().strip()))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Give task" if pick_none else "Wake selected")
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.accepted.connect(dlg.accept); buttons.rejected.connect(dlg.reject)
        lay.addWidget(buttons)
        for check in selection_boxes.values():
            check.toggled.connect(_update)
        prompt_box.textChanged.connect(_update)
        _update()
        if dlg.exec() != QDialog.Accepted:
            return
        prompt = prompt_box.toPlainText().strip()
        names = {username for username, check in selection_boxes.items() if check.isChecked()}
        chosen = [t for t in targets if t["username"] in names]
        if not prompt or not chosen:
            QMessageBox.information(self, "Wake all agents", "Nothing to do: the prompt is empty or no agent is ticked."); return

        mode_by_agent = {
            "claude": str(claude_default.currentData() or "auto"),
            "chatgpt": str(chatgpt_default.currentData() or "auto"),
        }
        saved_agent_overrides = dict(saved_agents)
        for username, combo in override_boxes.items():
            value = combo.currentData()
            if value is None:
                saved_agent_overrides.pop(username, None)
            else:
                mode_by_agent[username] = str(value)
                saved_agent_overrides[username] = str(value)
        try:
            mode_path.parent.mkdir(parents=True, exist_ok=True)
            temp_path = mode_path.with_suffix(mode_path.suffix + ".tmp")
            temp_path.write_text(json.dumps({
                "version": 1,
                "defaults": {
                    "claude": mode_by_agent["claude"],
                    "chatgpt": mode_by_agent["chatgpt"],
                },
                "agents": saved_agent_overrides,
            }, ensure_ascii=False, indent=2), encoding="utf-8")
            temp_path.replace(mode_path)
        except OSError as exc:
            QMessageBox.warning(self, "Wake mode preferences", f"Could not save mode preferences: {exc}")
            return
        selected_context = context_by_agent if resume_box.isChecked() else {}
        self._run_wake(wake_all, chosen, prompt, selected_context, mode_by_agent)

    def _run_wake(self, wake_all, chosen, prompt, context_by_agent=None, mode_by_agent=None):
        clipboard = QGuiApplication.clipboard()
        ops = wake_all.WindowsOps(lambda text: clipboard.setText(text))
        results, state = [], {"stop": False}
        gen = wake_all.wake_steps(chosen, prompt, ops, results, should_stop=lambda: state["stop"],
                                  context_by_agent=context_by_agent or {}, mode_by_agent=mode_by_agent or {})
        self._wake_running = True
        status = QDialog(self)
        status.setWindowTitle("Waking agents")
        status.setStyleSheet(CHAT_QSS)
        status.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        slay = QVBoxLayout(status)
        label = QLabel(f"Waking {len(chosen)} agent(s)… keep hands off the keyboard and mouse."); slay.addWidget(label)
        stop_btn = QPushButton("Stop"); stop_btn.setObjectName("primary"); slay.addWidget(stop_btn, 0, Qt.AlignRight)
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
        lst.setObjectName("picker")
        for p in profiles:
            checked = p.get("dir") in self._never_profiles
            row = QListWidgetItem(never_open_item_label(p, checked))
            row.setData(Qt.UserRole, p.get("dir"))
            row.setData(Qt.UserRole + 1, profile_label(p))
            row.setFlags(row.flags() | Qt.ItemIsUserCheckable)
            row.setCheckState(Qt.Checked if checked else Qt.Unchecked)
            lst.addItem(row)
        selected_summary = QLabel()
        selected_summary.setWordWrap(True)

        def refresh_summary():
            checked_dirs = [lst.item(i).data(Qt.UserRole) for i in range(lst.count())
                            if lst.item(i).checkState() == Qt.Checked]
            selected_summary.setText(
                f"Selected ({len(checked_dirs)}): " + (", ".join(checked_dirs) if checked_dirs else "none")
            )

        def refresh_marker(item):
            checked = item.checkState() == Qt.Checked
            was_blocked = lst.blockSignals(True)
            item.setText(("☑ " if checked else "☐ ") + str(item.data(Qt.UserRole + 1) or ""))
            lst.blockSignals(was_blocked)
            refresh_summary()

        lst.itemChanged.connect(refresh_marker)
        refresh_summary()
        lay.addWidget(selected_summary)
        lay.addWidget(lst, 1)
        clear_row = QHBoxLayout()
        clear_button = QPushButton("Clear all")
        clear_button.clicked.connect(
            lambda: [lst.item(i).setCheckState(Qt.Unchecked) for i in range(lst.count())]
        )
        clear_row.addWidget(clear_button)
        clear_row.addStretch()
        lay.addLayout(clear_row)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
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
        dialog = TextDialog(self, "New task", "Task", "", "Details", "", priority="normal")
        ok = bool(dialog.exec())
        title, details, priority = dialog.values()
        if ok and title.strip():
            self.app.client.send({"type": "chat_add_task", "title": title[:160], "details": details, "priority": priority})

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
        menu.addAction("Automizer").triggered.connect(self.show_main)
        from . import shortcuts
        self.startup_act = menu.addAction("Start with Windows (Administrator + auto-restart)")
        self.startup_act.setCheckable(True)
        self.startup_act.setChecked(shortcuts.startup_enabled())
        self.startup_act.toggled.connect(self.set_startup)
        self._add_watcher_menu(menu)
        menu.addSeparator()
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
        self.allow_all_act.setCheckable(True)
        self.allow_all_act.setChecked(self.settings["allow_all"])   # sent to the server on connect (on_status)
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
        menu.addAction("Agent Watch recent window...").triggered.connect(self.edit_watch_archive_window)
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
        self.choice_groups = {}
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

    def set_startup(self, on: bool):
        from . import shortcuts
        if shortcuts.set_startup(on):
            return
        self.startup_act.blockSignals(True)
        self.startup_act.setChecked(shortcuts.startup_enabled())
        self.startup_act.blockSignals(False)
        QMessageBox.warning(
            self, "Automizer startup",
            "Windows did not grant permission to change the elevated startup task. "
            "Accept the administrator prompt and try again."
        )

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
        self.settings.set("allow_all", bool(on))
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
        self.tray.setToolTip(f"pcbridge overlay: {mode}" + ("" if s.running else " (server off)")
                             + (" - ALLOW EVERYTHING ON" if self.allow_all_act.isChecked() else ""))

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
        for key in CUSTOM_DEFAULTS:
            if key in PRESETS.get(name, {}):
                self.settings.set(key, PRESETS[name][key])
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

    def _add_watcher_menu(self, menu):
        from .. import automation
        sub = menu.addMenu("Popups, Continue and nudge")
        switches = {}
        for key, label in (("popups", "Close harmless popups"), ("continue", "Press Continue"),
                           ("nudge", "Nudge stopped agent chats"), ("extra_enter", "Fallback: third Enter if not sent"),
                           ("resend", "Fallback: resend up to 3 times")):
            act = sub.addAction(label)
            act.setCheckable(True)
            act.triggered.connect(lambda on, k=key: automation.save_modes({k: on}))
            switches[key] = act

        def refresh():                       # the phone app can change these too
            modes = automation.load_modes()
            for key, act in switches.items():
                act.setChecked(modes[key])

        def say(text):
            self.tray.showMessage("Automizer", text, QSystemTrayIcon.Information, 6000)

        def learn():
            try:
                automation.teach_at_cursor()
                say("Button learned. It is clicked only while popup closing is on.")
            except Exception as exc:
                say(str(exc))

        def start_learning():
            say("Point the mouse at the button. It is captured in 5 seconds.")
            QTimer.singleShot(5000, learn)

        sub.aboutToShow.connect(refresh)
        refresh()
        sub.addSeparator()
        sub.addAction("Teach a popup button…").triggered.connect(start_learning)
        sub.addAction("Forget taught buttons").triggered.connect(
            lambda: say(f"Forgot {automation.forget_taught()} taught button(s)."))

    def show_main(self):
        from .main_window import MainWindow
        if getattr(self, 'main_win', None) is None:
            self.main_win = MainWindow(self)
            self.main_win.setWindowIcon(make_icon())
        self.main_win.showNormal()
        self.main_win.raise_()
        self.main_win.activateWindow()

    def chat_view(self):
        if getattr(self, "_chat_view", None) is None:
            self._chat_view = AgentChatWindow(self)
        return self._chat_view

    def show_chat(self):
        self.show_main()
        self.main_win.nav.setCurrentRow(self.main_win.CHAT)

    def edit_watch_archive_window(self):
        from .. import watch
        current = watch.archive_settings(self.cfg.data_dir)["default_recent_window"]
        self.show_main()
        value, ok = QInputDialog.getInt(
            self.main_win,
            "Agent Watch recent window",
            "Default number of recent chats shown per profile/provider (older chats are kept in the archive):",
            current,
            watch.MIN_RECENT_WINDOW,
            watch.MAX_RECENT_WINDOW,
            10,
        )
        if not ok:
            return
        settings = watch.set_archive_window(self.cfg.data_dir, value)
        QMessageBox.information(
            self.main_win,
            "Agent Watch recent window",
            f"Default recent window set to {settings['default_recent_window']} chats per profile/provider.\\n\\n"
            "This changes the default recent-history page size only. All older conversations remain in "
            "watch_archive.sqlite3 and stay searchable/fetchable; reducing this number never deletes them. "
            "Agents can set a different value for their own profile with agent_chat_archive_settings.",
        )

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
            tool = str(ev.get("tool") or "")
            if tgt and tgt.get("x") is not None and tgt.get("y") is not None:
                c.glide_cursor(tgt["x"], tgt["y"], click=tool in CLICK_TOOLS)
                if tool == "mouse_move":
                    c.add_trail_point(tgt["x"], tgt["y"])
                else:
                    c.add_ring(tgt["x"], tgt["y"])
            label = label_for(ev)
            if not c.note_action(label, tool):          # status bar off: the old floating label
                c.show_toast(label)
        elif t == "done":
            c.touch_glow()
            c.end_action()
        elif t in ("blocked", "error"):
            msg = str(ev.get("reason") or ev.get("error") or "")[:90]
            c.note_action("Blocked" if t == "blocked" else "Error", str(ev.get("tool") or ""), state=t, hold=4.0)
            c.show_toast(("Blocked: " if t == "blocked" else "Error: ") + msg, 4.0)
        elif t == "panic":
            self.allow_all_act.setChecked(False)
            self.settings.set("allow_all", False)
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
        Path(QDir.temp().filePath("automizer_open")).touch()     # ask the running copy to show its window
        return 0
    if not QSystemTrayIcon.isSystemTrayAvailable():
        print("No system tray available; the overlay still works but has no menu.")
    ui = App(cfg, serve=args.serve)
    app.aboutToQuit.connect(ui.shutdown)

    def why(reason):                    # exit.log otherwise only says "closed normally"
        with open(ROOT / "exit.log", "a", encoding="utf-8") as f:
            print(time.strftime("%Y-%m-%d %H:%M:%S"), os.getpid(), reason, file=f)

    app.commitDataRequest.connect(lambda *_: why("Windows asked it to close (shutdown or sign-out)"))
    for action in ui.tray.contextMenu().actions():
        if action.text().startswith("Quit"):
            action.triggered.connect(lambda *_: why("Quit picked in the tray menu"))
    app.aboutToQuit.connect(lambda: why("Qt is quitting"))
    flag = Path(QDir.temp().filePath("automizer_open"))
    flag.unlink(missing_ok=True)
    opener = QTimer()

    def open_if_asked():
        if flag.exists():
            flag.unlink(missing_ok=True)
            ui.show_main()

    opener.timeout.connect(open_if_asked)
    opener.start(1000)
    code = app.exec()
    lock.unlock()
    return code
