"""Global hotkeys (Windows). Physical keys only: injected keystrokes, including our own typing, are ignored.

trigger  -> remember where you were, jump to the Claude window, pause the agent while you type
Enter    -> (physical, no Shift, Claude window focused) send you back, agent resumes
Esc      -> same, but treated as cancel
panic    -> emergency stop, reset -> clear it (both configurable: hotkeys.panic / hotkeys.reset, see hotkey_spec.py)
"""
from __future__ import annotations

import threading

from pynput import keyboard

from .backends import winapi
from .hotkey_spec import ALT, CTRL, LWIN, MEDIA_VKS, MOD_VKS, RWIN, SHIFT, Combo, resolve

WM_KEYDOWN, WM_SYSKEYDOWN, WM_KEYUP, WM_SYSKEYUP = 0x100, 0x104, 0x101, 0x105
LLKHF_INJECTED = 0x10
VK = {"enter": 0x0D, "esc": 0x1B, "space": 0x20, "f23": 0x86}
PROMPT_PAUSE_REASON = "user is typing a prompt"


class Hotkeys:
    def __init__(self, cfg, ctx):
        self.cfg, self.ctx = cfg.hotkeys, ctx
        self.down: set[int] = set()
        self._swallow_up: set[int] = set()       # media keys whose key-down we swallowed: swallow the key-up too
        self.claude_hwnd = 0
        self._why = ""
        self.prev_hwnd = 0
        self.prompt_mode = False
        self._prompt_owns_pause = False
        self.listener: keyboard.Listener | None = None
        self.panic_combo, self.reset_combo = self._load_combos()

    # ---- helpers ----------------------------------------------------------------
    def _held(self, group) -> bool:
        return bool(self.down & group)

    def _load_combos(self) -> tuple[Combo, Combo]:
        """The emergency keys from the config. A setting that does not work must never leave you without a stop key:
        say so loudly and use the defaults."""
        panic, reset, problem = resolve(self.cfg)
        if problem:
            self._report(f"hotkeys.panic / hotkeys.reset not usable ({problem}). "
                         f"Using {panic.pretty()} and {reset.pretty()} instead")
        return panic, reset

    def _combo_down(self, combo: Combo, vk: int) -> bool:
        return vk in combo.vks and all(self._held(MOD_VKS[m]) for m in combo.mods)

    def _safety_action(self, vk: int):
        """Reset first: with the default keys it is panic's chord plus Shift (hotkey_spec.check_pair guarantees that
        a reset sharing panic's key always has more modifiers)."""
        if self._combo_down(self.reset_combo, vk):
            return self.ctx.safety.reset
        if self._combo_down(self.panic_combo, vk):
            return self.ctx.safety.panic
        return None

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
    def _release_prompt_pause(self):
        """Resume only the pause created by this prompt, never a pre-existing/new owner pause."""
        if not self._prompt_owns_pause:
            return
        self._prompt_owns_pause = False
        if self.ctx.safety.paused and self.ctx.safety._pause_reason == PROMPT_PAUSE_REASON:
            self.ctx.safety.resume()

    def _open_prompt(self):
        if self.prompt_mode:
            return
        hwnd = self._find_claude()
        if not hwnd:
            self._report(self._why or "Claude window not found (open claude.ai in Chrome)")
            return
        fg = winapi.foreground_handle()
        previous = self.prev_hwnd
        if fg != hwnd:
            self.prev_hwnd = fg
        self._prompt_owns_pause = not self.ctx.safety.paused
        if self._prompt_owns_pause:
            self.ctx.safety.pause(PROMPT_PAUSE_REASON)
        try:
            winapi.focus(hwnd)
            if winapi.foreground_handle() != hwnd:
                raise OSError("Windows did not make the selected Claude window foreground")
        except Exception as exc:
            self.prompt_mode = False
            self._release_prompt_pause()
            if fg and fg != hwnd and winapi.user32.IsWindow(fg):
                try:
                    winapi.focus(fg)
                except Exception:
                    pass
            self.prev_hwnd = previous
            self._report(f"Could not open the Claude prompt window: {type(exc).__name__}: {exc}")
            return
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
            self._release_prompt_pause()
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
            if vk in self._swallow_up:               # key-up of a media key we swallowed: no half keypress for the player
                self._swallow_up.discard(vk)
                self.listener.suppress_event()
            if vk == VK["f23"] and self.cfg.trigger == "copilot":
                self.listener.suppress_event()   # swallow the matching key-up too
            return True

        first_press = vk not in self.down
        self.down.add(vk)
        if not first_press:                  # key auto-repeat
            if vk in self._swallow_up:
                self.listener.suppress_event()
            return True

        stop = self._safety_action(vk)
        if stop:                             # emergency keys come first, so no other setting can shadow them
            stop()
            if vk in MEDIA_VKS:
                self._swallow_up.add(vk)
                self.listener.suppress_event()   # a media key: keep the player from reacting as well
            return True

        if self._is_trigger(vk):
            if self.prompt_mode:
                self._spawn(self._close_prompt, False)
            else:
                self._spawn(self._open_prompt)
            self.listener.suppress_event()   # keep Windows from launching the Copilot app
        elif self.prompt_mode and winapi.foreground_handle() == self.claude_hwnd:
            if vk == VK["enter"] and not self._held(SHIFT):
                self._spawn(self._close_prompt, True, delay=0.12)   # let Chrome receive the Enter first
            elif vk == VK["esc"]:
                self._spawn(self._close_prompt, False)
        return True

    def start(self):
        print(f"[pcbridge hotkey] emergency stop: {self.panic_combo.pretty()}, reset: {self.reset_combo.pretty()}", flush=True)
        self.listener = keyboard.Listener(win32_event_filter=self._filter)
        self.listener.daemon = True
        self.listener.start()