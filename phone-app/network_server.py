"""Automizer Network Server: independent registry and node transport.

Run with: python network_server.py
First launch creates ~/.automizer-network/server.json with one enrollment code
and an admin token. Keep that file private. Remote binds require TLS cert/key.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import ssl
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from device_hierarchy import NODE, CONTROLLER, DeviceIdentity, authorize
from storage_bridge import StorageBridgeError, StorageIndex
from storage_transfers import TransferError, TransferStore

MAX_BODY = 6 * 1024 * 1024
MAX_CLOCK_SKEW = 300
# Only scopes backed by working endpoints are grantable in this release.
ALLOWED_CAPABILITIES = frozenset({
    "storage.read", "storage.sync", "device.bridge.status", "device.screen.lock",
    "device.screen.blackout", "device.reboot",
})


class NetworkError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _now() -> float:
    return time.time()


def _json_bytes(value: Any) -> bytes:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _safe_text(value: Any, label: str, limit: int = 128) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise NetworkError(f"{label} is invalid.")
    return value.strip()


class NetworkStore:
    """Server-owned device identities, grants, replay protection and storage metadata."""

    def __init__(self, database: str | Path, storage_database: str | Path):
        self.database = str(database)
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.database, timeout=10, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA busy_timeout=10000")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS devices (
                device_id TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                platform TEXT NOT NULL CHECK(platform='android'),
                tier INTEGER NOT NULL CHECK(tier=0),
                secret TEXT NOT NULL,
                enrolled_at REAL NOT NULL,
                last_seen REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'offline',
                app_version TEXT NOT NULL DEFAULT '',
                revoked INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS controllers (
                controller_id TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                secret TEXT NOT NULL,
                created_at REAL NOT NULL,
                revoked INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS grants (
                controller_id TEXT NOT NULL REFERENCES controllers(controller_id),
                device_id TEXT NOT NULL REFERENCES devices(device_id),
                capability TEXT NOT NULL,
                granted_at REAL NOT NULL,
                PRIMARY KEY(controller_id, device_id, capability)
            );
            CREATE TABLE IF NOT EXISTS nonces (
                principal_id TEXT NOT NULL,
                nonce TEXT NOT NULL,
                seen_at REAL NOT NULL,
                PRIMARY KEY(principal_id, nonce)
            );
            CREATE TABLE IF NOT EXISTS commands (
                command_id TEXT PRIMARY KEY,
                device_id TEXT NOT NULL REFERENCES devices(device_id),
                controller_id TEXT NOT NULL REFERENCES controllers(controller_id),
                action TEXT NOT NULL,
                args_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                result_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL,
                delivered_at REAL NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS commands_pending
                ON commands(device_id,status,created_at);
        """)
        command_columns = {row["name"] for row in self.db.execute("PRAGMA table_info(commands)")}
        if "delivered_at" not in command_columns:
            self.db.execute("ALTER TABLE commands ADD COLUMN delivered_at REAL NOT NULL DEFAULT 0")
            self.db.commit()
        self.storage = StorageIndex(storage_database)
        database_path = Path(self.database)
        self.transfers = TransferStore(
            database_path.with_name("transfers.db"),
            database_path.parent / "transfers",
        )

    def close(self):
        with self.lock:
            self.storage.close()
            self.transfers.close()
            self.db.close()

    def enroll(self, enrollment_code: str, expected_code: str, display_name: str) -> dict:
        if not hmac.compare_digest(enrollment_code.encode(), expected_code.encode()):
            raise NetworkError("Enrollment code was not accepted.", 403)
        name = _safe_text(display_name, "Display name", 80)
        device_id = "node-" + uuid.uuid4().hex
        secret = secrets.token_hex(32)
        now = _now()
        with self.lock:
            self.db.execute(
                """INSERT INTO devices(device_id,display_name,platform,tier,secret,enrolled_at,last_seen,status)
                   VALUES(?,?, 'android', ?, ?, ?, ?, 'online')""",
                (device_id, name, NODE, secret, now, now),
            )
            self.db.commit()
        return {"device_id": device_id, "device_secret": secret, "tier": NODE,
                "platform": "android", "display_name": name, "enrolled_at": now}

    def create_controller(self, display_name: str) -> dict:
        name = _safe_text(display_name, "Controller display name", 80)
        controller_id = "controller-" + uuid.uuid4().hex
        secret = secrets.token_hex(32)
        with self.lock:
            self.db.execute(
                "INSERT INTO controllers(controller_id,display_name,secret,created_at) VALUES(?,?,?,?)",
                (controller_id, name, secret, _now()),
            )
            self.db.commit()
        return {"controller_id": controller_id, "controller_secret": secret, "display_name": name}

    def grant(self, controller_id: str, device_id: str, capabilities: list[str]) -> dict:
        if not isinstance(capabilities, list) or not capabilities or len(capabilities) > len(ALLOWED_CAPABILITIES):
            raise NetworkError("At least one supported capability is required.")
        if any(not isinstance(c, str) or c not in ALLOWED_CAPABILITIES for c in capabilities):
            raise NetworkError("One or more capabilities are not supported.")
        with self.lock:
            controller = self.db.execute(
                "SELECT revoked FROM controllers WHERE controller_id=?", (controller_id,)
            ).fetchone()
            device = self.db.execute(
                "SELECT revoked,tier FROM devices WHERE device_id=?", (device_id,)
            ).fetchone()
            if not controller or controller["revoked"]:
                raise NetworkError("Controller not found or revoked.", 404)
            if not device or device["revoked"] or device["tier"] != NODE:
                raise NetworkError("Node not found or revoked.", 404)
            self.db.executemany(
                "INSERT OR IGNORE INTO grants(controller_id,device_id,capability,granted_at) VALUES(?,?,?,?)",
                [(controller_id, device_id, c, _now()) for c in sorted(set(capabilities))],
            )
            self.db.commit()
        return {"controller_id": controller_id, "device_id": device_id,
                "capabilities": sorted(set(capabilities))}

    def revoke_grants(self, controller_id: str, device_id: str, capabilities: list[str]) -> dict:
        if not isinstance(capabilities, list) or not capabilities:
            raise NetworkError("Choose one or more capabilities to revoke.")
        if any(not isinstance(c, str) or c not in ALLOWED_CAPABILITIES for c in capabilities):
            raise NetworkError("One or more capabilities are not supported.")
        with self.lock:
            if not self.db.execute("SELECT 1 FROM controllers WHERE controller_id=? AND revoked=0",
                                   (controller_id,)).fetchone():
                raise NetworkError("Controller not found or revoked.", 404)
            if not self.db.execute("SELECT 1 FROM devices WHERE device_id=? AND revoked=0",
                                   (device_id,)).fetchone():
                raise NetworkError("Node not found or revoked.", 404)
            self.db.executemany(
                "DELETE FROM grants WHERE controller_id=? AND device_id=? AND capability=?",
                [(controller_id, device_id, capability) for capability in set(capabilities)],
            )
            self.db.commit()
            if "storage.read" in capabilities:
                self.transfers.cancel_pair(controller_id, device_id)
                self.db.execute(
                    "DELETE FROM commands WHERE controller_id=? AND device_id=? AND action='storage.transfer.prepare'",
                    (controller_id, device_id),
                )
            if "storage.sync" in capabilities:
                self.db.execute(
                    "DELETE FROM commands WHERE controller_id=? AND device_id=? AND action='storage.scan'",
                    (controller_id, device_id),
                )
            if "device.bridge.status" in capabilities:
                self.db.execute(
                    "DELETE FROM commands WHERE controller_id=? AND device_id=? AND action='device.bridge.status'",
                    (controller_id, device_id),
                )
            if "device.screen.lock" in capabilities:
                self.db.execute(
                    "DELETE FROM commands WHERE controller_id=? AND device_id=? AND action='device.screen.lock'",
                    (controller_id, device_id),
                )
            if "device.screen.blackout" in capabilities:
                self.db.execute(
                    """DELETE FROM commands WHERE controller_id=? AND device_id=?
                       AND action IN ('device.screen.blackout','device.screen.blackout.stop')""",
                    (controller_id, device_id),
                )
            if "device.reboot" in capabilities:
                self.db.execute(
                    "DELETE FROM commands WHERE controller_id=? AND device_id=? AND action='device.reboot'",
                    (controller_id, device_id),
                )
            self.db.commit()
        return {"controller_id": controller_id, "device_id": device_id,
                "revoked_capabilities": sorted(set(capabilities))}

    def revoke_identity(self, principal_type: str, principal_id: str) -> dict:
        if principal_type == "node":
            table, key = "devices", "device_id"
        elif principal_type == "controller":
            table, key = "controllers", "controller_id"
        else:
            raise NetworkError("Identity type must be node or controller.")
        with self.lock:
            row = self.db.execute(f"SELECT revoked FROM {table} WHERE {key}=?", (principal_id,)).fetchone()
            if not row:
                raise NetworkError("Identity not found.", 404)
            self.db.execute(f"UPDATE {table} SET revoked=1,secret='' WHERE {key}=?", (principal_id,))
            if principal_type == "node":
                self.db.execute("DELETE FROM grants WHERE device_id=?", (principal_id,))
                self.db.execute("DELETE FROM commands WHERE device_id=?", (principal_id,))
            else:
                self.db.execute("DELETE FROM grants WHERE controller_id=?", (principal_id,))
                self.db.execute("DELETE FROM commands WHERE controller_id=?", (principal_id,))
            self.db.commit()
            self.transfers.cancel_principal(principal_type, principal_id)
        return {"principal_type": principal_type, "principal_id": principal_id, "revoked": True}

    def principal(self, kind: str, principal_id: str) -> dict:
        table, key = ("devices", "device_id") if kind == "node" else ("controllers", "controller_id")
        with self.lock:
            row = self.db.execute(f"SELECT * FROM {table} WHERE {key}=?", (principal_id,)).fetchone()
        if not row or row["revoked"]:
            raise NetworkError("Device identity was revoked or is unknown.", 401)
        return dict(row)

    def accept_nonce(self, principal_id: str, nonce: str, timestamp: int) -> None:
        if not 8 <= len(nonce) <= 128 or any(ch not in "0123456789abcdefABCDEF-_" for ch in nonce):
            raise NetworkError("Invalid request nonce.", 401)
        if abs(int(_now()) - timestamp) > MAX_CLOCK_SKEW:
            raise NetworkError("Request timestamp is outside the allowed window.", 401)
        with self.lock:
            try:
                self.db.execute(
                    "INSERT INTO nonces(principal_id,nonce,seen_at) VALUES(?,?,?)",
                    (principal_id, nonce, _now()),
                )
                self.db.execute("DELETE FROM nonces WHERE seen_at<?", (_now() - 600,))
                self.db.commit()
            except sqlite3.IntegrityError:
                raise NetworkError("Request replay was rejected.", 401) from None

    def heartbeat(self, device_id: str, data: dict) -> dict:
        status = data.get("status", "online")
        if status not in {"online", "idle", "degraded"}:
            raise NetworkError("Invalid node status.")
        version = str(data.get("app_version", ""))[:40]
        now = _now()
        with self.lock:
            cur = self.db.execute(
                "UPDATE devices SET last_seen=?,status=?,app_version=? WHERE device_id=? AND revoked=0",
                (now, status, version, device_id),
            )
            if cur.rowcount != 1:
                raise NetworkError("Node was revoked or removed.", 401)
            self.db.commit()
        return {"device_id": device_id, "tier": NODE, "status": status,
                "server_time": now, "commands_pending": self.pending_count(device_id), "next_check_seconds": 900}

    def pending_count(self, device_id: str) -> int:
        with self.lock:
            return int(self.db.execute(
                "SELECT COUNT(*) AS n FROM commands WHERE device_id=? AND status='pending' AND expires_at>?",
                (device_id, _now()),
            ).fetchone()["n"])

    def pending_commands(self, device_id: str) -> list[dict]:
        now = _now()
        with self.lock:
            rows = self.db.execute(
                """SELECT command_id,action,args_json FROM commands
                   WHERE device_id=? AND expires_at>? AND
                     (status='pending' OR (status='delivered' AND delivered_at<?))
                   ORDER BY created_at LIMIT 20""",
                (device_id, now, now - 60),
            ).fetchall()
            ids = [r["command_id"] for r in rows]
            self.db.executemany("UPDATE commands SET status='delivered',delivered_at=? WHERE command_id=?",
                                [(now, value) for value in ids])
            self.db.commit()
        return [{"command_id": r["command_id"], "action": r["action"],
                 "args": json.loads(r["args_json"])} for r in rows]

    def command_result(self, device_id: str, command_id: str, result: dict) -> None:
        payload = json.dumps(result)[:16_000]
        with self.lock:
            cur = self.db.execute(
                """UPDATE commands SET status='completed',result_json=?
                   WHERE command_id=? AND device_id=? AND status='delivered' AND expires_at>?""",
                (payload, command_id, device_id, _now()),
            )
            self.db.commit()
        if cur.rowcount != 1:
            raise NetworkError("Command is missing, expired or already completed.", 404)

    def enqueue_command(self, controller_id: str, device_id: str, action: str, args: dict) -> dict:
        if not isinstance(args, dict):
            raise NetworkError("Node command arguments must be an object.")
        if action == "storage.scan" and not args:
            required = "storage.sync"
        elif action == "storage.transfer.prepare" and set(args) == {
            "job_id", "volume_id", "path", "size", "chunk_size"
        }:
            required = "storage.read"
            job = self.transfers.status(controller_id, device_id, args["job_id"])
            if (job["volume_id"] != args["volume_id"] or job["path"] != args["path"]
                    or job["size"] != args["size"] or job["chunk_size"] != args["chunk_size"]):
                raise NetworkError("Transfer command does not match its server-issued job.")
        elif action == "device.bridge.status" and not args:
            required = "device.bridge.status"
        elif action == "device.screen.lock" and not args:
            required = "device.screen.lock"
        elif action == "device.reboot" and not args:
            required = "device.reboot"
        elif action == "device.screen.blackout" and set(args) == {"seconds"}:
            seconds = args.get("seconds")
            if isinstance(seconds, bool) or not isinstance(seconds, int) or seconds not in range(30, 301):
                raise NetworkError("Screen blackout duration must be an integer from 30 to 300 seconds.")
            required = "device.screen.blackout"
        elif action == "device.screen.blackout.stop" and not args:
            required = "device.screen.blackout"
        else:
            raise NetworkError("Unsupported Node command or arguments.")
        if not self.has_grant(controller_id, device_id, required):
            raise NetworkError(f"This controller lacks the {required} grant.", 403)
        command_id = uuid.uuid4().hex
        now = _now()
        expires_at = now + (60 if action in {
            "device.screen.lock", "device.reboot", "device.screen.blackout", "device.screen.blackout.stop"
        } else 120 if action == "device.bridge.status" else 900)
        if action == "storage.transfer.prepare":
            expires_at = self.transfers.status(controller_id, device_id, args["job_id"])["expires_at"]
        with self.lock:
            self.db.execute(
                """INSERT INTO commands(command_id,device_id,controller_id,action,args_json,status,created_at,expires_at)
                   VALUES(?,?,?,?,?,'pending',?,?)""",
                (command_id, device_id, controller_id, action, json.dumps(args), now, expires_at),
            )
            self.db.commit()
        return {"command_id": command_id, "status": "pending", "expires_at": expires_at}

    def controller_command_status(self, controller_id: str, device_id: str, command_id: str) -> dict:
        with self.lock:
            row = self.db.execute(
                """SELECT command_id,action,status,result_json,created_at,expires_at
                   FROM commands WHERE command_id=? AND controller_id=? AND device_id=?""",
                (command_id, controller_id, device_id),
            ).fetchone()
        required = {
            "device.bridge.status": "device.bridge.status",
            "device.screen.lock": "device.screen.lock",
            "device.reboot": "device.reboot",
            "device.screen.blackout": "device.screen.blackout",
            "device.screen.blackout.stop": "device.screen.blackout",
        }.get(row["action"] if row else "")
        if not row or not required:
            raise NetworkError("Typed device command was not found.", 404)
        if not self.has_grant(controller_id, device_id, required):
            raise NetworkError(f"Controller lacks the {required} grant for this Node.", 403)
        status = row["status"]
        if status != "completed" and row["expires_at"] <= _now():
            status = "expired"
        return {
            "command_id": row["command_id"], "action": row["action"],
            "status": status, "result": json.loads(row["result_json"]),
            "created_at": row["created_at"], "expires_at": row["expires_at"],
        }

    def create_transfer(self, controller_id: str, device_id: str,
                        volume_id: str, relative_path: str) -> dict:
        if not self.has_grant(controller_id, device_id, "storage.read"):
            raise NetworkError("Controller lacks the storage.read grant for this Node.", 403)
        entry = self.storage.get_entry(device_id, volume_id, relative_path)
        if not entry or entry["kind"] != "file":
            raise NetworkError("The requested file is not present in the Node's current storage index.", 404)
        job = self.transfers.create(
            device_id, controller_id, volume_id, relative_path,
            entry["size"], entry["sha256"],
        )
        try:
            command = self.enqueue_command(controller_id, device_id, "storage.transfer.prepare", {
                "job_id": job["job_id"], "volume_id": volume_id,
                "path": relative_path, "size": entry["size"], "chunk_size": job["chunk_size"],
            })
        except Exception:
            self.transfers.cancel(controller_id, device_id, job["job_id"])
            raise
        return {**job, "command_id": command["command_id"]}

    def has_grant(self, controller_id: str, device_id: str, capability: str) -> bool:
        controller = self.principal("controller", controller_id)
        node = self.principal("node", device_id)
        with self.lock:
            rows = self.db.execute(
                "SELECT capability FROM grants WHERE controller_id=? AND device_id=?",
                (controller_id, device_id),
            ).fetchall()
        actor = DeviceIdentity(controller_id, "pc", CONTROLLER)
        target = DeviceIdentity(device_id, "android", NODE)
        return authorize(actor, target, capability,
                         target_grants=frozenset(row["capability"] for row in rows))

    def nodes_for(self, controller_id: str) -> list[dict]:
        with self.lock:
            rows = self.db.execute(
                """SELECT d.device_id,d.display_name,d.platform,d.tier,
                          CASE WHEN d.last_seen<? THEN 'offline' ELSE d.status END AS status,
                          d.last_seen,d.app_version,GROUP_CONCAT(g.capability, ',') AS capabilities
                   FROM grants g JOIN devices d ON d.device_id=g.device_id
                   WHERE g.controller_id=? AND d.revoked=0
                   GROUP BY d.device_id ORDER BY d.display_name COLLATE NOCASE""",
                (_now() - 45 * 60, controller_id),
            ).fetchall()
        return [dict(row) for row in rows]

    def device(self, device_id: str) -> dict:
        with self.lock:
            row = self.db.execute(
                """SELECT device_id,display_name,platform,tier,status,last_seen,app_version
                   FROM devices WHERE device_id=? AND revoked=0""", (device_id,)
            ).fetchone()
        if not row:
            raise NetworkError("Node not found.", 404)
        return dict(row)


class NetworkApplication:
    def __init__(self, store: NetworkStore, config: dict):
        self.store = store
        self.config = config

    def handle(self, method: str, path: str, query: dict[str, str], headers: dict[str, str], body: bytes) -> tuple[int, dict]:
        try:
            data = json.loads(body or b"{}")
            if not isinstance(data, dict):
                raise NetworkError("Request body must be a JSON object.")
            if method == "GET" and path == "/health":
                return 200, {"service": "Automizer Network Server", "ok": True, "time": _now()}
            if method == "POST" and path == "/api/enroll":
                result = self.store.enroll(
                    str(data.get("enrollment_code") or ""),
                    self.config["enrollment_code"],
                    data.get("display_name"),
                )
                return 201, result

            if method == "POST" and path.startswith("/api/admin/"):
                if not hmac.compare_digest(headers.get("authorization", "").removeprefix("Bearer ").encode(),
                                           self.config["admin_token"].encode()):
                    raise NetworkError("Admin authorization failed.", 401)
                if path == "/api/admin/controllers":
                    return 201, self.store.create_controller(data.get("display_name"))
                if path == "/api/admin/grants":
                    return 200, self.store.grant(data.get("controller_id"), data.get("device_id"),
                                                 data.get("capabilities"))
                if path == "/api/admin/revoke-grants":
                    return 200, self.store.revoke_grants(data.get("controller_id"), data.get("device_id"),
                                                         data.get("capabilities"))
                if path == "/api/admin/revoke-device":
                    return 200, self.store.revoke_identity(data.get("principal_type"), data.get("principal_id"))
                raise NetworkError("Admin route not found.", 404)

            kind = "controller" if headers.get("x-controller-id") else "node"
            principal_id = headers.get("x-controller-id") if kind == "controller" else headers.get("x-node-id")
            principal_id = _safe_text(principal_id, "Authenticated identity", 128)
            principal = self.store.principal(kind, principal_id)
            prefix = "x-controller" if kind == "controller" else "x-node"
            timestamp = int(headers.get(f"{prefix}-time") or "")
            nonce = headers.get(f"{prefix}-nonce") or ""
            signature = headers.get(f"{prefix}-signature") or ""
            body_hash = hashlib.sha256(body or b"{}").hexdigest()
            signed_target = headers.get("_request_target") or path
            expected = hmac.new(bytes.fromhex(principal["secret"]),
                f"v1\n{method}\n{signed_target}\n{timestamp}\n{nonce}\n{body_hash}".encode(), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(expected, signature):
                raise NetworkError("Device authentication failed.", 401)
            self.store.accept_nonce(principal_id, nonce, timestamp)

            if kind == "node":
                if method == "POST" and path == "/api/node/heartbeat":
                    return 200, self.store.heartbeat(principal_id, data)
                if method == "GET" and path == "/api/node/commands":
                    return 200, {"commands": self.store.pending_commands(principal_id)}
                if method == "POST" and path.startswith("/api/node/commands/") and path.endswith("/result"):
                    command_id = path.split("/")[-2]
                    self.store.command_result(principal_id, command_id, data)
                    return 200, {"ok": True}
                if method == "POST" and path == "/api/node/storage/snapshot":
                    volume = _safe_text(data.get("volume_id"), "Volume ID", 128)
                    entries = data.get("entries")
                    if not isinstance(entries, list) or len(entries) > 5000:
                        raise NetworkError("A snapshot must contain at most 5,000 entries.")
                    result = self.store.storage.apply_snapshot(
                        principal_id, volume, entries,
                        complete=data.get("complete"),
                        inaccessible_prefixes=data.get("inaccessible_prefixes") or (),
                    )
                    return 200, result
                if method in {"GET", "POST"} and path.startswith("/api/node/transfers/"):
                    parts = path.split("/")
                    if method == "GET" and len(parts) == 5:
                        job_id = _safe_text(parts[4], "Transfer job ID", 64)
                        return 200, self.store.transfers.node_status(principal_id, job_id)
                    if method == "POST" and len(parts) == 7 and parts[5] == "chunks":
                        job_id = _safe_text(parts[4], "Transfer job ID", 64)
                        try:
                            chunk_index = int(parts[6])
                            offset = data.get("offset")
                            encoded = data.get("data_b64")
                            if not isinstance(encoded, str) or len(encoded) > 400_000:
                                raise NetworkError("Encoded chunk is missing or too large.")
                            payload = base64.b64decode(encoded, validate=True)
                        except (ValueError, TypeError):
                            raise NetworkError("Chunk encoding or index is invalid.") from None
                        return 200, self.store.transfers.put_chunk(
                            principal_id, job_id, chunk_index, offset, payload
                        )
                    if method == "POST" and len(parts) == 6 and parts[5] == "complete":
                        job_id = _safe_text(parts[4], "Transfer job ID", 64)
                        return 200, self.store.transfers.finalize(
                            principal_id, job_id, data.get("sha256")
                        )
                raise NetworkError("Node route not found.", 404)

            if method == "GET" and path == "/api/controller/nodes":
                return 200, {"nodes": self.store.nodes_for(principal_id)}
            if path.startswith("/api/controller/nodes/"):
                parts = path.split("/")
                if len(parts) >= 5:
                    device_id = parts[4]
                    self.store.device(device_id)
                    if method == "GET" and len(parts) == 8 and parts[5] == "commands" and parts[7] == "status":
                        return 200, self.store.controller_command_status(principal_id, device_id, parts[6])
                    if method == "POST" and len(parts) == 6 and parts[5] == "commands":
                        action = data.get("action")
                        required = {
                            "device.bridge.status": "device.bridge.status",
                            "device.screen.lock": "device.screen.lock",
                            "device.reboot": "device.reboot",
                            "device.screen.blackout": "device.screen.blackout",
                            "device.screen.blackout.stop": "device.screen.blackout",
                        }.get(action, "storage.sync")
                        if not self.store.has_grant(principal_id, device_id, required):
                            raise NetworkError(f"Controller lacks the {required} grant for this Node.", 403)
                        return 202, self.store.enqueue_command(principal_id, device_id, action, data.get("args", {}))
                    if method == "GET" and len(parts) == 6 and parts[5] == "storage":
                        if not self.store.has_grant(principal_id, device_id, "storage.read"):
                            raise NetworkError("Controller lacks the storage.read grant for this Node.", 403)
                        volume = query.get("volume_id", "internal")
                        parent = query.get("parent", "")
                        limit = int(query.get("limit", "200"))
                        return 200, {"entries": self.store.storage.children(device_id, volume, parent, limit),
                                     "overview": self.store.storage.overview(device_id)}
                    if method == "POST" and len(parts) == 6 and parts[5] == "transfers":
                        job = self.store.create_transfer(
                            principal_id, device_id,
                            data.get("volume_id", ""), data.get("path", ""),
                        )
                        return 202, job
                    if len(parts) >= 7 and parts[5] == "transfers":
                        job_id = _safe_text(parts[6], "Transfer job ID", 64)
                        if not self.store.has_grant(principal_id, device_id, "storage.read"):
                            raise NetworkError("Controller lacks the storage.read grant for this Node.", 403)
                        if method == "GET" and len(parts) == 7:
                            return 200, self.store.transfers.status(principal_id, device_id, job_id)
                        if method == "POST" and len(parts) == 8 and parts[7] == "cancel":
                            return 200, self.store.transfers.cancel(principal_id, device_id, job_id)
                        if method == "GET" and len(parts) == 9 and parts[7] == "chunks":
                            try:
                                chunk_index = int(parts[8])
                            except ValueError:
                                raise NetworkError("Chunk index is invalid.") from None
                            chunk = self.store.transfers.read_chunk(
                                principal_id, device_id, job_id, chunk_index
                            )
                            return 200, {
                                "job": chunk["job"], "chunk_index": chunk["chunk_index"],
                                "offset": chunk["offset"], "chunk_sha256": chunk["chunk_sha256"],
                                "data_b64": base64.b64encode(chunk["data"]).decode("ascii"),
                            }
            raise NetworkError("Route not found.", 404)
        except NetworkError as exc:
            return exc.status, {"error": str(exc)}
        except (StorageBridgeError, TransferError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            return 400, {"error": str(exc)[:300]}
        except Exception as exc:
            return 500, {"error": f"{type(exc).__name__}: {exc}"[:300]}


def load_config(folder: Path) -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "server.json"
    if path.exists():
        config = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(config.get("enrollment_code"), str) or not isinstance(config.get("admin_token"), str):
            raise RuntimeError(f"Invalid Network Server config: {path}")
        return config
    config = {"enrollment_code": secrets.token_urlsafe(24), "admin_token": secrets.token_urlsafe(48)}
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(config, indent=2), encoding="utf-8")
    try:
        os.chmod(temp, 0o600)
    except OSError:
        pass
    temp.replace(path)
    print(f"Created private Network Server credentials: {path}", flush=True)
    return config


def create_server(host: str, port: int, data_dir: Path, cert: Path | None = None,
                  key: Path | None = None) -> tuple[ThreadingHTTPServer, NetworkApplication]:
    config = load_config(data_dir)
    store = NetworkStore(data_dir / "network.db", data_dir / "storage-index.db")
    app = NetworkApplication(store, config)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def do_GET(self):
            self.dispatch("GET")

        def do_POST(self):
            self.dispatch("POST")

        def dispatch(self, method: str):
            parsed = urlsplit(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            if length < 0 or length > MAX_BODY:
                return self.send_json(413, {"error": "Request body too large."})
            body = self.rfile.read(length) if length else b"{}"
            query = {k: v[0] for k, v in parse_qs(parsed.query).items() if v}
            headers = {k.lower(): v for k, v in self.headers.items()}
            headers["_request_target"] = self.path
            status, result = app.handle(method, parsed.path, query, headers, body)
            self.send_json(status, result)

        def send_json(self, status: int, payload: dict):
            raw = _json_bytes(payload)
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    if cert and key:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(cert), str(key))
        server.socket = context.wrap_socket(server.socket, server_side=True)
    elif host not in {"127.0.0.1", "::1", "localhost"}:
        server.server_close()
        store.close()
        raise RuntimeError("TLS certificate and key are mandatory when binding outside localhost.")
    return server, app


def main():
    parser = argparse.ArgumentParser(description="Automizer's independent Network Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8791)
    parser.add_argument("--data-dir", type=Path, default=Path.home() / ".automizer-network")
    parser.add_argument("--cert", type=Path)
    parser.add_argument("--key", type=Path)
    parser.add_argument("--show-credentials", action="store_true",
                        help="print the local enrollment/admin credentials and exit")
    args = parser.parse_args()
    if args.show_credentials:
        print(json.dumps(load_config(args.data_dir), indent=2))
        return
    server, app = create_server(args.host, args.port, args.data_dir, args.cert, args.key)
    print(f"Automizer Network Server listening on {args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
        app.store.close()


if __name__ == "__main__":
    main()
