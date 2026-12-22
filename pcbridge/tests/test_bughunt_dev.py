import pytest

from conftest import call
from test_dev import git, repo  # noqa: F401  (fixture reused)
from test_workspace import text, ws_env  # noqa: F401


@pytest.mark.asyncio
async def test_git_log_of_a_folder_lists_only_its_commits(repo):
    root, server, _ = repo
    (root / "sub").mkdir()
    (root / "sub" / "b.txt").write_text("b\n", encoding="utf-8")
    git(root, "add", "sub/b.txt")
    git(root, "commit", "-q", "-m", "inside-sub")
    inside = text(await call(server, "git_log", path="sub"))
    assert "inside-sub" in inside and "first" not in inside
    whole = text(await call(server, "git_log"))
    assert "inside-sub" in whole and "first" in whole
