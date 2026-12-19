"""Fake desktop for tests and for trying the server on any OS. Records every call."""
from __future__ import annotations

from PIL import Image, ImageDraw

from .base import Backend, Win


class DryBackend(Backend):
    def __init__(self):
        self.calls: list[tuple] = []
        self.clip = ""
        self.fg = 100
        self.wins = [
            Win(100, "Claude - Google Chrome", "Chrome_WidgetWin_1", False, (0, 0, 1920, 1080)),
            Win(200, "Notepad", "Notepad", False, (100, 100, 800, 600)),
            Win(300, "KeePass - Vault", "WindowsForms", False, (200, 200, 900, 700)),
        ]

    def _rec(self, *a):
        self.calls.append(a)

    def monitors(self): return [(0, 0, 1920, 1080), (1920, 0, 1280, 1024)]

    def screen_size(self):
        _, _, w, h = self.monitor_rect()
        return (w, h)

    def screenshot(self, region=None):
        w, h = (region[2], region[3]) if region else self.screen_size()
        img = Image.new("RGB", (w, h), (30, 34, 40))
        ImageDraw.Draw(img).text((20, 20), f"dry-run screen (monitor {self.monitor_index})", fill=(255, 255, 255))
        self._rec("screenshot", region)
        return img

    def move(self, x, y, duration=0.0): self._rec("move", x, y)
    def click(self, x, y, button="left", clicks=1): self._rec("click", x, y, button, clicks)
    def drag(self, x1, y1, x2, y2, duration=0.3): self._rec("drag", x1, y1, x2, y2)
    def scroll(self, amount, x=None, y=None): self._rec("scroll", amount, x, y)
    def type_text(self, text): self._rec("type", text)
    def press(self, combo): self._rec("press", combo)

    def list_windows(self): return list(self.wins)
    def foreground(self): return next((w for w in self.wins if w.handle == self.fg), None)

    def focus(self, handle):
        self.fg = handle
        self._rec("focus", handle)

    def minimize(self, handle):
        for w in self.wins:
            if w.handle == handle:
                w.minimized = True
        self._rec("minimize", handle)

    def restore(self, handle):
        for w in self.wins:
            if w.handle == handle:
                w.minimized = False
        self._rec("restore", handle)

    def maximize(self, handle):
        left, top, width, height = self.monitor_rect()
        for w in self.wins:
            if w.handle == handle:
                w.minimized = False
                w.rect = (left, top, left + width, top + height)
        self._rec("maximize", handle)
        return True

    def clipboard_get(self): return self.clip

    # Stands in for a Chrome with several profiles: window 100 belongs to the profile "Rajaneesh".
    profile_suffixes = {100: "Rajaneesh"}

    def window_accessible_name(self, handle):
        title = next((w.title for w in self.wins if w.handle == handle), "")
        suffix = self.profile_suffixes.get(handle)
        return f"{title} - {suffix}" if suffix else title

    def ui_controls(self, handle, max_items=120, max_depth=12):
        self._rec("ui_controls", handle)
        if handle != 200:
            return []
        return [{"depth": 1, "type": "MenuBar", "name": "Application", "id": "MenuBar", "rect": (100, 130, 800, 160), "enabled": True},
                {"depth": 2, "type": "MenuItem", "name": "File", "id": "", "rect": (110, 130, 150, 160), "enabled": True},
                {"depth": 1, "type": "Edit", "name": "Text Editor", "id": "15", "rect": (100, 160, 800, 580), "enabled": True},
                {"depth": 1, "type": "Button", "name": "Save", "id": "", "rect": (700, 560, 780, 590), "enabled": False}][:max_items]
    def clipboard_set(self, text): self.clip = text