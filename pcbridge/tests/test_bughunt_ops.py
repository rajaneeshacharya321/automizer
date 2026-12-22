"""Risky-command check and git_checkout (t134)."""
import subprocess

import pytest

from conftest import call
from test_workspace import ws_env  # noqa: F401  (fixture reused)
from pcbridge.tools.ops import looks_risky


@pytest.mark.parametrize("cmd", [
    "1..3 | % {del x}", "gci | ForEach-Object {Remove-Item $_}", "curl.exe -O http://x", "taskkill.exe /f /im a.exe",
    r"C:\Windows\System32\taskkill.exe /f /im a.exe", "shutdown;", "Get-Process a | kill)", "git -C repo push",
    'git -C "a b" reset --hard', "git --no-pager push", "git.exe clean -fdx"])
def test_disguised_risky_commands_are_flagged(cmd):
    assert looks_risky(cmd)


@pytest.mark.parametrize("cmd", ["git -C repo status", "git --no-pager log", "node model.exe", "dir src\\format"])
def test_ordinary_commands_stay_unflagged(cmd):
    assert not looks_risky(cmd)


@pytest.mark.asyncio
async def test_git_checkout_of_a_file_name_keeps_the_changes(ws_env):
    root, _, server, _ = ws_env

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root, check=True,
                       capture_output=True)

    git("init", "-q", "-b", "main")
    (root / "keep.txt").write_text("old", encoding="utf-8")
    git("add", "keep.txt")
    git("commit", "-q", "-m", "one")
    (root / "keep.txt").write_text("uncommitted", encoding="utf-8")
    with pytest.raises(Exception):
        await call(server, "git_checkout", branch="keep.txt")
    assert (root / "keep.txt").read_text(encoding="utf-8") == "uncommitted"
    await call(server, "git_checkout", branch="side", create=True)
    await call(server, "git_checkout", branch="main")
