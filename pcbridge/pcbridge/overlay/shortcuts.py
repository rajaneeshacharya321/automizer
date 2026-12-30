"""Elevated, self-healing Windows startup for Automizer."""
from __future__ import annotations

import ctypes
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TASK = r"\Automizer Watchdog"
SETUP = ROOT / "startup_setup.ps1"
STARTUP = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "Automizer.lnk"


def startup_enabled() -> bool:
    result = subprocess.run(
        ["schtasks.exe", "/Query", "/TN", TASK],
        capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return result.returncode == 0


def set_startup(on: bool) -> bool:
    """Ask Windows for elevation, then install/remove the logon watchdog task."""
    if not SETUP.is_file():
        return False
    powershell = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    args = f'-NoProfile -ExecutionPolicy Bypass -File "{SETUP}"' + ("" if on else " -Remove")
    result = ctypes.windll.shell32.ShellExecuteW(None, "runas", powershell, args, str(ROOT), 1)
    if int(result) <= 32:
        return False
    # Remove the old non-elevated Startup shortcut so there is only one launch path.
    STARTUP.unlink(missing_ok=True)
    return True
