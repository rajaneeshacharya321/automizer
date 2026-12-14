import subprocess

import pytest

from conftest import call
from test_workspace import text, ws_env  # noqa: F401  (fixture reused)


def git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t", "PATH": __import__("os").environ["PATH"],
                        "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")})


@pytest.fixture
def repo(ws_env):
    root, _, server, ctx = ws_env
    git(root, "init", "-q")
    (root / ".env").write_text("TOKEN=abc\n", encoding="utf-8")
    git(root, "add", "-f", "a.py", ".env")
    git(root, "commit", "-q", "-m", "first")
    return root, server, ctx


@pytest.mark.asyncio
async def test_git_tools_listed(ws_env):
    _, _, server, _ = ws_env
    names = {t.name for t in await server.list_tools()}
    assert {"git_status", "git_diff", "git_log", "run_tests"} <= names


@pytest.mark.asyncio
async def test_git_status_diff_log_and_secret_exclusion(repo):
    root, server, _ = repo
    (root / "a.py").write_text("print('hello')\nx = 99\n", encoding="utf-8")
    (root / ".env").write_text("TOKEN=changed\n", encoding="utf-8")
    assert "a.py" in text(await call(server, "git_status"))
    diff = text(await call(server, "git_diff"))
    assert "x = 99" in diff and "TOKEN" not in diff and "changed" not in diff
    assert "first" in text(await call(server, "git_log"))


@pytest.mark.asyncio
async def test_git_refuses_outside_root(repo):
    _, server, _ = repo
    with pytest.raises(Exception, match="outside"):
        await call(server, "git_status", path="..\\..")


@pytest.mark.asyncio
async def test_run_tests_runs_pytest_without_prompt_but_asks_if_configured(repo):
    root, server, ctx = repo
    (root / "tests").mkdir()
    (root / "tests" / "test_ok.py").write_text("def test_ok():\n    assert 1 + 1 == 2\n", encoding="utf-8")
    out = text(await call(server, "run_tests"))              # default: no approval needed
    assert "1 passed" in out and "[exit 0]" in out
    ctx.cfg.safety.require_approval = ["run_tests"]          # user opted in -> refused without an overlay
    with pytest.raises(Exception, match="needs approval"):
        await call(server, "run_tests")
    asked = []

    async def yes(tool, summary):
        asked.append((tool, summary))
    ctx.safety.approve = yes
    assert "[exit 0]" in text(await call(server, "run_tests"))
    assert asked and asked[0][0] == "run_tests"
