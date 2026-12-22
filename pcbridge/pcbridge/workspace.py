"""File access for coding work, confined to the folders listed in `[workspace] roots`.

Every path goes through Workspace.resolve(): it must land inside an allowed root after resolving `..` and symlinks,
must not be a secret file (pcbridge.toml, ngrok.yml, .env, keys ...) and must not be inside pcbridge_data/ (audit log,
browser profile with cookies, tunnel token). Every file change is snapshotted first so fs_undo can put the old version back.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import time
from pathlib import Path

from .safety import Blocked

UNDO_DEPTH = 20                      # snapshots kept per file
ROOTS_FILE = "workspace_roots.json"  # folders the user approved with fs_add_root (in the data dir)
SENSITIVE_HOME_DIRS = (".ssh", ".aws", ".azure", ".gnupg", ".kube", ".pcbridge")   # never offered as a workspace folder


def glob_regex(pattern: str) -> re.Pattern:
    """Glob -> regex over '/'-separated paths: ** spans folders (or none), * and ? stay inside one name,
    [abc] is a character class and {a,b} means either."""
    out, i, braces = [], 0, 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
            continue
        if pattern.startswith("**", i):
            out.append(".*")
            i += 2
            continue
        c = pattern[i]
        close = pattern.find("]", i + 2) if c == "[" else -1
        if c == "*":
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif close > 0:
            body = pattern[i + 1:close].replace("\\", "\\\\")
            out.append("[" + ("^" + body[1:] if body[0] in "!^" else body) + "]")
            i = close
        elif c == "{":
            braces += 1
            out.append("(?:")
        elif c == "}" and braces:
            braces -= 1
            out.append(")")
        elif c == "," and braces:
            out.append("|")
        else:
            out.append(re.escape(c))
        i += 1
    try:
        return re.compile("".join(out) + r"\Z", re.IGNORECASE)
    except re.error:
        raise Blocked(f"Bad glob pattern: {pattern}")


class Workspace:
    def __init__(self, cfg):
        ws = cfg.workspace
        self.roots = [Path(r).expanduser().resolve() for r in ws.roots if str(r).strip()]
        self.blocked = [p.lower() for p in ws.blocked_files]
        self.skip_dirs = {d.lower() for d in ws.skip_dirs}
        self.max_read_chars = int(ws.max_read_chars)
        self.private = [Path(cfg.data_dir).resolve()]
        self.undo_dir = Path(cfg.data_dir) / "undo"
        self._seq = 0
        self.fixed = list(self.roots)                       # from pcbridge.toml: the tools cannot take these away
        self.roots_file = Path(cfg.data_dir) / ROOTS_FILE
        self._load_added()

    # ---- folders added while pcbridge runs (fs_add_root) -------------------------------
    def _load_added(self) -> None:
        """Folders the user approved earlier, as long as they still exist and are still acceptable."""
        try:
            saved = json.loads(self.roots_file.read_text(encoding="utf-8"))["roots"]
            candidates = [str(x) for x in saved]
        except (OSError, ValueError, KeyError, TypeError):
            return
        for raw in candidates:
            try:
                self.roots.append(self.vet_new_root(raw))
            except Blocked:
                continue                                    # moved, deleted, or now part of another folder

    def _save_added(self) -> None:
        added = [str(r) for r in self.roots if r not in self.fixed]
        self.roots_file.parent.mkdir(parents=True, exist_ok=True)
        self.roots_file.write_text(json.dumps({"roots": added}, indent=2), encoding="utf-8")

    def vet_new_root(self, raw: str) -> Path:
        """The resolved folder if it may become a workspace folder. Blocked says why not (nothing is asked of the user yet)."""
        typed = (raw or "").strip().strip('"')
        p = Path(typed).expanduser()
        if not typed or not p.is_absolute():
            raise Blocked("Give the full path of an existing folder, for example C:\\Users\\me\\Projects\\app.")
        p = p.resolve()
        if not p.is_dir():
            raise Blocked(f"'{typed}' is not an existing folder.")
        for r in self.roots:
            if p == r or p.is_relative_to(r):
                raise Blocked(f"{p} is already inside the allowed folder {r}.")
        home = Path.home().resolve()
        system = [Path(os.environ[v]).resolve() for v in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData")
                  if os.environ.get(v)]
        if p == Path(p.anchor) or p == home or home.is_relative_to(p):
            raise Blocked("That folder is too broad (a whole drive or your whole user profile). Name the project folder itself.")
        if any(p.is_relative_to(s) for s in system):
            raise Blocked("Windows and program folders cannot be added.")
        if any(p.is_relative_to(home / d) for d in SENSITIVE_HOME_DIRS):
            raise Blocked("That folder holds credentials or pcbridge's own bridge files. Not allowed.")
        if any(p == d or p.is_relative_to(d) for d in self.private):
            raise Blocked("pcbridge's own data folder cannot be added.")
        return p

    def add_root(self, p: Path) -> None:
        if p not in self.roots:
            self.roots.append(p)                            # the same list object is shared with the other tool modules
            self._save_added()

    def remove_root(self, raw: str) -> Path:
        typed = (raw or "").strip().strip('"')
        if not typed or not Path(typed).expanduser().is_absolute():
            raise Blocked("Give the full path of the folder, as fs_roots shows it.")
        p = Path(typed).expanduser().resolve()
        if p in self.fixed:
            raise Blocked(f"{p} comes from pcbridge.toml. The user has to remove it there.")
        if p not in self.roots:
            raise Blocked(f"{p} is not one of the added folders (fs_roots lists them).")
        self.roots.remove(p)
        self._save_added()
        return p

    # ---- paths ------------------------------------------------------------------------
    def resolve(self, path: str, must_exist: bool = False) -> Path:
        if not self.roots:
            raise Blocked("No workspace folders are allowed. Ask the user to add one under [workspace] roots.")
        raw = (path or "").strip().strip('"')
        p = Path(raw).expanduser()
        if not p.is_absolute():
            p = self.roots[0] / p
        p = p.resolve()
        if not any(p == r or p.is_relative_to(r) for r in self.roots):
            raise Blocked(f"'{raw}' is outside the allowed folders: {', '.join(str(r) for r in self.roots)}")
        if any(p == d or p.is_relative_to(d) for d in self.private):
            raise Blocked("pcbridge's own data folder is off limits (audit log, browser cookies, tunnel token).")
        if self.is_secret(p):
            raise Blocked(f"'{p.name}' looks like a secret (config, key or .env file). Ask the user.")
        if must_exist and not p.exists():
            raise Blocked(f"'{raw}' does not exist.")
        return p

    def is_secret(self, p: Path) -> bool:
        name = p.name.lower()
        return any(fnmatch.fnmatch(name, pat) for pat in self.blocked)

    def rel(self, p: Path) -> str:
        for r in self.roots:
            if p == r or p.is_relative_to(r):
                return str(p.relative_to(r.parent))     # 'Automizer\pcbridge\x.py': root name kept for clarity
        return str(p)

    @staticmethod
    def _is_link(p: Path) -> bool:
        return os.path.islink(p) or getattr(os.path, "isjunction", lambda _: False)(p)

    def _link_ok(self, p: Path) -> bool:
        """True for an ordinary entry, or a link/junction whose target is inside a root and not private or secret."""
        if not self._is_link(p):
            return True
        try:
            real = p.resolve()
        except (OSError, RuntimeError):
            return False
        return (any(real == r or real.is_relative_to(r) for r in self.roots)
                and not any(real == d or real.is_relative_to(d) for d in self.private)
                and not self.is_secret(real))

    def walk(self, base: Path, pattern: str = "*", limit: int = 200) -> list[Path]:
        """Files under base matching a glob, skipping skip_dirs, newest first. A pattern without '/' ('*.py') matches
        file names at any depth; one with '/' ('src/*', 'src/**/*.{ts,tsx}') matches the path below base."""
        pat = (pattern or "*").replace("\\", "/").removeprefix("./")
        rx, by_name = glob_regex(pat), "/" not in pat
        out: list[Path] = []
        for dirpath, dirnames, filenames in os.walk(base):
            dp = Path(dirpath)
            # os.walk follows Windows junctions, so a link must not lead anywhere resolve() would refuse.
            dirnames[:] = [d for d in dirnames if d.lower() not in self.skip_dirs and self._link_ok(dp / d)]
            if any(dp == d or dp.is_relative_to(d) for d in self.private):
                dirnames[:] = []
                continue
            for f in filenames:
                fp = dp / f
                if self.is_secret(fp) or not self._link_ok(fp):
                    continue
                if rx.match(f if by_name else fp.relative_to(base).as_posix()):
                    out.append(fp)
            if len(out) >= limit * 5:                    # enough candidates; avoid walking a whole drive
                break
        out.sort(key=lambda x: x.stat().st_mtime if x.exists() else 0, reverse=True)
        return out[:limit]

    # ---- reading ----------------------------------------------------------------------
    @staticmethod
    def read_text(p: Path) -> str:
        data = p.read_bytes()
        if b"\x00" in data[:4096]:
            raise Blocked(f"'{p.name}' is a binary file.")
        return data.decode("utf-8", errors="replace")

    @staticmethod
    def read_exact(p: Path) -> str:
        """Content for changing a file: strict UTF-8, line endings untouched (a lossy decode would damage it on write)."""
        data = p.read_bytes()
        if b"\x00" in data[:4096]:
            raise Blocked(f"'{p.name}' is a binary file.")
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            raise Blocked(f"'{p.name}' is not valid UTF-8, so editing it here would damage it.")

    def search(self, base: Path, query: str, regex=False, case_sensitive=True, include="*", limit=200) -> list[str]:
        flags = 0 if case_sensitive else re.IGNORECASE
        try:
            rx = re.compile(query if regex else re.escape(query), flags)
        except re.error as e:
            raise Blocked(f"Bad regular expression: {e}")
        files = [base] if base.is_file() else self.walk(base, include or "*", limit=5000)
        hits: list[str] = []
        for f in files:
            try:
                if f.stat().st_size > 2_000_000:
                    continue
                text = self.read_text(f)
            except (OSError, Blocked):
                continue
            for n, line in enumerate(text.splitlines(), 1):
                if rx.search(line):
                    hits.append(f"{self.rel(f)}:{n}: {line.strip()[:200]}")
                    if len(hits) >= limit:
                        return hits
        return hits

    # ---- undo -------------------------------------------------------------------------
    def _undo_file(self, p: Path) -> Path:
        return self.undo_dir / (hashlib.sha1(str(p).lower().encode()).hexdigest()[:16] + ".json")

    def snapshot(self, p: Path) -> None:
        """Remember the current content (None = file did not exist) before a change."""
        self.undo_dir.mkdir(parents=True, exist_ok=True)
        uf = self._undo_file(p)
        try:
            stack = json.loads(uf.read_text(encoding="utf-8"))["stack"]
        except (OSError, ValueError, KeyError):
            stack = []
        prev = p.read_bytes().decode("utf-8", errors="surrogateescape") if p.is_file() else None
        self._seq = max(time.time_ns(), self._seq + 1)              # orders changes across files
        stack.append({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "seq": self._seq, "content": prev})
        uf.write_text(json.dumps({"path": str(p), "stack": stack[-UNDO_DEPTH:]}), encoding="utf-8")

    def latest_change(self) -> Path:
        """The file with the most recent change that can still be undone."""
        best = (0, "")
        for uf in self.undo_dir.glob("*.json"):
            try:
                data = json.loads(uf.read_text(encoding="utf-8"))
                best = max(best, (data["stack"][-1].get("seq", 0), data["path"]))
            except (OSError, ValueError, KeyError, IndexError):
                continue
        if not best[0]:
            raise Blocked("Nothing to undo.")
        return Path(best[1])

    def undo(self, p: Path) -> str:
        uf = self._undo_file(p)
        try:
            data = json.loads(uf.read_text(encoding="utf-8"))
            entry = data["stack"].pop()
        except (OSError, ValueError, KeyError, IndexError):
            raise Blocked(f"Nothing to undo for '{p.name}'.")
        if entry["content"] is None:
            if p.exists():
                p.unlink()
            result = "removed (it did not exist before)"
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(entry["content"].encode("utf-8", errors="surrogateescape"))
            result = f"restored the version from {entry['t']}"
        uf.write_text(json.dumps(data), encoding="utf-8")
        return result

    # ---- writing ----------------------------------------------------------------------
    @staticmethod
    def put(p: Path, content: str) -> None:
        """Write without a snapshot (callers take one first)."""
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8", newline="")

    def write(self, p: Path, content: str) -> None:
        self.snapshot(p)
        self.put(p, content)

    def edit(self, p: Path, old: str, new: str, replace_all: bool = False) -> int:
        text = self.read_exact(p)
        if text.count("\r\n") * 2 > text.count("\n"):       # Windows line endings: fs_read shows lines without the \r
            new = new.replace("\r\n", "\n").replace("\n", "\r\n")
            if old not in text:
                old = old.replace("\r\n", "\n").replace("\n", "\r\n")
        count = text.count(old) if old else 0
        if count == 0:
            raise Blocked("old_string was not found. Read the file again and copy the text exactly.")
        if count > 1 and not replace_all:
            raise Blocked(f"old_string matches {count} places. Add surrounding lines to make it unique, or set replace_all.")
        self.write(p, text.replace(old, new) if replace_all else text.replace(old, new, 1))
        return count if replace_all else 1

    def delete(self, p: Path) -> None:
        if not p.is_file():
            raise Blocked("Only single files can be deleted (use fs_rmdir for a folder).")
        self.snapshot(p)
        p.unlink()

    def check_removable(self, raw: str, p: Path) -> int:
        """May this folder be deleted as a whole? Returns how many files it holds."""
        typed = Path((raw or "").strip().strip('"')).expanduser()
        if not typed.is_absolute():
            typed = self.roots[0] / typed
        if os.path.islink(typed) or getattr(os.path, "isjunction", lambda _: False)(typed):
            raise Blocked("That path is a link to another folder. Remove the link yourself, or name the real folder.")
        if not p.is_dir():
            raise Blocked(f"'{p.name}' is not a folder (use fs_delete for a file).")
        if any(r.is_relative_to(p) for r in self.roots):
            raise Blocked("A whole workspace folder cannot be deleted.")
        if any(d.is_relative_to(p) for d in self.private):
            raise Blocked("That folder holds pcbridge's own data.")
        count = 0
        for dirpath, dirnames, filenames in os.walk(p):
            dp = Path(dirpath)
            # The delete removes a link but not what it points to, so do not look behind links.
            dirnames[:] = [d for d in dirnames if not self._is_link(dp / d)]
            dependency = any(part.lower() in self.skip_dirs for part in dp.relative_to(p.parent).parts)
            for f in filenames:
                count += 1
                if not dependency and self.is_secret(dp / f):       # .venv and node_modules ship harmless *.pem files
                    raise Blocked(f"That folder holds '{f}', which looks like a secret file. Delete it yourself.")
        return count
