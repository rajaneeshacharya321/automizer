"""Start menu and Startup folder shortcuts for Automizer (current user only)."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROGRAMS = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
START_MENU = PROGRAMS / "Automizer.lnk"
STARTUP = PROGRAMS / "Startup" / "Automizer.lnk"


def make(path: Path) -> None:
    from win32com.client import Dispatch
    link = Dispatch("WScript.Shell").CreateShortcut(str(path))
    link.TargetPath = str(ROOT / ".venv" / "Scripts" / "pythonw.exe")
    link.Arguments = f'"{ROOT / "pcbridge.pyw"}"'
    link.WorkingDirectory = str(ROOT)
    link.Description = "Automizer"
    icon = ROOT / "automizer.ico"
    if icon.is_file():
        link.IconLocation = str(icon)
    link.Save()


def set_startup(on: bool) -> None:
    if on:
        make(STARTUP)
    else:
        STARTUP.unlink(missing_ok=True)
