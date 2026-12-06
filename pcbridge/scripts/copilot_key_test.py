"""Copilot key test. Listens ~20 s, beeps once when it starts, logs key events, never types anything.
Mimics pcbridge: swallows the F23 key-down/up when Win+Shift are held."""
import sys
import time
import winsound
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pynput import keyboard

NAMES = {0x5B: "LWIN", 0x5C: "RWIN", 0xA0: "LSHIFT", 0xA1: "RSHIFT", 0x86: "F23", 0x87: "F24"}
DOWN = (0x100, 0x104)
events, held, suppressed = [], set(), []
t0 = time.time()
listener = None


def flt(msg, data):
    vk = data.vkCode
    is_down = msg in DOWN
    if is_down:
        held.add(vk)
    else:
        held.discard(vk)
    events.append((round(time.time() - t0, 3), NAMES.get(vk, hex(vk)), "down" if is_down else "up",
                   bool(data.flags & 0x10)))
    if vk == 0x86 and not (data.flags & 0x10) and (held & {0x5B, 0x5C} or not is_down):
        suppressed.append("down" if is_down else "up")
        listener.suppress_event()
    return True


listener = keyboard.Listener(win32_event_filter=flt)
listener.start()
winsound.Beep(900, 250)
print("LISTENING 20 s: press the Copilot key once now")
sys.stdout.flush()
time.sleep(20)
listener.stop()

print("\nEvents (time, key, action, injected):")
for e in events:
    print(" ", e)
print("\nF23 events swallowed:", suppressed or "none")
print("Saw F23:", any(e[1] == "F23" for e in events))
