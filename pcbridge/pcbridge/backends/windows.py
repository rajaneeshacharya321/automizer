from __future__ import annotations

import mss
import pyautogui
import pyperclip
from PIL import Image

from . import winapi
from .base import Backend, ControlList, Win, clean_control_name, visible_in, walk_bounds

pyautogui.PAUSE = 0
pyautogui.FAILSAFE = True   # slam the mouse into a screen corner to abort pyautogui actions


def _win(t) -> Win:
    return Win(handle=t[0], title=t[1], cls=t[2], minimized=t[3], rect=t[4])


class WindowsBackend(Backend):
    def __init__(self, cfg):
        winapi.set_dpi_aware()
        self.monitor_index = 1
        try:
            self.set_monitor(int(cfg.screen.monitor))
        except (ValueError, TypeError):
            pass                          # bad config value: stay on the primary monitor

    def monitors(self):
        with mss.mss() as sct:
            return [(m["left"], m["top"], m["width"], m["height"]) for m in sct.monitors[1:]]

    def screen_size(self):
        _, _, w, h = self.monitor_rect()
        return (w, h)

    def screenshot(self, region=None):
        with mss.mss() as sct:
            mon = sct.monitors[self.monitor_index]
            box = mon if region is None else {
                "left": mon["left"] + region[0], "top": mon["top"] + region[1],
                "width": region[2], "height": region[3]}
            shot = sct.grab(box)
            return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

    def _abs(self, x, y):
        with mss.mss() as sct:
            m = sct.monitors[self.monitor_index]
            return m["left"] + x, m["top"] + y

    def move(self, x, y, duration=0.0):
        pyautogui.moveTo(*self._abs(x, y), duration=duration)

    def click(self, x, y, button="left", clicks=1):
        ax, ay = self._abs(x, y)
        pyautogui.click(ax, ay, clicks=clicks, button=button)

    def drag(self, x1, y1, x2, y2, duration=0.3):
        pyautogui.moveTo(*self._abs(x1, y1))
        ax, ay = self._abs(x2, y2)
        pyautogui.dragTo(ax, ay, duration=duration, button="left")

    def scroll(self, amount, x=None, y=None):
        if x is not None and y is not None:
            pyautogui.moveTo(*self._abs(x, y))
        pyautogui.scroll(amount)

    def type_text(self, text):
        winapi.type_unicode(text)

    def press(self, combo):
        parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
        if not parts:
            raise ValueError("empty key combo")
        pyautogui.hotkey(*parts) if len(parts) > 1 else pyautogui.press(parts[0])

    def list_windows(self):
        return [_win(t) for t in winapi.enum_windows()]

    def foreground(self):
        h = winapi.foreground_handle()
        return _win(winapi.window_info(h)) if h else None

    def ui_controls(self, handle, max_items=120, max_depth=12):
        """Flat list of visible, named controls of a window via UI Automation (never reads edit-box contents).
        `.errors` on the result counts the controls it failed on (each skipped, with anything below it)."""
        import uiautomation as auto
        out = ControlList()
        with auto.UIAutomationInitializerInThread():
            root = auto.ControlFromHandle(handle)
            if not root:
                return out
            rb = root.BoundingRectangle
            uia_rect = (rb.left, rb.top, rb.right, rb.bottom) if rb.width() > 0 and rb.height() > 0 else None
            try:
                win_rect = winapi.window_info(handle)[4]
            except Exception:
                win_rect = None
            bounds = walk_bounds(uia_rect, win_rect)   # includes the title bar even when UIA's root rect is client-only
            stack = [(root, 0)]
            while stack and len(out) < max_items:
                ctl, depth = stack.pop()
                try:
                    kids = ctl.GetChildren() if depth < max_depth else []
                    if depth > 0:
                        r = ctl.BoundingRectangle
                        name = clean_control_name(ctl.Name)
                        rect = (r.left, r.top, r.right, r.bottom)
                        if ((name or ctl.AutomationId) and not ctl.IsOffscreen and r.width() > 0 and r.height() > 0
                                and (bounds is None or visible_in(rect, bounds))):
                            out.append({"depth": depth, "type": ctl.ControlTypeName.replace("Control", ""),
                                        "name": name[:80], "id": (ctl.AutomationId or "")[:40],
                                        "rect": rect, "enabled": bool(ctl.IsEnabled)})
                    stack.extend((k, depth + 1) for k in reversed(kids))
                except Exception:
                    out.errors += 1               # vanished mid-walk or refused: skip it, but say so
        return out

    def window_accessible_name(self, handle):
        """UI Automation name of the window (Chrome adds ' - <profile>' here). Falls back to the plain title."""
        try:
            import uiautomation as auto
            with auto.UIAutomationInitializerInThread():
                root = auto.ControlFromHandle(handle)
                name = clean_control_name(root.Name) if root else ""
                # Chrome puts the profile on a child pane ("... - Google Chrome - <account> (<profile>)"), not on the window.
                if root and name.endswith("Google Chrome"):
                    for child in root.GetChildren():
                        cname = clean_control_name(child.Name)
                        if " - Google Chrome - " in cname:
                            return cname
            if name:
                return name
        except Exception:
            pass
        return super().window_accessible_name(handle)

    def elevation_blocks(self, handle):
        return winapi.window_elevated(handle) is True and winapi.self_elevated() is False

    def focus(self, handle): winapi.focus(handle)
    def minimize(self, handle): winapi.minimize(handle)
    def restore(self, handle): winapi.restore(handle)
    def maximize(self, handle): return winapi.maximize(handle)
    def clipboard_get(self): return pyperclip.paste()
    def clipboard_set(self, text): pyperclip.copy(text)