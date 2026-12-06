"""Global hotkeys (Windows). Physical keys only: injected keystrokes, including our own typing, are ignored.

trigger  -> remember where you were, jump to the Claude window, pause the agent while you type
Enter    -> (physical, no Shift, Claude window focused) send you back, agent resumes
Esc      -> same, but treated as cancel
panic    -> emergency stop, reset -> clear it
"""
from __future__ import annotations

import threading

from pynput import keyboard

from .backends import winapi

WM_KEYDOWN, WM_SYSKEYDOWN, WM_KEYUP, WM_SYSKEYUP = 0x100, 0x104, 0x101, 0x105
LLKHF_INJECTED = 0x10
VK = {"enter": 0x0D, "esc": 0x1B, "space": 0x20, "pause": 0x13, "f23": 0x86}
LWIN, RWIN = 0x5B, 0x5C
SHIFT, CTRL, ALT = {0xA0, 0xA1, 0x10}, {0xA2, 0xA3, 0x11}, {0xA4, 0xA5, 0x12}


class Hotkeys:
    def __init__(self, cfg, ctx):
        self.cfg, self.ctx = cfg.hotkeys, ctx
        self.down: set[int] = set()
        self.claude_hwnd = 0
        self._why = ""
        self.prev_hwnd = 0
        self.prompt_mode = False
        self.listener: keyboard.Listener | None = None

    # ---- helpers ----------------------------------------------------------------
    def _held(self, group) -> bool:
        return bool(self.down & group)

    def _is_trigger(self, vk) -> bool:
        if self.cfg.trigger == "copilot":
            return vk == VK["f23"] and bool(self.down & {LWIN, RWIN}) and self._held(SHIFT)
        return vk == VK["space"] and self._held(CTRL) and self._held(ALT)

    def _report(self, msg: str):
        """Hotkey problems must be visible: console line + low beep (no overlay yet)."""
        print(f"[pcbridge hotkey] {msg}", flush=True)
        try:
            import winsound
            winsound.Beep(300, 200)
        except Exception:
            pass
        self.ctx.bus.publish("error", tool="hotkey", error=msg)

    def _find_claude(self) -> int:
        """Pick the one Claude window and pin it.

        Several Chrome windows can match "Claude" (one per chat), so never guess:
        - pressing the trigger while a Claude window is focused pins that one;
        - otherwise use the pinned window if it still exists;
        - otherwise pin the only match, or ask the user to focus the right one first.
        """
        needle = self.cfg.window_title_match.lower()
        self._why = ""
        matches = [hwnd for hwnd, title, cls, _min, _rect in winapi.enum_windows()
                   if cls == self.cfg.window_class and needle in title.lower()]
        fg = winapi.foreground_handle()
        if fg in matches and not self.prompt_mode:
            self._pin(fg)
            return fg
        if self.claude_hwnd and winapi.user32.IsWindow(self.claude_hwnd):
            return self.claude_hwnd
        if len(matches) == 1:
            self._pin(matches[0])
            return self.claude_hwnd
        if len(matches) > 1:
            self._why = "Several Claude windows are open: click the one you want, then press the trigger once to pin it"
        return 0

    # ---- pinned window (shown in the overlay tray menu) ---------------------------------
    def _title_of(self, hwnd: int) -> str:
        for h, title, *_ in winapi.enum_windows():
            if h == hwnd:
                return title
        return ""

    def _pin(self, hwnd: int):
        if hwnd != self.claude_hwnd:
            self.claude_hwnd = hwnd
            self.ctx.bus.publish("pin", **self.pin_info())

    def pin_info(self) -> dict:
        ok = bool(self.claude_hwnd) and bool(winapi.user32.IsWindow(self.claude_hwnd))
        return {"hwnd": self.claude_hwnd if ok else 0, "title": self._title_of(self.claude_hwnd) if ok else ""}

    def forget_pin(self):
        """Drop the pinned window; the next trigger press from a focused Claude window pins again."""
        self.claude_hwnd = 0
        self.ctx.bus.publish("pin", hwnd=0, title="")

    # ---- actions (run on worker threads: a keyboard hook must return in a few ms) -----
    def _open_prompt(self):
        hwnd = self._find_claude()
        if not hwnd:
            self._report(self._why or "Claude window not found (open claude.ai in Chrome)")
            return
        fg = winapi.foreground_handle()
        self.prev_hwnd = fg if fg != hwnd else self.prev_hwnd
        self.ctx.safety.pause("user is typing a prompt")
        winapi.focus(hwnd)
        self.prompt_mode = True
        self.ctx.bus.publish("prompt_open", hwnd=hwnd)

    def _close_prompt(self, sent: bool):
        if not self.prompt_mode:
            return
        self.prompt_mode = False
        try:
            if self.cfg.return_mode == "minimize" or not self.prev_hwnd \
                    or not winapi.user32.IsWindow(self.prev_hwnd):
                winapi.minimize(self.claude_hwnd)
            else:
                winapi.focus(self.prev_hwnd)
        finally:
            self.ctx.safety.resume()
            self.ctx.bus.publish("prompt_closed", sent=sent)

    def _spawn(self, fn, *a, delay=0.0):
        t = threading.Timer(delay, fn, a)
        t.daemon = True
        t.start()

    # ---- the hook -----------------------------------------------------------------
    def _filter(self, msg, data) -> bool:
        if data.flags & LLKHF_INJECTED:
            return True                      # synthetic key (ours or anyone's): never a hotkey
        vk, is_down = data.vkCode, msg in (WM_KEYDOWN, WM_SYSKEYDOWN)

        if not is_down:
            self.down.discard(vk)
            if vk == VK["f23"] and self.cfg.trigger == "copilot":
                self.listener.suppress_event()   # swallow the matching key-up too
            return True

        first_press = vk not in self.down
        self.down.add(vk)
        if not first_press:                  # key auto-repeat
            return True

        if self._is_trigger(vk):
            if self.prompt_mode:
                self._spawn(self._close_prompt, False)
            else:
                self._spawn(self._open_prompt)
            self.listener.suppress_event()   # keep Windows from launching the Copilot app
        elif vk == VK["pause"] and self._held(CTRL) and self._held(ALT):
            (self.ctx.safety.reset if self._held(SHIFT) else self.ctx.safety.panic)()
        elif self.prompt_mode and winapi.foreground_handle() == self.claude_hwnd:
            if vk == VK["enter"] and not self._held(SHIFT):
                self._spawn(self._close_prompt, True, delay=0.12)   # let Chrome receive the Enter first
            elif vk == VK["esc"]:
                self._spawn(self._close_prompt, False)
        return True

    def start(self):
        self.listener = keyboard.Listener(win32_event_filter=self._filter)
        self.listener.daemon = True
        self.listener.start()