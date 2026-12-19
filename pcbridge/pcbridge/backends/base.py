"""What the tools need from a platform. Add a LinuxBackend later by implementing this."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Win:
    handle: int
    title: str
    cls: str
    minimized: bool
    rect: tuple  # left, top, right, bottom


def clean_control_name(name: str) -> str:
    """Drop icon-font glyphs (Unicode private-use area, e.g. Segoe Fluent Icons '\\ue827') and squeeze whitespace."""
    kept = "".join(ch for ch in (name or "") if not 0xE000 <= ord(ch) <= 0xF8FF)
    return " ".join(kept.split())


class ControlList(list):
    """What ui_controls() returns: the controls, plus how many errors were hit while reading them."""
    errors: int = 0


def visible_in(rect, bounds) -> bool:
    """True if rect's centre lies inside bounds (both left, top, right, bottom). Catches controls UIA does not flag as
    offscreen but that are scrolled out of view (e.g. Notepad tabs at negative x)."""
    cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
    return bounds[0] <= cx < bounds[2] and bounds[1] <= cy < bounds[3]


def walk_bounds(uia_rect, window_rect):
    """Rectangle that decides which controls count as inside a window: the union of UI Automation's root rect and the
    window's own rect from Windows. Qt windows report a root rect for the client area only, which used to drop the
    title-bar buttons (minimize, maximize, close). Either rect may be missing or empty; None when neither is usable."""
    usable = [tuple(r) for r in (uia_rect, window_rect) if r and r[2] > r[0] and r[3] > r[1]]
    if not usable:
        return None
    return (min(r[0] for r in usable), min(r[1] for r in usable), max(r[2] for r in usable), max(r[3] for r in usable))


class Backend:
    monitor_index = 1   # 1-based, like mss: 1 = primary
    # screen
    def monitors(self) -> list[tuple[int, int, int, int]]:
        """(left, top, width, height) in physical pixels for monitor 1, 2, ... (index 0 of the list is monitor 1)."""
        raise NotImplementedError

    def set_monitor(self, index: int):
        """Choose which monitor screenshots and clicks refer to. Raises ValueError for a number that does not exist."""
        n = len(self.monitors())
        if not 1 <= index <= n:
            raise ValueError(f"monitor must be between 1 and {n}")
        self.monitor_index = index

    def monitor_rect(self) -> tuple[int, int, int, int]:
        return self.monitors()[self.monitor_index - 1]

    def screen_size(self) -> tuple[int, int]: raise NotImplementedError
    def screenshot(self, region=None) -> "PIL.Image.Image": raise NotImplementedError   # noqa: F821
    # mouse
    def move(self, x: int, y: int, duration: float = 0.0): raise NotImplementedError
    def click(self, x: int, y: int, button: str = "left", clicks: int = 1): raise NotImplementedError
    def drag(self, x1: int, y1: int, x2: int, y2: int, duration: float = 0.3): raise NotImplementedError
    def scroll(self, amount: int, x: int | None = None, y: int | None = None): raise NotImplementedError
    # keyboard
    def type_text(self, text: str): raise NotImplementedError
    def press(self, combo: str): raise NotImplementedError
    # windows
    def list_windows(self) -> list[Win]: raise NotImplementedError
    def foreground(self) -> Win | None: raise NotImplementedError
    def focus(self, handle: int): raise NotImplementedError
    def minimize(self, handle: int): raise NotImplementedError
    def restore(self, handle: int): raise NotImplementedError
    def maximize(self, handle: int) -> bool:
        """Maximize a window (a minimized one comes back maximized). False when Windows leaves it as it is, which
        happens for fixed-size windows such as dialogs."""
        raise NotImplementedError
    def ui_controls(self, handle: int, max_items: int = 120, max_depth: int = 12) -> list[dict]:
        """Named controls of a window: dicts with depth, type, name, id, rect (desktop pixels), enabled."""
        raise NotImplementedError
    def window_accessible_name(self, handle: int) -> str:
        """The name assistive tech sees for a window. For Chrome it carries the profile ('... - Google Chrome - Rajaneesh'),
        which the plain window title does not. Falls back to the plain title."""
        return next((w.title for w in self.list_windows() if w.handle == handle), "")
    def elevation_blocks(self, handle: int) -> bool:
        """True when the window runs as administrator and this process does not: the system then hides its controls
        from us and blocks our clicks and typing."""
        return False
    # clipboard
    def clipboard_get(self) -> str: raise NotImplementedError
    def clipboard_set(self, text: str): raise NotImplementedError