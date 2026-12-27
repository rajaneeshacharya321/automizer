"""Local automation without AI: find a page's chat box, press Continue, close nuisance popups, click taught pictures.

The phone server runs the watcher while a mode is switched on from the app; wake_all uses Chrome() to wait for a chat
page to be ready before typing into it. Nothing here is sent to any model, so it costs no tokens.

Rules:
  * Every mode is off until the owner turns it on.
  * Buttons like Allow, Approve, Accept, Delete or Buy are never clicked, and dialogs that ask about permissions,
    terms or payment are left alone.
  * Continue is pressed only on AI chat pages, at most once per 20 s and 20 times an hour per window.
"""
from __future__ import annotations

import ctypes
import json
import re
import threading
import time
from pathlib import Path

from . import input_lock

HOME = Path.home() / ".automizer"
MODES_FILE = HOME / "modes.json"
POPUPS = HOME / "popups"
LOG_FILE = HOME / "automation.log"

AI_PAGES = ("claude.ai/", "chatgpt.com/", "gemini.google.com/")
CHAT_PAGES = ("claude.ai/chat/", "chatgpt.com/c/", "gemini.google.com/app/")
CONTINUE = {"continue", "continue generating"}
DISMISS = {"got it", "dismiss", "not now", "maybe later", "no thanks", "no, thanks"}
DIALOG_CLOSE = DISMISS | {"close", "skip"}
RISKY = re.compile(r"allow|permission|approv|accept|agree|terms|privacy|delete|remove|purchase|payment|subscri|"
                   r"upgrade|confirm|log ?out|sign ?out", re.I)
SEND = re.compile(r"^send( message| prompt)?$", re.I)
COMPOSER = re.compile(r"prompt|message|reply|ask|chat|write", re.I)

# UI Automation ids (patterns, control types, properties)
INVOKE, VALUE, TEXT = 10000, 10002, 10014
BUTTON, EDIT, TEXT_TYPE, DOCUMENT = 50000, 50004, 50020, 50030
CONTROL_TYPE, ARIA_ROLE = 30003, 30101

DEFAULTS = {"continue": False, "popups": False, "nudge": False, "nudge_minutes": 3, "nudge_max": 3,
            "nudge_text": "continue"}


def load_modes() -> dict:
    modes = dict(DEFAULTS)
    try:
        saved = json.loads(MODES_FILE.read_text(encoding="utf-8-sig"))
        modes.update({k: v for k, v in saved.items() if k in DEFAULTS and type(v) is type(DEFAULTS[k])})
    except (OSError, ValueError, AttributeError):
        pass
    return modes


def save_modes(changes: dict) -> dict:
    modes = load_modes()
    modes.update({k: v for k, v in changes.items() if k in DEFAULTS and type(v) is type(DEFAULTS[k])})
    modes["nudge_minutes"] = max(1, min(modes["nudge_minutes"], 60))
    modes["nudge_max"] = max(1, min(modes["nudge_max"], 20))
    modes["nudge_text"] = modes["nudge_text"].strip()[:500] or "continue"
    MODES_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = MODES_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(modes), encoding="utf-8")
    tmp.replace(MODES_FILE)
    return modes


def note(text: str) -> None:
    """One line in the activity log the phone app shows."""
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        lines = LOG_FILE.read_text(encoding="utf-8").splitlines()[-199:] if LOG_FILE.exists() else []
        lines.append(f"{time.strftime('%m-%d %H:%M')}  {text}")
        LOG_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except (OSError, UnicodeError):
        pass


def recent(count: int = 20) -> list[str]:
    try:
        return LOG_FILE.read_text(encoding="utf-8").splitlines()[-count:][::-1]
    except (OSError, UnicodeError):
        return []


def on_page(url: str, pages: tuple) -> bool:
    return str(url).split("://", 1)[-1].startswith(pages)


def safe_to_close(dialog_words: str) -> bool:
    return not RISKY.search(dialog_words or "")


class Chrome:
    """UI Automation view of the web pages in Chrome windows. Call from a thread inside `com()`."""

    def __init__(self, pages: tuple = AI_PAGES):
        import uiautomation
        self.auto = uiautomation
        self.pages = pages

    def com(self):
        return self.auto.UIAutomationInitializerInThread()

    def window_name(self, hwnd) -> str:
        """The window's accessible name; Chrome ends it with ' - Google Chrome - <profile>' (on a child pane)."""
        try:
            root = self.auto.ControlFromHandle(hwnd)
            if not root:
                return ""
            name = root.Name or ""
            if name.endswith("Google Chrome"):
                for child in root.GetChildren():
                    if " - Google Chrome - " in (child.Name or ""):
                        return child.Name
            return name
        except Exception:
            return ""

    def find(self, element, prop: int, value):
        client = self.auto.uiautomation._AutomationClient.instance().IUIAutomation
        found = element.FindAll(4, client.CreatePropertyCondition(prop, value))     # 4: all descendants
        return [found.GetElement(i) for i in range(found.Length)] if found else []

    def control(self, element):
        return self.auto.Control.CreateControlFromElement(element)

    def documents(self, hwnd):
        """(element, url) for each AI web page shown in this window."""
        try:
            root = self.auto.ControlFromHandle(hwnd)
            found = self.find(root.Element, CONTROL_TYPE, DOCUMENT) if root else []
        except Exception:
            return []
        pages = []
        for element in found:
            try:
                url = self.control(element).GetPattern(VALUE).Value
            except Exception:
                continue
            if on_page(url, self.pages):
                pages.append((element, url))
        return pages

    def page_url(self, hwnd) -> str:
        pages = self.documents(hwnd)
        return pages[0][1] if pages else ""

    def close_dialog(self, dialog, buttons=None) -> str:
        """Press the close button of a harmless dialog. Returns the button's name, or '' when it is left alone."""
        if not safe_to_close(self.words(dialog)):
            return ""
        for button, name, enabled in self.buttons(dialog) if buttons is None else buttons:
            if enabled and name in DIALOG_CLOSE and self.press(button):
                return name
        return ""

    def close_popup(self, hwnd) -> str:
        """Close one harmless popup on this window's AI page, if there is one."""
        for doc, _ in self.documents(hwnd):
            for dialog in self.dialogs(doc):
                name = self.close_dialog(dialog)
                if name:
                    note(f"closed a popup ('{name}')")
                    return name
        return ""

    def composer(self, hwnd):
        """The chat's message box, or None while the page is still loading (or signed out)."""
        try:
            for doc, _ in self.documents(hwnd):
                boxes = [e for e in self.find(doc, CONTROL_TYPE, EDIT)
                         if e.CurrentIsEnabled and "search" not in (e.CurrentName or "").lower()
                         and (COMPOSER.search(e.CurrentName or "") or e.CurrentAutomationId == "prompt-textarea")]
                if boxes:
                    return boxes[-1]
        except Exception:
            pass
        return None

    def text(self, element) -> str:
        try:
            control = self.control(element)
            pattern = control.GetPattern(TEXT)
            if pattern:
                return pattern.DocumentRange.GetText(-1) or ""
            pattern = control.GetPattern(VALUE)
            return pattern.Value if pattern else ""
        except Exception:
            return ""

    def buttons(self, element):
        """(element, lower-case name, enabled) for every button below `element`."""
        out = []
        try:
            for button in self.find(element, CONTROL_TYPE, BUTTON):
                out.append((button, (button.CurrentName or "").strip().lower(), bool(button.CurrentIsEnabled)))
        except Exception:
            pass
        return out

    def send_button(self, hwnd):
        for doc, _ in self.documents(hwnd):
            for button, name, enabled in self.buttons(doc):
                if enabled and SEND.match(name):
                    return button
        return None

    def dialogs(self, doc):
        try:
            return self.find(doc, ARIA_ROLE, "dialog") + self.find(doc, ARIA_ROLE, "alertdialog")
        except Exception:
            return []

    def words(self, element) -> str:
        try:
            texts = self.find(element, CONTROL_TYPE, TEXT_TYPE)
            return " ".join([element.CurrentName or ""] + [e.CurrentName or "" for e in texts])
        except Exception:
            return "confirm"                      # unreadable: treat as risky and leave it alone

    def key(self, element):
        try:
            return tuple(element.GetRuntimeId())
        except Exception:
            return id(element)

    def press(self, element) -> bool:
        try:
            self.control(element).GetPattern(INVOKE).Invoke()   # no mouse movement, no focus change
            return True
        except Exception:
            return False

    def focus(self, element) -> None:
        try:
            element.SetFocus()
        except Exception:
            pass


def chrome_windows() -> list[int]:
    from .backends import winapi
    return [w[0] for w in winapi.enum_windows() if w[2] == "Chrome_WidgetWin_1" and w[1]]


def idle_seconds() -> float:
    """How long since the last mouse or keyboard input on this PC."""
    class LastInput(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint), ("tick", ctypes.c_uint)]
    info = LastInput(ctypes.sizeof(LastInput), 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
    return ((ctypes.windll.kernel32.GetTickCount() - info.tick) & 0xFFFFFFFF) / 1000


def click(x: int, y: int) -> None:
    user = ctypes.windll.user32
    user.SetCursorPos(x, y)
    user.mouse_event(2, 0, 0, 0, 0)
    user.mouse_event(4, 0, 0, 0, 0)


def find_picture(screen, template, tolerance: float = 6.0):
    """Centre of the first place `template` appears on `screen` (both greyscale), or None. Small differences (a cursor,
    a hover shade) are allowed: a few of its most detailed rows find candidates, then the whole area is compared."""
    from PIL import ImageChops, ImageStat
    (W, H), (w, h) = screen.size, template.size
    if w > W or h > H:
        return None
    S, T = screen.tobytes(), template.tobytes()
    def changes(r):                               # how often the colour changes along a row: more is rarer
        row = T[r * w:(r + 1) * w]
        return sum(a != b for a, b in zip(row, row[1:]))
    rows = [r for r in sorted(range(h), key=lambda r: -changes(r))[:4] if changes(r)]   # flat rows match anywhere
    for r in rows:
        needle = T[r * w:(r + 1) * w]
        tried = set()
        at = S.find(needle)
        while at >= 0 and len(tried) < 200:
            y, x = divmod(at, W)
            top = y - r
            if x + w <= W and 0 <= top <= H - h and (x, top) not in tried:
                tried.add((x, top))
                diff = ImageChops.difference(screen.crop((x, top, x + w, top + h)), template)
                if ImageStat.Stat(diff).mean[0] <= tolerance:
                    return x + w // 2, top + h // 2
            at = S.find(needle, at + 1)
    return None


def teach(x0: float, y0: float, x1: float, y1: float) -> Path:
    """Save the part of the screen inside this box (fractions of the screen) as a picture to click when seen."""
    from PIL import ImageGrab
    img = ImageGrab.grab().convert("L")
    xs = sorted(min(max(float(v), 0.0), 1.0) * img.width for v in (x0, x1))
    ys = sorted(min(max(float(v), 0.0), 1.0) * img.height for v in (y0, y1))
    if xs[1] - xs[0] < 8 or ys[1] - ys[0] < 8:    # a tap, not a box: take a button-sized area around it
        cx, cy = sum(xs) / 2, sum(ys) / 2
        xs, ys = [cx - 50, cx + 50], [cy - 14, cy + 14]
    box = (int(max(xs[0], 0)), int(max(ys[0], 0)),
           int(min(xs[1], xs[0] + 600, img.width)), int(min(ys[1], ys[0] + 300, img.height)))
    POPUPS.mkdir(parents=True, exist_ok=True)
    path = POPUPS / f"{int(time.time() * 1000)}.png"
    img.crop(box).save(path)
    return path


class Watcher:
    """One pass over the AI pages per `tick`: close popups, press Continue, nudge chats that stopped."""

    def __init__(self, chrome=None, windows=chrome_windows, chat_pages: tuple = CHAT_PAGES):
        self.chrome = chrome or Chrome()
        self.windows, self.chat_pages = windows, chat_pages
        self.presses: dict[int, list[float]] = {}
        self.busy_at: dict[str, float] = {}
        self.nudged: dict[str, int] = {}

    def may_press(self, hwnd: int, now: float) -> bool:
        times = self.presses[hwnd] = [t for t in self.presses.get(hwnd, []) if now - t < 3600]
        return len(times) < 20 and (not times or now - times[-1] >= 20)

    def tick(self, modes: dict) -> None:
        for hwnd in self.windows():
            for doc, url in self.chrome.documents(hwnd):
                try:
                    self.page(hwnd, doc, url, modes)
                except Exception as exc:
                    note(f"could not check a page: {type(exc).__name__}")
        if modes["popups"]:
            self.pictures()

    def page(self, hwnd, doc, url, modes) -> None:
        chrome, in_dialog = self.chrome, set()
        for dialog in chrome.dialogs(doc):
            buttons = chrome.buttons(dialog)
            in_dialog.update(chrome.key(b) for b, _, _ in buttons)
            if modes["popups"]:
                name = chrome.close_dialog(dialog, buttons)
                if name:
                    note(f"closed a popup ('{name}')")
                    return                        # the page just changed: look again next round
        buttons = chrome.buttons(doc)
        chat = on_page(url, self.chat_pages)
        for button, name, enabled in buttons:
            if not enabled or chrome.key(button) in in_dialog:
                continue
            if modes["popups"] and name in DISMISS and chrome.press(button):
                note(f"dismissed a notice ('{name}')")
            elif (modes["continue"] and chat and name in CONTINUE and self.may_press(hwnd, time.time())
                  and chrome.press(button)):
                self.presses[hwnd].append(time.time())
                note("pressed Continue")
        if modes["nudge"] and chat:
            self.nudge(hwnd, url, buttons, modes)

    def nudge(self, hwnd, url, buttons, modes) -> None:
        now = time.time()
        if any(name.startswith("stop") for _, name, _ in buttons):       # "Stop response": still working
            self.busy_at[url] = now
            return
        if now - self.busy_at.setdefault(url, now) < modes["nudge_minutes"] * 60:
            return
        if self.nudged.get(url, 0) >= modes["nudge_max"] or idle_seconds() < 60:
            return                                # enough tries, or the owner is at the PC
        if any(enabled and SEND.match(name) for _, name, enabled in buttons):
            return                                # there is an unsent draft in the box
        from . import wake_all
        outcome = wake_all.send_to(hwnd, modes["nudge_text"])
        self.busy_at[url] = now
        self.nudged[url] = self.nudged.get(url, 0) + 1
        note(f"a chat had stopped, sent '{modes['nudge_text'][:30]}': {outcome}")

    def pictures(self) -> None:
        templates = sorted(POPUPS.glob("*.png"))
        if not templates or idle_seconds() < 10:  # do not fight the owner for the mouse
            return
        from PIL import Image, ImageGrab
        screen = ImageGrab.grab().convert("L")
        for path in templates:
            spot = find_picture(screen, Image.open(path).convert("L"))
            if spot:
                with input_lock.held() as mine:
                    if mine:
                        click(*spot)
                        note(f"clicked a taught picture ({path.stem})")
                return


def _leader_lock():
    """Only one process (phone server or a second copy of it) may click things at a time."""
    import msvcrt
    HOME.mkdir(parents=True, exist_ok=True)
    handle = open(HOME / "watcher.lock", "a+b")
    try:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        return handle
    except OSError:
        handle.close()
        return None


def watch_forever(interval: float = 4.0) -> None:
    lock = watcher = None
    while True:
        time.sleep(interval)
        modes = load_modes()
        if not (modes["continue"] or modes["popups"] or modes["nudge"]):
            continue                              # costs nothing while everything is off
        lock = lock or _leader_lock()
        if lock is None:
            continue
        try:
            watcher = watcher or Watcher()
            with watcher.chrome.com():
                watcher.tick(modes)
        except Exception as exc:
            note(f"automation problem: {type(exc).__name__}: {exc}"[:200])
            time.sleep(20)


def start_watcher() -> threading.Thread:
    thread = threading.Thread(target=watch_forever, daemon=True, name="automizer-watcher")
    thread.start()
    return thread
