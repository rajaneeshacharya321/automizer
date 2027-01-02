"""Agent Watch: live chat states from the read-only browser extension (agent-watch-extension/).

Shares the Scout port (path /watch). Unlike Scout, many connections are kept: one per Chrome profile.
Each report names its profile's e-mail, which is how it is matched to the agents bound to that profile.
A limit notice that names its reset time is copied onto the roster, because a limited agent cannot report it.
`python -m pcbridge.watch` prints what was last reported."""
from __future__ import annotations

import asyncio
import hmac
import json
import re
import secrets
import sqlite3
import sys
import threading
import time
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

from . import input_lock, media
from .limit_switch import provider_key
from .agents import parse_reset_time
from .scout import HELLO_TIMEOUT_S, ScoutHub

EXTENSION = Path(__file__).resolve().parents[2] / "agent-watch-extension"
STATES = {"replying", "quiet", "approval", "limited", "login", "verification", "unknown"}
SITES = {"https://claude.ai/": "claude", "https://chatgpt.com/": "chatgpt"}   # page -> provider_key()
STALE_S = 90
KEEP_S = 24 * 3600
SETTLE_S = 20       # a chat watched this long without a notice: one that appears now is new, not left over
MAX_SIDEBAR_LINKS_PER_REPORT = 100
MAX_HISTORY_PAGE_SIZE = 500
DEFAULT_RECENT_WINDOW = 100
MIN_RECENT_WINDOW = 10
MAX_RECENT_WINDOW = MAX_HISTORY_PAGE_SIZE
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
RESET = re.compile(r"(?:until|at|after|resets?|returns?)[\s,]+(?:on\s+)?(?:(today|tomorrow|(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*),?\s+(?:at\s+)?|at\s+)?"
                   r"(?:(\d{1,2})(?::(\d\d))?\s*([ap])\.?m|([01]?\d|2[0-3]):([0-5]\d))", re.I)
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
LIVE = re.compile(r"usage returns at|messages return\b|out of (free |extra )?(messages|usage)", re.I)    # banners the site removes itself
SESSION_S = 5.5 * 3600
AGREE = timedelta(minutes=10)
MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
DATE = re.compile(rf"\b{MONTH}\s+\d{{1,2}}\b|\b\d{{1,2}}(?:st|nd|rd|th)?\s+{MONTH}\b|\b\d{{1,2}}/\d{{1,2}}\b", re.I)
RESET_IN = re.compile(r"(?:resets?|again|returns)\s+in\s+(?:(\d{1,3})\s*h(?:(?:ou)?rs?)?\b)?\s*"
                      r"(?:(\d{1,3})\s*m(?:in(?:ute)?s?)?\b)?", re.I)


def reset_time(notice: str, seen: datetime) -> str:
    """The reset time a notice names, as a full local date and time; '' when it names none.
    A time with no day is the nearest one within 12 hours, so an old notice left in a chat lands in the past."""
    text = notice or ""
    m = RESET_IN.search(text)
    if m and (m[1] or m[2]):
        return (seen + timedelta(hours=int(m[1] or 0), minutes=int(m[2] or 0))).isoformat(timespec="minutes")
    base = seen.replace(second=0, microsecond=0)
    date = None
    d = DATE.search(text)
    if d:
        word = re.search(MONTH, d[0], re.I)
        if not word:
            return ""                               # 3/1 could be either order: no time is better than the wrong day
        month = MONTHS.index(word[0][:3].lower()) + 1
        day_of_month = int(re.search(r"\d+", d[0])[0])
        text = text[:d.start()] + text[d.end():]    # leaves "resets at 5 PM"
    m = RESET.search(text)
    if not m:
        return ""
    day, hour, minute, half = (m[1] or "").lower(), int(m[2] or m[5]), int(m[3] or m[6] or 0), (m[4] or "").lower()
    if minute > 59 or (half and not 1 <= hour <= 12) or hour > 23:
        return ""
    if half:
        hour = hour % 12 + (12 if half == "p" else 0)
    when = base.replace(hour=hour, minute=minute)
    if d:
        try:
            date = when.replace(month=month, day=day_of_month)
            if date < base - timedelta(days=180):
                date = date.replace(year=date.year + 1)
        except ValueError:
            return ""
        when = date
    elif day == "tomorrow":
        when += timedelta(days=1)
    elif day[:3] in DAYS:
        when += timedelta(days=(DAYS.index(day[:3]) - seen.weekday()) % 7)
        if when <= seen:
            when += timedelta(days=7)
    elif not day:
        ahead = (when - base) % timedelta(days=1)
        when = base + ahead - timedelta(days=1 if ahead > timedelta(hours=12) else 0)
    return when.isoformat(timespec="minutes")


def exact_reset(hits, shown: str, now: float) -> str:
    """The reset time from the site's own data (reset_hook.js: [field path, epoch ms] pairs), or ''.
    With a time on screen, a hit must agree with its clock time. Without one, all chat-wide hits must agree."""
    future = []
    for hit in hits if isinstance(hits, list) else []:
        try:
            path, at = str(hit[0]), float(hit[1]) / 1000
            if now < at <= now + 8 * 86400:
                future.append((path, datetime.fromtimestamp(at)))
        except (TypeError, ValueError, IndexError, KeyError, OverflowError, OSError):
            continue
    if shown:
        clock = datetime.fromisoformat(shown)
        day = timedelta(days=1)
        match = [t for _, t in future if min((t - clock) % day, (clock - t) % day) <= AGREE]
    else:
        match = [t for p, t in future if not re.search(r"feature|limits_progress", p, re.I)]
        if match and max(match) - min(match) > AGREE:
            return ""
    return min(match).isoformat(timespec="minutes") if match else ""


def _shape(text: str) -> str:
    """A notice without its numbers, to know a countdown when its figures move."""
    return re.sub(r"\d+", "#", text)


def _archive_profile_key(agent: dict) -> str:
    site = provider_key(agent.get("provider") or "")
    email = str(agent.get("chrome_email") or "").casefold()
    return f"{email} {site}" if site and email else ""


def _load_archive_settings(data_dir) -> dict:
    path = Path(data_dir) / "watch_archive_settings.json"
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(value, dict):
            return value
    except (OSError, ValueError):
        pass
    return {}


def archive_settings(data_dir, agent: dict | None = None) -> dict:
    saved = _load_archive_settings(data_dir)
    default = max(MIN_RECENT_WINDOW, min(int(saved.get("default_recent_window", DEFAULT_RECENT_WINDOW)), MAX_RECENT_WINDOW))
    key = _archive_profile_key(agent or {})
    overrides = saved.get("profile_recent_windows") if isinstance(saved.get("profile_recent_windows"), dict) else {}
    override = overrides.get(key) if key else None
    if override is not None:
        try:
            override = max(MIN_RECENT_WINDOW, min(int(override), MAX_RECENT_WINDOW))
        except (TypeError, ValueError):
            override = None
    return {
        "default_recent_window": default,
        "profile_override": override,
        "effective_recent_window": override if override is not None else default,
        "min_recent_window": MIN_RECENT_WINDOW,
        "max_recent_window": MAX_RECENT_WINDOW,
        "archive_unbounded": True,
    }


def set_archive_window(data_dir, recent_window: int, agent: dict | None = None) -> dict:
    try:
        value = int(recent_window)
    except (TypeError, ValueError) as exc:
        raise ValueError("Recent-window size must be a whole number.") from exc
    if not MIN_RECENT_WINDOW <= value <= MAX_RECENT_WINDOW:
        raise ValueError(f"Choose a recent-window size from {MIN_RECENT_WINDOW} to {MAX_RECENT_WINDOW}.")
    path = Path(data_dir) / "watch_archive_settings.json"
    saved = _load_archive_settings(data_dir)
    saved.setdefault("default_recent_window", DEFAULT_RECENT_WINDOW)
    saved.setdefault("profile_recent_windows", {})
    if agent is None:
        saved["default_recent_window"] = value
    else:
        key = _archive_profile_key(agent)
        if not key:
            raise ValueError("This agent has no bound Chrome profile/provider, so its archive window cannot be set.")
        saved["profile_recent_windows"][key] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return archive_settings(data_dir, agent)


def _recent_window_for_key(data_dir, profile_key: str) -> int:
    saved = _load_archive_settings(data_dir)
    default = saved.get("default_recent_window", DEFAULT_RECENT_WINDOW)
    overrides = saved.get("profile_recent_windows") if isinstance(saved.get("profile_recent_windows"), dict) else {}
    try:
        value = int(overrides.get(profile_key, default))
    except (TypeError, ValueError):
        value = DEFAULT_RECENT_WINDOW
    return max(MIN_RECENT_WINDOW, min(value, MAX_RECENT_WINDOW))


class Store:
    def __init__(self, path: Path):
        self.path = path
        self.history_path = path.with_name("watch_history.json")  # one-time legacy JSON import
        self.archive_db_path = path.with_name("watch_archive.sqlite3")  # authoritative, unbounded local archive
        self._ensure_archive()
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            self.chats = {k: c for k, c in loaded.items() if isinstance(c, dict) and "url" in c}
        except (OSError, ValueError, AttributeError):
            self.chats = {}

    def _connect_archive(self):
        self.archive_db_path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.archive_db_path, timeout=10)
        db.execute("PRAGMA busy_timeout=10000")
        db.execute(
            "CREATE TABLE IF NOT EXISTS chat_archive ("
            "profile_key TEXT NOT NULL, url TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', "
            "started_at REAL NOT NULL DEFAULT 0, seen REAL NOT NULL DEFAULT 0, "
            "context TEXT NOT NULL DEFAULT '', sidebar_rank INTEGER, "
            "PRIMARY KEY(profile_key, url))"
        )
        db.execute("CREATE INDEX IF NOT EXISTS idx_chat_archive_started ON chat_archive(profile_key, started_at DESC)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_chat_archive_sidebar ON chat_archive(profile_key, sidebar_rank, started_at DESC)")
        db.execute("CREATE TABLE IF NOT EXISTS archive_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        return db

    @staticmethod
    def _normalise_history_item(item: dict) -> dict | None:
        if not isinstance(item, dict) or not item.get("url"):
            return None
        result = {
            "url": str(item.get("url", ""))[:300],
            "title": str(item.get("title", ""))[:180],
            "started_at": float(item.get("started_at") or 0),
            "seen": float(item.get("seen") or 0),
            "context": str(item.get("context") or "")[-100000:],
        }
        if item.get("sidebar_rank") is not None:
            try:
                result["sidebar_rank"] = int(item["sidebar_rank"])
            except (TypeError, ValueError):
                pass
        return result

    def _ensure_archive(self) -> None:
        # Merge the former JSON-only archive whenever that file changes. The old
        # bridge may still be running during an upgrade and can append newer reports;
        # a later startup imports those by timestamp without ever pruning SQLite rows.
        try:
            legacy_mtime = str(self.history_path.stat().st_mtime_ns)
        except OSError:
            legacy_mtime = "missing"
        with closing(self._connect_archive()) as db:
            with db:
                migrated = db.execute(
                    "SELECT value FROM archive_meta WHERE key='legacy_json_mtime'"
                ).fetchone()
                if migrated and migrated[0] == legacy_mtime:
                    return
                try:
                    legacy = json.loads(self.history_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    legacy = {}
                if isinstance(legacy, dict):
                    for profile_key, items in legacy.items():
                        if not isinstance(items, list):
                            continue
                        for raw in items:
                            item = self._normalise_history_item(raw)
                            if not item:
                                continue
                            db.execute(
                                "INSERT INTO chat_archive(profile_key, url, title, started_at, seen, context, sidebar_rank) "
                                "VALUES(?, ?, ?, ?, ?, ?, ?) "
                                "ON CONFLICT(profile_key, url) DO UPDATE SET "
                                "title=excluded.title, started_at=excluded.started_at, seen=excluded.seen, "
                                "context=excluded.context, sidebar_rank=excluded.sidebar_rank "
                                "WHERE excluded.seen > chat_archive.seen",
                                (profile_key, item["url"], item["title"], item["started_at"],
                                 item["seen"], item["context"], item.get("sidebar_rank")),
                            )
                db.execute(
                    "INSERT OR REPLACE INTO archive_meta(key, value) VALUES('legacy_json_mtime', ?)",
                    (legacy_mtime,),
                )

    @property
    def history(self) -> dict[str, list[dict]]:
        """Compatibility/debug view. Normal runtime queries use targeted SQLite reads."""
        result: dict[str, list[dict]] = {}
        with closing(self._connect_archive()) as db:
            for row in db.execute(
                "SELECT profile_key, url, title, started_at, seen, context, sidebar_rank FROM chat_archive"
            ):
                profile_key, url, title, started_at, seen, context, sidebar_rank = row
                item = self._normalise_history_item({
                    "url": url, "title": title, "started_at": started_at, "seen": seen,
                    "context": context, "sidebar_rank": sidebar_rank,
                })
                if item:
                    result.setdefault(profile_key, []).append(item)
        return result

    @staticmethod
    def valid_tab_id(value) -> bool:
        # Chrome tab IDs are non-negative 32-bit integers. Reject bools and coercible strings.
        return type(value) is int and 0 <= value <= 2_147_483_647

    def report(self, m: dict, now: float | None = None) -> dict | None:
        """Record one tab's report; return it when this chat's state or reset time changed."""
        url = str(m.get("url", ""))[:300]
        site = next((s for page, s in SITES.items() if url.startswith(page)), "")
        if not site:
            return None
        has_tab_id = "tab_id" in m
        tab_id = m.get("tab_id")
        if has_tab_id and not self.valid_tab_id(tab_id):
            return None
        now = time.time() if now is None else now
        email = str(m.get("email", "")).strip().casefold()[:120]
        state = m.get("state") if m.get("state") in STATES else "unknown"
        notice = str(m.get("notice", ""))[:300]
        key = f"{email} {url}" if tab_id is None else f"{email} {url} tab:{tab_id}"
        old = self.chats.get(key, {})
        watched = bool(old) and now - old["seen"] <= STALE_S                  # the reports kept coming
        last, found, fresh = old.get("last_notice", ""), old.get("last_reset", ""), old.get("fresh", False)
        clean_since = 0
        if not notice:
            clean_since = (watched and old.get("clean_since")) or now
        elif notice != last and not (RESET_IN.search(notice) and _shape(notice) == _shape(last)):
            # worked out once, when first seen: "tomorrow" and "in 2 hours" mean something else later
            found = reset_time(notice, datetime.fromtimestamp(now))
            # new only if it arrived on a chat watched without one; a notice already there may be old
            fresh = bool(watched and old.get("clean_since") and now - old["clean_since"] >= SETTLE_S)
        reset = found if notice else ""
        exact = exact_reset(m.get("hits"), reset, now) if notice else ""
        reset = exact or reset
        # A newly appeared, strong limit notice is enough to mark the state even if the site
        # does not expose a reset time. A known time is retained when available.
        trusted = bool(notice) and (fresh or bool(exact) or bool(
            reset and LIVE.search(notice) and 0 < datetime.fromisoformat(reset).timestamp() - now <= SESSION_S))
        if state == "limited" and reset and datetime.fromisoformat(reset).timestamp() <= now:
            state = "quiet"                         # an old notice still on the page: that limit is over
        # Track actual generation time in rolling five-hour windows. A segment is
        # extended only while the tab continues reporting `replying`.
        segments = list(old.get("work_segments", []))
        if state == "replying":
            if segments and now - float(segments[-1][1]) <= STALE_S:
                segments[-1][1] = now
            else:
                segments.append([now, now])
        elif segments and now - float(segments[-1][1]) <= STALE_S:
            segments[-1][1] = min(now, float(segments[-1][1]) + STALE_S)
        cutoff = now - 5 * 3600
        segments = [[max(cutoff, float(a)), min(now, float(b))] for a, b in segments
                    if float(b) > cutoff and float(b) >= float(a)]
        chat = {"url": url, "email": email, "site": site, "state": state, "notice": notice, "reset_at": reset, "seen": now,
                "last": str(m.get("last", ""))[-300:], "last_notice": notice or last, "last_reset": found, "fresh": fresh,
                "trusted": trusted, "clean_since": clean_since,
                "title": str(m.get("title", ""))[:180],
                "work_segments": segments,
                # a heads-up such as "90% used": shown with its reset time, never treated as a limit
                "near": str(m.get("near", ""))[:300],
                "near_reset": reset_time(str(m.get("near", ""))[:300], datetime.fromtimestamp(now))}
        if tab_id is not None:
            chat["tab_id"] = tab_id
        self.chats = {
            k: c for k, c in self.chats.items()
            if now - c.get("seen", 0) <= KEEP_S
            and not (tab_id is not None and str(c.get("email", "")).casefold() == email
                     and c.get("tab_id") == tab_id and c.get("url") != url)
        }
        self.chats[key] = chat
        if m.get("chat_page") and ("/chat/" in url or "/c/" in url):
            profile_key = f"{email} {site}"
            # Read just this conversation, preserving a stable first-observed date
            # and the previous full transcript when unchanged heartbeats send "".
            with closing(self._connect_archive()) as db:
                with db:
                    previous = db.execute(
                        "SELECT title, started_at, context FROM chat_archive WHERE profile_key=? AND url=?",
                        (profile_key, url),
                    ).fetchone()
                    previous_title, previous_started, previous_context = previous or ("", 0, "")
                    started = float(previous_started or 0) or now
                    context = str(m.get("context", ""))[-100000:]
                    if not context:
                        context = str(previous_context or "")[-100000:]
                    title = str(m.get("title") or previous_title or "")[:180]
                    db.execute(
                        "INSERT INTO chat_archive(profile_key, url, title, started_at, seen, context, sidebar_rank) "
                        "VALUES(?, ?, ?, ?, ?, ?, NULL) "
                        "ON CONFLICT(profile_key, url) DO UPDATE SET "
                        "title=excluded.title, started_at=excluded.started_at, seen=excluded.seen, context=excluded.context",
                        (profile_key, url, title, started, now, context),
                    )

                    # The provider sidebar is newest-first. Refresh only its visible
                    # rank metadata; conversations outside the current 100-link slice
                    # remain in SQLite and are never removed.
                    links = m.get("chat_links") if isinstance(m.get("chat_links"), list) else []
                    db.execute("UPDATE chat_archive SET sidebar_rank=NULL WHERE profile_key=?", (profile_key,))
                    for rank, link in enumerate(links[:MAX_SIDEBAR_LINKS_PER_REPORT]):
                        if not isinstance(link, dict):
                            continue
                        link_url = str(link.get("url", ""))[:300]
                        if not ("/chat/" in link_url or "/c/" in link_url):
                            continue
                        db.execute(
                            "INSERT INTO chat_archive(profile_key, url, title, started_at, seen, context, sidebar_rank) "
                            "VALUES(?, ?, ?, 0, 0, '', ?) "
                            "ON CONFLICT(profile_key, url) DO UPDATE SET "
                            "title=CASE WHEN excluded.title<>'' THEN excluded.title ELSE chat_archive.title END, "
                            "sidebar_rank=excluded.sidebar_rank",
                            (profile_key, link_url, str(link.get("title", ""))[:180], rank),
                        )
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.chats, indent=1), encoding="utf-8")
        except OSError:
            pass
        return chat if (old.get("state"), old.get("reset_at"), old.get("trusted")) != (state, reset, trusted) else None

    def remove_tab(self, email: str, tab_id) -> bool:
        """Remove only the exact identified tab; legacy records without IDs are untouched."""
        if not self.valid_tab_id(tab_id):
            return False
        email = str(email or "").strip().casefold()[:120]
        if not email:
            return False
        matches = [
            key for key, chat in self.chats.items()
            if str(chat.get("email", "")).casefold() == email and chat.get("tab_id") == tab_id
        ]
        if not matches:
            return False
        for key in matches:
            self.chats.pop(key, None)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.chats, indent=1), encoding="utf-8")
        except OSError:
            pass
        return True

    def live(self, now: float | None = None) -> list[dict]:
        """Chats reported in the last STALE_S seconds."""
        now = time.time() if now is None else now
        return [c for _, c in sorted(self.chats.items()) if now - c["seen"] <= STALE_S]

    def lines(self, now: float | None = None) -> list[str]:
        now = time.time() if now is None else now
        out = []
        for _, c in sorted(self.chats.items()):
            state = c["state"] if now - c["seen"] <= STALE_S else f"unknown (last: {c['state']})"
            out.append(f"{state:<24} {c['url']}  {c['email']}" + (f"  resets {c['reset_at']}" if c["reset_at"] else "")
                       + (f"  near limit, resets {c['near_reset']}" if c.get("near_reset") else ""))
        return out


def owners(chat: dict, agents) -> list[str]:
    """Usernames of the agents bound to this chat's Chrome profile and AI."""
    if not chat.get("email"):
        return []
    return [a["username"] for a in agents
            if str(a.get("chrome_email") or "").casefold() == chat["email"]
            and provider_key(a.get("provider") or "") == chat.get("site")]


def replying(cfg, agents) -> set[str]:
    """Agents whose chat is writing right now, in any tab."""
    if cfg is None:
        return set()
    store = Store(Path(cfg.data_dir) / "watch.json")
    return {name for c in store.live() if c["state"] == "replying" for name in owners(c, agents)}


ORDER = ("replying", "limited", "approval", "quiet", "login", "verification", "unknown")
HOME = {"claude": "https://claude.ai/new", "chatgpt": "https://chatgpt.com/"}
CHECK_WAIT, SETTLE_PAGE_S = 45, 6


def annotate(rows: list[dict], data_dir) -> list[dict]:
    """Attach live chat context without overwriting the agent's own task/activity text."""
    store = Store(Path(data_dir) / "watch.json")
    live = [c for c in store.live() if is_chat(c["url"])]
    states: dict[str, list[str]] = {}
    for c in live:
        state = c["state"]
        if state == "limited" and c.get("reset_at") and datetime.fromisoformat(c["reset_at"]).timestamp() <= time.time():
            state = "quiet"                         # reported before the reset time, which has now passed
        for name in owners(c, rows):
            states.setdefault(name, []).append(state)
    for row in rows:
        found = states.get(row.get("username"), [])
        if found:
            state = "replying" if "replying" in found else "limited" if "limited" in found else next(
                (s for s in ORDER if s in found), "unknown")
            row["open_chat"] = True
            row["chat_state"] = state
            row["open_chat_count"] = len(found)
            if state == "replying" and row.get("limited"):     # a chat that is writing is not limited
                row.update(limited=False, effective_status="available", effective_note="")
        else:
            row["open_chat"] = False
            row["chat_state"] = ""
            row["open_chat_count"] = 0
        if found and state == "limited" and not row.get("reset_at"):
            row["reset_at"] = next((c.get("reset_at") for c in live
                                    if c["state"] == "limited" and c.get("reset_at") and owners(c, [row])), "")
        _mark_near(row, store)
        mine = [c for c in store.chats.values() if owners(c, [row])]
        cutoff = time.time() - 5 * 3600
        reset = parse_reset_time(row.get("reset_at"))
        if row.get("limited") and (reset is None or reset > time.time()):
            work = 0
        else:
            baseline = max(cutoff, reset or 0)
            work = sum(max(0.0, min(time.time(), float(b)) - max(baseline, float(a)))
                       for c in mine for a, b in c.get("work_segments", []) if float(b) > baseline)
        row["work_seconds_5h"] = int(work)
        row["work_minutes_5h"] = int(work // 60)
    return rows


def latest_context(data_dir, agent: dict) -> dict | None:
    """Most recently ranked tracked conversation for this provider/profile."""
    profile_key = _archive_profile_key(agent)
    if not profile_key:
        return None
    store = Store(Path(data_dir) / "watch.json")
    order = "CASE WHEN sidebar_rank IS NULL THEN 1 ELSE 0 END, sidebar_rank, started_at DESC"
    with closing(store._connect_archive()) as db:
        row = db.execute(
            f"SELECT url, title, started_at, seen, context, sidebar_rank FROM chat_archive "
            f"WHERE profile_key=? ORDER BY {order} LIMIT 1",
            (profile_key,),
        ).fetchone()
        if not row:
            return None
        links = db.execute(
            f"SELECT url, title, started_at FROM chat_archive WHERE profile_key=? "
            f"ORDER BY {order} LIMIT 15",
            (profile_key,),
        ).fetchall()
    latest = {
        "url": row[0], "title": row[1], "started_at": row[2],
        "seen": row[3], "context": row[4], "sidebar_rank": row[5],
    }
    latest["recent_links"] = [
        {"url": item[0], "title": item[1], "started_at": item[2]} for item in links
    ]
    return latest


def history_index(data_dir, agent: dict, query: str = "", from_date: str = "",
                  to_date: str = "", limit: int | None = None,
                  offset: int = 0) -> dict:
    """List archived chat metadata without loading unrelated transcript bodies.

    started_at is when Agent Watch first observed a chat, not a provider-authored
    creation date. A zero timestamp denotes a sidebar-discovered link not yet opened.
    """
    profile_key = _archive_profile_key(agent)
    if not profile_key:
        return {"total": 0, "offset": 0, "limit": 0, "entries": []}
    clauses = ["profile_key=?"]
    params: list = [profile_key]
    if from_date:
        start_date = date.fromisoformat(from_date)
        clauses.append("started_at >= ?")
        params.append(datetime.combine(start_date, datetime.min.time()).timestamp())
    if to_date:
        end_date = date.fromisoformat(to_date) + timedelta(days=1)
        clauses.append("started_at < ?")
        params.append(datetime.combine(end_date, datetime.min.time()).timestamp())
    needle = (query or "").strip()
    if needle:
        clauses.append("(instr(lower(title), lower(?))>0 OR instr(lower(url), lower(?))>0 "
                       "OR instr(lower(context), lower(?))>0)")
        params.extend([needle, needle, needle])
    where = " AND ".join(clauses)
    requested = _recent_window_for_key(data_dir, profile_key) if limit is None else int(limit)
    page_size = max(1, min(requested, MAX_HISTORY_PAGE_SIZE))
    start = max(0, int(offset))
    store = Store(Path(data_dir) / "watch.json")
    order = "CASE WHEN sidebar_rank IS NULL THEN 1 ELSE 0 END, sidebar_rank, started_at DESC"
    with closing(store._connect_archive()) as db:
        total = int(db.execute(f"SELECT COUNT(*) FROM chat_archive WHERE {where}", params).fetchone()[0])
        context_column = "context" if needle else "''"
        rows = db.execute(
            f"SELECT url, title, started_at, sidebar_rank, length(context), {context_column} "
            f"FROM chat_archive WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
            [*params, page_size, start],
        ).fetchall()
    entries = []
    for url, title, started, rank, chars, context in rows:
        first_seen = (
            datetime.fromtimestamp(float(started)).astimezone().isoformat(timespec="seconds")
            if float(started or 0) > 0 else ""
        )
        snippet = ""
        if needle and context:
            folded = context.casefold()
            pos = folded.find(needle.casefold())
            if pos >= 0:
                snippet = context[max(0, pos - 100):pos + len(needle) + 180].replace("\n", " ")
        entries.append({
            "title": title or "",
            "url": url,
            "first_seen": first_seen or None,
            "date_basis": "first_seen" if first_seen else "not_observed_yet",
            "sidebar_rank": rank,
            "transcript_chars": int(chars or 0),
            "has_transcript": int(chars or 0) > 0,
            "snippet": snippet,
        })
    return {"total": total, "offset": start, "limit": page_size, "entries": entries}


def contexts_for(data_dir, agent: dict, urls: list[str]) -> list[dict]:
    """Fetch selected archived transcripts by exact URL, preserving the caller's order."""
    profile_key = _archive_profile_key(agent)
    if not profile_key or not urls:
        return []
    store = Store(Path(data_dir) / "watch.json")
    placeholders = ",".join("?" for _ in urls)
    with closing(store._connect_archive()) as db:
        rows = db.execute(
            f"SELECT url, title, started_at, seen, context, sidebar_rank FROM chat_archive "
            f"WHERE profile_key=? AND url IN ({placeholders})",
            [profile_key, *urls],
        ).fetchall()
    by_url = {
        row[0]: {"url": row[0], "title": row[1], "started_at": row[2],
                 "seen": row[3], "context": row[4], "sidebar_rank": row[5]}
        for row in rows
    }
    return [by_url[url] for url in urls if url in by_url]


def _mark_near(row: dict, store: Store) -> None:
    """A "90% used" heads-up belongs to the account: keep it until its reset time, even if that tab is closed."""
    now = time.time()
    notes = [c for c in store.chats.values() if c.get("near") and owners(c, [row])
             and (datetime.fromisoformat(c["near_reset"]).timestamp() > now if c.get("near_reset")
                  else now - c.get("seen", 0) <= STALE_S)]
    newest = max(notes, key=lambda c: c.get("seen", 0), default=None)
    percent = re.search(r"(\d{1,3})\s*%", newest["near"]) if newest else None
    row["near_limit"] = bool(newest)
    row["near_percent"] = int(percent[1]) if percent else 0
    row["near_reset"] = (newest.get("near_reset") or "") if newest else ""


def is_chat(url: str) -> bool:
    """A page that can hold a chat or its limit notice; settings and plugin pages cannot."""
    path = "/" + url.split("://", 1)[-1].partition("/")[2].split("?")[0].split("#")[0]
    return path in ("/", "/new") or path.startswith(("/chat/", "/c/"))


def check_plan(store: Store, agents, excluded=(), now: float | None = None) -> list[dict]:
    """One entry per profile and AI: its agents, the chat already reporting, or the address to open."""
    skip = {str(d).casefold() for d in excluded or ()}
    plan: dict[tuple, dict] = {}
    for a in agents:
        site = provider_key(a.get("provider") or "")
        email = str(a.get("chrome_email") or "").casefold()
        pdir = str(a.get("chrome_profile_dir") or "")
        if not (site in HOME and email and pdir):
            continue
        if (pdir, site) in plan:
            plan[pdir, site]["names"].append(a["username"])
            continue
        mine = [c for c in store.chats.values() if c["email"] == email and c["site"] == site]
        live = [c for c in store.live(now) if c in mine and is_chat(c["url"])]
        saved = [c for c in mine if "/chat/" in c["url"] or "/c/" in c["url"]]
        plan[pdir, site] = {
            "names": [a["username"]], "email": email, "site": site, "profile_dir": pdir,
            "url": max(saved, key=lambda c: c["seen"])["url"] if saved else HOME[site],
            "chat": min(live, key=lambda c: ORDER.index(c["state"])) if live else None,
            "skip": pdir.casefold() in skip}
    return list(plan.values())


def describe(entry: dict, chat: dict | None, note: str = "") -> str:
    who = ", ".join(entry["names"])
    if chat is None:
        return f"{who}: unknown ({note})"
    line = f"{who}: {chat['state']}"
    if chat["state"] == "limited" and chat["reset_at"]:
        line += f", resets {chat['reset_at']}"
    if chat.get("last"):
        line += f"\n    last reply: {chat['last']}"
    return line + (f" ({note})" if note else "")


def check(plan, store_path: Path, ops, keep=False, should_stop=lambda: False, clock=time.time, sleep=time.sleep) -> str:
    """The "Check status of agents" run. `ops` has windows(), launch(profile_dir, url) and close(hwnd).
    Only a window this run opened is ever closed, and only when it is the single new one."""
    lines = []
    for entry in plan:
        if entry["chat"] or entry["skip"]:
            lines.append(describe(entry, entry["chat"], "never-open list"))
            continue
        if should_stop():
            lines.append(describe(entry, None, "stopped"))
            continue
        before, start = ops.windows(), clock()
        try:
            ops.launch(entry["profile_dir"], entry["url"])
        except Exception as exc:
            lines.append(describe(entry, None, f"could not open Chrome: {exc}"))
            continue
        chat = None
        while clock() - start < CHECK_WAIT and not should_stop():
            sleep(1)
            found = [c for c in Store(store_path).chats.values() if c["email"] == entry["email"]
                     and c["site"] == entry["site"] and c["seen"] >= start + SETTLE_PAGE_S]
            if found:
                chat = max(found, key=lambda c: c["seen"])
                break
        new = ops.windows() - before
        note = "" if chat else "no report: is the extension installed in this profile?"
        if len(new) == 1 and not keep and chat and chat["state"] in ("quiet", "limited"):
            ops.close(next(iter(new)))
        elif new:
            note = note or "left open"
        lines.append(describe(entry, chat, note))
    return "\n".join(lines) or "No agent has a Chrome profile to check."


class WindowOps:
    def __init__(self):
        from .backends import winapi
        self._w = winapi

    def windows(self):
        return {i[0] for i in self._w.enum_windows() if i[2] == "Chrome_WidgetWin_1"}

    def launch(self, profile_dir, url):
        from . import limit_switch
        exe = limit_switch.find_chrome()
        if not exe:
            raise RuntimeError("Chrome was not found")
        limit_switch.launch_window(exe, profile_dir, url)

    def close(self, hwnd):
        import ctypes
        ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)        # WM_CLOSE


_checking = threading.Lock()


def start_check(cfg, agents, excluded, keep, should_stop, on_done) -> str:
    if not _checking.acquire(blocking=False):
        return "A status check is already going."
    path = Path(cfg.data_dir) / "watch.json"
    plan = check_plan(Store(path), agents, excluded)

    def work():
        try:
            with input_lock.held() as mine:
                on_done(check(plan, path, WindowOps(), keep, should_stop) if mine else input_lock.BUSY)
        except Exception as exc:
            on_done(f"The check stopped: {type(exc).__name__}: {exc}"[:300])
        finally:
            _checking.release()

    threading.Thread(target=work, daemon=True).start()
    opening = sum(1 for e in plan if not (e["chat"] or e["skip"]))
    return f"Checking agents. {opening} closed chat(s) will be opened" + (" and kept open." if keep else ".")


def summary(cfg, agents) -> str:
    """One line per live chat. Never its title or text."""
    if cfg is None:
        return ""
    lines = set()
    for c in Store(Path(cfg.data_dir) / "watch.json").live():
        who = ", ".join(owners(c, agents)) or c["email"] or "unknown profile"
        until = f", resets {c['reset_at']}" if c["state"] == "limited" and c["reset_at"] else ""
        lines.add(f"{who}: {c['site']}, {c['state']}{until}")
    return "\n".join(sorted(lines))


def with_live(text: str, cfg, agents) -> str:
    """A chat survey (visible tabs only) with what the extension sees in every tab added."""
    live = summary(cfg, agents)
    return f"{text}\nFrom Agent Watch (every tab):\n{live}" if live else text


class WatchHub(ScoutHub):
    title, kind, path, pin_setting = "Agent Watch", "watch", "/watch", "watch_extension_id"

    def __init__(self, cfg, audit, agents=None):
        self.cfg, self.audit, self.agents = cfg, audit, agents
        self.downloads: set = set()
        self.store = Store(Path(cfg.data_dir) / "watch.json")
        fixed = Path(cfg.data_dir) / "watch_token.txt"      # optional owner-chosen code (watch_install --token)
        self.token = (fixed.read_text(encoding="utf-8-sig").strip() if fixed.is_file() else "") or secrets.token_urlsafe(24)      # new at every start; the extension re-reads it
        if EXTENSION.is_dir():
            (EXTENSION / "token.txt").write_text(f"{self.token}\n{cfg.scout.port}", encoding="utf-8")

    def report(self, m: dict, now: float | None = None) -> None:
        chat = self.store.report(m, now)
        if chat:
            try:
                self.mark_limited(chat)
                self.mark_free(chat)
            except Exception as exc:                # a roster problem must not drop the extension's link
                self.audit("watch_mark_failed", error=type(exc).__name__)

    def mark_free(self, chat: dict) -> None:
        """A chat that is writing proves its account is not limited: drop an old limit from the roster."""
        if self.agents is None or chat["state"] != "replying":
            return
        rows = self.agents.roster()
        names = owners(chat, rows)
        for a in rows:
            if a["username"] in names and a.get("status") == "limited":
                self.agents.owner_set_status(a["username"], "available", "", "Writing in its chat again", by="Agent Watch")

    def mark_limited(self, chat: dict) -> None:
        """A limited agent cannot say so itself: copy the limit and its reset time onto the roster.
        Only for a notice that arrived while the chat was watched, with no other tab of that account writing."""
        if self.agents is None or chat["state"] != "limited" or not chat["trusted"]:
            return
        account = (chat["email"], chat["site"])
        if any(c["state"] == "replying" and (c["email"], c["site"]) == account for c in self.store.live(chat["seen"])):
            return
        rows = self.agents.roster()
        names = owners(chat, rows)
        for a in rows:
            if a["username"] in names and not (a.get("status") == "limited" and a.get("reset_at") == (chat["reset_at"] or None)):
                self.agents.owner_set_status(a["username"], "limited", chat["reset_at"],
                                             "Reset time not shown by provider" if not chat["reset_at"] else "Read from its chat by Agent Watch",
                                             by="Agent Watch")

    async def serve_socket(self, sock) -> None:
        try:
            hello = json.loads((await asyncio.wait_for(sock.receive(), HELLO_TIMEOUT_S)).get("text") or "")
            token = str(hello.get("token", ""))
        except (asyncio.TimeoutError, ValueError, TypeError, AttributeError):
            token = ""
        if not hmac.compare_digest(token.encode(), self.token.encode()):
            self.audit("watch_ws_refused", reason="bad hello")
            await sock.close(code=1008)
            return
        try:
            version = json.loads((EXTENSION / "manifest.json").read_text(encoding="utf-8")).get("version", "")
        except (OSError, ValueError):
            version = ""
        await sock.send_text(json.dumps({"type": "ready", "version": version}))
        while True:
            msg = await sock.receive()
            if msg.get("type") == "websocket.disconnect":
                return
            try:
                m = json.loads(msg.get("text") or "")
            except ValueError:
                continue
            if isinstance(m, dict) and m.get("type") == "ping":   # a new version on disk is picked up without a restart
                try:
                    now = json.loads((EXTENSION / "manifest.json").read_text(encoding="utf-8")).get("version", "")
                except (OSError, ValueError):
                    now = version
                if now != version:
                    await sock.send_text(json.dumps({"type": "version", "version": now}))
            if isinstance(m, dict) and m.get("type") == "download":
                send = lambda reply: sock.send_text(json.dumps(reply))
                await send({"type": "download_started", "id": m.get("id")})
                task = asyncio.create_task(media.handle(m, send))
                self.downloads.add(task)                    # keeps the task alive until it ends
                task.add_done_callback(self.downloads.discard)
            if isinstance(m, dict) and m.get("type") == "report":
                self.report(m)
            elif isinstance(m, dict) and m.get("type") == "remove":
                self.store.remove_tab(m.get("email", ""), m.get("tab_id"))


if __name__ == "__main__":
    from .config import load
    print("\n".join(Store(Path(load().data_dir) / "watch.json").lines()) or "No reports yet.", file=sys.stdout)
