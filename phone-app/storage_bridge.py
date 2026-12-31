"""Persistent metadata index for the Automizer phone/PC storage bridge.

This first layer stores directory metadata, not file contents. The scanner and
authenticated transfer transport are separate so partial/denied scans can never
be mistaken for authoritative deletions.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from pathlib import PurePosixPath
from typing import Any, Callable, Iterable


MAX_ENTRIES_PER_SCAN = 250_000
MAX_PATH_LENGTH = 4096
MAX_NAME_LENGTH = 255
MAX_MIME_LENGTH = 160
_VOLUME_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class StorageBridgeError(ValueError):
    """Invalid or unsafe storage-index input."""


def normalize_path(value: Any, *, allow_root: bool = True) -> str:
    if not isinstance(value, str) or len(value) > MAX_PATH_LENGTH or "\x00" in value:
        raise StorageBridgeError("Storage path is missing or too long.")
    if value == "":
        if allow_root:
            return ""
        raise StorageBridgeError("A file path cannot be the volume root.")
    if value.startswith(("/", "\\")) or "\\" in value or re.match(r"^[A-Za-z]:", value):
        raise StorageBridgeError("Storage paths must be relative to an indexed volume.")
    parts = value.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise StorageBridgeError("Storage path contains an unsafe component.")
    if any(len(part) > MAX_NAME_LENGTH for part in parts):
        raise StorageBridgeError("A storage path component is too long.")
    if any(any(ord(ch) < 32 for ch in part) for part in parts):
        raise StorageBridgeError("Storage path contains a control character.")
    normalized = str(PurePosixPath(*parts))
    if normalized != value:
        raise StorageBridgeError("Storage path is not normalized.")
    return normalized


def _entry(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise StorageBridgeError("Each storage entry must be an object.")
    path = normalize_path(raw.get("path"), allow_root=True)
    kind = raw.get("kind")
    if not isinstance(kind, str) or kind not in {"directory", "file"}:
        raise StorageBridgeError("Storage entry kind must be directory or file.")
    size = raw.get("size", 0)
    if isinstance(size, bool) or not isinstance(size, int) or not 0 <= size <= 2**63 - 1:
        raise StorageBridgeError("Storage entry size must be a non-negative integer.")
    modified_ns = raw.get("modified_ns", 0)
    if isinstance(modified_ns, bool) or not isinstance(modified_ns, int) or not 0 <= modified_ns <= 2**63 - 1:
        raise StorageBridgeError("Modification time must be a non-negative integer timestamp.")
    mime = raw.get("mime_type") or ""
    if not isinstance(mime, str) or len(mime) > MAX_MIME_LENGTH:
        raise StorageBridgeError("MIME type is invalid or too long.")
    digest = raw.get("sha256") or ""
    if not isinstance(digest, str) or (digest and not _SHA256.fullmatch(digest)):
        raise StorageBridgeError("SHA-256 must be 64 lowercase hexadecimal characters.")
    if kind == "directory" and digest:
        raise StorageBridgeError("Directory entries cannot have a file-content hash.")
    if path == "" and kind != "directory":
        raise StorageBridgeError("The volume root must be a directory.")
    parent = path.rpartition("/")[0] if "/" in path else ""
    name = path.rpartition("/")[2] if path else ""
    return {
        "path": path,
        "parent_path": parent,
        "name": name,
        "kind": kind,
        "size": size if kind == "file" else 0,
        "modified_ns": modified_ns,
        "mime_type": mime if kind == "file" else "",
        "sha256": digest,
    }


def _under(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


class StorageIndex:
    """SQLite-backed per-device directory snapshots and index queries."""

    def __init__(self, path: str | Path | None = None, clock: Callable[[], float] = time.time):
        if path is None:
            path = Path.home() / ".automizer" / "storage-index.db"
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._clock = clock
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.path, timeout=5, isolation_level=None, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.execute("PRAGMA busy_timeout=5000")
        if self.path != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS storage_scans (
                device_id TEXT NOT NULL,
                volume_id TEXT NOT NULL,
                scan_id TEXT NOT NULL,
                scanned_at REAL NOT NULL,
                complete INTEGER NOT NULL,
                entry_count INTEGER NOT NULL,
                inaccessible_json TEXT NOT NULL DEFAULT '[]',
                PRIMARY KEY(device_id, volume_id)
            );
            CREATE TABLE IF NOT EXISTS storage_entries (
                device_id TEXT NOT NULL,
                volume_id TEXT NOT NULL,
                path TEXT NOT NULL,
                parent_path TEXT NOT NULL,
                name TEXT NOT NULL,
                kind TEXT NOT NULL CHECK(kind IN ('directory','file')),
                size INTEGER NOT NULL,
                modified_ns INTEGER NOT NULL,
                mime_type TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                scan_id TEXT NOT NULL,
                indexed_at REAL NOT NULL,
                PRIMARY KEY(device_id, volume_id, path)
            );
            CREATE INDEX IF NOT EXISTS storage_children
                ON storage_entries(device_id, volume_id, parent_path, kind, name);
            CREATE INDEX IF NOT EXISTS storage_hash
                ON storage_entries(device_id, volume_id, sha256) WHERE sha256 <> '';
        """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def apply_snapshot(
        self,
        device_id: str,
        volume_id: str,
        entries: Iterable[dict[str, Any]],
        *,
        complete: bool,
        inaccessible_prefixes: Iterable[str] = (),
    ) -> dict[str, Any]:
        if not isinstance(device_id, str) or not device_id.strip() or len(device_id) > 128:
            raise StorageBridgeError("Device ID is invalid.")
        if not isinstance(volume_id, str) or not _VOLUME_ID.fullmatch(volume_id):
            raise StorageBridgeError("Volume ID is invalid.")
        if not isinstance(complete, bool):
            raise StorageBridgeError("Scan completeness must be explicit.")
        inaccessible = sorted({normalize_path(p, allow_root=False) for p in inaccessible_prefixes})
        normalized: dict[str, dict[str, Any]] = {}
        for raw in entries:
            if len(normalized) >= MAX_ENTRIES_PER_SCAN:
                raise StorageBridgeError("This scan exceeds the entry limit.")
            row = _entry(raw)
            if row["path"] in normalized:
                raise StorageBridgeError("Scan contains a duplicate path.")
            normalized[row["path"]] = row

        scan_id = uuid.uuid4().hex
        now = float(self._clock())
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                old = self._db.execute(
                    "SELECT COUNT(*) AS n FROM storage_entries WHERE device_id=? AND volume_id=?",
                    (device_id, volume_id),
                ).fetchone()["n"]
                for row in normalized.values():
                    self._db.execute("""
                        INSERT INTO storage_entries(
                            device_id,volume_id,path,parent_path,name,kind,size,modified_ns,
                            mime_type,sha256,scan_id,indexed_at
                        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(device_id,volume_id,path) DO UPDATE SET
                            parent_path=excluded.parent_path, name=excluded.name, kind=excluded.kind,
                            size=excluded.size, modified_ns=excluded.modified_ns,
                            mime_type=excluded.mime_type, sha256=excluded.sha256,
                            scan_id=excluded.scan_id, indexed_at=excluded.indexed_at
                    """, (
                        device_id, volume_id, row["path"], row["parent_path"], row["name"],
                        row["kind"], row["size"], row["modified_ns"], row["mime_type"],
                        row["sha256"], scan_id, now,
                    ))

                removed = 0
                if complete:
                    stale = self._db.execute(
                        "SELECT path FROM storage_entries WHERE device_id=? AND volume_id=? AND scan_id<>?",
                        (device_id, volume_id, scan_id),
                    ).fetchall()
                    deletions = [
                        (device_id, volume_id, row["path"])
                        for row in stale
                        if not any(_under(row["path"], prefix) for prefix in inaccessible)
                    ]
                    self._db.executemany(
                        "DELETE FROM storage_entries WHERE device_id=? AND volume_id=? AND path=?",
                        deletions,
                    )
                    removed = len(deletions)

                self._db.execute("""
                    INSERT INTO storage_scans(device_id,volume_id,scan_id,scanned_at,complete,entry_count,inaccessible_json)
                    VALUES(?,?,?,?,?,?,?)
                    ON CONFLICT(device_id,volume_id) DO UPDATE SET
                        scan_id=excluded.scan_id, scanned_at=excluded.scanned_at,
                        complete=excluded.complete, entry_count=excluded.entry_count,
                        inaccessible_json=excluded.inaccessible_json
                """, (device_id, volume_id, scan_id, now, int(complete), len(normalized),
                      json.dumps(inaccessible)))
                current = self._db.execute(
                    "SELECT COUNT(*) AS n FROM storage_entries WHERE device_id=? AND volume_id=?",
                    (device_id, volume_id),
                ).fetchone()["n"]
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return {
            "scan_id": scan_id,
            "received": len(normalized),
            "previous_entries": old,
            "removed": removed,
            "indexed_entries": current,
            "complete": complete,
            "scanned_at": now,
        }

    def children(self, device_id: str, volume_id: str, parent_path: str = "", limit: int = 500) -> list[dict[str, Any]]:
        parent = normalize_path(parent_path)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise StorageBridgeError("Page size must be between 1 and 500.")
        with self._lock:
            rows = self._db.execute("""
                SELECT path,parent_path,name,kind,size,modified_ns,mime_type,sha256,scan_id,indexed_at
                FROM storage_entries WHERE device_id=? AND volume_id=? AND parent_path=?
                ORDER BY CASE kind WHEN 'directory' THEN 0 ELSE 1 END, name COLLATE NOCASE
                LIMIT ?
            """, (device_id, volume_id, parent, limit)).fetchall()
        return [dict(row) for row in rows]

    def get_entry(self, device_id: str, volume_id: str, path: str) -> dict[str, Any] | None:
        normalized = normalize_path(path, allow_root=False)
        with self._lock:
            row = self._db.execute(
                """SELECT path,parent_path,name,kind,size,modified_ns,mime_type,sha256,scan_id,indexed_at
                   FROM storage_entries WHERE device_id=? AND volume_id=? AND path=?""",
                (device_id, volume_id, normalized),
            ).fetchone()
        return dict(row) if row else None

    def overview(self, device_id: str) -> dict[str, Any]:
        with self._lock:
            counts = self._db.execute("""
                SELECT COUNT(*) AS entries,
                       SUM(CASE WHEN kind='file' THEN 1 ELSE 0 END) AS files,
                       SUM(CASE WHEN kind='directory' THEN 1 ELSE 0 END) AS directories,
                       COALESCE(SUM(CASE WHEN kind='file' THEN size ELSE 0 END),0) AS indexed_bytes
                FROM storage_entries WHERE device_id=?
            """, (device_id,)).fetchone()
            scans = self._db.execute("""
                SELECT volume_id,scan_id,scanned_at,complete,entry_count,inaccessible_json
                FROM storage_scans WHERE device_id=? ORDER BY volume_id
            """, (device_id,)).fetchall()
        return {
            **dict(counts),
            "volumes": [dict(row) for row in scans],
        }
