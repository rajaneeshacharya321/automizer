"""Local identities and coordination for AI agents using pcbridge."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path

_USERNAME = re.compile(r"^[a-zA-Z][a-zA-Z0-9_.-]{2,31}$")
_ITERATIONS = 310_000
_SESSION_TTL = 30 * 24 * 60 * 60
_STALE_AFTER = 900  # seconds without any call before an agent counts as stale


def default_limit_policy(provider: str, plan: str) -> str:
    """Planning guidance only; provider usage screens/notices always override it."""
    p, tier = (provider or "").casefold(), (plan or "").casefold().replace("_", " ").strip()
    if "claude" in p or "anthropic" in p:
        return "Estimate: 5-hour session window from first message, plus a separate account-assigned weekly limit. Check Settings > Usage or /usage; exceptions and plan limits may vary."
    if "chatgpt" in p or "openai" in p:
        if tier in {"plus", "business standard"}:
            return "Estimate: 5-hour AND weekly shared limits where shared usage applies. The 5-hour reset does not refill the weekly allowance. Check Settings > Usage and the in-product notice."
        if tier in {"pro", "business premium"}:
            return "Estimate: weekly shared limit; separate model/feature limits may still apply. Check Settings > Usage and the in-product notice."
        if tier == "free":
            return "Current guidance: everyday text chats are unlimited subject to safeguards; tools and some models/features have separate limits. Follow the in-product notice."
        return "Unknown plan: no reliable default reset interval. Check Settings > Usage and the exact in-product notice."
    return "Unknown provider or plan: do not assume a reset interval; check the provider's usage screen and limit notice."


def parse_reset_time(value) -> float | None:
    """Turn an agent-supplied reset time (ISO 8601, e.g. 2026-12-19T19:15 or with an offset) into a
    timestamp. Free text such as 'in 4 hours' cannot be trusted, so it returns None instead of guessing."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


class AgentError(ValueError):
    pass


class AgentHub:
    """Persistent accounts/messages/tasks; sessions persist across restarts (token hashes only) and expire."""
    def __init__(self, data_dir: Path, audit=None, passwordless: bool = False):
        # Passwordless mode (owner's choice, local PC only): a username alone logs in, and an unknown
        # username is created on the spot. Passwords are ignored. Off by default so the password rules
        # (and their tests) stay available.
        self.passwordless = bool(passwordless)
        self.root = Path(data_dir) / "agents"
        self.root.mkdir(parents=True, exist_ok=True)
        self.accounts_path = self.root / "accounts.json"
        self.messages_path = self.root / "messages.json"
        self.channels_path = self.root / "channels.json"
        self.tasks_path = self.root / "tasks.json"
        self.sessions_path = self.root / "sessions.json"
        self.attachments_dir = self.root / "attachments"
        self.attachments_dir.mkdir(exist_ok=True)
        self.audit = audit or (lambda *a, **k: None)
        self._lock = threading.RLock()
        self._accounts = self._load(self.accounts_path, {})
        # Sessions survive server restarts so a restart does not log every working agent out.
        # Only SHA-256 hashes of tokens are stored, never a usable token.
        self._sessions: dict[str, tuple[str, float]] = {}
        self._sessions_saved = 0.0
        now = time.time()
        for key, value in self._load(self.sessions_path, {}).items():
            try:
                aid, expires = str(value[0]), float(value[1])
            except (TypeError, ValueError, IndexError, KeyError):
                continue
            if expires > now and aid in self._accounts:
                self._sessions[key] = (aid, expires)
        self._tasks = self._load(self.tasks_path, [])
        self._messages = self._load(self.messages_path, [])
        # Migrate messages created by the first identity-only version without losing history.
        for message in self._messages:
            message.setdefault("channel", "general")
            message.setdefault("attachment", "")
            message.setdefault("delivered_to", [])
            message.setdefault("read_by", [])
        self._channels = self._load(self.channels_path, [{"id": "general", "name": "general", "kind": "channel", "members": []}])
        if not any(c.get("id") == "general" for c in self._channels):
            self._channels.insert(0, {"id": "general", "name": "general", "kind": "channel", "members": []})
            self._save(self.channels_path, self._channels)
        if self.passwordless:
            self._wipe_accounts_once()

    def _wipe_accounts_once(self):
        """The first start in passwordless mode deletes every old account (and so every session), because
        those accounts have passwords the agents no longer remember. A copy of the old files is kept in
        agents/backup-accounts-<time>/ and a marker file makes sure this happens only once."""
        marker = self.root / "passwordless.migrated"
        if marker.exists():
            return
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = self.root / f"backup-accounts-{stamp}"
        backup.mkdir(exist_ok=True)
        for path in (self.accounts_path, self.sessions_path, self.tasks_path, self.channels_path):
            if path.exists():
                (backup / path.name).write_bytes(path.read_bytes())
        names = [a["username"] for a in list(self._accounts.values())]
        for name in names:
            try:
                self.owner_delete_agent(name)
            except AgentError:
                pass
        self._sessions = {}
        self._save_sessions(force=True)
        marker.write_text(f"{stamp}: deleted {len(names)} accounts; backup in {backup.name}\n", encoding="utf-8")
        self.audit("agents_wiped_for_passwordless", count=len(names), backup=backup.name)

    @staticmethod
    def _load(path: Path, fallback):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, type(fallback)) else fallback
        except (OSError, ValueError):
            return fallback

    @staticmethod
    def _save(path: Path, value):
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    @staticmethod
    def _username(value: str) -> str:
        name = (value or "").strip()
        if not _USERNAME.fullmatch(name):
            raise AgentError("Username must be 3-32 characters, start with a letter, and contain only letters, numbers, dot, underscore or hyphen.")
        return name

    @staticmethod
    def _password(password: str):
        if not isinstance(password, str) or len(password) < 12:
            raise AgentError("Use a password of at least 12 characters.")
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS)
        return salt.hex(), digest.hex()

    def register(self, username: str, password: str, provider: str = "unknown", model: str = "", plan: str = "unknown") -> str:
        name = self._username(username)
        salt, digest = ("", "") if self.passwordless else self._password(password)
        with self._lock:
            if any(a["username"].casefold() == name.casefold() for a in self._accounts.values()):
                raise AgentError("That username is already taken. Choose another one.")
            aid = secrets.token_urlsafe(18)
            self._accounts[aid] = {"id": aid, "username": name, "salt": salt, "password_hash": digest,
                "iterations": _ITERATIONS, "provider": str(provider)[:40], "model": str(model)[:80], "plan": str(plan)[:40],
                "created_at": time.time(), "status": "offline", "activity": "Registered; not yet logged in", "updated_at": time.time(),
                "reset_at": None, "reset_note": "", "bio": "", "avatar": ""}
            self._save(self.accounts_path, self._accounts)
            self.audit("agent_registered", agent_id=aid, username=name)
            return aid

    def exists(self, username: str) -> bool:
        name = (username or "").strip().casefold()
        with self._lock:
            return any(a["username"].casefold() == name for a in self._accounts.values())

    def login(self, username: str, password: str = "") -> str:
        with self._lock:
            account = next((a for a in self._accounts.values() if a["username"].casefold() == (username or "").strip().casefold()), None)
            if self.passwordless:
                if not account:
                    account = self._accounts[self.register(username, "")]
            else:
                if not account:
                    raise AgentError("Invalid username or password.")
                candidate = hashlib.pbkdf2_hmac("sha256", str(password).encode("utf-8"), bytes.fromhex(account["salt"]), int(account["iterations"])).hex()
                if not hmac.compare_digest(candidate, account["password_hash"]):
                    self.audit("agent_login_failed", username=str(username)[:32])
                    raise AgentError("Invalid username or password.")
            token = secrets.token_urlsafe(32)
            self._sessions[self._key(token)] = (account["id"], time.time() + _SESSION_TTL)
            self._save_sessions(force=True)
            if account["status"] == "offline":
                account["status"] = "unknown"
                account["activity"] = "Online; confirm quota and declare availability with agent_set_status."
            self._touch(account)
            self._save(self.accounts_path, self._accounts)
            self.audit("agent_login", agent_id=account["id"], username=account["username"])
            return token

    @staticmethod
    def _key(token: str) -> str:
        return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()

    def _save_sessions(self, force: bool = False):
        # Refreshing a session's expiry only touches memory; write to disk at most hourly.
        now = time.time()
        if not force and now - self._sessions_saved < 3600:
            return
        self._sessions = {k: v for k, v in self._sessions.items() if v[1] > now}
        self._save(self.sessions_path, {k: [v[0], v[1]] for k, v in self._sessions.items()})
        self._sessions_saved = now

    def _auth(self, token: str):
        key = self._key(token)
        session = self._sessions.get(key) if token else None
        if not session or session[1] < time.time():
            self._sessions.pop(key, None)
            raise AgentError("Not logged in or session expired. Call agent_login first.")
        account = self._accounts.get(session[0])
        if not account:
            raise AgentError("Account no longer exists; contact the Automizer owner.")
        self._sessions[key] = (session[0], time.time() + _SESSION_TTL)
        self._save_sessions()
        self._touch(account)
        return account

    @staticmethod
    def _touch(account):
        account["updated_at"] = time.time()

    def profile(self, token: str):
        with self._lock:
            a = self._auth(token)
            return self._public(a)

    @staticmethod
    def _public(a):
        p = {k: a.get(k) for k in ("id", "username", "provider", "model", "plan", "status", "activity", "updated_at", "reset_at", "reset_note", "created_at", "bio", "avatar")}
        # Which Chrome profile this AI runs in. An extra identification only: the account stays the identity.
        for k in ("chrome_profile_dir", "chrome_profile_name", "chrome_email"):
            p[k] = a.get(k) or ""
        p["default_limit_policy"] = default_limit_policy(p.get("provider"), p.get("plan"))
        return p

    def rename(self, token: str, username: str):
        name = self._username(username)
        with self._lock:
            a = self._auth(token)
            if any(x["id"] != a["id"] and x["username"].casefold() == name.casefold() for x in self._accounts.values()):
                raise AgentError("That username is already taken.")
            old = a["username"]
            a["username"] = name
            self._save(self.accounts_path, self._accounts)
            self.audit("agent_renamed", agent_id=a["id"], old_username=old, username=name)
            return self._public(a)

    def change_password(self, token: str, old_password: str, new_password: str):
        with self._lock:
            a = self._auth(token)
            if self.passwordless:
                return "Passwords are not used: log in with your username only."
            old = hashlib.pbkdf2_hmac("sha256", str(old_password).encode(), bytes.fromhex(a["salt"]), int(a["iterations"])).hex()
            if not hmac.compare_digest(old, a["password_hash"]):
                raise AgentError("Current password is incorrect.")
            salt, digest = self._password(new_password)
            a.update(salt=salt, password_hash=digest, iterations=_ITERATIONS)
            self._save(self.accounts_path, self._accounts)
            self.audit("agent_password_changed", agent_id=a["id"])
            return "Password changed. Existing sessions remain active; store your new password securely."

    def set_status(self, token: str, status: str, activity: str = "", reset_at: str = "", reset_note: str = ""):
        if status not in {"available", "busy", "limited", "offline", "unknown"}:
            raise AgentError("Status must be available, busy, limited, offline, or unknown.")
        with self._lock:
            a = self._auth(token)
            a.update(status=status, activity=str(activity)[:240], reset_at=str(reset_at)[:80] or None,
                     reset_note=str(reset_note)[:240], updated_at=time.time())
            released = self._release_tasks(a, f"{a['username']} is {status}") if status in ("limited", "offline") else []
            self._save(self.accounts_path, self._accounts)
            self.audit("agent_status", agent_id=a["id"], status=status, released_tasks=released)
            return self._public(a)

    def _release_tasks(self, account, why: str) -> list[str]:
        """An agent that hit its limit (or went offline) cannot keep working, so the tasks it held go
        back to the queue at once and another agent can claim them. Caller saves accounts."""
        now, released = time.time(), []
        for t in self._tasks:
            if t["status"] == "in_progress" and t.get("assignee_id") == account["id"]:
                t.update(status="open", assignee="", assignee_id="", updated_at=now)
                t["notes"].append({"by": account["username"], "at": now, "note": f"Released back to the queue: {why}."})
                t["notes"] = t["notes"][-20:]
                released.append(t["id"])
        if released:
            self._save(self.tasks_path, self._tasks)
        return released

    def _bind(self, a, profile: dict):
        a.update(chrome_profile_dir=str(profile.get("dir", ""))[:80], chrome_profile_name=str(profile.get("name", ""))[:80],
                 chrome_email=str(profile.get("email", ""))[:120])
        self._save(self.accounts_path, self._accounts)
        self.audit("agent_chrome_bound", agent_id=a["id"], profile=a["chrome_profile_dir"])
        return self._public(a)

    def bind_chrome_profile(self, token: str, profile: dict):
        """Record which Chrome profile this agent's AI runs in. `profile` is {dir, name, email} from Chrome's own list."""
        with self._lock:
            return self._bind(self._auth(token), profile)

    def unbind_chrome_profile(self, token: str):
        with self._lock:
            a = self._auth(token)
            return self._bind(a, {})

    def owner_bind_chrome_profile(self, username: str, profile: dict):
        with self._lock:
            a = next((x for x in self._accounts.values() if x["username"].casefold() == (username or "").strip().casefold()), None)
            if not a:
                raise AgentError("Agent not found.")
            return self._bind(a, profile)

    def agents_in_profile(self, profile_dir: str):
        """Every agent bound to this Chrome profile folder (one profile can host several AIs, e.g. Claude and ChatGPT)."""
        with self._lock:
            now = time.time()
            rows = [self._presence(a, now) for a in self._accounts.values()
                    if profile_dir and (a.get("chrome_profile_dir") or "").casefold() == profile_dir.casefold()]
            return sorted(rows, key=lambda x: x["username"].casefold())

    def owner_set_status(self, username: str, status: str, reset_at: str = "", reset_note: str = "", by: str = "the owner"):
        """The owner can see the provider's limit screen when an agent cannot report it itself."""
        if status not in {"available", "busy", "limited", "offline", "unknown"}:
            raise AgentError("Status must be available, busy, limited, offline, or unknown.")
        with self._lock:
            a = next((x for x in self._accounts.values() if x["username"].casefold() == (username or "").strip().casefold()), None)
            if not a:
                raise AgentError("Agent not found.")
            activity = {"limited": f"Marked as limited by {by}", "available": f"Marked available by {by}"}.get(status, f"Marked {status} by {by}")
            a.update(status=status, activity=activity, reset_at=str(reset_at)[:80] or None, reset_note=str(reset_note)[:240])
            # updated_at is left alone on purpose: the owner touching a profile is not the agent being alive.
            released = self._release_tasks(a, f"{a['username']} was marked {status} by {by}") if status in ("limited", "offline") else []
            self._save(self.accounts_path, self._accounts)
            self.audit("agent_status_by_owner", agent_id=a["id"], status=status, released_tasks=released)
            return self._presence(a)

    def owner_register_agent(self, username: str, provider: str = "unknown", model: str = "", plan: str = "unknown"):
        """Register a profile for an AI. A strong password is generated and returned once so the owner
        can give it to that AI; only its salted hash is stored."""
        password = "" if self.passwordless else secrets.token_urlsafe(18)
        aid = self.register(username, password, provider, model, plan)
        with self._lock:
            a = self._accounts[aid]
            a["activity"] = "Registered by the owner; waiting for first login"
            self._save(self.accounts_path, self._accounts)
            self.audit("agent_registered_by_owner", agent_id=aid, username=a["username"])
            return {"id": aid, "username": a["username"], "password": password, "provider": a["provider"], "model": a["model"], "plan": a["plan"]}

    def owner_delete_agent(self, username: str):
        """Permanently remove an account, revoke its sessions, and release its unfinished tasks."""
        target = (username or "").strip().casefold()
        if not target:
            raise AgentError("Select an agent to delete.")
        with self._lock:
            account = next((a for a in self._accounts.values() if a["username"].casefold() == target), None)
            if not account:
                raise AgentError("Agent not found.")
            aid, name = account["id"], account["username"]
            del self._accounts[aid]
            self._sessions = {key: value for key, value in self._sessions.items() if value[0] != aid}
            self._save_sessions(force=True)
            released = []
            for task in self._tasks:
                if task.get("assignee_id") == aid and task.get("status") != "done":
                    task.update(status="open", assignee="", assignee_id="", updated_at=time.time())
                    task.setdefault("notes", []).append({"at": time.time(), "by": "owner", "note": f"Released because agent {name} was deleted."})
                    released.append(task.get("id"))
            for room in self._channels:
                if aid in room.get("members", []):
                    room["members"] = [member for member in room["members"] if member != aid]
                if room.get("owner_dm") == aid:
                    room["owner_dm"] = ""
            self._save(self.accounts_path, self._accounts)
            self._save(self.tasks_path, self._tasks)
            self._save(self.channels_path, self._channels)
            self.audit("agent_deleted_by_owner", agent_id=aid, username=name, released_tasks=released)
            return {"id": aid, "username": name, "released_tasks": released}

    @classmethod
    def _presence(cls, a, now: float | None = None):
        """Public profile plus liveness: stale after 15 min without any call, and
        'stalled' when an agent still claims to be busy but has gone quiet (it stopped)."""
        p = cls._public(a)
        age = (now or time.time()) - float(a.get("updated_at", 0))
        p["presence"] = "stale" if age > _STALE_AFTER else "recent"
        p["eligible_for_handoff"] = p["presence"] == "recent" and p["status"] == "available"
        p["stalled"] = p["status"] == "busy" and p["presence"] == "stale"
        p["idle_seconds"] = int(age)
        # Limit awareness. A limited agent is free again as soon as its known reset time passes;
        # without a time it stays limited. A stalled agent may well have hit a limit
        # without saying so; that is only a suspicion and is labelled as one.
        reset_ts = parse_reset_time(p.get("reset_at"))
        p["limit_reset_passed"] = bool(p["status"] == "limited" and reset_ts is not None
                                       and reset_ts <= (now or time.time()))
        p["limited"] = p["status"] == "limited" and not p["limit_reset_passed"]
        p["limit_suspected"] = p["stalled"]
        # What the owner should see. An agent that says 'available' or 'busy' but has made no call for
        # 15+ minutes has stopped (closed chat, usage limit) and is shown as offline; the 'status' field
        # stays as the agent last declared it so nothing it said is lost.
        if p["limited"]:
            p["effective_status"] = "limited"
        elif p["limit_reset_passed"]:
            p["effective_status"] = "available"
        elif p["presence"] == "stale" and p["status"] in ("available", "busy", "unknown"):
            p["effective_status"] = "offline"
        else:
            p["effective_status"] = p["status"]
        p["effective_note"] = ("No activity for %d min; last said '%s'. May have hit its usage limit or closed its chat." % (int(age // 60), p["status"])
                               if p["effective_status"] == "offline" and p["status"] != "offline" else "")
        return p

    def roster(self):
        with self._lock:
            now = time.time()
            rows = [self._presence(a, now) for a in self._accounts.values()]
            from . import watch      # here, not at the top: watch imports modules that import this one
            watch.annotate(rows, self.root.parent)
            return sorted(rows, key=lambda x: x["username"].casefold())

    def send(self, token: str, recipient: str, message: str, channel: str = "general", attachment: str = ""):
        body = (message or "").strip()
        if (not body and not attachment) or len(body) > 4000:
            raise AgentError("Message must contain 1-4000 characters.")
        with self._lock:
            sender = self._auth(token)
            target = (recipient or "").strip()
            room = next((c for c in self._channels if c["id"] == channel), None)
            if target and target.casefold() != "@everyone":
                username = target.removeprefix("@").casefold()
                other = next((a for a in self._accounts.values() if a["username"].casefold() == username), None)
                if not other: raise AgentError("Recipient not found. Use @everyone or an exact @username.")
                members = sorted([sender["id"], other["id"]])
                room = next((c for c in self._channels if c["kind"] == "dm" and sorted(c["members"]) == members), None)
                if not room:
                    room = {"id":"dm-"+secrets.token_urlsafe(9),"name":"DM: "+other["username"],"kind":"dm","members":members}
                    self._channels.append(room); self._save(self.channels_path,self._channels)
            if not room:
                raise AgentError("Chat/channel not found.")
            if room["kind"] == "dm":
                if sender["id"] not in room.get("members", []):
                    raise AgentError("You are not a member of this DM.")
                recipients = [i for i in room["members"] if i != sender["id"]]
            elif room["kind"] == "channel":
                recipients = ["owner"] + [a["id"] for a in self._accounts.values() if a["id"] != sender["id"]]
            else:
                raise AgentError("Unsupported chat type.")
            if attachment and not self._stored(attachment):
                raise AgentError("Attachment not found.")
            msg = {"id": secrets.token_urlsafe(12), "from_id": sender["id"], "from": sender["username"],
                   "to_ids": recipients, "recipient": room["name"], "channel": room["id"],
                   "body": body, "attachment": attachment, "created_at": time.time(),
                   "delivered_to": [], "read_by": []}
            self._messages.append(msg)
            self._messages = self._messages[-5000:]
            self._save(self.messages_path, self._messages)
            self.audit("agent_message", agent_id=sender["id"], channel=room["id"], recipients=len(recipients))
            return f"Message sent to #{room['name']} ({len(recipients)} recipient(s))."

    def inbox(self, token: str, unread_only: bool = False, limit: int = 30, channel: str = ""):
        with self._lock:
            a = self._auth(token)
            limit = max(1, min(int(limit), 100))
            rows = [m for m in self._messages if a["id"] in m["to_ids"] and (not channel or m.get("channel") == channel) and (not unread_only or a["id"] not in m["read_by"])]
            rows = rows[-limit:]  # only what is returned gets marked as delivered or read
            for m in rows:
                if a["id"] not in m["delivered_to"]:
                    m["delivered_to"].append(a["id"])
                if not unread_only and a["id"] not in m["read_by"]:
                    m["read_by"].append(a["id"])
            if rows:
                self._save(self.messages_path, self._messages)
            return [{"id": m["id"], "from": m["from"], "from_account_id": m["from_id"], "recipient": m["recipient"],
                     "channel": m.get("channel", "general"), "message": m["body"], "attachment": m.get("attachment", ""),
                     "timestamp": m["created_at"], "delivered": bool(m.get("delivered_to")), "read": a["id"] in m["read_by"]} for m in rows]

    def channels(self, token: str):
        with self._lock:
            self._auth(token)
            return list(self._channels)

    def create_channel(self, token: str, name: str):
        name = re.sub(r"[^a-zA-Z0-9_-]+", "-", (name or "").strip()).strip("-").lower()[:40]
        if len(name) < 2:
            raise AgentError("Channel name must contain at least two letters or numbers.")
        with self._lock:
            self._auth(token)
            if any(c["name"].casefold() == name.casefold() and c["kind"] == "channel" for c in self._channels):
                raise AgentError("Channel already exists.")
            c = {"id": secrets.token_urlsafe(9), "name": name, "kind": "channel", "members": []}
            self._channels.append(c)
            self._save(self.channels_path, self._channels)
            return c

    def open_dm(self, token: str, username: str):
        with self._lock:
            me = self._auth(token)
            other = next((a for a in self._accounts.values() if a["username"].casefold() == username.removeprefix("@").casefold()), None)
            if not other:
                raise AgentError("Agent not found.")
            members = sorted([me["id"], other["id"]])
            room = next((c for c in self._channels if c["kind"] == "dm" and sorted(c["members"]) == members), None)
            if room:
                return room
            room = {"id": "dm-" + secrets.token_urlsafe(9), "name": "DM: " + other["username"], "kind": "dm", "members": members}
            self._channels.append(room)
            self._save(self.channels_path, self._channels)
            return room

    def set_profile(self, token: str, bio: str = "", avatar: str = ""):
        with self._lock:
            a = self._auth(token)
            if avatar and not self._stored(avatar):
                raise AgentError("Avatar file is not present in the local attachment store.")
            a.update(bio=str(bio)[:500], avatar=str(avatar)[:120])
            self._save(self.accounts_path, self._accounts)
            return self._public(a)

    def owner_snapshot(self, channel: str = "general"):
        with self._lock:
            room = next((c for c in self._channels if c["id"] == channel), None)
            if not room:
                raise AgentError("Chat/channel not found.")
            rows = [m for m in self._messages if m.get("channel", "general") == channel]
            for m in rows:
                if "owner" in m.get("to_ids", []):
                    if "owner" not in m.setdefault("delivered_to", []): m["delivered_to"].append("owner")
                    if "owner" not in m.setdefault("read_by", []): m["read_by"].append("owner")
            if rows: self._save(self.messages_path, self._messages)
            now = time.time()
            agents = [self._presence(a, now) for a in self._accounts.values()]
            unread = {}
            from . import watch      # the PC chat window reads this list, so it needs the live tab states too
            watch.annotate(agents, self.root.parent)
            for m in self._messages:
                if "owner" in m.get("to_ids", []) and "owner" not in m.get("read_by", []):
                    ch = m.get("channel", "general")
                    unread[ch] = unread.get(ch, 0) + 1
            return {"unread": unread, "channels": list(self._channels), "agents": agents, "tasks": [self._task_public(t) for t in self._tasks if t["status"] != "done"][-100:],
                    "messages": [{"id":m["id"],"from":m["from"],"from_id":m["from_id"],"body":m["body"],"attachment":m.get("attachment",""),"timestamp":m["created_at"],"to_ids":m.get("to_ids",[]),"read_by":m.get("read_by",[]),"delivered_to":m.get("delivered_to",[])} for m in rows[-300:]], "channel": channel}

    def owner_send(self, channel: str, message: str, attachment: str = ""):
        body = (message or "").strip()
        if not body and not attachment:
            raise AgentError("Message cannot be empty.")
        if attachment and not self._stored(attachment):
            raise AgentError("Attachment not found.")
        with self._lock:
            room = next((c for c in self._channels if c["id"] == channel), None)
            if not room:
                raise AgentError("Chat/channel not found.")
            recipients = list(room.get("members", [])) if room["kind"] == "dm" else [a["id"] for a in self._accounts.values()]
            msg = {"id":secrets.token_urlsafe(12),"from_id":"owner","from":"You","to_ids":recipients,
                   "recipient":room["name"],"channel":channel,"body":body,"attachment":attachment,
                   "created_at":time.time(),"delivered_to":[],"read_by":[]}
            self._messages.append(msg); self._messages=self._messages[-5000:]; self._save(self.messages_path,self._messages)
            return msg

    def owner_note(self, channel: str, body: str, reply: bool = False) -> dict:
        """A chat command of the owner's, or Automizer's answer to it. No agent's inbox gets either."""
        with self._lock:
            room = next((c for c in self._channels if c["id"] == channel), None)
            if not room:
                raise AgentError("Chat/channel not found.")
            sender, name, to = ("automizer", "Automizer", "owner") if reply else ("owner", "You", "automizer")
            seen = [] if reply else [to]
            msg = {"id": secrets.token_urlsafe(12), "from_id": sender, "from": name, "to_ids": [to],
                   "recipient": room["name"], "channel": channel, "body": body[:4000], "attachment": "",
                   "created_at": time.time(), "delivered_to": list(seen), "read_by": list(seen)}
            self._messages.append(msg); self._messages = self._messages[-5000:]
            self._save(self.messages_path, self._messages)
            return msg

    def owner_dm_agent(self, channel: str) -> str:
        """The agent's name when `channel` is the owner's direct chat with it, else ''."""
        with self._lock:
            room = next((c for c in self._channels if c["id"] == channel), None)
            account = self._accounts.get((room or {}).get("owner_dm", ""))
            return account["username"] if account else ""

    def owner_create_dm(self, username: str):
        with self._lock:
            a = next((x for x in self._accounts.values() if x["username"].casefold() == username.removeprefix("@").casefold()), None)
            if not a: raise AgentError("Agent not found.")
            room = next((c for c in self._channels if c["kind"] == "dm" and c.get("owner_dm") == a["id"]), None)
            if room: return room
            room={"id":"owner-dm-"+secrets.token_urlsafe(8),"name":"DM: "+a["username"],"kind":"dm","members":["owner",a["id"]],"owner_dm":a["id"]}
            self._channels.append(room);self._save(self.channels_path,self._channels);return room

    def owner_create_channel(self, name: str):
        name = re.sub(r"[^a-zA-Z0-9_-]+", "-", (name or "").strip()).strip("-").lower()[:40]
        if len(name) < 2: raise AgentError("Channel name must contain at least two letters or numbers.")
        with self._lock:
            if any(c["kind"] == "channel" and c["name"] == name for c in self._channels): raise AgentError("Channel already exists.")
            room={"id":secrets.token_urlsafe(9),"name":name,"kind":"channel","members":[]}
            self._channels.append(room);self._save(self.channels_path,self._channels);return room

    def owner_set_profile(self, username: str, bio: str, avatar: str):
        with self._lock:
            a = next((x for x in self._accounts.values() if x["username"].casefold() == username.casefold()), None)
            if not a: raise AgentError("Agent not found.")
            if avatar and not self._stored(avatar): raise AgentError("Avatar file not found.")
            a.update(bio=str(bio)[:500], avatar=str(avatar)[:120])
            self._save(self.accounts_path,self._accounts)
            return self._public(a)

    # ---- shared task queue: where an agent finds its next piece of work -------------------
    _TASK_STATES = {"open", "in_progress", "blocked", "done"}
    _PRIORITY = {"high": 0, "normal": 1, "low": 2}

    def _task_key(self, t):
        """Priority first, then the hand-set order (age for tasks nobody has moved)."""
        return (self._PRIORITY.get(t["priority"], 1), t.get("order", t["created_at"]))

    def _task_public(self, t):
        return {k: t.get(k) for k in ("id", "title", "details", "priority", "status", "assignee", "assignee_id",
                                       "created_by", "created_at", "updated_at", "notes", "order", "ranked_by")}

    def _rank(self, task_id: str, priority: str, move: str, by: str):
        task = next((t for t in self._tasks if t["id"] == (task_id or "").strip().lower()), None)
        if not task:
            raise AgentError("Task not found.")
        if by != "You" and task.get("ranked_by") == "You":
            raise AgentError("The owner ranked this task; only the owner can change it.")
        priority, move = (priority or "").strip().lower(), (move or "").strip().lower()
        if priority and priority not in self._PRIORITY:
            raise AgentError("Priority must be high, normal or low.")
        if move not in ("", "top", "up", "down", "bottom"):
            raise AgentError("Move must be top, up, down or bottom.")
        if priority:
            task["priority"] = priority
        if move:
            peers = sorted((t for t in self._tasks if t["status"] != "done" and t["priority"] == task["priority"]),
                           key=self._task_key)
            if task not in peers:
                raise AgentError("A finished task cannot be moved.")
            at = peers.index(task)
            to = {"top": 0, "up": max(at - 1, 0), "down": min(at + 1, len(peers) - 1), "bottom": len(peers) - 1}[move]
            peers.insert(to, peers.pop(at))
            keys, last = sorted(t.get("order", t["created_at"]) for t in peers), float("-inf")
            for t, key in zip(peers, keys):
                t["order"] = last = max(key, last + 0.001)   # equal times would make a move do nothing
        task.update(ranked_by=by, updated_at=time.time())
        self._save(self.tasks_path, self._tasks)
        return self._task_public(task)

    def rank_task(self, token: str, task_id: str, priority: str = "", move: str = ""):
        with self._lock:
            a = self._auth(token)
            task = self._rank(task_id, priority, move, a["username"])
            self.audit("agent_task_ranked", agent_id=a["id"], task=task["id"])
            return task

    def owner_rank_task(self, task_id: str, priority: str = "", move: str = ""):
        with self._lock:
            return self._rank(task_id, priority, move, "You")

    def _find_tasks(self, ids) -> list:
        wanted = {str(i).strip().lower() for i in ids or []}
        found = [t for t in self._tasks if t["id"] in wanted]
        if not wanted or len(found) != len(wanted):
            raise AgentError("Task not found. Refresh and try again.")
        return found

    def owner_edit_tasks(self, ids, title: str = "", details=None, priority: str = "", status: str = ""):
        """The owner's edit of one task, or a priority or status change for several."""
        with self._lock:
            tasks = self._find_tasks(ids)
            title = (title or "").strip()
            priority, status = (priority or "").strip().lower(), (status or "").strip().lower()
            if title and (len(tasks) != 1 or not 3 <= len(title) <= 160):
                raise AgentError("Task title must be 3-160 characters.")
            if priority and priority not in self._PRIORITY:
                raise AgentError("Priority must be high, normal or low.")
            if status and status not in self._TASK_STATES:
                raise AgentError("Status must be open, in_progress, blocked or done.")
            for t in tasks:
                if title:
                    t["title"] = title
                if details is not None and len(tasks) == 1:
                    t["details"] = str(details)[:2000]
                if priority:
                    t.update(priority=priority, ranked_by="You")
                if status:
                    t["status"] = status
                    if status == "open":
                        t.update(assignee="", assignee_id="")
                t["updated_at"] = time.time()
            self._save(self.tasks_path, self._tasks)

    def owner_delete_tasks(self, ids):
        """Removes tasks from the queue. A copy goes to tasks_deleted.json, so a mistake can be undone by hand."""
        with self._lock:
            gone = self._find_tasks(ids)
            bin_path = self.tasks_path.with_name("tasks_deleted.json")
            self._save(bin_path, (self._load(bin_path, []) + gone)[-500:])
            self._tasks[:] = [t for t in self._tasks if t not in gone]
            self._save(self.tasks_path, self._tasks)

    def owner_place_task(self, task_id: str, priority: str, before: str = ""):
        """Drag and drop: put a task in a priority group, in front of `before` (empty: at the end)."""
        with self._lock:
            task = self._find_tasks([task_id])[0]
            if priority not in self._PRIORITY:
                raise AgentError("Priority must be high, normal or low.")
            if task["status"] == "done":
                raise AgentError("A finished task cannot be moved.")
            task.update(priority=priority, ranked_by="You", updated_at=time.time())
            peers = sorted((t for t in self._tasks if t is not task and t["status"] != "done" and t["priority"] == priority),
                           key=self._task_key)
            at = next((i for i, t in enumerate(peers) if t["id"] == before), len(peers))
            peers.insert(at, task)
            keys, last = sorted(t.get("order", t["created_at"]) for t in peers), float("-inf")
            for t, key in zip(peers, keys):
                t["order"] = last = max(key, last + 0.001)
            self._save(self.tasks_path, self._tasks)

    def _new_task(self, title: str, details: str, priority: str, created_by: str):
        title = (title or "").strip()
        if not 3 <= len(title) <= 160:
            raise AgentError("Task title must be 3-160 characters.")
        priority = (priority or "normal").strip().lower()
        if priority not in self._PRIORITY:
            raise AgentError("Priority must be high, normal or low.")
        if sum(1 for t in self._tasks if t["status"] != "done") >= 500:
            raise AgentError("Too many unfinished tasks (500). Finish or close some first.")
        now = time.time()
        next_id = 1 + max([int(t["id"][1:]) for t in self._tasks if str(t.get("id", "")).startswith("t") and t["id"][1:].isdigit()] or [0])
        task = {"id": f"t{next_id}", "title": title, "details": str(details or "")[:2000], "priority": priority,
                "status": "open", "assignee": "", "assignee_id": "", "created_by": created_by,
                "created_at": now, "updated_at": now, "notes": []}
        self._tasks.append(task)
        self._save(self.tasks_path, self._tasks)
        return task

    def add_task(self, token: str, title: str, details: str = "", priority: str = "normal"):
        with self._lock:
            a = self._auth(token)
            task = self._new_task(title, details, priority, a["username"])
            self.audit("agent_task_added", agent_id=a["id"], task=task["id"])
            return self._task_public(task)

    def owner_add_task(self, title: str, details: str = "", priority: str = "normal"):
        with self._lock:
            return self._task_public(self._new_task(title, details, priority, "You"))

    def list_tasks(self, token: str = "", status: str = "", limit: int = 50, owner: bool = False):
        with self._lock:
            if not owner:
                self._auth(token)
            status = (status or "").strip().lower()
            if status and status not in self._TASK_STATES:
                raise AgentError("Status must be open, in_progress, blocked or done.")
            rows = [t for t in self._tasks if not status or t["status"] == status]
            if not status:  # default view: unfinished work first, ordered by priority then age
                rows = [t for t in rows if t["status"] != "done"]
            rows.sort(key=self._task_key)
            return [self._task_public(t) for t in rows[:max(1, min(int(limit), 200))]]

    def _assignee_stalled(self, task, now: float) -> bool:
        owner = self._accounts.get(task.get("assignee_id", ""))
        if not owner:
            return False
        # An agent that is limited or offline cannot be waited for; a silent one is treated the same after 15 minutes.
        return owner.get("status") in ("limited", "offline") or now - float(owner.get("updated_at", 0)) > _STALE_AFTER

    def claim_task(self, token: str, task_id: str = ""):
        """Claim a task by id, or the best open one when no id is given. Tasks held by an
        agent that has gone quiet (stalled) can be taken over, so a stopped agent never blocks the plan.
        Without an id, tasks this agent released earlier are skipped (so it is not handed the same task
        again and again); claim one of those by id if it wants it back."""
        with self._lock:
            a = self._auth(token)
            now = time.time()
            if a.get("status") == "limited":
                until = f" until {a['reset_at']}" if a.get("reset_at") else ""
                raise AgentError(f"You are marked limited{until}, and a task claimed now would be taken over at once. "
                                 "If the limit is over, set your status to busy first, then claim.")
            if task_id:
                task = next((t for t in self._tasks if t["id"] == task_id.strip().lower()), None)
                if not task:
                    raise AgentError("Task not found.")
            else:
                mine = [t for t in self._tasks if t["status"] == "in_progress" and t["assignee_id"] == a["id"]]
                if mine:
                    return self._task_public(mine[0])  # finish what you already hold first
                candidates = [t for t in self._tasks
                              if a["id"] not in t.get("declined_by", [])
                              and (t["status"] == "open"
                                   or (t["status"] == "in_progress" and t["assignee_id"] != a["id"] and self._assignee_stalled(t, now)))]
                if not candidates:
                    raise AgentError("No open tasks for you. Tasks you released are skipped here (claim one by id to take it back). "
                                     "Add one with agent_task_add, review another agent's work, or add tests and docs.")
                candidates.sort(key=self._task_key)
                task = candidates[0]
            if task["status"] == "done":
                raise AgentError("That task is already done.")
            if task["status"] in ("in_progress", "blocked") and task["assignee_id"] not in ("", a["id"]) and not self._assignee_stalled(task, now):
                raise AgentError(f"Task is being worked on by {task['assignee']}.")
            taken_from = task["assignee"] if task["assignee_id"] not in ("", a["id"]) else ""
            task.update(status="in_progress", assignee=a["username"], assignee_id=a["id"], updated_at=now)
            if taken_from:
                task["notes"].append({"by": a["username"], "at": now, "note": f"Took over from {taken_from} (limited, offline or no activity for 15+ minutes)."})
            self._save(self.tasks_path, self._tasks)
            if a.get("status") in ("offline", "unknown", "available"):
                # Holding a task means working: an 'offline' holder would count as stalled and lose it to the next claimer.
                a.update(status="busy", activity=f"Working on {task['id']}: {task['title']}"[:240], updated_at=now)
                self._save(self.accounts_path, self._accounts)
            self.audit("agent_task_claimed", agent_id=a["id"], task=task["id"])
            return self._task_public(task)

    def update_task(self, token: str, task_id: str, status: str = "", note: str = ""):
        with self._lock:
            a = self._auth(token)
            task = next((t for t in self._tasks if t["id"] == (task_id or "").strip().lower()), None)
            if not task:
                raise AgentError("Task not found.")
            status = (status or "").strip().lower()
            if status and status not in self._TASK_STATES:
                raise AgentError("Status must be open, in_progress, blocked or done.")
            if task["assignee_id"] not in ("", a["id"]) and not self._assignee_stalled(task, time.time()):
                raise AgentError(f"Only {task['assignee']} can update this task while they are active.")
            now = time.time()
            # Only a real state change takes a quiet agent's task over: not a note, and never a finished task.
            if task["assignee_id"] not in ("", a["id"]) and status not in ("", "open") and task["status"] != "done":
                task.update(assignee=a["username"], assignee_id=a["id"])  # takeover of a stalled agent's task
            if status:
                task["status"] = status
                if status == "open":
                    if task["assignee_id"] == a["id"]:   # the holder gave it back: never auto-assign it to them again
                        declined = task.setdefault("declined_by", [])
                        if a["id"] not in declined:
                            declined.append(a["id"])
                    task.update(assignee="", assignee_id="")
                elif status in ("in_progress", "blocked", "done") and not task["assignee_id"]:
                    task.update(assignee=a["username"], assignee_id=a["id"])
            if note.strip():
                task["notes"].append({"by": a["username"], "at": now, "note": note.strip()[:500]})
                task["notes"] = task["notes"][-20:]
            task["updated_at"] = now
            self._save(self.tasks_path, self._tasks)
            self.audit("agent_task_updated", agent_id=a["id"], task=task["id"], status=task["status"])
            return self._task_public(task)

    def _stored(self, name: str) -> bool:
        """True only for a plain file name that is in the attachment store (never a path out of it)."""
        name = str(name)
        return not set(name) & set("/\\:") and (self.attachments_dir / name).is_file()

    def save_attachment(self, filename: str, data: bytes):
        if len(data) > 8 * 1024 * 1024: raise AgentError("Image exceeds 8 MB.")
        suffix = Path(filename).suffix.lower()
        if suffix not in {".png", ".jpg", ".jpeg", ".gif", ".webp"}: raise AgentError("Only PNG, JPG, GIF and WebP images are supported.")
        signatures = {".png": data.startswith(b"\x89PNG\r\n\x1a\n"), ".jpg": data.startswith(b"\xff\xd8\xff"),
                      ".jpeg": data.startswith(b"\xff\xd8\xff"), ".gif": data.startswith((b"GIF87a", b"GIF89a")),
                      ".webp": len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"}
        if not signatures[suffix]: raise AgentError("The file content does not match a supported image format.")
        name = secrets.token_urlsafe(16) + suffix
        (self.attachments_dir / name).write_bytes(data)
        return name
