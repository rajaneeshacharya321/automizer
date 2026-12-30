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
import tomllib
from pathlib import Path

from . import chrome_profiles, input_lock
from .continue_campaigns import CampaignStore
from .limit_switch import provider_key

HOME = Path.home() / ".automizer"
MODES_FILE = HOME / "modes.json"
POPUPS = HOME / "popups"
LOG_FILE = HOME / "automation.log"
HOLD_FILE = HOME / "watcher.hold"      # there while the owner has paused or panicked; every watcher process obeys it

AI_PAGES = ("claude.ai/", "chatgpt.com/", "gemini.google.com/")
CHAT_PAGES = ("claude.ai/chat/", "chatgpt.com/c/", "gemini.google.com/app/")
CONTINUE = {"continue", "continue generating"}
STOP = re.compile(r"^stop( (response|generating|streaming|answering))?$", re.I)
DISMISS = {"got it", "dismiss", "not now", "maybe later", "no thanks", "no, thanks"}
DIALOG_CLOSE = DISMISS | {"close", "skip"}
RISKY = re.compile(r"allow|permission|approv|accept|agree|terms|privacy|delete|remove|purchase|payment|subscri|"
                   r"upgrade|confirm|log ?out|sign ?out|\blog ?in\b|\bsign ?in\b|\bsign ?up\b|\bbuy\b|\bpay\b|checkout|"
                   r"billing|authori[sz]|\bgrant\b|verif|captcha|not a robot", re.I)
# Screens the watcher leaves completely alone: the owner has to deal with them, and a limit is a stop.
LOGIN_URL = re.compile(r"/(log-?in|log-?out|sign-?in|sign-?up|auth|magic-link)(?=[/?#]|$)", re.I)
CHECK_URL = re.compile(r"/(verify|challenge|captcha)(?=[/?#]|$)|__cf_chl", re.I)
CHECK_TITLE = re.compile(r"^(just a moment\.*|attention required!.*|security check)$", re.I)
CHECK_WORDS = re.compile(r"verify(ing)? (that )?(you are|you['’]re) (a )?human|not a robot|checking your browser|"
                         r"complete the security check|unusual activity", re.I)
# A full conversation context is not an account usage limit: preserve that thread and continue in a fresh one.
CONTEXT_LIMIT_WORDS = re.compile(
    r"(?:this |the )?(?:conversation|chat) (?:is )?(?:too long|at its (?:maximum )?length|has reached (?:the )?(?:maximum )?length)|"
    r"(?:maximum length|context window (?:is )?(?:full|exhausted)).{0,60}(?:conversation|chat)?|"
    r"start a new chat to continue|can't continue (?:this|the) conversation|cannot continue (?:this|the) conversation",
    re.I,
)
LIMIT_WORDS = re.compile(r"out of (free )?(messages|usage)|(reached|hit) (your|the) [\w .-]{0,40}limit|"
                         r"(message|usage|rate) limit (reached|exceeded)|usage returns at|limit (will )?resets? (at|in)",
                         re.I)
# A limit notice that names its time ("... usage returns at 11:35 PM. Continue then.") stays in the chat afterwards.
TIMED_NOTICE = re.compile(r"(?:usage returns|limit (?:will )?resets?) at (\d{1,2}):(\d\d) ?([ap])\.?m", re.I)
SEND = re.compile(r"^send( message| prompt)?$", re.I)
COMPOSER = re.compile(r"prompt|message|reply|ask|chat|write", re.I)

# UI Automation ids (patterns, control types, properties)
INVOKE, VALUE, TEXT = 10000, 10002, 10014
BUTTON, EDIT, TEXT_TYPE, DOCUMENT = 50000, 50004, 50020, 50030
CLICKABLE = {BUTTON, 50005, 50011}             # button, link, menu item
CONTROL_TYPE, ARIA_ROLE = 30003, 30101
PICTURE_GAP, PICTURES_AN_HOUR = 60, 5          # how often one taught picture may be clicked in one window
BANNER_TEXTS = 150                             # the last texts on a page: the message box and its banners

DEFAULTS = {"continue": False, "popups": False, "nudge": False, "nudge_minutes": 3, "nudge_max": 0,
            "nudge_text": "continue"}  # zero means no lifetime cap; one nudge is still allowed per observed response
DEFAULTS["resend"] = False         # v56 fallback, off: up to 3 more sends while the text is provably still in the box
DEFAULTS["extra_enter"] = False    # v56 fallback, off: a third Enter when the text is still sitting in the box


def set_hold(on: bool) -> None:
    try:
        if on:
            HOME.mkdir(parents=True, exist_ok=True)
            HOLD_FILE.touch()
        else:
            HOLD_FILE.unlink(missing_ok=True)
    except OSError:
        pass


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
    modes["nudge_max"] = max(0, min(modes["nudge_max"], 20))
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
    words = dialog_words or ""
    return not (RISKY.search(words) or CHECK_WORDS.search(words) or LIMIT_WORDS.search(words))


def drop_past_notices(words: str, now) -> str:
    """`words` without the limit notices whose time has passed. One due within the next 12 hours is still in force."""
    def check(m):
        hour = int(m[1]) % 12 + (12 if m[3].lower() == "p" else 0)
        ahead = (hour * 60 + int(m[2]) - now.tm_hour * 60 - now.tm_min) % 1440
        return "" if ahead > 720 else m[0]
    return TIMED_NOTICE.sub(check, words)


def blocked_screen(url: str, title: str, words: str, now=None) -> str:
    """'login', 'verification' or 'limit' when a page shows such a screen, '' otherwise."""
    address = str(url).split("://", 1)[-1]
    if LOGIN_URL.search(address.split("?", 1)[0]):
        return "login"
    words = " ".join((words or "").split())
    if CHECK_URL.search(address) or CHECK_TITLE.search((title or "").strip()) or CHECK_WORDS.search(words):
        return "verification"
    if CONTEXT_LIMIT_WORDS.search(words):
        return "context_limit"
    return "limit" if LIMIT_WORDS.search(drop_past_notices(words, now or time.localtime())) else ""


def bound_agents() -> list[dict]:
    """Minimal identity/profile rows used to route a campaign to the correct agent chat."""
    project = Path(__file__).resolve().parents[1]
    try:
        try:
            settings = tomllib.loads((project / "pcbridge.toml").read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            settings = {}
        folder = project / settings.get("data_dir", "pcbridge_data")      # an absolute data_dir replaces project
        accounts = json.loads((folder / "agents" / "accounts.json").read_text(encoding="utf-8-sig"))
        return [
            {"username": str(a.get("username") or "").strip(),
             "provider": str(a.get("provider") or "").strip(),
             "chrome_profile_name": str(a.get("chrome_profile_name") or "").strip(),
             "limited": bool(a.get("limited")) or str(a.get("status") or "").casefold() == "limited"}
            for a in accounts.values()
            if isinstance(a, dict) and a.get("chrome_profile_name")
        ] if isinstance(accounts, dict) else []
    except (OSError, ValueError, TypeError, AttributeError):
        return []                                      # unknown: no chat counts as an agent's


def bound_profiles() -> set[str]:
    """Names of the Chrome profiles some agent is bound to, read from the agent accounts file."""
    return {a["chrome_profile_name"] for a in bound_agents()}


def physical_pixels() -> None:
    """So that screen pictures, page rectangles and mouse positions use the same pixels on a scaled display."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        pass


def refusal(chrome, x: int, y: int) -> str:
    """Why a click at this screen point is not allowed, or '' when it is: it has to be inside an AI chat page of the
    window really showing there, not on a risky button, and not on a login, verification or limit screen."""
    hwnd = chrome.window_at(x, y)
    for doc, url in chrome.documents(hwnd) if hwnd else []:
        left, top, right, bottom = chrome.area(doc)
        if left <= x < right and top <= y < bottom:
            for name in chrome.names_at(x, y):
                if RISKY.search(name):
                    return f"it is on '{name[:40]}', which Automizer never presses"
            why = chrome.blocked(doc, url)
            return f"that page shows a {why} screen" if why else ""
    return "it is not on an AI chat page"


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

    def has_composer(self, doc):
        """True/False for an accessible chat composer; None when UIA could not inspect the document."""
        try:
            boxes = [e for e in self.find(doc, CONTROL_TYPE, EDIT)
                     if e.CurrentIsEnabled and "search" not in (e.CurrentName or "").lower()
                     and (COMPOSER.search(e.CurrentName or "") or e.CurrentAutomationId == "prompt-textarea")]
            return bool(boxes)
        except Exception:
            return None

    def composer(self, hwnd):
        """The chat's message box, or None while the page is still loading (or signed out)."""
        try:
            for doc, _ in self.documents(hwnd):
                if self.has_composer(doc):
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

    def blocked(self, doc, url) -> str:
        try:
            texts = self.find(doc, CONTROL_TYPE, TEXT_TYPE)[-BANNER_TEXTS:]
            return blocked_screen(url, doc.CurrentName or "", " ".join(e.CurrentName or "" for e in texts))
        except Exception:
            return "verification"                   # unreadable: leave it alone

    def area(self, doc) -> tuple:
        """(left, top, right, bottom) of a page on the screen."""
        rect = doc.CurrentBoundingRectangle
        return rect.left, rect.top, rect.right, rect.bottom

    def window_at(self, x: int, y: int) -> int:
        """The top-level window really showing at this screen point, 0 when there is none."""
        from ctypes import wintypes
        user = ctypes.WinDLL("user32")              # own copy: the types set here stay out of other modules
        user.WindowFromPoint.argtypes, user.WindowFromPoint.restype = [wintypes.POINT], wintypes.HWND
        user.GetAncestor.argtypes, user.GetAncestor.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
        child = user.WindowFromPoint(wintypes.POINT(x, y))
        return (user.GetAncestor(child, 2) or 0) if child else 0      # 2: GA_ROOT

    def names_at(self, x: int, y: int) -> list[str]:
        """The name of what is under this point, and of the buttons and links it sits in."""
        try:
            control = self.auto.ControlFromPoint(x, y)
            names = [] if control.ControlType == DOCUMENT else [control.Name or ""]
            for _ in range(5):
                control = control.GetParentControl()
                if not control or control.ControlType == DOCUMENT:
                    break
                if control.ControlType in CLICKABLE:
                    names.append(control.Name or "")
            return names
        except Exception:
            return ["confirm"]                      # unreadable: treat as risky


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


def teach(x0: float, y0: float, x1: float, y1: float, chrome=None) -> Path:
    """Save the part of the screen inside this box (fractions of the screen) as a picture to click when seen."""
    from PIL import ImageGrab
    physical_pixels()
    img = ImageGrab.grab().convert("L")
    xs = sorted(min(max(float(v), 0.0), 1.0) * img.width for v in (x0, x1))
    ys = sorted(min(max(float(v), 0.0), 1.0) * img.height for v in (y0, y1))
    if xs[1] - xs[0] < 8 or ys[1] - ys[0] < 8:    # a tap, not a box: take a button-sized area around it
        cx, cy = sum(xs) / 2, sum(ys) / 2
        xs, ys = [cx - 50, cx + 50], [cy - 14, cy + 14]
    box = (int(max(xs[0], 0)), int(max(ys[0], 0)),
           int(min(xs[1], xs[0] + 600, img.width)), int(min(ys[1], ys[0] + 300, img.height)))
    chrome = chrome or Chrome()
    with chrome.com():
        why = refusal(chrome, (box[0] + box[2]) // 2, (box[1] + box[3]) // 2)     # the point a click would hit
    if why:
        note(f"did not learn a button: {why}")
        raise ValueError(f"Not learned: {why}.")
    POPUPS.mkdir(parents=True, exist_ok=True)
    path = POPUPS / f"{int(time.time() * 1000)}.png"
    img.crop(box).save(path)
    return path


def teach_at_cursor() -> Path:
    """Learn the button the mouse is pointing at, on the main screen."""
    from ctypes import wintypes
    physical_pixels()
    user, point = ctypes.windll.user32, wintypes.POINT()
    user.GetCursorPos(ctypes.byref(point))
    x, y = point.x / user.GetSystemMetrics(0), point.y / user.GetSystemMetrics(1)
    if not (0 <= x < 1 and 0 <= y < 1):
        raise ValueError("Not learned: point at a button on the main screen.")
    return teach(x, y, x, y)


def forget_taught() -> int:
    pictures = list(POPUPS.glob("*.png"))
    for path in pictures:
        path.unlink(missing_ok=True)
    return len(pictures)


class Watcher:
    """One pass over the AI pages per `tick`: close popups, press Continue, nudge chats that stopped."""

    def __init__(self, chrome=None, windows=chrome_windows, chat_pages: tuple = CHAT_PAGES, bound=bound_profiles,
                 campaign_store=None, recover_inflight: bool = False):
        self.chrome = chrome or Chrome()
        self.windows, self.chat_pages, self.bound = windows, chat_pages, bound
        self.presses: dict[int, list[float]] = {}
        self.busy_at: dict[str, float] = {}
        self.campaign_busy_at: dict[tuple[int, str], float] = {}
        self.nudged: dict[str, int] = {}  # 1 means a nudge was sent for the latest observed response
        self.campaigns = campaign_store or CampaignStore()
        if recover_inflight:
            self.campaigns.recover_inflight()
        self.clicks: dict[tuple, list[float]] = {}
        self.told: set[tuple] = set()

    def once(self, key, text: str) -> None:
        """Log a reason once, not every few seconds."""
        if key not in self.told:
            self.told.add(key)
            note(text)

    def stopped(self, doc, url) -> bool:
        """True on a login, verification or limit screen. Asked only just before doing something."""
        why = self.chrome.blocked(doc, url)
        if why:
            self.once((url, why), f"left a page alone: it shows a {why} screen")
        return bool(why)

    def agent_window(self, hwnd) -> bool:
        shown = [(hwnd, self.chrome.window_name(hwnd))]
        return any(chrome_profiles.windows_in_profile(shown, {"name": name}) for name in self.bound())

    def may_press(self, hwnd: int, now: float) -> bool:
        times = self.presses[hwnd] = [t for t in self.presses.get(hwnd, []) if now - t < 3600]
        return len(times) < 20 and (not times or now - times[-1] >= 20)

    def tick(self, modes: dict) -> None:
        for hwnd in self.windows():
            for doc, url in self.chrome.documents(hwnd):
                if HOLD_FILE.exists():
                    return
                try:
                    self.page(hwnd, doc, url, modes)
                except Exception as exc:
                    note(f"could not check a page: {type(exc).__name__}")
        if modes["popups"] and not HOLD_FILE.exists():
            self.pictures()

    def page(self, hwnd, doc, url, modes) -> None:
        chrome, in_dialog = self.chrome, set()
        for dialog in chrome.dialogs(doc):
            buttons = chrome.buttons(dialog)
            in_dialog.update(chrome.key(b) for b, _, _ in buttons)
            if modes["popups"]:
                name = "" if self.stopped(doc, url) else chrome.close_dialog(dialog, buttons)
                if name:
                    note(f"closed a popup ('{name}')")
                    return                        # the page just changed: look again next round
        buttons = chrome.buttons(doc)
        chat = on_page(url, self.chat_pages)
        for button, name, enabled in buttons:
            if not enabled or chrome.key(button) in in_dialog:
                continue
            if modes["popups"] and name in DISMISS and not self.stopped(doc, url) and chrome.press(button):
                note(f"dismissed a notice ('{name}')")
            elif (modes["continue"] and chat and name in CONTINUE and self.may_press(hwnd, time.time())
                  and not self.stopped(doc, url) and chrome.press(button)):
                self.presses[hwnd].append(time.time())
                note("pressed Continue")
                return
        if chat and self.campaign(hwnd, doc, url, buttons):
            return
        if modes["nudge"] and chat:
            self.nudge(hwnd, doc, url, buttons, modes)

    def campaign(self, hwnd, doc, url, buttons) -> bool:
        """Advance configured per-agent campaigns only after an observed response fully settles."""
        store = self.campaigns
        snapshot = store.snapshot()
        if not snapshot.get("enabled"):
            return False
        shown = [(hwnd, self.chrome.window_name(hwnd))]
        from . import wake_all
        matches = [
            row for row in bound_agents()
            if provider_key(row.get("provider", "")) == provider_key(url)
            and chrome_profiles.windows_in_profile(shown, {"name": row["chrome_profile_name"]})
            and row["username"] in snapshot.get("targets", {})
            and snapshot["targets"][row["username"]].get("enabled")
            and snapshot["targets"][row["username"]].get("status") == "active"
        ]
        if not matches:
            return False
        if len(matches) != 1:
            for row in matches:
                store.pause(row["username"], "needs_review")
            self.once((url, "ambiguous-campaign"), "paused a continuation campaign: this Chrome profile/provider is bound to multiple agents")
            return True
        username = matches[0]["username"]
        if matches[0].get("limited"):
            store.pause(username, "limited")
            self.once((url, "account-limited"), f"paused {username}'s continuation campaign because its bound account is limited")
            return True
        risky = sorted({name for _, name, enabled in buttons if enabled and RISKY.search(name)})
        if risky:
            store.pause(username, "needs_review")
            self.once((url, "approval"), f"paused {username}'s continuation campaign: approval or permission control is visible ({', '.join(risky[:3])})")
            return True
        documents = getattr(self.chrome, "documents", None)
        if callable(documents):
            chat_docs = [(page, address) for page, address in documents(hwnd) if on_page(address, self.chat_pages)]
            if len(chat_docs) > 1:
                store.pause(username, "needs_review")
                self.once((hwnd, "multiple-chat-tabs"), f"paused {username}'s continuation campaign: multiple AI chat tabs share this Chrome window")
                return True
        now = time.time()
        slot = (hwnd, url)
        stop_visible = any(name.startswith("stop") for _, name, _ in buttons)
        if stop_visible:
            self.campaign_busy_at[slot] = now
            return True
        if slot not in self.campaign_busy_at:
            return True                              # never prompt a chat that was already quiet when monitoring began
        if any(enabled and name in CONTINUE for _, name, enabled in buttons):
            return True                              # a cut-off response must be continued before the next prompt
        if any(enabled and SEND.match(name) for _, name, enabled in buttons):
            return True                              # preserve a pre-existing unsent draft
        blocked = self.chrome.blocked(doc, url)
        if blocked:
            store.pause(username, "limited" if blocked == "limit" else "blocked")
            self.once((url, blocked), f"paused {username}'s continuation campaign: the page shows a {blocked} screen")
            return True
        if idle_seconds() < 60:
            return True
        target = snapshot["targets"][username]
        if now - self.campaign_busy_at[slot] < max(6, int(target.get("delay_seconds", 0))):
            return True
        response_key = f"{hwnd}|{url}|{self.campaign_busy_at[slot]:.3f}"
        prompt = store.claim(username, response_key, now=now)
        if prompt is None:
            return True
        outcome = wake_all.send_to(hwnd, prompt.replace("{agent}", username))
        store.finish(username, response_key, outcome, now=now)
        note(f"{username}: continuation campaign {target.get('sent', 0) + (1 if outcome == 'started' else 0)}/{target.get('max_sends', 0)} — {outcome}")
        return True

    def nudge(self, hwnd, doc, url, buttons, modes) -> None:
        now = time.time()
        if any(name.startswith("stop") for _, name, _ in buttons):       # "Stop response": still working
            self.busy_at[url] = now
            self.nudged[url] = 0                  # a new response permits exactly one next-task prompt
            return
        if url not in self.busy_at:
            return                                # never nudge a tab that was already quiet when we started
        if self.nudged.get(url, 0):
            return                                # wait for the next observed response; never nag every minute
        if now - self.busy_at[url] < modes["nudge_minutes"] * 60:
            return
        if (modes["nudge_max"] and self.nudged.get(url, 0) >= modes["nudge_max"]) or idle_seconds() < 60:
            return                                # optional lifetime cap, or the owner is at the PC
        if any(enabled and SEND.match(name) for _, name, enabled in buttons):
            return                                # there is an unsent draft in the box
        if not self.agent_window(hwnd):
            self.once((url, "owner"), "did not nudge a chat: its Chrome profile is not bound to an agent")
            return
        if self.stopped(doc, url):
            return
        from . import wake_all
        outcome = wake_all.send_to(hwnd, modes["nudge_text"])
        if outcome == "started":
            self.nudged[url] = 1
        note(f"a chat response finished; continuation prompt {'sent' if outcome == 'started' else 'not sent'}: {outcome}")

    def pictures(self) -> None:
        """Click a taught button, only where it shows inside an AI chat window."""
        templates = sorted(POPUPS.glob("*.png"))
        if not templates or idle_seconds() < 10:  # do not fight the owner for the mouse
            return
        from PIL import Image, ImageGrab
        physical_pixels()
        screen = ImageGrab.grab().convert("L")
        taught = [(path, Image.open(path).convert("L")) for path in templates]
        for hwnd in self.windows():
            for doc, _ in self.chrome.documents(hwnd):
                left, top, right, bottom = self.chrome.area(doc)
                left, top = max(left, 0), max(top, 0)
                right, bottom = min(right, screen.width), min(bottom, screen.height)
                if right <= left or bottom <= top:
                    continue                      # minimised, or on another monitor
                page = screen.crop((left, top, right, bottom))
                for path, picture in taught:
                    spot = find_picture(page, picture)
                    if spot and self.click_picture(hwnd, path, left + spot[0], top + spot[1]):
                        return                    # one click a round: the screen has changed

    def click_picture(self, hwnd, path, x: int, y: int) -> bool:
        now, key = time.time(), (hwnd, path.name)
        times = self.clicks[key] = [t for t in self.clicks.get(key, []) if now - t < 3600]
        if len(times) >= PICTURES_AN_HOUR or (times and now - times[-1] < PICTURE_GAP):
            return False
        why = refusal(self.chrome, x, y)
        if why:
            self.once((key, why), f"did not click a taught picture ({path.stem}): {why}")
            return False
        with input_lock.held() as mine:
            if not mine:
                return False
            click(x, y)
        times.append(now)
        note(f"clicked a taught picture ({path.stem})")
        return True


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


def watcher_should_run(modes: dict, campaigns_enabled: bool = False) -> bool:
    """The campaign scheduler is independent of the legacy global Continue/Nudge switches."""
    return bool(modes.get("continue") or modes.get("popups") or modes.get("nudge") or campaigns_enabled)


def watch_forever(interval: float = 4.0) -> None:
    lock = watcher = None
    campaigns = CampaignStore()
    while True:
        time.sleep(interval)
        modes = load_modes()
        campaigns_enabled = bool(campaigns.snapshot().get("enabled"))
        if HOLD_FILE.exists() or not watcher_should_run(modes, campaigns_enabled):
            continue                              # costs nothing while everything is off
        lock = lock or _leader_lock()
        if lock is None:
            continue
        try:
            watcher = watcher or Watcher(recover_inflight=True)
            with watcher.chrome.com():
                watcher.tick(modes)
        except Exception as exc:
            note(f"automation problem: {type(exc).__name__}: {exc}"[:200])
            time.sleep(20)


def start_watcher() -> threading.Thread:
    thread = threading.Thread(target=watch_forever, daemon=True, name="automizer-watcher")
    thread.start()
    return thread
