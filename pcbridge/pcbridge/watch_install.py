"""Macro: load the Agent Watch extension into each Chrome profile, one by one.

    python -m pcbridge.watch_install --list               show the profiles, touch nothing
    python -m pcbridge.watch_install --only "Profile 1"   one profile (repeatable)
    python -m pcbridge.watch_install                      every profile
    python -m pcbridge.watch_install --token MYCODE       keep a fixed link code ('random' to undo), then restart Automizer

Buttons are found by name (UI Automation), not by screen position. To stop: put the mouse in the top-left corner.
No code has to be entered: Automizer writes it into the extension's token.txt by itself.
"""
from __future__ import annotations

import argparse
import ctypes
import time
from ctypes import wintypes
from pathlib import Path

from . import chrome_profiles, input_lock, limit_switch, watch

NAME, TOGGLE, VALUE, INVOKE = 30005, 10015, 10002, 10000      # UI Automation ids
CTRL, ENTER, KEY_L = 0x11, 0x0D, 0x4C


class Stopped(Exception):
    pass


class Installer:
    def __init__(self):
        from . import wake_all
        from .automation import Chrome
        from .backends import winapi
        self.w, self.chrome = winapi, Chrome()
        self.ops = wake_all.WindowsOps(lambda text: None)

    def pause(self, seconds):
        time.sleep(seconds)
        point = wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
        if point.x <= 2 and point.y <= 2:
            raise Stopped()

    def wait(self, find, seconds=12):
        for _ in range(int(seconds * 2)):
            found = find()
            if found:
                return found
            self.pause(0.5)
        return None

    def named(self, hwnd, name):
        try:
            root = self.chrome.auto.ControlFromHandle(hwnd)
            found = self.chrome.find(root.Element, NAME, name) if root else []
            # a label and its switch share the name: take the switch (a button), else the first match
            return next((e for e in found if e.CurrentControlType == 50000), found[0] if found else None)
        except Exception:
            return None

    def click(self, element):
        control = self.chrome.control(element)
        for pattern, action in ((INVOKE, "Invoke"), (TOGGLE, "Toggle")):
            try:
                getattr(control.GetPattern(pattern), action)()
                return
            except Exception:
                pass
        control.Click(simulateMove=False)

    def dialog(self):
        """Chrome's folder picker, when it is the window in front."""
        hwnd = self.w.foreground_handle()
        info = self.w.window_info(hwnd)
        return hwnd if info and info[2] == "#32770" else None

    def one(self, profile, folder: Path) -> str:
        before = self.ops.chrome_windows()
        self.ops.launch(profile["dir"], "")
        new = self.wait(lambda: self.ops.chrome_windows() - before)
        if not new:
            return "its window did not appear"
        hwnd = self.ops.pick_new(new)
        self.pause(1.5)
        if not self.ops.foreground(hwnd):
            return "could not bring its window to the front"
        self.ops._combo(CTRL, KEY_L)
        self.pause(0.3)
        self.w.type_unicode("chrome://extensions")
        self.pause(0.3)
        if self.w.foreground_handle() != hwnd:
            return "focus moved; left as it is"
        self.ops.enter()
        if not self.wait(lambda: self.named(hwnd, "Developer mode")):
            return "the extensions page was not readable"
        result = "installed"
        if self.named(hwnd, "Agent Watch"):
            # Update makes Chrome read unpacked extensions from disk again, so an old copy picks up the new version
            if not self.named(hwnd, "Update"):
                self.click(self.named(hwnd, "Developer mode"))       # Update only shows in developer mode
            button = self.wait(lambda: self.named(hwnd, "Update"), 6)
            if not button:
                return "already installed, but no 'Update' button to reload it"
            self.click(button)
            self.pause(3)
            result = "already installed, pressed Update"
        else:
            if not self.named(hwnd, "Load unpacked"):
                self.click(self.named(hwnd, "Developer mode"))       # Load unpacked only shows in developer mode
            button = self.wait(lambda: self.named(hwnd, "Load unpacked"), 6)
            if not button:
                return "no 'Load unpacked' button (blocked by policy?)"
            self.click(button)
            picker = self.wait(self.dialog)
            if not picker:
                return "the folder window did not open"
            box = self.wait(lambda: self.named(picker, "Folder:"), 6)
            if not box:
                return "no path box in the folder window"
            edits = self.chrome.find(self.chrome.auto.ControlFromHandle(picker).Element, 30003, 50004)
            field = next((e for e in edits if e.CurrentName == "Folder:"), box)
            self.chrome.control(field).GetPattern(VALUE).SetValue(str(folder))
            self.pause(0.5)
            for _ in range(2):                  # the first press may only open the folder
                select = self.named(picker, "Select Folder")
                if not select or not self.w.window_info(picker):
                    break
                self.click(select)
                self.pause(1.5)
            if not self.wait(lambda: self.named(hwnd, "Agent Watch"), 10):
                return "chosen, but Agent Watch did not appear: check this window"
        if len(new) == 1:
            ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)     # close only the window opened here
        return result


def set_token(data_dir: Path, value: str) -> str:
    path = data_dir / "watch_token.txt"
    if value == "random":
        path.unlink(missing_ok=True)
        return "A new random code is made at each start again. Restart Automizer."
    if len(value) < 16 or any(c.isspace() for c in value):
        return "Use at least 16 characters with no spaces."
    data_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")
    return "Code saved. Restart Automizer to use it."


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--only", action="append", help="profile folder or name")
    parser.add_argument("--token")
    args = parser.parse_args(argv)
    if args.token:
        from .config import load
        print(set_token(Path(load().data_dir), args.token))
        return 0
    profiles = chrome_profiles.load_chrome_profiles()
    if args.only:
        wanted = {w.casefold() for w in args.only}
        profiles = [p for p in profiles if {p["dir"].casefold(), p["name"].casefold()} & wanted]
    if args.list or not profiles:
        print("\n".join(f"{p['dir']}: {p['name']}" for p in profiles) or "No such profile.")
        return 0
    if not (watch.EXTENSION / "manifest.json").is_file() or not limit_switch.find_chrome():
        print("The extension folder or Chrome was not found.")
        return 1
    with input_lock.held() as mine:
        if not mine:
            print(input_lock.BUSY)
            return 1
        import uiautomation
        with uiautomation.UIAutomationInitializerInThread():
            macro = Installer()
            for profile in profiles:
                try:
                    result = macro.one(profile, watch.EXTENSION)
                except Stopped:
                    print("Stopped: the mouse was put in the top-left corner.")
                    return 1
                except Exception as exc:
                    result = f"failed: {type(exc).__name__}: {exc}"[:200]
                print(f"{profile['name']}: {result}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
