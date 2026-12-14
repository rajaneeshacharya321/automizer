"""Behaviour tests for LocalBridge-parity tools that test_parity.py only checks by name and options:
run_tests(command=...), fs_patch / fs_mkdir / fs_delete / fs_rmdir, fs_add_root / fs_remove_root, git_branch / git_show /
git_diff(staged) and the `shell` option of run_command / start_process. Everything runs on tmp folders with the dry backend."""
import json
import os
import sys
import time
from pathlib import Path

import pytest

from conftest import call
from pcbridge.safety import Blocked
from pcbridge.tools.ops import shell_argv
from pcbridge.workspace import Workspace
from test_dev import git, repo  # noqa: F401  (fixture reused)
from test_workspace import text, ws_env  # noqa: F401  (fixture reused)

PY = f"& '{sys.executable}'"            # PowerShell: call the interpreter that runs these tests


def approve_all(ctx) -> list:
    """Stand-in for the overlay: says yes and remembers what was asked, as (tool, summary)."""
    asked = []

    async def yes(tool, summary):
        asked.append((tool, summary))
    ctx.safety.approve = yes
    return asked


# ---- run_tests(command=...) ---------------------------------------------------------------------
@pytest.mark.asyncio
async def test_run_tests_command_runs_that_command_in_cwd_and_reports_exit(ws_env):
    root, _, server, ctx = ws_env
    ctx.cfg.safety.max_actions_per_sec = 1000
    (root / "sub").mkdir()
    (root / "sub" / "test_ok.py").write_text("def test_ok():\n    assert 1 + 1 == 2\n", encoding="utf-8")
    out = text(await call(server, "run_tests", command=f"{PY} -m pytest -q --color=no test_ok.py", cwd="sub"))
    assert "1 passed" in out and "[exit 0]" in out
    (root / "sub" / "test_bad.py").write_text("def test_bad():\n    assert False\n", encoding="utf-8")
    out = text(await call(server, "run_tests", command=f"{PY} -m pytest -q --color=no test_bad.py", path="sub"))
    assert "1 failed" in out and "[exit 0]" not in out                  # path works as well as cwd
    assert "[exit 3]" in text(await call(server, "run_tests", command="exit 3"))
    t0 = time.time()
    with pytest.raises(Exception, match="timed out"):
        await call(server, "run_tests", command="Start-Sleep -Seconds 30", timeout_s=2)
    assert time.time() - t0 < 15


@pytest.mark.asyncio
async def test_run_tests_command_follows_the_run_command_rules(ws_env):
    root, outside, server, ctx = ws_env
    ctx.cfg.safety.max_actions_per_sec = 1000
    with pytest.raises(Exception, match="needs approval"):              # destructive-looking, no overlay connected
        await call(server, "run_tests", command="Remove-Item a.py")
    assert (root / "a.py").exists()
    with pytest.raises(Exception, match="secret"):
        await call(server, "run_tests", command="Get-Content pcbridge.toml")
    with pytest.raises(Exception, match="outside"):
        await call(server, "run_tests", command="dir", cwd=str(outside.parent))
    with pytest.raises(Exception, match="not both"):
        await call(server, "run_tests", command="dir", cwd="a", path="b")
    with pytest.raises(Exception, match="args"):
        await call(server, "run_tests", command="dir", args="-x")
    asked = approve_all(ctx)
    await call(server, "run_tests", command="Remove-Item a.py")         # approved -> runs
    assert not (root / "a.py").exists() and asked[0][0] == "run_command_risky"


@pytest.mark.asyncio
async def test_run_tests_cwd_is_path_and_an_ordinary_command_asks_only_if_configured(ws_env):
    root, _, server, ctx = ws_env
    (root / "sub" / "tests").mkdir(parents=True)
    (root / "sub" / "tests" / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    assert "1 passed" in text(await call(server, "run_tests", cwd="sub"))     # auto-detected, folder given as cwd
    ctx.cfg.safety.require_approval = ["run_tests"]                           # user opted in
    with pytest.raises(Exception, match="needs approval"):
        await call(server, "run_tests", command="Write-Output hi")
    asked = approve_all(ctx)
    assert "hi" in text(await call(server, "run_tests", command="Write-Output hi"))
    assert asked[0][0] == "run_tests" and "Write-Output hi" in asked[0][1]


# ---- fs_patch, fs_mkdir, fs_delete, fs_rmdir -----------------------------------------------------
@pytest.mark.asyncio
async def test_fs_patch_updates_adds_moves_deletes_and_is_all_or_nothing(ws_env):
    root, _, server, ctx = ws_env
    ctx.cfg.safety.max_actions_per_sec = 1000
    (root / "old.txt").write_text("keep\n", encoding="utf-8")
    (root / "gone.txt").write_text("bye\n", encoding="utf-8")
    patch = "\n".join([
        "*** Begin Patch", "*** Update File: a.py", "@@", " print('hello')", "-x = 1", "+x = 2",
        "*** Add File: sub/new.txt", "+one", "+two",
        "*** Update File: old.txt", "*** Move to: moved.txt", "*** End Patch"])
    assert "wrote" in text(await call(server, "fs_patch", patch_text=patch))
    assert (root / "a.py").read_text(encoding="utf-8") == "print('hello')\nx = 2\n"
    assert (root / "sub" / "new.txt").read_text(encoding="utf-8") == "one\ntwo\n"
    assert not (root / "old.txt").exists() and (root / "moved.txt").read_text(encoding="utf-8") == "keep\n"

    bad = "\n".join([
        "*** Begin Patch", "*** Update File: a.py", "@@", "-x = 2", "+x = 5",
        "*** Update File: moved.txt", "@@", "-no such line", "+whatever", "*** End Patch"])
    with pytest.raises(Exception, match="not found"):
        await call(server, "fs_patch", patch_text=bad)
    assert "x = 2" in (root / "a.py").read_text(encoding="utf-8")        # the good first section was not applied either
    with pytest.raises(Exception, match="Begin Patch"):
        await call(server, "fs_patch", patch_text="just some text")

    delete = "*** Begin Patch\n*** Delete File: gone.txt\n*** End Patch"
    with pytest.raises(Exception, match="needs approval"):               # deleting asks, like fs_delete
        await call(server, "fs_patch", patch_text=delete)
    assert (root / "gone.txt").exists()
    asked = approve_all(ctx)
    await call(server, "fs_patch", patch_text=delete)
    assert not (root / "gone.txt").exists() and asked[0][0] == "fs_delete"
    await call(server, "fs_undo", path="gone.txt")
    assert (root / "gone.txt").exists()


@pytest.mark.asyncio
async def test_mkdir_delete_and_rmdir(ws_env):
    root, _, server, ctx = ws_env
    ctx.cfg.safety.max_actions_per_sec = 1000
    assert "created folder" in text(await call(server, "fs_mkdir", path="pkg/sub"))
    assert (root / "pkg" / "sub").is_dir()
    assert "already exists" in text(await call(server, "fs_mkdir", path="pkg/sub"))
    with pytest.raises(Exception, match="is a file"):
        await call(server, "fs_mkdir", path="a.py")
    (root / "pkg" / "f.txt").write_text("x", encoding="utf-8")
    with pytest.raises(Exception, match="needs approval"):
        await call(server, "fs_delete", path="pkg/f.txt")
    with pytest.raises(Exception, match="needs approval"):
        await call(server, "fs_rmdir", path="pkg")
    assert (root / "pkg" / "f.txt").exists()
    asked = approve_all(ctx)
    assert "deleted" in text(await call(server, "fs_delete", path="pkg/f.txt"))
    assert not (root / "pkg" / "f.txt").exists()
    await call(server, "fs_undo", path="pkg/f.txt")                      # fs_delete is undoable
    assert (root / "pkg" / "f.txt").exists()
    assert "1 files" in text(await call(server, "fs_rmdir", path="pkg"))
    assert not (root / "pkg").exists() and [a[0] for a in asked] == ["fs_delete", "fs_delete"]
    with pytest.raises(Exception, match="whole workspace folder"):
        await call(server, "fs_rmdir", path=str(root))
    (root / "app").mkdir()
    (root / "app" / ".env").write_text("TOKEN=1\n", encoding="utf-8")
    with pytest.raises(Exception, match="secret"):                       # refused before anyone is asked
        await call(server, "fs_rmdir", path="app")
    assert (root / "app" / ".env").exists()


# ---- fs_add_root / fs_remove_root ---------------------------------------------------------------
@pytest.mark.asyncio
async def test_add_root_always_asks_persists_and_remove_root_takes_it_away(ws_env, tmp_path):
    root, _, server, ctx = ws_env
    ctx.cfg.safety.max_actions_per_sec = 1000
    extra = tmp_path / "extra"
    extra.mkdir()
    (extra / "x.txt").write_text("hi", encoding="utf-8")
    with pytest.raises(Exception, match="outside"):
        await call(server, "fs_read", path=str(extra / "x.txt"))
    ctx.cfg.safety.require_approval = []                                 # even an emptied list must not switch the prompt off
    with pytest.raises(Exception, match="needs approval"):
        await call(server, "fs_add_root", path=str(extra))
    asked = approve_all(ctx)
    out = text(await call(server, "fs_add_root", path=str(extra)))
    assert asked[0][0] == "fs_add_root" and str(extra.resolve()) in out and "(added with fs_add_root)" in out
    assert "1\thi" in text(await call(server, "fs_read", path=str(extra / "x.txt")))
    saved = json.loads((ctx.cfg.data_dir / "workspace_roots.json").read_text(encoding="utf-8"))
    assert saved["roots"] == [str(extra.resolve())]
    assert extra.resolve() in Workspace(ctx.cfg).roots                   # a restart picks it up again
    with pytest.raises(Exception, match="pcbridge.toml"):
        await call(server, "fs_remove_root", path=str(root))             # folders from the config stay
    assert "removed" in text(await call(server, "fs_remove_root", path=str(extra)))
    with pytest.raises(Exception, match="outside"):
        await call(server, "fs_read", path=str(extra / "x.txt"))
    assert json.loads((ctx.cfg.data_dir / "workspace_roots.json").read_text(encoding="utf-8"))["roots"] == []
    with pytest.raises(Exception, match="not one of the added"):
        await call(server, "fs_remove_root", path=str(extra))


def test_vet_new_root_refuses_what_it_should(ws_env, tmp_path, monkeypatch):
    root, _, _, ctx = ws_env
    ws = ctx.workspace
    home = tmp_path / "home"
    (home / ".ssh" / "keys").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    refused = {
        "src\\app": "full path",                                         # not absolute
        str(tmp_path / "missing"): "not an existing folder",
        str(root / ".venv"): "already inside",
        tmp_path.anchor: "too broad",                                    # a whole drive
        str(home): "too broad",                                          # the whole user profile
        str(home / ".ssh" / "keys"): "credentials",
        str(ctx.cfg.data_dir): "own data folder",
    }
    for raw, why in refused.items():
        with pytest.raises(Blocked, match=why):
            ws.vet_new_root(raw)
    windir = os.environ.get("SystemRoot")
    if windir:
        with pytest.raises(Blocked, match="Windows and program"):
            ws.vet_new_root(windir)
    fine = tmp_path / "fine"
    fine.mkdir()
    assert ws.vet_new_root(str(fine)) == fine.resolve()


# ---- git_branch, git_show, git_diff(staged) -----------------------------------------------------
@pytest.mark.asyncio
async def test_git_branch_show_and_staged_diff(repo):
    root, server, ctx = repo
    ctx.cfg.safety.max_actions_per_sec = 1000
    branch = text(await call(server, "git_branch"))
    assert "##" in branch and "first" in branch                          # current branch, then the branch list
    show = text(await call(server, "git_show"))
    assert "first" in show and "a.py" in show and "TOKEN" not in show    # .env is in the commit but never shown
    with pytest.raises(Exception, match="not a commit"):
        await call(server, "git_show", revision="nosuchbranch")
    with pytest.raises(Exception, match="Give a commit"):
        await call(server, "git_show", revision="HEAD:.env")             # the 'commit:file' form could print a secret
    (root / "a.py").write_text("print('staged')\n", encoding="utf-8")
    git(root, "add", "a.py")
    assert "(no changes)" in text(await call(server, "git_diff"))        # everything is staged
    assert "+print('staged')" in text(await call(server, "git_diff", staged=True))


# ---- the shell option of run_command / start_process --------------------------------------------
def test_shell_argv_names_paths_and_refusals():
    assert shell_argv("echo hi", "cmd") == ["cmd", "/d", "/s", "/c", "echo hi"]
    default = shell_argv("Write-Output 1")
    assert default[0] == "powershell" and "-NonInteractive" in default and default[-1].endswith("Write-Output 1")
    comspec = os.environ.get("ComSpec", r"C:\Windows\System32\cmd.exe")
    assert shell_argv("echo hi", comspec)[0] == comspec                  # full path of an installed shell
    with pytest.raises(Blocked, match="Unknown shell"):
        shell_argv("echo hi", "zsh")
    with pytest.raises(Blocked, match="does not exist"):
        shell_argv("echo hi", r"C:\no\such\dir\bash.exe")


@pytest.mark.asyncio
async def test_run_command_and_start_process_take_a_shell(ws_env):
    _, _, server, _ = ws_env
    out = text(await call(server, "run_command", command="echo from-cmd", shell="cmd"))
    assert "from-cmd" in out and "[exit 0" in out
    with pytest.raises(Exception, match="Unknown shell"):
        await call(server, "run_command", command="echo x", shell="zsh")
    with pytest.raises(Exception, match="Unknown shell"):
        await call(server, "start_process", command="echo x", shell="zsh")
