"""Remove the old Automizer connector and add the new one for every Claude and ChatGPT agent's Chrome profile.

Shared by reconnect_connectors.py (command line), the reconnect_connectors MCP tool and the app's Home page.
It uses the pages' own buttons through UI Automation and never closes a window.
"""
from __future__ import annotations

import json
import threading
import time
import tomllib
import urllib.request
from pathlib import Path

from . import input_lock
from .automation import CONTROL_TYPE, Chrome
from .wake_all import WindowsOps

NAME = "Automizer"
BUTTON, CHECK, COMBO, EDIT, LINK, LISTITEM, MENUITEM, TEXT = 50000, 50002, 50003, 50004, 50005, 50007, 50011, 50020
PRESSABLE = (BUTTON, LINK, MENUITEM, LISTITEM)
HERE = Path(__file__).resolve().parents[1]


class Skip(Exception):
    pass


def agents():
    try:
        settings = tomllib.loads((HERE / "pcbridge.toml").read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        settings = {}
    path = HERE / settings.get("data_dir", "pcbridge_data") / "agents" / "accounts.json"
    out = []
    for a in json.loads(path.read_text(encoding="utf-8-sig")).values():
        site = {"anthropic": "claude", "openai": "chatgpt"}.get(a.get("provider"))
        if site and a.get("chrome_profile_dir"):
            out.append((a["chrome_profile_dir"], a.get("chrome_profile_name", ""), site, a.get("username", "")))
    return sorted(out, key=lambda x: (x[1], x[2]))


def pick(names=(), sites=()):
    wanted = {n.casefold() for n in names}
    return [a for a in agents() if a[2] in (sites or ("claude", "chatgpt"))
            and (not wanted or a[1].casefold() in wanted or a[3].casefold() in wanted)]


def check_url(url: str) -> str:
    """Why this address must not be used, or '' when an MCP server answers there."""
    if not url.startswith("https://") or not url.endswith("/mcp"):
        return "That is not a connector address (https://.../mcp)."
    hello = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                        "clientInfo": {"name": "automizer-check", "version": "1"}}}
    request = urllib.request.Request(url, json.dumps(hello).encode(), {
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
        "ngrok-skip-browser-warning": "1"})
    try:
        with urllib.request.urlopen(request, timeout=20) as reply:
            return "" if reply.status == 200 else f"The server answered {reply.status}."
    except Exception as exc:
        return f"No server answers at that address ({type(exc).__name__}). Is Automizer and its tunnel running?"


def configured_url() -> str:
    from . import config
    return config.connector_url(config.load(HERE / "pcbridge.toml"))


class Page:
    def __init__(self, chrome, ops, hwnd):
        self.chrome, self.ops, self.hwnd = chrome, ops, hwnd

    def doc(self):
        pages = self.chrome.documents(self.hwnd)
        return pages[0] if pages else (None, "")

    def all(self, kinds, match, dialog=False):
        doc, _ = self.doc()
        if doc is None:
            return []
        roots = self.chrome.dialogs(doc) if dialog else [doc]
        return [e for r in roots for k in kinds for e in self.chrome.find(r, CONTROL_TYPE, k)
                if match((e.CurrentName or "").strip())]

    def wait(self, name, kinds=PRESSABLE, seconds=30, dialog=False, starts=False):
        match = (lambda n: n.startswith(name)) if starts else (lambda n: n == name)
        end = time.time() + seconds
        while time.time() < end:
            found = self.all(kinds, match, dialog)
            if found:
                return found[-1]
            time.sleep(1)
        return None

    def press(self, name, **kw):
        element = self.wait(name, **kw)
        if element is None:
            raise Skip(f"'{name}' not found")
        if not self.chrome.press(element):
            try:
                self.chrome.control(element).GetPattern(10005).Expand()        # menu buttons
            except Exception:
                raise Skip(f"could not press '{name}'")
        time.sleep(1.5)

    def fill(self, name, value):
        box = self.wait(name, kinds=(EDIT,))
        if box is None:
            raise Skip(f"field '{name}' not found")
        self.chrome.control(box).GetPattern(10002).SetValue(value)
        time.sleep(0.5)

    def front(self):
        if not self.ops.foreground(self.hwnd):
            raise Skip("could not bring the window to the front")

    def go(self, url):
        self.front()
        self.ops._combo(0x11, 0x4C)                  # Ctrl+L
        time.sleep(0.5)
        root = self.chrome.auto.ControlFromHandle(self.hwnd)
        bar = [e for e in self.chrome.find(root.Element, CONTROL_TYPE, EDIT)
               if e.CurrentName == "Address and search bar"]
        if not bar:
            raise Skip("no address bar")
        self.chrome.control(bar[0]).GetPattern(10002).SetValue(url)
        time.sleep(0.5)
        self.front()
        self.ops.enter()
        time.sleep(4)


def claude(page, url):
    page.go("https://claude.ai/plugins")
    if page.wait("Add", kinds=(BUTTON,)) is None:
        raise Skip("plugins page did not open (signed out?)")
    time.sleep(3)
    removed = 0
    while removed < 5 and page.wait(f"More actions for {NAME}", kinds=(BUTTON,), seconds=3, starts=True):
        page.press(f"More actions for {NAME}", starts=True)
        page.press("Remove", kinds=(MENUITEM,))
        page.press("Delete", kinds=(BUTTON,))
        removed += 1
        time.sleep(3)
    page.press("Add", kinds=(BUTTON,))
    page.press("Add custom connector")
    page.fill("Server URL", url)
    page.press("Continue", kinds=(BUTTON,))
    if page.wait("Name", kinds=(EDIT,)) is None:
        raise Skip("step 2 did not open")
    time.sleep(2)                                    # sign-in detection
    page.fill("Name", NAME)
    if page.wait("No sign-in", kinds=(TEXT,), seconds=10) is None:
        raise Skip("'No sign-in' was not detected; finish this one by hand")
    page.press("Add", kinds=(BUTTON,))
    if page.wait("Connected", kinds=(TEXT,), seconds=25) is None:
        if page.wait("Connect", kinds=(BUTTON,), seconds=3) is not None:
            page.press("Connect", kinds=(BUTTON,))
        if page.wait("Connected", kinds=(TEXT,), seconds=20) is None:
            raise Skip("added, but not showing Connected: check it")
    return f"removed {removed}, added, connected"


def chatgpt(page, url):
    removed = 0
    while removed < 5:
        page.go("https://chatgpt.com/settings/plugins-settings")
        if page.wait("Browse directory", kinds=(BUTTON,)) is None:
            raise Skip("plugin settings did not open (signed out?)")
        if not page.wait(NAME, kinds=(LINK,), seconds=5, starts=True):
            break
        page.press(NAME, kinds=(LINK,), starts=True)
        page.press("Delete app", kinds=(BUTTON,))
        page.press("Delete app", kinds=(BUTTON,), dialog=True)
        for _ in range(40):                          # deleting can take a while
            time.sleep(1)
            if page.doc()[1].rstrip("/").endswith("plugins-settings"):
                break
        else:
            raise Skip("delete did not finish")
        removed += 1
    page.go("https://chatgpt.com/plugins")
    page.press("Add", kinds=(BUTTON,))
    page.press("Add custom MCP server")
    page.fill("Name", NAME)
    page.fill("Server URL", url)
    combo = page.wait("Authentication", kinds=(COMBO,))
    if combo is None:
        raise Skip("no Authentication list")
    page.chrome.control(combo).GetPattern(10005).Expand()
    time.sleep(1.5)
    item = page.wait("No authentication", kinds=(LISTITEM,), seconds=5)
    if item is None:
        raise Skip("no 'No authentication' choice")
    page.front()
    rect = item.CurrentBoundingRectangle
    page.chrome.auto.Click((rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2)
    time.sleep(1)
    box = page.wait("I understand", kinds=(CHECK,), starts=True)
    if box is None:
        raise Skip("no risk checkbox")
    toggle = page.chrome.control(box).GetPattern(10015)
    if toggle.ToggleState == 0:
        toggle.Toggle()
        time.sleep(1)
    page.press("Create as a plugin", kinds=(BUTTON,))
    for _ in range(40):
        time.sleep(1)
        if not page.all((BUTTON,), lambda n: n == "Create as a plugin"):
            break
    else:
        raise Skip("the dialog did not close: check the message in it")
    time.sleep(3)
    for label in ("Install", "Connect", f"Connect {NAME}"):      # some accounts ask once more
        if page.wait(label, kinds=(BUTTON,), seconds=3):
            page.press(label, kinds=(BUTTON,))
    time.sleep(3)
    page.go("https://chatgpt.com/settings/plugins-settings")
    if page.wait(NAME, kinds=(LINK,), seconds=20, starts=True) is None:
        raise Skip("added, but not listed in plugin settings: check it")
    return f"removed {removed}, added, listed"


def run(url, todo, results, should_stop=lambda: False, say=lambda line: None):
    """Go through `todo` one by one. Appends a line per agent to `results`."""
    def done(line):
        results.append(line)
        say(line)

    problem = check_url(url)
    if problem:
        done(f"Nothing was changed. {problem}")
        return
    chrome = Chrome()
    ops = WindowsOps(lambda text: None)
    windows = {}
    with chrome.com(), input_lock.held() as mine:
        if not mine:
            done(f"Nothing was changed: {input_lock.BUSY}")
            return
        for folder, name, site, _ in todo:
            if should_stop():
                done("Stopped: the rest were not touched.")
                break
            try:
                if folder not in windows:
                    before = ops.chrome_windows()
                    ops.launch(folder, "https://claude.ai/plugins" if site == "claude" else "https://chatgpt.com/plugins")
                    for _ in range(40):
                        time.sleep(0.5)
                        new = ops.chrome_windows() - before
                        if new:
                            windows[folder] = ops.pick_new(new)
                            break
                    else:
                        raise Skip("Chrome window did not appear")
                    time.sleep(5)
                outcome = (claude if site == "claude" else chatgpt)(Page(chrome, ops, windows[folder]), url)
            except Skip as why:
                outcome = f"SKIPPED: {why}"
            except Exception as exc:
                outcome = f"FAILED: {type(exc).__name__}: {exc}"[:200]
            done(f"{name:18} {site:8} {outcome}")
    (HERE / "reconnect_report.txt").write_text("\n".join(results) + "\n", encoding="utf-8")


class Runner:
    """One background reconnect run at a time."""

    def __init__(self):
        self.results, self.total, self.thread = [], 0, None
        self.cancel = threading.Event()

    def busy(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def start(self, url, todo, stopped=lambda: False) -> bool:
        if self.busy():
            return False
        self.cancel.clear()
        results = self.results = []
        self.total = len(todo)

        def work():
            try:
                run(url, todo, results, should_stop=lambda: self.cancel.is_set() or stopped())
            except Exception as exc:
                results.append(f"The run stopped: {type(exc).__name__}: {exc}"[:200])

        self.thread = threading.Thread(target=work, daemon=True)
        self.thread.start()
        return True

    def stop(self) -> None:
        self.cancel.set()

    def report(self) -> str:
        head = f"{'Running' if self.busy() else 'Finished'}: {len(self.results)} of {self.total} done."
        return "\n".join([head, *self.results])
