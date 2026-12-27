"""One-click entry point: tray overlay + hidden server (+ tunnel if configured). No console window.

Run it with .venv\Scripts\pythonw.exe pcbridge.pyw (scripts\make_shortcut.ps1 makes a shortcut that does this).
Quit from the tray menu: that also stops the server and tunnel. Startup errors land in pcbridge_data\launcher_crash.log.
"""
import ctypes
import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

import atexit
import faulthandler
import time

exit_log = open(ROOT / "exit.log", "a", encoding="utf-8")


def note(text):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), os.getpid(), text, file=exit_log, flush=True)


faulthandler.enable(exit_log)
note("started")
atexit.register(note, "closed normally (Quit, or a second copy)")

try:
    from pcbridge.overlay.app import main
    code = main(["--serve"] + sys.argv[1:])
except SystemExit as e:
    code = e.code
except BaseException:
    log = ROOT / "pcbridge_data" / "launcher_crash.log"
    log.parent.mkdir(exist_ok=True)
    log.write_text(traceback.format_exc(), encoding="utf-8")
    ctypes.windll.user32.MessageBoxW(0, f"pcbridge could not start.\nDetails: {log}", "pcbridge", 0x10)
    code = 1
sys.exit(code)
