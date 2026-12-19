"""Local identities and coordination for AI agents using pcbridge."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from pathlib import Path

_USERNAME = re.compile(r"^[a-zA-Z][a-zA-Z0-9_.-]{2,31}$")
_ITERATIONS = 310_000
_SESSION_TTL = 30 * 24 * 60 * 60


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


class AgentError(ValueError):
    pass


class AgentHub:
    """Persistent accounts/messages; bearer sessions are memory-only and expire."""
    def __init__(self, data_dir: Path, audit=None):
        self.root = Path(data_dir) / "agents"
        self.root.mkdir(parents=True, exist_ok=True)
        self.accounts_path = self.root / "accounts.json"
        self.messages_path = self.root / "messages.json"
        self.channels_path = self.root / "channels.json"
        self.attachments_dir = self.root / "attachments"
        self.attachments_dir.mkdir(exist_ok=True)
        self.audit = audit or (lambda *a, **k: None)
        self._lock = threading.RLock()
        self._sessions: dict[str, tuple[str, float]] = {}
        self._accounts = self._load(self.accounts_path, {})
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
        salt, digest = self._password(password)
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

    def login(self, username: str, password: str) -> str:
        with self._lock:
            account = next((a for a in self._accounts.values() if a["username"].casefold() == (username or "").strip().casefold()), None)
            if not account:
                raise AgentError("Invalid username or password.")
            candidate = hashlib.pbkdf2_hmac("sha256", str(password).encode("utf-8"), bytes.fromhex(account["salt"]), int(account["iterations"])).hex()
            if not hmac.compare_digest(candidate, account["password_hash"]):
                self.audit("agent_login_failed", username=str(username)[:32])
                raise AgentError("Invalid username or password.")
            token = secrets.token_urlsafe(32)
            self._sessions[token] = (account["id"], time.time() + _SESSION_TTL)
            if account["status"] == "offline":
                account["status"] = "unknown"
                account["activity"] = "Online; confirm quota and declare availability with agent_set_status."
            self._touch(account)
            self._save(self.accounts_path, self._accounts)
            self.audit("agent_login", agent_id=account["id"], username=account["username"])
            return token

    def _auth(self, token: str):
        session = self._sessions.get(token or "")
        if not session or session[1] < time.time():
            self._sessions.pop(token or "", None)
            raise AgentError("Not logged in or session expired. Call agent_login first.")
        account = self._accounts.get(session[0])
        if not account:
            raise AgentError("Account no longer exists; contact the Automizer owner.")
        self._sessions[token] = (session[0], time.time() + _SESSION_TTL)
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
            self._save(self.accounts_path, self._accounts)
            self.audit("agent_status", agent_id=a["id"], status=status)
            return self._public(a)

    def roster(self):
        with self._lock:
            now = time.time()
            rows = []
            for a in self._accounts.values():
                p = self._public(a)
                age = now - float(a.get("updated_at", 0))
                p["presence"] = "stale" if age > 900 else "recent"
                p["eligible_for_handoff"] = p["presence"] == "recent" and p["status"] == "available"
                rows.append(p)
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
            if attachment and not (self.attachments_dir / attachment).is_file():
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
            for m in rows:
                if a["id"] not in m["delivered_to"]:
                    m["delivered_to"].append(a["id"])
                if not unread_only and a["id"] not in m["read_by"]:
                    m["read_by"].append(a["id"])
            if rows:
                self._save(self.messages_path, self._messages)
            return [{"id": m["id"], "from": m["from"], "from_account_id": m["from_id"], "recipient": m["recipient"],
                     "channel": m.get("channel", "general"), "message": m["body"], "attachment": m.get("attachment", ""),
                     "timestamp": m["created_at"], "delivered": bool(m.get("delivered_to")), "read": a["id"] in m["read_by"]} for m in rows[-limit:]]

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
            if avatar and not (self.attachments_dir / avatar).is_file():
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
            agents = []
            for a in self._accounts.values():
                p = self._public(a); p["presence"] = "stale" if now - float(a.get("updated_at", 0)) > 900 else "recent"
                p["eligible_for_handoff"] = p["presence"] == "recent" and p["status"] == "available"
                agents.append(p)
            return {"channels": list(self._channels), "agents": agents,
                    "messages": [{"id":m["id"],"from":m["from"],"from_id":m["from_id"],"body":m["body"],"attachment":m.get("attachment",""),"timestamp":m["created_at"],"to_ids":m.get("to_ids",[]),"read_by":m.get("read_by",[]),"delivered_to":m.get("delivered_to",[])} for m in rows[-300:]], "channel": channel}

    def owner_send(self, channel: str, message: str, attachment: str = ""):
        body = (message or "").strip()
        if not body and not attachment:
            raise AgentError("Message cannot be empty.")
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
            if avatar and not (self.attachments_dir / avatar).is_file(): raise AgentError("Avatar file not found.")
            a.update(bio=str(bio)[:500], avatar=str(avatar)[:120])
            self._save(self.accounts_path,self._accounts)
            return self._public(a)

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
