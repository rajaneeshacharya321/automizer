"""Read-only git tools and a test runner for the workspace (part of the LocalBridge replacement).

Only registered together with the fs_* tools, i.e. when `[workspace] roots` is set. Git calls are fixed argv lists (no shell,
nothing the model types is ever run as a command), always inside an allowed root, and secret files (blocked_files) are
left out of diffs. run_tests asks for approval only if 'run_tests' is listed in safety.require_approval.
"""
import asyncio
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from ..safety import Blocked

MAX_OUT = 12000
GIT_TIMEOUT_S = 20
TEST_TIMEOUT_S = 300
MAX_TEST_TIMEOUT_S = 1800
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CMD_UNSAFE = re.compile(r'[&|<>^%!"\r\n]')
LOCKFILES = (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("bun.lockb", "bun"), ("bun.lock", "bun"),
             ("package-lock.json", "npm"))


def kill_tree(pid: int) -> None:
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)


def _git(ws, cwd, args: list[str]) -> str:
    try:
        r = subprocess.run(["git", "--no-pager", *args], cwd=cwd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT_S, creationflags=NO_WINDOW)
    except FileNotFoundError:
        raise Blocked("git is not installed or not on PATH.")
    except subprocess.TimeoutExpired:
        raise Blocked(f"git timed out after {GIT_TIMEOUT_S}s.")
    if r.returncode != 0:
        raise Blocked((r.stderr or r.stdout).strip()[:500] or f"git failed ({r.returncode})")
    out = r.stdout
    return out if len(out) <= MAX_OUT else out[:MAX_OUT] + "\n(cut off: narrow it with path)"


def _excludes(ws) -> list[str]:
    return [f":(exclude,glob)**/{pat}" for pat in ws.blocked] + [":(exclude,glob)**/pcbridge_data/**"]


def package_manager(folder: Path) -> str:
    """npm, pnpm, yarn or bun, judged by the lock file. '' if the folder is not a Node project."""
    for lock, name in LOCKFILES:
        if (folder / lock).exists():
            return name
    return "npm" if (folder / "package.json").exists() else ""


def _project_python(cwd: Path, roots) -> str:
    """The project's own .venv interpreter if there is one between cwd and its workspace root, else pcbridge's."""
    for d in (cwd, *cwd.parents):
        for exe in (d / ".venv" / "Scripts" / "python.exe", d / ".venv" / "bin" / "python"):
            if exe.is_file():
                return str(exe)
        if d in roots:
            break
    return sys.executable


def _detect_test_command(cwd: Path, args: list[str], script: str = "test", python: str = sys.executable) -> list[str]:
    if (cwd / "package.json").exists():
        pm = package_manager(cwd)
        return [pm, "run", script, *(["--", *args] if args and pm == "npm" else args)]
    if (cwd / "Cargo.toml").exists():
        return ["cargo", "test", *args]
    if (cwd / "go.mod").exists():
        return ["go", "test", "./...", *args]
    if (cwd / "pom.xml").exists():
        wrapper = cwd / "mvnw.cmd"
        return [str(wrapper) if wrapper.exists() else "mvn", "test", *args]
    if (cwd / "build.gradle").exists() or (cwd / "build.gradle.kts").exists():
        wrapper = cwd / "gradlew.bat"
        return [str(wrapper) if wrapper.exists() else "gradle", "test", *args]
    if (cwd / "pytest.ini").exists() or (cwd / "tests").is_dir() or (cwd / "pyproject.toml").exists():
        return [python, "-m", "pytest", "-q", "--color=no", *args]
    raise Blocked("No test setup found there (package.json, Cargo.toml, go.mod, pom.xml, build.gradle or pytest).")


def split_args(args: str) -> list[str]:
    """Split like a command line, keeping Windows backslashes and dropping the quotes around a quoted argument."""
    try:
        parts = shlex.split(args, posix=False) if args.strip() else []
    except ValueError as e:
        raise Blocked(f"bad args: {e}")
    return [a[1:-1] if len(a) > 1 and a[0] == a[-1] and a[0] in "\"'" else a for a in parts]


def runnable(argv: list[str]) -> list[str]:
    """Full path of the program (so 'npm' finds npm.cmd). cmd.exe re-reads the arguments of .cmd/.bat programs, and
    run_tests runs without a prompt, so arguments it could treat as commands are refused."""
    exe = argv[0] if os.path.isabs(argv[0]) else shutil.which(argv[0])
    if not exe:
        raise Blocked(f"'{argv[0]}' is not installed or not on PATH.")
    if exe.lower().endswith((".cmd", ".bat")) and any(CMD_UNSAFE.search(a) for a in argv[1:]):
        raise Blocked("These arguments contain characters cmd.exe could run as commands. Use run_command instead.")
    return [exe, *argv[1:]]


def register(server, ctx):
    ws = getattr(ctx, "workspace", None)
    if ws is None:
        return

    def folder(path: str):
        p = ws.resolve(path or str(ws.roots[0]), must_exist=True)
        return p if p.is_dir() else p.parent

    def history_target(path: str):
        """(path, folder to run git in, pathspec) for git_diff and git_log. The file may be deleted: that is exactly when
        its diff or history is wanted, so only a folder above it has to exist."""
        p = ws.resolve(path or str(ws.roots[0]))
        if p.is_dir():
            return p, p, ["."]
        cwd = p.parent
        while not cwd.is_dir():
            cwd = cwd.parent
        return p, cwd, [p.relative_to(cwd).as_posix()]

    @server.tool()
    async def git_status(path: str = "") -> str:
        """Branch and changed files of the git repository at/above path (read-only)."""
        cwd = folder(path)
        async with ctx.action("git_status", detail={"path": ws.rel(cwd)}):
            return await ctx.sync(_git, ws, cwd, ["status", "--short", "--branch"]) or "(clean)"

    @server.tool()
    async def git_branch(path: str = "") -> str:
        """Current branch with its upstream and ahead/behind count, then all local branches (read-only)."""
        cwd = folder(path)
        async with ctx.action("git_branch", detail={"path": ws.rel(cwd)}):
            def work():
                head = _git(ws, cwd, ["status", "--short", "--branch", "--untracked-files=no"]).splitlines()
                branches = _git(ws, cwd, ["branch", "-vv", "--no-color"]).rstrip()
                return f"{head[0] if head else ''}\n{branches or '(no commits yet)'}"
            return await ctx.sync(work)

    @server.tool()
    async def git_diff(path: str = "", staged: bool = False, context_lines: int = 3) -> str:
        """Diff of working changes (or staged ones) for a folder or one file. Secret files are left out."""
        p, cwd, spec = history_target(path)
        args = ["diff", f"-U{max(0, min(int(context_lines), 20))}"] + (["--staged"] if staged else [])
        async with ctx.action("git_diff", detail={"path": ws.rel(p)}):
            out = await ctx.sync(_git, ws, cwd, [*args, "--", *spec, *_excludes(ws)])
        if not out and not p.exists():
            raise Blocked(f"'{path}' does not exist and has no changes.")
        return out or "(no changes)"

    @server.tool()
    async def git_show(revision: str = "HEAD", path: str = "") -> str:
        """One commit: author, message, changed files and diff. revision: a hash, branch, tag, HEAD~2 ... Read-only;
        secret files are left out."""
        rev = (revision or "HEAD").strip()
        if not re.fullmatch(r"\w[\w./~^@{}-]*", rev):       # no options, no 'commit:file' form (it could print a secret)
            raise Blocked("Give a commit: a hash, branch, tag or something like HEAD~2.")
        cwd = folder(path)
        async with ctx.action("git_show", detail={"path": ws.rel(cwd), "revision": rev}):
            def work():
                try:
                    commit = _git(ws, cwd, ["rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"]).strip()
                except Blocked:
                    raise Blocked(f"'{rev}' is not a commit here.")
                head = _git(ws, cwd, ["log", "-1", "--date=iso", "--pretty=format:commit %H%nAuthor: %an%nDate:   %ad%n%n%B",
                                      commit])
                diff = _git(ws, cwd, ["show", "--no-ext-diff", "--no-textconv", "--stat", "--patch", "--pretty=format:",
                                      commit, "--", ".", *_excludes(ws)])
                return f"{head.rstrip()}\n\n{diff.strip() or '(no changes in this folder)'}"
            return await ctx.sync(work)

    @server.tool()
    async def git_log(path: str = "", max_count: int = 15) -> str:
        """Recent commits (one line each) for the repository, or for one file/folder."""
        p, cwd, spec = history_target(path)
        # the repository root: whole history (a pathspec would drop merges); a folder inside it: only its commits
        spec = [] if (p / ".git").exists() else spec
        n = max(1, min(int(max_count), 100))
        async with ctx.action("git_log", detail={"path": ws.rel(p)}):
            out = await ctx.sync(_git, ws, cwd, ["log", f"-{n}", "--date=short", "--pretty=format:%h %ad %an  %s",
                                                 "--", *spec])
        if not out and not p.exists():
            raise Blocked(f"'{path}' does not exist and has no history.")
        return out or "(no commits)"

    @server.tool()
    async def run_tests(path: str = "", args: str = "", script: str = "test", timeout_s: int = TEST_TIMEOUT_S,
                        command: str = "", cwd: str = "") -> str:
        """Run the project's tests. Without command they are auto-detected in the folder: npm/pnpm/yarn/bun (script,
        default 'test'), cargo, go, Maven, Gradle or pytest (with the project's .venv if it has one); args are extra
        arguments such as 'tests/test_x.py -k name'. With command, that shell command (PowerShell) runs instead, for
        example 'python -m pytest -q tests/test_x.py' or 'npm run test:unit', under the rules of run_command: commands
        that delete, move, install or download need the user's approval, secret files are refused. cwd means the same
        as path (LocalBridge's name for it). The output ends with [exit N]."""
        if cwd and path and cwd != path:
            raise Blocked("Give the folder as path or cwd, not both.")
        where = cwd or path
        if command.strip():
            if args.strip():
                raise Blocked("args goes with the auto-detected run only: put everything into command.")
            prepare = getattr(ctx, "prepare_command", None)     # set by ops.register: the very same checks as run_command
            if prepare is None:
                raise Blocked("Custom test commands are not available here.")
            workdir, risky, argv = prepare(command, where, "powershell")
            shown = " ".join(command.split())[:200]
            name = "run_command_risky" if risky else "run_tests"
        else:
            workdir = folder(where)
            if not re.fullmatch(r"[A-Za-z0-9][\w:.-]*", script):
                raise Blocked("Bad script name.")
            argv = _detect_test_command(workdir, split_args(args), script, _project_python(workdir, ws.roots))
            shown = " ".join(["python" if Path(argv[0]).stem == "python" else Path(argv[0]).name, *argv[1:]])
            argv = runnable(argv)
            name = "run_tests"
        timeout = max(1, min(int(timeout_s), MAX_TEST_TIMEOUT_S))
        async with ctx.action(name, detail={"command": shown, "cwd": ws.rel(workdir)}, approval=f"Run tests: {shown}"):
            proc = await asyncio.create_subprocess_exec(
                *argv, cwd=str(workdir), stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT, creationflags=NO_WINDOW)
            try:
                out, _ = await asyncio.wait_for(proc.communicate(), timeout)
            except asyncio.TimeoutError:
                await ctx.sync(kill_tree, proc.pid)
                await proc.wait()
                raise Blocked(f"Tests timed out after {timeout}s.")
        text = out.decode(errors="replace")
        text = text if len(text) <= MAX_OUT else "(start cut off)\n" + text[-MAX_OUT:]
        return f"{text}\n[exit {proc.returncode}]"
