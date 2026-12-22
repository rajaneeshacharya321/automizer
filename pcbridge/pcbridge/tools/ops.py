"""LocalBridge parity, part 2: commands, background processes, git write operations, project notes, workspace info.

Registered together with the fs_* tools (needs `[workspace] roots`). Design:
- Commands run with their cwd inside an allowed root. Ordinary commands run without a prompt. Commands that look destructive,
  install software, download, or rewrite git history are "risky": they need approval in the overlay (tool name
  `run_command_risky`, listed in `safety.require_approval`). The check is a safety net for mistakes, NOT a sandbox.
  Text sent into a running process is checked the same way.
- A command that mentions a secret file (pcbridge.toml, ngrok.yml, .env, keys, pcbridge_data ...) is refused outright.
- Git writes (init, add, commit, checkout) need no approval, but secret files are never staged and `git_init` writes a .gitignore.
"""
import atexit
import collections
import fnmatch
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from ..safety import Blocked
from .dev import NO_WINDOW, _excludes, _git, kill_tree, package_manager

MAX_OUT = 12000
MAX_INPUT = 20000
DEFAULT_TIMEOUT_S = 60
MAX_TIMEOUT_S = 600
GRACE_S = 3                       # stop_process: time to exit on its own after its input is closed

RISKY = re.compile(r"""(?ix)
    (?:^|[\s;|&({`"']|[\\/](?=[\w-]+\.exe\b))
    (?:rm|del|erase|rmdir|rd|ri|remove-item|format|diskpart|shutdown|restart-computer|stop-computer|
       taskkill|stop-process|kill|reg|regedit|sc|net|netsh|schtasks|icacls|takeown|cipher|sudo|runas|
       curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod|invoke-expression|iex|bitsadmin|certutil|
       set-executionpolicy|setx|move|mv|rename|ren|move-item|mi)(?:\.exe)?(?:[\s;|&)}"'`]|$)
  | \b(?:pip3?|npm|pnpm|yarn|npx|choco|winget|scoop|cargo|go|uv|poetry|conda)\s+
        (?:install|i|add|uninstall|remove|update|upgrade|get)\b
  | -m\s+pip\b
  | \bgit(?:\.exe)?\s+(?:(?:-C\s+(?:"[^"]*"|'[^']*'|\S+)|-c\s+\S+|--[\w-]+(?:=\S+)?)\s+)*
        (?:push|reset|clean|rebase|restore|remote|config|filter-branch|gc|reflog|stash\s+drop|branch\s+-d|checkout\s+--)
  | -enc(?:odedcommand)?\b
  | frombase64string
""")

GITIGNORE_EXTRA = [".venv/", "venv/", "__pycache__/", "*.pyc", ".pytest_cache/", "node_modules/", "pcbridge_data/"]


def looks_risky(command: str) -> bool:
    return bool(RISKY.search(command))


def mentions_secret(command: str, blocked: list[str]) -> str | None:
    """Name of the secret-looking thing a command touches, or None. Cheap word-level check, easy to evade on purpose-built input."""
    for tok in re.split(r"""[\s"'\\/;|&()<>=,]+""", command.lower()):
        if not tok:
            continue
        if "pcbridge_data" in tok or "ngrok" in tok or tok.endswith(".toml") or tok == ".pcbridge":
            return tok
        if any(fnmatch.fnmatch(tok, pat) for pat in blocked):
            return tok
        if "*" in tok and any(x in tok for x in ("toml", "env", "ngrok", "pem", "key")):
            return tok
    return None


SHELLS = ("powershell", "pwsh", "cmd", "bash", "sh")
PS_PREFIX = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ProgressPreference='SilentlyContinue'; "


def shell_argv(command: str, shell: str = "powershell") -> list[str]:
    """argv that runs `command` in a shell: powershell (default), pwsh, cmd, bash or sh, by name or by full path (LocalBridge's
    optional shell executable). Anything else is refused instead of quietly running PowerShell."""
    raw = (shell or "powershell").strip().strip('"')
    name = Path(raw.replace("\\", "/")).stem.lower()                # 'C:\Program Files\Git\bin\bash.exe' -> 'bash'
    if name not in SHELLS:
        raise Blocked(f"Unknown shell '{shell}'. Use powershell (default), pwsh, cmd, bash or sh, or the full path of one of them.")
    if os.path.isabs(raw):
        if not os.path.isfile(raw):
            raise Blocked(f"The shell '{raw}' does not exist.")
        exe = raw
    elif name in ("powershell", "cmd"):
        exe = name                                                  # part of Windows
    else:
        exe = shutil.which(name)
        if not exe:
            raise Blocked(f"The shell '{name}' is not installed or not on PATH.")
    if name == "cmd":
        return [exe, "/d", "/s", "/c", command]
    if name in ("powershell", "pwsh"):
        return [exe, "-NoProfile", "-NonInteractive", "-Command", PS_PREFIX + command]
    return [exe, "-c", command]


def tail(text: str) -> str:
    return text if len(text) <= MAX_OUT else "(start cut off)\n" + text[-MAX_OUT:]


def clip_bytes(text: str, max_bytes: int) -> str:
    """Keep only the last max_bytes bytes of text (0 or less: no extra limit)."""
    if max_bytes <= 0:
        return text
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return text
    return "(start cut off)\n" + raw[-max_bytes:].decode("utf-8", errors="ignore")


def run_command_sync(argv, cwd, timeout) -> tuple[str, int | None, float, bool]:
    t0 = time.time()
    p = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         creationflags=NO_WINDOW)
    timed_out = False
    try:
        out, _ = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        kill_tree(p.pid)
        out, _ = p.communicate()
    return out.decode("utf-8", errors="replace"), p.returncode, time.time() - t0, timed_out


class Proc:
    """A background process whose output is collected by a reader thread."""

    def __init__(self, pid_name: str, command: str, cwd: str, popen: subprocess.Popen):
        self.name, self.command, self.cwd, self.p = pid_name, command, cwd, popen
        self.lines: collections.deque = collections.deque(maxlen=3000)
        self.n = 0
        self.cursor = 0
        self.partial = ""                  # text without a newline yet, such as a prompt waiting for input
        self.started = time.time()
        self.lock = threading.Lock()
        threading.Thread(target=self._pump, daemon=True).start()

    def _add(self, raw: bytes):
        self.n += 1
        self.lines.append((self.n, raw.decode("utf-8", errors="replace").rstrip()))

    def _pump(self):
        pending = b""
        while chunk := self.p.stdout.read1(4096):
            *complete, pending = (pending + chunk).split(b"\n")
            with self.lock:
                for raw in complete:
                    self._add(raw)
                self.partial = pending.decode("utf-8", errors="replace").rstrip()
        with self.lock:
            if pending:
                self._add(pending)
            self.partial = ""

    def read(self, everything: bool = False, max_lines: int = 0, advance: bool = True) -> str:
        with self.lock:
            start = 0 if everything else self.cursor
            out = [t for n, t in self.lines if n > start]
            if self.partial:
                out.append(self.partial)
            if advance:
                self.cursor = self.n
        return tail("\n".join(out[-max_lines:] if max_lines > 0 else out))

    def send(self, data: str) -> None:
        if self.p.poll() is not None:
            raise Blocked(f"{self.name} has already exited.")
        try:
            self.p.stdin.write(data.encode("utf-8"))
            self.p.stdin.flush()
        except (OSError, ValueError) as e:
            raise Blocked(f"{self.name} no longer accepts input ({e}).")

    def status(self) -> str:
        rc = self.p.poll()
        return "running" if rc is None else f"exited ({rc})"


class Processes:
    def __init__(self):
        self.items: dict[str, Proc] = {}
        self.counter = 0
        atexit.register(self.stop_all)

    def start(self, command, cwd, argv) -> Proc:
        p = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.PIPE,
                             creationflags=NO_WINDOW)
        self.counter += 1
        proc = Proc(f"p{self.counter}", command, cwd, p)
        self.items[proc.name] = proc
        return proc

    def get(self, name: str) -> Proc:
        if name not in self.items:
            raise Blocked(f"No process '{name}'. Use list_processes.")
        return self.items[name]

    def stop(self, name: str, force: bool = False) -> str:
        proc = self.get(name)
        if proc.p.poll() is None and not force:          # ask nicely first: end of input
            try:
                proc.p.stdin.close()
                proc.p.wait(GRACE_S)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if proc.p.poll() is None:
            kill_tree(proc.p.pid)
            try:
                proc.p.wait(5)
            except subprocess.TimeoutExpired:
                pass
        return proc.status()

    def stop_all(self):
        for name in list(self.items):
            try:
                self.stop(name, force=True)
            except Exception:
                pass


def project_kind(root: Path) -> str:
    marks = [("package.json", "node"), ("pyproject.toml", "python"), ("requirements.txt", "python"), ("pytest.ini", "python"),
             ("Cargo.toml", "rust"), ("go.mod", "go"), ("pom.xml", "java"), ("build.gradle", "java")]
    found = [kind for f, kind in marks if (root / f).exists() or (root / "pcbridge" / f).exists()]
    return ", ".join(dict.fromkeys(found)) or "unknown"


def register(server, ctx):
    ws = getattr(ctx, "workspace", None)
    if ws is None:
        return
    procs = ctx.processes = Processes()
    notes_file = Path(ctx.cfg.data_dir) / "project_context.json"
    notes_lock = threading.Lock()       # several agents save notes at once

    def folder(path: str) -> Path:
        p = ws.resolve(path or str(ws.roots[0]), must_exist=True)
        return p if p.is_dir() else p.parent

    def prepare(command: str, cwd: str, shell: str):
        if not command.strip():
            raise Blocked("Empty command.")
        secret = mentions_secret(command, ws.blocked)
        if secret:
            raise Blocked(f"The command mentions '{secret}', which looks like a secret or pcbridge's private data. Not allowed.")
        workdir = folder(cwd)
        risky = looks_risky(command)
        return workdir, risky, shell_argv(command, shell)

    ctx.prepare_command = prepare          # run_tests(command=...) applies the very same checks

    # ---- commands ---------------------------------------------------------------------
    @server.tool()
    async def run_command(command: str, cwd: str = "", timeout_s: int = DEFAULT_TIMEOUT_S, shell: str = "powershell") -> str:
        """Run a finite shell command (PowerShell by default; shell can also be 'cmd', 'pwsh', 'bash', 'sh' or the full path of
        one of them) with cwd inside a workspace folder.
        Runs right away, except commands that delete, move, install, download or rewrite git history: those need the
        user's approval in the overlay. Commands that mention secret files are refused. Use start_process for servers."""
        workdir, risky, argv = prepare(command, cwd, shell)
        timeout = max(1, min(int(timeout_s), MAX_TIMEOUT_S))
        name = "run_command_risky" if risky else "run_command"
        approval = f"Run: {command[:200]}" if risky else None
        async with ctx.action(name, detail={"command": command[:300], "cwd": ws.rel(workdir)}, approval=approval):
            out, rc, secs, timed_out = await ctx.sync(run_command_sync, argv, str(workdir), timeout)
        note = f"timed out after {timeout}s and was stopped" if timed_out else f"exit {rc}, {secs:.1f}s"
        return f"{tail(out)}\n[{note}]"

    @server.tool()
    async def start_process(command: str, cwd: str = "", shell: str = "powershell") -> str:
        """Start a long-running command (dev server, watcher) in the background. Returns its id: use read_process_output,
        send_process_input and stop_process. Same approval rules as run_command. Processes end when pcbridge stops."""
        workdir, risky, argv = prepare(command, cwd, shell)
        name = "run_command_risky" if risky else "start_process"
        approval = f"Start: {command[:200]}" if risky else None
        async with ctx.action(name, detail={"command": command[:300], "cwd": ws.rel(workdir)}, approval=approval):
            proc = await ctx.sync(procs.start, command, str(workdir), argv)
        return f"started {proc.name} (pid {proc.p.pid}) in {ws.rel(workdir)}"

    @server.tool()
    async def read_process_output(process_id: str = "", everything: bool = False, max_lines: int = 0,
                                  max_bytes: int = 0) -> str:
        """Output of a background process: what is new since the last read (everything=true: the whole buffer) and its
        status. Leave process_id empty for the recent output of every process. max_lines keeps only the last lines,
        max_bytes only the last bytes."""
        if not process_id:
            async with ctx.action("read_process_output", detail={"id": "all"}):
                parts = [f"== {p.name} [{p.status()}] {p.command[:80]}\n{p.read(True, max_lines or 40, advance=False)}"
                         for p in procs.items.values()]
            return clip_bytes("\n\n".join(parts), max_bytes) or "No background processes."
        proc = procs.get(process_id)
        async with ctx.action("read_process_output", detail={"id": process_id}):
            out = await ctx.sync(proc.read, everything, max_lines)
        return f"{clip_bytes(out, max_bytes) or '(no new output)'}\n[{proc.name}: {proc.status()}]"

    @server.tool()
    async def read_terminal(process_id: str = "", max_lines: int = 0) -> str:
        """Recent output of the background processes pcbridge started (LocalBridge's read_terminal). Does not consume
        anything: read_process_output still returns what is new. process_id limits it to one process, max_lines
        keeps only the last lines (default 100). There is no VS Code terminal to scrape, only our own processes."""
        limit = max_lines if max_lines > 0 else 100
        if process_id:
            targets = [procs.get(process_id)]
        else:
            targets = list(procs.items.values())
        if not targets:
            return "No background processes."
        async with ctx.action("read_terminal", detail={"id": process_id or "all"}):
            def work():
                return [f"== {p.name} [{p.status()}] {p.command[:80]}\n{p.read(True, limit, advance=False) or '(no output yet)'}"
                        for p in targets]
            parts = await ctx.sync(work)
        return tail("\n\n".join(parts))

    @server.tool()
    async def send_process_input(process_id: str, text: str, press_enter: bool = True) -> str:
        """Type into a background process started with start_process (press_enter adds the newline). The rules of
        run_command apply to what you send: destructive-looking input needs approval, secret files are refused."""
        proc = procs.get(process_id)
        if len(text) > MAX_INPUT:
            raise Blocked(f"Send at most {MAX_INPUT} characters at once.")
        secret = mentions_secret(text, ws.blocked)
        if secret:
            raise Blocked(f"The input mentions '{secret}', which looks like a secret or pcbridge's private data. Not allowed.")
        risky = looks_risky(text)
        name = "run_command_risky" if risky else "send_process_input"
        approval = f"Send to {process_id} ({proc.command[:80]}): {text[:200]}" if risky else None
        data = text + "\n" if press_enter and not text.endswith("\n") else text
        async with ctx.action(name, detail={"id": process_id, "chars": len(data)}, approval=approval):
            await ctx.sync(proc.send, data)             # the text itself is not logged: it may be a password
        return f"sent {len(data)} characters to {process_id}"

    @server.tool()
    async def list_processes() -> str:
        """Background processes started by start_process."""
        if not procs.items:
            return "No background processes."
        return "\n".join(f"{p.name}  {p.status():12}  {int(time.time() - p.started)}s  {p.command[:80]}" for p in procs.items.values())

    @server.tool()
    async def stop_process(process_id: str, force: bool = False) -> str:
        """Stop a background process and everything it started. It first gets a few seconds to exit after its input is
        closed; force=true kills it at once."""
        async with ctx.action("stop_process", detail={"id": process_id}):
            status = await ctx.sync(procs.stop, process_id, force)
        return f"{process_id}: {status}"

    # ---- git writes -------------------------------------------------------------------
    def toplevel(path: str) -> Path:
        cwd = folder(path)
        return Path(_git(ws, cwd, ["rev-parse", "--show-toplevel"]).strip())

    def unstage_secrets(top: Path) -> list[str]:
        removed = []
        # -z: without it git quotes non-ASCII paths, and a quoted name no longer matches the secret patterns
        for n in filter(None, _git(ws, top, ["diff", "--cached", "--name-only", "-z"]).split("\0")):
            parts = [x.lower() for x in n.split("/")]
            if ws.is_secret(Path(n)) or "pcbridge_data" in parts:
                _git(ws, top, ["rm", "--cached", "-q", "--", n])
                removed.append(n)
        return removed

    @server.tool()
    async def git_init(path: str = "") -> str:
        """Turn a workspace folder into a git repository and create/extend .gitignore so secrets, .venv and pcbridge_data are never committed."""
        cwd = folder(path)
        async with ctx.action("git_init", detail={"path": ws.rel(cwd)}):
            def work():
                made = "already a repository" if (cwd / ".git").exists() else (
                    _git(ws, cwd, ["init", "-q", "-b", "main"]) or "initialised")
                gi = cwd / ".gitignore"
                have = gi.read_text(encoding="utf-8").splitlines() if gi.exists() else []
                want = list(ws.blocked) + GITIGNORE_EXTRA
                missing = [w for w in want if w not in have]
                if missing:
                    gi.write_text("\n".join(have + missing) + "\n", encoding="utf-8")
                return made, len(missing)
            made, added = await ctx.sync(work)
        return f"{ws.rel(cwd)}: {made}; .gitignore {'updated (+' + str(added) + ' lines)' if added else 'already complete'}"

    @server.tool()
    async def git_add(paths: list[str] | None = None, path: str = "") -> str:
        """Stage files. paths: files or folders (default: everything under the repository). Secret files and pcbridge_data are never staged."""
        cwd = folder(path)
        targets = [str(ws.resolve(p, must_exist=True)) for p in paths] if paths else ["."]
        async with ctx.action("git_add", detail={"path": ws.rel(cwd), "paths": targets[:5]}):
            def work():
                _git(ws, cwd, ["add", "-A", "--", *targets, *_excludes(ws)])
                top = toplevel(path)
                removed = unstage_secrets(top)
                return _git(ws, top, ["status", "--short"]), removed
            status, removed = await ctx.sync(work)
        extra = f"\n(unstaged secret files: {', '.join(removed)})" if removed else ""
        return f"{status or '(nothing to stage)'}{extra}"

    @server.tool()
    async def git_commit(message: str, add_all: bool = False, path: str = "", paths: list[str] | None = None) -> str:
        """Commit the staged changes (add_all=true stages everything first, minus secrets). Never pushes.
        paths: commit only these files or folders (new and deleted files included, relative to path), leaving whatever
        else is staged alone. Use it when other agents work in the same repository."""
        if not message.strip():
            raise Blocked("A commit message is required.")
        cwd = folder(path)
        targets = [f":(literal){ws.resolve(str(cwd / p)).as_posix()}" for p in paths or []]
        async with ctx.action("git_commit", detail={"path": ws.rel(cwd), "message": message[:120]}):
            def work():
                top = toplevel(path)
                only, removed = [], []
                if targets:
                    _git(ws, top, ["add", "-A", "--", *targets, *_excludes(ws)])
                    names = _git(ws, top, ["diff", "--cached", "--name-only", "--no-renames", "-z", "--", *targets])
                    files = [n for n in names.split("\0") if n and not ws.is_secret(Path(n))
                             and "pcbridge_data" not in n.lower().split("/")]
                    if not files:
                        return "nothing to commit (no changes in those paths)", removed
                    if len(files) > 200:
                        raise Blocked(f"{len(files)} files: too many for paths. Commit a smaller folder at a time.")
                    only = ["--", *[f":(literal){n}" for n in files]]
                else:
                    if add_all:
                        _git(ws, top, ["add", "-A", "--", ".", *_excludes(ws)])
                    removed = unstage_secrets(top)
                    if not _git(ws, top, ["diff", "--cached", "--name-only"]).strip():
                        return "nothing to commit (no staged changes)", removed
                ident = []
                for key in ("user.name", "user.email"):
                    try:
                        has = _git(ws, top, ["config", key]).strip()
                    except Blocked:
                        has = ""
                    if not has:
                        ident += ["-c", f"{key}={'pcbridge' if key == 'user.name' else 'pcbridge@localhost'}"]
                _git(ws, top, [*ident, "commit", "-q", "-m", message, *only])
                return _git(ws, top, ["log", "-1", "--pretty=format:committed %h %s"]), removed
            result, removed = await ctx.sync(work)
        extra = f"\n(unstaged secret files: {', '.join(removed)})" if removed else ""
        return result + extra

    @server.tool()
    async def git_checkout(branch: str, create: bool = False, path: str = "") -> str:
        """Switch to a branch (create=true makes it). Git refuses if your uncommitted changes would be overwritten."""
        if not re.fullmatch(r"[\w][\w./-]*", branch):
            raise Blocked("Bad branch name.")
        cwd = folder(path)
        async with ctx.action("git_checkout", detail={"path": ws.rel(cwd), "branch": branch}):
            # The trailing "--" makes git read the name as a branch only: without it, a file name here would silently
            # throw away that file's uncommitted changes.
            await ctx.sync(_git, ws, cwd, ["checkout", *(["-b"] if create else []), branch, "--"])
        return f"now on {branch}"

    # ---- workspace info, project notes ------------------------------------------------
    @server.tool()
    async def get_workspace_info() -> str:
        """Workspace folders with project type, package manager, git branch and number of changed files."""
        async with ctx.action("get_workspace_info"):
            def work():
                rows = []
                for r in ws.roots:
                    try:
                        status = _git(ws, r, ["status", "--short", "--branch"]).splitlines()
                        git = f"branch: {status[0].removeprefix('## ')} | changed files: {len(status) - 1}"
                    except Blocked:
                        git = "(no git repository)"
                    rows.append(f"{r}  | type: {project_kind(r)} | package manager: {package_manager(r) or 'none'} | {git}")
                return "\n".join(rows)
            return await ctx.sync(work)

    def load_notes() -> dict:
        try:
            return json.loads(notes_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    @server.tool()
    async def get_project_context() -> str:
        """Shared project notes (summary, objective, active task, todos, known issues, conventions) left by earlier sessions."""
        async with ctx.action("get_project_context"):
            notes = await ctx.sync(load_notes)
        return json.dumps(notes, indent=2) if notes else "No project notes yet. Use update_project_context."

    @server.tool()
    async def update_project_context(project_summary: str = "", current_objective: str = "", active_task: str = "",
                                     task_status: str = "", architecture_notes: str = "", conventions: str = "",
                                     todos: list[str] | None = None, known_issues: list[str] | None = None) -> str:
        """Save project notes for future sessions. Only the fields you pass are changed; lists replace the old list."""
        fields = {"projectSummary": project_summary, "currentObjective": current_objective, "activeTask": active_task,
                  "taskStatus": task_status, "architectureNotes": architecture_notes, "conventions": conventions}
        if task_status and task_status not in ("pending", "in_progress", "done"):
            raise Blocked("task_status must be pending, in_progress or done.")
        async with ctx.action("update_project_context"):
            def work():
                with notes_lock:
                    return save()

            def save():
                notes = load_notes()
                changed = []
                for k, v in fields.items():
                    if v:
                        notes[k] = v
                        changed.append(k)
                for k, v in (("todos", todos), ("knownIssues", known_issues)):
                    if v is not None:
                        notes[k] = list(v)
                        changed.append(k)
                notes["lastUpdated"] = time.strftime("%Y-%m-%d %H:%M:%S")
                hist = notes.get("history", [])
                hist.append({"t": notes["lastUpdated"], "changed": changed})
                notes["history"] = hist[-30:]
                tmp = notes_file.with_suffix(".tmp")        # a reader must never see a half-written file
                tmp.write_text(json.dumps(notes, indent=2), encoding="utf-8")
                tmp.replace(notes_file)
                return changed
            changed = await ctx.sync(work)
        return f"saved: {', '.join(changed) or 'nothing changed'}"
