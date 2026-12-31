"""Bounded, resumable file-byte staging for the Automizer Network Server.

Authorization is deliberately enforced by NetworkStore before these primitives
are called. This module additionally binds every job to its issued Node and
Controller IDs and never accepts a client-selected filesystem path.
"""
from __future__ import annotations

import hashlib
import os
import re
import secrets
import sqlite3
import threading
import time
from pathlib import Path

from storage_bridge import StorageBridgeError, normalize_path

CHUNK_SIZE = 256 * 1024
MAX_FILE_SIZE = 512 * 1024 * 1024
MAX_ACTIVE_JOBS_PER_NODE = 4
MAX_ACTIVE_JOBS_PER_CONTROLLER = 8
MAX_RESERVED_BYTES = 2 * 1024 * 1024 * 1024
JOB_TTL_SECONDS = 24 * 60 * 60
MAX_CHUNK_REQUESTS_PER_MINUTE = 120
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_VOLUME = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


class TransferError(ValueError):
    """Invalid, unauthorized or inconsistent transfer state."""


class TransferStore:
    """SQLite job ledger with bounded disk-backed chunk staging."""

    def __init__(self, database: str | Path, spool_dir: str | Path,
                 clock=time.time):
        self.database = str(database)
        self.spool_dir = Path(spool_dir).resolve()
        self.spool_dir.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        self.lock = threading.RLock()
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.database, timeout=10, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA busy_timeout=10000")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS transfer_jobs (
                job_id TEXT PRIMARY KEY,
                node_id TEXT NOT NULL,
                controller_id TEXT NOT NULL,
                volume_id TEXT NOT NULL,
                relative_path TEXT NOT NULL,
                expected_size INTEGER NOT NULL,
                expected_sha256 TEXT NOT NULL DEFAULT '',
                chunk_size INTEGER NOT NULL,
                received_bytes INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL,
                final_sha256 TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS transfer_node_status
                ON transfer_jobs(node_id,status,created_at);
            CREATE INDEX IF NOT EXISTS transfer_controller_status
                ON transfer_jobs(controller_id,status,created_at);
            CREATE TABLE IF NOT EXISTS transfer_chunks (
                job_id TEXT NOT NULL REFERENCES transfer_jobs(job_id) ON DELETE CASCADE,
                chunk_index INTEGER NOT NULL,
                byte_length INTEGER NOT NULL,
                sha256 TEXT NOT NULL,
                PRIMARY KEY(job_id,chunk_index)
            );
            CREATE TABLE IF NOT EXISTS transfer_events (
                principal_id TEXT NOT NULL,
                action TEXT NOT NULL,
                occurred_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS transfer_events_window
                ON transfer_events(principal_id,action,occurred_at);
        """)
        self.cleanup_expired()

    def close(self):
        with self.lock:
            self.db.close()

    def _part(self, job_id: str) -> Path:
        return self.spool_dir / (job_id + ".part")

    def _final(self, job_id: str) -> Path:
        return self.spool_dir / (job_id + ".bin")

    def _row(self, job_id: str):
        row = self.db.execute("SELECT * FROM transfer_jobs WHERE job_id=?", (job_id,)).fetchone()
        if not row:
            raise TransferError("Transfer job was not found.")
        if row["expires_at"] <= self.clock() and row["status"] not in {"cancelled", "expired"}:
            self._cancel_locked(job_id, "expired")
            raise TransferError("Transfer job expired.")
        return row

    @staticmethod
    def _public(row) -> dict:
        return {
            "job_id": row["job_id"], "node_id": row["node_id"],
            "controller_id": row["controller_id"], "volume_id": row["volume_id"],
            "path": row["relative_path"], "size": row["expected_size"],
            "chunk_size": row["chunk_size"], "received_bytes": row["received_bytes"],
            "status": row["status"], "sha256": row["final_sha256"] or row["expected_sha256"],
            "expires_at": row["expires_at"],
        }

    def _rate_limit(self, principal_id: str, action: str):
        now = float(self.clock())
        self.db.execute(
            "DELETE FROM transfer_events WHERE occurred_at<?", (now - 60,)
        )
        count = self.db.execute(
            "SELECT COUNT(*) AS n FROM transfer_events WHERE principal_id=? AND action=? AND occurred_at>=?",
            (principal_id, action, now - 60),
        ).fetchone()["n"]
        if count >= MAX_CHUNK_REQUESTS_PER_MINUTE:
            raise TransferError("Transfer chunk rate limit reached; retry shortly.")
        self.db.execute(
            "INSERT INTO transfer_events(principal_id,action,occurred_at) VALUES(?,?,?)",
            (principal_id, action, now),
        )
        self.db.commit()

    def create(self, node_id: str, controller_id: str, volume_id: str,
               relative_path: str, size: int, sha256: str = "") -> dict:
        if not isinstance(node_id, str) or not node_id.startswith("node-") or len(node_id) > 128:
            raise TransferError("Node identity is invalid.")
        if not isinstance(controller_id, str) or not controller_id.startswith("controller-") or len(controller_id) > 128:
            raise TransferError("Controller identity is invalid.")
        if not isinstance(volume_id, str) or not _VOLUME.fullmatch(volume_id):
            raise TransferError("Volume ID is invalid.")
        try:
            path = normalize_path(relative_path, allow_root=False)
        except StorageBridgeError as exc:
            raise TransferError(str(exc)) from None
        if isinstance(size, bool) or not isinstance(size, int) or not 0 <= size <= MAX_FILE_SIZE:
            raise TransferError(f"File size must be between 0 bytes and {MAX_FILE_SIZE} bytes.")
        if sha256 and (not isinstance(sha256, str) or not _SHA256.fullmatch(sha256)):
            raise TransferError("Expected SHA-256 is invalid.")
        now = float(self.clock())
        with self.lock:
            self.cleanup_expired()
            node_count = self.db.execute(
                "SELECT COUNT(*) AS n FROM transfer_jobs WHERE node_id=? AND status IN ('pending','uploading') AND expires_at>?",
                (node_id, now)).fetchone()["n"]
            controller_count = self.db.execute(
                "SELECT COUNT(*) AS n FROM transfer_jobs WHERE controller_id=? AND status IN ('pending','uploading') AND expires_at>?",
                (controller_id, now)).fetchone()["n"]
            reserved = self.db.execute(
                "SELECT COALESCE(SUM(expected_size),0) AS n FROM transfer_jobs WHERE status IN ('pending','uploading','complete') AND expires_at>?",
                (now,)).fetchone()["n"]
            if node_count >= MAX_ACTIVE_JOBS_PER_NODE or controller_count >= MAX_ACTIVE_JOBS_PER_CONTROLLER:
                raise TransferError("Too many active transfers for this Node or Controller.")
            if reserved + size > MAX_RESERVED_BYTES:
                raise TransferError("Network Server transfer storage quota is full.")
            job_id = secrets.token_hex(16)
            expires = now + JOB_TTL_SECONDS
            part = self._part(job_id)
            with part.open("xb") as stream:
                stream.truncate(size)
            try:
                self.db.execute(
                    """INSERT INTO transfer_jobs(job_id,node_id,controller_id,volume_id,relative_path,
                       expected_size,expected_sha256,chunk_size,status,created_at,expires_at)
                       VALUES(?,?,?,?,?,?,?,?, 'pending',?,?)""",
                    (job_id, node_id, controller_id, volume_id, path, size, sha256,
                     CHUNK_SIZE, now, expires))
                self.db.commit()
            except Exception:
                part.unlink(missing_ok=True)
                raise
            return self._public(self._row(job_id))

    def put_chunk(self, node_id: str, job_id: str, chunk_index: int,
                  offset: int, payload: bytes) -> dict:
        if not isinstance(payload, bytes) or not 1 <= len(payload) <= CHUNK_SIZE:
            raise TransferError("Chunk length is outside the allowed range.")
        digest = hashlib.sha256(payload).hexdigest()
        with self.lock:
            row = self._row(job_id)
            if row["node_id"] != node_id:
                raise TransferError("Transfer belongs to a different Node.")
            self._rate_limit(node_id, "upload")
            if row["status"] not in {"pending", "uploading"}:
                raise TransferError("Transfer is not accepting chunks.")
            if isinstance(chunk_index, bool) or not isinstance(chunk_index, int) or chunk_index < 0:
                raise TransferError("Chunk index is invalid.")
            if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
                raise TransferError("Chunk offset is invalid.")
            expected_offset = chunk_index * row["chunk_size"]
            expected_length = min(row["chunk_size"], row["expected_size"] - expected_offset)
            if expected_offset >= row["expected_size"] or offset != expected_offset or len(payload) != expected_length:
                raise TransferError("Chunk index, offset or length does not match the transfer manifest.")
            previous = self.db.execute(
                "SELECT byte_length,sha256 FROM transfer_chunks WHERE job_id=? AND chunk_index=?",
                (job_id, chunk_index)).fetchone()
            if previous:
                if previous["byte_length"] == len(payload) and previous["sha256"] == digest:
                    return {"job_id": job_id, "chunk_index": chunk_index,
                            "received_bytes": row["received_bytes"], "duplicate": True}
                raise TransferError("A retry conflicts with the previously accepted chunk.")
            if offset != row["received_bytes"]:
                raise TransferError("Chunks must be uploaded sequentially without gaps.")
            part = self._part(job_id)
            if not part.is_file():
                raise TransferError("Transfer staging file is missing.")
            with part.open("r+b") as stream:
                stream.seek(offset)
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            received = row["received_bytes"] + len(payload)
            self.db.execute(
                "INSERT INTO transfer_chunks(job_id,chunk_index,byte_length,sha256) VALUES(?,?,?,?)",
                (job_id, chunk_index, len(payload), digest))
            self.db.execute("UPDATE transfer_jobs SET received_bytes=?,status='uploading' WHERE job_id=?",
                            (received, job_id))
            self.db.commit()
            return {"job_id": job_id, "chunk_index": chunk_index,
                    "received_bytes": received, "duplicate": False}

    def finalize(self, node_id: str, job_id: str, sha256: str) -> dict:
        if not isinstance(sha256, str) or not _SHA256.fullmatch(sha256):
            raise TransferError("Final SHA-256 is invalid.")
        with self.lock:
            row = self._row(job_id)
            if row["node_id"] != node_id:
                raise TransferError("Transfer belongs to a different Node.")
            if row["status"] == "complete":
                if row["final_sha256"] == sha256:
                    return self._public(row)
                raise TransferError("Completed transfer cannot be finalized with a different hash.")
            if row["status"] not in {"pending", "uploading"} or row["received_bytes"] != row["expected_size"]:
                raise TransferError("Transfer is incomplete.")
            chunks = self.db.execute(
                "SELECT COUNT(*) AS n FROM transfer_chunks WHERE job_id=?", (job_id,)).fetchone()["n"]
            expected_chunks = (row["expected_size"] + row["chunk_size"] - 1) // row["chunk_size"]
            if chunks != expected_chunks:
                raise TransferError("Transfer is missing one or more chunks.")
            digest = hashlib.sha256()
            with self._part(job_id).open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            actual = digest.hexdigest()
            if actual != sha256 or (row["expected_sha256"] and actual != row["expected_sha256"]):
                self._cancel_locked(job_id, "failed")
                raise TransferError("Final file checksum does not match the transfer manifest.")
            os.replace(self._part(job_id), self._final(job_id))
            self.db.execute(
                "UPDATE transfer_jobs SET status='complete',final_sha256=? WHERE job_id=?",
                (actual, job_id))
            self.db.commit()
            return self._public(self._row(job_id))

    def read_chunk(self, controller_id: str, node_id: str, job_id: str,
                   chunk_index: int) -> dict:
        with self.lock:
            row = self._row(job_id)
            if row["controller_id"] != controller_id or row["node_id"] != node_id:
                raise TransferError("Transfer belongs to a different Controller or Node.")
            self._rate_limit(controller_id, "download")
            if row["status"] != "complete":
                raise TransferError("Transfer is not complete.")
            if isinstance(chunk_index, bool) or not isinstance(chunk_index, int) or chunk_index < 0:
                raise TransferError("Chunk index is invalid.")
            offset = chunk_index * row["chunk_size"]
            if offset >= row["expected_size"]:
                raise TransferError("Chunk index is outside the transfer.")
            length = min(row["chunk_size"], row["expected_size"] - offset)
            with self._final(job_id).open("rb") as stream:
                stream.seek(offset)
                payload = stream.read(length)
            if len(payload) != length:
                raise TransferError("Completed transfer staging data is truncated.")
            return {"job": self._public(row), "chunk_index": chunk_index,
                    "offset": offset, "data": payload,
                    "chunk_sha256": hashlib.sha256(payload).hexdigest()}

    def status(self, controller_id: str, node_id: str, job_id: str) -> dict:
        with self.lock:
            row = self._row(job_id)
            if row["controller_id"] != controller_id or row["node_id"] != node_id:
                raise TransferError("Transfer belongs to a different Controller or Node.")
            return self._public(row)

    def node_status(self, node_id: str, job_id: str) -> dict:
        with self.lock:
            row = self._row(job_id)
            if row["node_id"] != node_id:
                raise TransferError("Transfer belongs to a different Node.")
            return self._public(row)

    def _cancel_locked(self, job_id: str, state: str = "cancelled"):
        self.db.execute("UPDATE transfer_jobs SET status=? WHERE job_id=?", (state, job_id))
        self.db.execute("DELETE FROM transfer_chunks WHERE job_id=?", (job_id,))
        self.db.commit()
        self._part(job_id).unlink(missing_ok=True)
        self._final(job_id).unlink(missing_ok=True)

    def cancel(self, controller_id: str, node_id: str, job_id: str) -> dict:
        with self.lock:
            row = self._row(job_id)
            if row["controller_id"] != controller_id or row["node_id"] != node_id:
                raise TransferError("Transfer belongs to a different Controller or Node.")
            self._cancel_locked(job_id)
            return {"job_id": job_id, "status": "cancelled"}

    def cancel_principal(self, principal_type: str, principal_id: str):
        column = {"node": "node_id", "controller": "controller_id"}.get(principal_type)
        if not column:
            raise TransferError("Principal type is invalid.")
        with self.lock:
            rows = self.db.execute(
                f"SELECT job_id FROM transfer_jobs WHERE {column}=? AND status IN ('pending','uploading','complete')",
                (principal_id,)).fetchall()
            for row in rows:
                self._cancel_locked(row["job_id"])

    def cancel_pair(self, controller_id: str, node_id: str):
        with self.lock:
            rows = self.db.execute(
                """SELECT job_id FROM transfer_jobs
                   WHERE controller_id=? AND node_id=?
                     AND status IN ('pending','uploading','complete')""",
                (controller_id, node_id)).fetchall()
            for row in rows:
                self._cancel_locked(row["job_id"])

    def cleanup_expired(self):
        with self.lock:
            rows = self.db.execute(
                "SELECT job_id FROM transfer_jobs WHERE expires_at<=? AND status NOT IN ('expired','cancelled','failed')",
                (self.clock(),)).fetchall()
            for row in rows:
                self._cancel_locked(row["job_id"], "expired")
