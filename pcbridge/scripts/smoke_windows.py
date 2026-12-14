r"""Read-only smoke test for the Windows backend. Run from the project folder:
    .venv\Scripts\python.exe scripts\smoke_windows.py
It never clicks or types. It sends one synthetic F24 key (unused on real keyboards) to verify the hook's injected-key filter."""
import ctypes
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pynput import keyboard

from pcbridge import config
from pcbridge.backends import winapi
from pcbridge.backends.windows import WindowsBackend

cfg = config.load(None)
b = WindowsBackend(cfg)

print("INPUT struct size (expect 40 on 64-bit):", ctypes.sizeof(winapi.INPUT))
print("screen size:", b.screen_size())
img = b.screenshot()
print("full screenshot:", img.size, img.mode)
print("region screenshot:", b.screenshot((0, 0, 200, 100)).size)

wins = b.list_windows()
print("visible windows:", len(wins))
fg = b.foreground()
print("foreground window class:", fg.cls if fg else None)
chrome = [w for w in wins if w.cls == cfg.hotkeys.window_class]
print("Chrome-class windows:", len(chrome))
claude = [w for w in chrome if cfg.hotkeys.window_title_match.lower() in w.title.lower()]
print("Claude window found by title:", bool(claude))

old = b.clipboard_get()
if old:
    b.clipboard_set("pcbridge-smoke")
    print("clipboard roundtrip ok:", b.clipboard_get() == "pcbridge-smoke")
    b.clipboard_set(old)
else:
    print("clipboard roundtrip: skipped (clipboard empty or not text; left untouched)")

seen = []


def flt(msg, data):
    if data.vkCode == 0x87:
        seen.append(bool(data.flags & 0x10))
    return True


listener = keyboard.Listener(win32_event_filter=flt)
listener.start()
time.sleep(0.5)
winapi._send([winapi._key(vk=0x87), winapi._key(vk=0x87, flags=winapi.KEYEVENTF_KEYUP)])
time.sleep(0.5)
listener.stop()
print("hook saw synthetic F24, injected flag per event:", seen, "(all True = filter will work)")
