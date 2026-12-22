import subprocess
import sys
import time

import pytest

from conftest import call
from test_workspace import text, ws_env  # noqa: F401  (fixture reused)
from pcbridge.tools.ops import looks_risky, mentions_secret


def tracked(root):
    r = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True)
    return r.stdout.split()


# ---- the classification helpers ------------------------------------------------------------
@pytest.mark.parametrize("cmd", [
    "rm -rf build", "Remove-Item x -Recurse", "del foo.txt", "pip install requests", "python -m pip install x",
    "npm install", "git push origin main", "git reset --hard", "curl http://x", "Invoke-WebRequest http://x",
    "move a b", "powershell -enc AAAA"])
def test_risky_commands_are_flagged(cmd):
    assert looks_risky(cmd)


@pytest.mark.parametrize("cmd", [
    "Write-Output hi", "dir", "git status", "git log -5", "python -m pytest -q", "npm test", "npm run build",
    "Get-ChildItem -Recurse", "git commit -m 'x'", "echo remove"])
def test_ordinary_commands_are_not_flagged(cmd):
    assert not looks_risky(cmd)


@pytest.mark.parametrize("cmd", [
    "type pcbridge.toml", "Get-Content .\\pcbridge\\pcbridge.toml", "cat .env", "dir pcbridge_data", "type ngrok.yml",
    "gc *.toml", "copy id_rsa x"])
def test_secret_mentions_are_caught(cmd):
    blocked = ["pcbridge.toml", "ngrok.yml", ".env", ".env.*", "*.pem", "*.key", "*.pfx", "id_rsa*"]
    assert mentions_secret(cmd, blocked)


def test_virtualenv_paths_are_not_secrets():
    assert mentions_secret(r".venv\Scripts\python.exe -m pytest", [".env", ".env.*"]) is None


# ---- commands ------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_run_command_runs_without_prompt_and_reports_exit(ws_env):
    root, _, server, _ = ws_env
    out = text(await call(server, "run_command", command="Write-Output hello-from-ps"))
    assert "hello-from-ps" in out and "[exit 0" in out
    out = text(await call(server, "run_command", command="exit 3"))
    assert "[exit 3" in out
    (root / "sub").mkdir()
    out = text(await call(server, "run_command", command="(Get-Location).Path", cwd="sub"))
    assert out.strip().splitlines()[0].endswith("sub")


@pytest.mark.asyncio
async def test_run_command_times_out_and_stops_the_command(ws_env):
    _, _, server, _ = ws_env
    t0 = time.time()
    out = text(await call(server, "run_command", command="Start-Sleep -Seconds 30", timeout_s=2))
    assert "timed out" in out and time.time() - t0 < 15


@pytest.mark.asyncio
async def test_risky_needs_approval_secrets_and_outside_cwd_refused(ws_env):
    root, outside, server, ctx = ws_env
    with pytest.raises(Exception, match="needs approval"):          # no overlay connected
        await call(server, "run_command", command="Remove-Item a.py")
    assert (root / "a.py").exists()
    with pytest.raises(Exception, match="secret"):
        await call(server, "run_command", command="Get-Content pcbridge.toml")
    with pytest.raises(Exception, match="outside"):
        await call(server, "run_command", command="dir", cwd=str(outside.parent))
    asked = []

    async def yes(tool, summary):
        asked.append((tool, summary))
    ctx.safety.approve = yes
    await call(server, "run_command", command="Remove-Item a.py")   # approved -> runs
    assert not (root / "a.py").exists() and asked[0][0] == "run_command_risky"


# ---- background processes ------------------------------------------------------------------
@pytest.mark.asyncio
async def test_background_process_lifecycle(ws_env):
    root, _, server, ctx = ws_env
    ctx.cfg.safety.max_actions_per_sec = 1000                       # this test fires many calls in a row
    (root / "sleeper.py").write_text("import time\nprint('up', flush=True)\ntime.sleep(60)\n", encoding="utf-8")
    started = text(await call(server, "start_process", command=f'& "{sys.executable}" sleeper.py'))
    pid = started.split()[1]
    try:
        out = ""
        for _ in range(40):                                          # up to ~10 s for the first line
            out = text(await call(server, "read_process_output", process_id=pid))
            if "up" in out:
                break
            time.sleep(0.25)
        assert "up" in out and "running" in out
        assert pid in text(await call(server, "list_processes"))
        term = text(await call(server, "read_terminal", process_id=pid))          # does not consume output
        assert "up" in term and pid in term
        assert "up" in text(await call(server, "read_terminal"))
        assert "up" in text(await call(server, "read_terminal", process_id=pid, max_lines=1))
        assert len(text(await call(server, "read_process_output", process_id=pid, everything=True, max_bytes=5))) < 80
    finally:
        stopped = text(await call(server, "stop_process", process_id=pid))
    assert "exited" in stopped
    with pytest.raises(Exception, match="No process"):
        await call(server, "read_process_output", process_id="p99")
    with pytest.raises(Exception, match="No process"):
        await call(server, "read_terminal", process_id="p99")


@pytest.mark.asyncio
async def test_read_terminal_without_processes(ws_env):
    _, _, server, _ = ws_env
    assert "No background processes" in text(await call(server, "read_terminal"))


# ---- git writes ----------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_git_init_add_commit_never_stages_secrets(ws_env):
    root, _, server, _ = ws_env
    (root / "pcbridge_data").mkdir(exist_ok=True)
    (root / "pcbridge_data" / "audit.jsonl").write_text("{}", encoding="utf-8")
    (root / ".env").write_text("TOKEN=abc\n", encoding="utf-8")
    assert "initialised" in text(await call(server, "git_init"))
    gi = (root / ".gitignore").read_text(encoding="utf-8")
    assert "pcbridge.toml" in gi and ".venv/" in gi and "pcbridge_data/" in gi
    res = text(await call(server, "git_commit", message="first", add_all=True))
    assert "committed" in res
    files = tracked(root)
    assert "a.py" in files and ".gitignore" in files
    assert not any(f in files for f in ("pcbridge.toml", ".env")) and not any("pcbridge_data" in f or ".venv" in f for f in files)
    assert "first" in text(await call(server, "git_log"))
    assert "nothing to commit" in text(await call(server, "git_commit", message="again"))


@pytest.mark.asyncio
async def test_git_commit_paths_leaves_other_staged_files_alone(ws_env):
    root, _, server, _ = ws_env
    await call(server, "git_init")
    (root / "gone.txt").write_text("g", encoding="utf-8")
    await call(server, "git_commit", message="base", add_all=True)
    (root / "theirs.txt").write_text("t", encoding="utf-8")
    await call(server, "git_add", paths=["theirs.txt"])                 # another agent's staged work
    (root / "app").mkdir()
    (root / "app" / "[slug].txt").write_text("s", encoding="utf-8")     # brackets are not a glob here
    (root / "app" / ".env").write_text("TOKEN=abc\n", encoding="utf-8")
    (root / "gone.txt").unlink()
    res = text(await call(server, "git_commit", message="mine", paths=["app", "gone.txt"]))
    assert "committed" in res
    files = tracked(root)
    assert "app/[slug].txt" in files and "gone.txt" not in files
    assert "theirs.txt" in files and "app/.env" not in files            # still in the index...
    assert "A  theirs.txt" in text(await call(server, "git_status"))    # ...but not committed
    assert "nothing to commit" in text(await call(server, "git_commit", message="again", paths=["app"]))


@pytest.mark.asyncio
async def test_git_add_specific_path_then_checkout_branch(ws_env):
    root, _, server, _ = ws_env
    await call(server, "git_init")
    await call(server, "git_commit", message="base", add_all=True)
    (root / "new.txt").write_text("n", encoding="utf-8")
    assert "new.txt" in text(await call(server, "git_add", paths=["new.txt"]))
    await call(server, "git_commit", message="add new")
    assert "now on feature/x" in text(await call(server, "git_checkout", branch="feature/x", create=True))
    assert "feature/x" in text(await call(server, "git_status"))
    with pytest.raises(Exception, match="Bad branch name"):
        await call(server, "git_checkout", branch="--force")
    with pytest.raises(Exception, match="secret"):
        await call(server, "git_add", paths=["pcbridge.toml"])


# ---- notes, info, checks -------------------------------------------------------------------
@pytest.mark.asyncio
async def test_project_context_roundtrip_and_workspace_info(ws_env):
    root, _, server, _ = ws_env
    assert "No project notes" in text(await call(server, "get_project_context"))
    await call(server, "update_project_context", project_summary="demo", todos=["a", "b"], task_status="in_progress")
    await call(server, "update_project_context", active_task="step 2")
    notes = text(await call(server, "get_project_context"))
    assert '"projectSummary": "demo"' in notes and '"activeTask": "step 2"' in notes and '"b"' in notes
    with pytest.raises(Exception, match="task_status"):
        await call(server, "update_project_context", task_status="whatever")
    info = text(await call(server, "get_workspace_info"))
    assert str(root) in info and "no git repository" in info


@pytest.mark.asyncio
async def test_diagnostics_and_symbols(ws_env):
    root, _, server, _ = ws_env
    assert "No syntax errors" in text(await call(server, "get_diagnostics"))
    (root / "bad.py").write_text("def f(:\n    pass\n", encoding="utf-8")
    (root / "bad.json").write_text("{nope", encoding="utf-8")
    out = text(await call(server, "get_diagnostics"))
    assert "bad.py:1" in out and "bad.json" in out
    (root / "good.py").write_text("class A:\n    def m(self):\n        pass\n\nasync def top():\n    pass\n", encoding="utf-8")
    syms = text(await call(server, "file_symbols", path="good.py"))
    assert "class A" in syms and "  def m" in syms and "def top" in syms
