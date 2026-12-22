"""Which Chrome profile is an AI running in?

Chrome keeps every profile in one browser process, so a window's process id says nothing about its
profile. Two read-only facts do: the window's accessible name ends with " - Google Chrome - <profile name>"
when the user has more than one profile, and Chrome's own `Local State` file maps each profile folder
("Default", "Profile 13", ...) to its display name and Google account email. Nothing here reads
cookies, passwords or history, and nothing here changes Chrome.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

_CHROME_NAME = re.compile(r"\s-\sGoogle Chrome(?:\s-\s(?P<profile>.+))?$")


def profile_from_window_name(name: str) -> str | None:
    """Profile display name from a Chrome window's accessible name.

    Returns None when this is not a Chrome window, and "" when it is one but shows no profile
    (Chrome only adds the name once more than one profile exists)."""
    match = _CHROME_NAME.search((name or "").strip())
    if not match:
        return None
    profile = (match.group("profile") or "").strip()
    # Chrome writes "<Google account name> (<profile name>)" when the two differ; the profile name is what Chrome lists.
    inner = re.search(r"\(([^()]+)\)$", profile)
    return inner.group(1).strip() if inner else profile


def default_local_state() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "Google" / "Chrome" / "User Data" / "Local State"


def load_chrome_profiles(local_state: Path | None = None) -> list[dict]:
    """[{dir, name, email}] for every profile Chrome knows about; [] when the file is missing or unreadable."""
    path = Path(local_state) if local_state else default_local_state()
    try:
        cache = json.loads(path.read_text(encoding="utf-8")).get("profile", {}).get("info_cache", {})
    except (OSError, ValueError, AttributeError):
        return []
    if not isinstance(cache, dict):
        return []
    rows = []
    for folder, info in cache.items():
        if not isinstance(info, dict):
            continue
        rows.append({"dir": str(folder), "name": str(info.get("name") or info.get("gaia_name") or folder),
                     "email": str(info.get("user_name") or "")})

    def order(row):
        tail = row["dir"].rsplit(" ", 1)[-1]
        return (0, 0, "") if row["dir"] == "Default" else (1, int(tail) if tail.isdigit() else 10**6, row["dir"])
    return sorted(rows, key=order)


def free_profiles(profiles: list[dict], agents: list[dict]) -> list[dict]:
    """Profiles no agent is bound to yet: the candidates for a fresh window once an AI hit its limit."""
    taken = {(a.get("chrome_profile_dir") or "").casefold() for a in agents if a.get("chrome_profile_dir")}
    return [p for p in profiles if p["dir"].casefold() not in taken]


def windows_in_profile(windows: list[tuple], profile: dict) -> list[int]:
    """Handles of the Chrome windows that show this profile's display name. `windows` is [(handle, accessible_name)]."""
    want = (profile.get("name") or "").strip().casefold()
    if not want:
        return []

    def shows(name: str) -> bool:
        match = _CHROME_NAME.search((name or "").strip())
        full = ((match.group("profile") or "") if match else "").strip().casefold()
        # the whole suffix, or the part in the closing brackets; a profile name may hold brackets itself
        return full == want or full.endswith(f"({want})")

    return [h for h, name in windows if shows(name)]


def open_command(profile_dir: str, url: str = "") -> str:
    """The command that opens a Chrome window in a profile. Only text: nothing here starts a process."""
    return f'chrome.exe --profile-directory="{profile_dir}"' + (f" {url}" if url else "")


def resolve_profile(profiles: list[dict], name: str = "", folder: str = "") -> tuple[dict | None, str]:
    """Pick the one profile that matches a folder (exact) or a display name. Returns (profile, problem);
    a problem is a plain sentence when nothing, or more than one profile, matches."""
    if folder:
        hit = [p for p in profiles if p["dir"].casefold() == folder.strip().casefold()]
        return (hit[0], "") if hit else (None, f"No Chrome profile folder named '{folder}'. Known: {', '.join(p['dir'] for p in profiles) or 'none found'}.")
    if name:
        hit = [p for p in profiles if p["name"].casefold() == name.strip().casefold()]
        if len(hit) == 1:
            return hit[0], ""
        if len(hit) > 1:
            return None, f"{len(hit)} Chrome profiles are called '{name}' ({', '.join(p['dir'] for p in hit)}). Pass profile_dir to say which."
        return None, f"No Chrome profile called '{name}'. Known: {', '.join(p['name'] for p in profiles) or 'none found'}."
    if len(profiles) == 1:
        return profiles[0], ""
    return None, "Say which profile: pass profile_name or profile_dir."
