"""When an AI hits its usage limit, open a fresh Chrome window in a profile no AI uses yet, on ANOTHER provider.

This only ever OPENS a window. It never closes, moves or touches an existing window: the owner may have
other work or their own tabs open there, so nothing is closed automatically (owner's rule).
It does not sign in, type or send anything: the owner continues the work there. The window starts on a
different provider than the limited AI (provider hand-off, not account rotation to get past a limit).

The switch fires when an agent reports `limited` (agent_set_status) or the owner marks one limited in the
chat window. The owner can turn it off with the checkbox in the chat window; the choice is saved in
<data_dir>/agents/limit_switch.json. A cooldown stops the same agent from opening window after window.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from . import chrome_profiles

COOLDOWN_SECONDS = 30 * 60
START_PAGES = {
    "claude": "https://claude.ai/new",
    "chatgpt": "https://chatgpt.com/",
    "gemini": "https://gemini.google.com/app",
}


def find_chrome(env=None) -> str | None:
    """Path of chrome.exe from the usual install folders, or None."""
    env = os.environ if env is None else env
    for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = env.get(var)
        if base:
            exe = Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
            if exe.is_file():
                return str(exe)
    return shutil.which("chrome")


def provider_key(provider: str) -> str:
    low = (provider or "").casefold()
    # Accounts may name the company instead of the chat product.
    for company, key in (("anthropic", "claude"), ("openai", "chatgpt"), ("google", "gemini")):
        if company in low:
            return key
    return next((key for key in START_PAGES if key in low), "")


def start_page(provider: str) -> str:
    """Start page of a provider; empty (a blank new window) when unknown."""
    return START_PAGES.get(provider_key(provider), "")


def handoff_page(limited_provider: str, roster: list[dict]) -> str:
    """Where the new window starts: a DIFFERENT provider than the one that hit its limit (owner's direction:
    move work to another AI provider, never rotate accounts of the same provider to get past its limit).
    Prefers a provider that a registered, not-limited agent uses; otherwise the first other known provider."""
    limited = provider_key(limited_provider)
    for a in roster:
        key = provider_key(a.get("provider") or "")
        if key and key != limited and a.get("status") != "limited":
            return START_PAGES[key]
    return next((url for key, url in START_PAGES.items() if key != limited), "")


def pick_profile(profiles: list[dict], agents: list[dict], limited_dir: str = "", excluded=()) -> dict | None:
    """First signed-in profile that no AI is bound to, is not the limited AI's own profile and is not on the
    owner's "never open a window here" list (matched by folder name, e.g. "Default")."""
    own = (limited_dir or "").casefold()
    skip = {str(d).casefold() for d in excluded or ()}
    for p in chrome_profiles.free_profiles(profiles, agents):
        if p.get("email") and p["dir"].casefold() != own and p["dir"].casefold() not in skip:
            return p
    return None


def launch_window(exe: str, profile_dir: str, url: str = "") -> None:
    """Start chrome.exe for one profile in a new window. List arguments, no shell. Chrome hands the request to
    the browser that is already running and this process exits by itself."""
    argv = [exe, f"--profile-directory={profile_dir}", "--new-window"] + ([url] if url else [])
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     close_fds=True, creationflags=flags)


class LimitSwitch:
    def __init__(self, data_dir, *, launch=launch_window, chrome=find_chrome,
                 load_profiles=chrome_profiles.load_chrome_profiles, clock=time.time):
        self.path = Path(data_dir) / "agents" / "limit_switch.json"
        self._launch, self._chrome, self._load, self._clock = launch, chrome, load_profiles, clock
        self._last: dict[str, float] = {}

    def _settings(self) -> dict:
        try:
            # utf-8-sig: a hand edit can add a BOM, which must not drop the never-open list
            data = json.loads(self.path.read_text(encoding="utf-8-sig"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, **changes) -> None:
        data = self._settings()
        data.update(changes)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data), encoding="utf-8")

    @property
    def enabled(self) -> bool:
        return bool(self._settings().get("auto_open", True))   # on by default

    def set_enabled(self, on: bool) -> None:
        self._save(auto_open=bool(on))

    @property
    def excluded(self) -> list[str]:
        """Chrome profile folders (e.g. "Default") where Automizer must never open a window by itself."""
        raw = self._settings().get("excluded_profiles", [])
        return [str(d) for d in raw if str(d).strip()] if isinstance(raw, list) else []

    def set_excluded(self, dirs) -> None:
        seen, clean = set(), []
        for d in dirs or ():
            d = str(d).strip()
            if d and d.casefold() not in seen:
                seen.add(d.casefold())
                clean.append(d)
        self._save(excluded_profiles=clean)

    def on_limited(self, agent: dict, roster: list[dict]) -> dict:
        """Open one window for an agent that just hit its limit. Returns {opened, message, profile}."""
        name = agent.get("username") or "An AI"
        if not self.enabled:
            return {"opened": False, "message": "", "profile": ""}
        now = self._clock()
        key = str(agent.get("id") or name)
        if now - self._last.get(key, -COOLDOWN_SECONDS) < COOLDOWN_SECONDS:
            return {"opened": False, "message": "", "profile": ""}   # already opened a window for it a moment ago
        exe = self._chrome()
        if not exe:
            return {"opened": False, "profile": "", "message": f"{name} hit its limit, but Chrome was not found, so no window was opened."}
        profile = pick_profile(self._load(), roster, agent.get("chrome_profile_dir") or "", self.excluded)
        if profile is None:
            return {"opened": False, "profile": "",
                    "message": f"{name} hit its limit, but every signed-in Chrome profile either has an AI bound or is on your never-open list. Bind or add a profile to get a fresh window."}
        try:
            self._launch(exe, profile["dir"], handoff_page(agent.get("provider") or "", roster))
        except Exception as exc:   # a launch problem must never break the status call
            return {"opened": False, "profile": profile["dir"], "message": f"{name} hit its limit; opening a window in {profile['dir']} failed: {exc}"}
        self._last[key] = now
        who = profile.get("email") or profile.get("name") or ""
        page = handoff_page(agent.get("provider") or "", roster)
        where = f" on {page.split('//', 1)[-1].split('/', 1)[0]}" if page else ""
        return {"opened": True, "profile": profile["dir"],
                "message": f"{name} hit its limit. Opened a new Chrome window in {profile['dir']} ({who}){where}. Nothing was closed."}


def handle_limit(ctx, row: dict) -> dict:
    """Run the switch for an agent row that was just set to limited, then tell the overlay and the audit log."""
    switch, hub = getattr(ctx, "limit_switch", None), getattr(ctx, "agents", None)
    if switch is None or hub is None:
        return {"opened": False, "message": "", "profile": ""}
    try:
        result = switch.on_limited(row, hub.roster())
    except Exception as exc:
        result = {"opened": False, "profile": "", "message": f"Opening a window after the limit failed: {exc}"}
    if result["message"]:
        ctx.safety.audit("limit_window", agent=row.get("username", ""), opened=result["opened"], profile=result["profile"])
        ctx.bus.publish("limit_switch", username=row.get("username", ""), message=result["message"], opened=result["opened"])
    return result
