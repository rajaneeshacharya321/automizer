import pytest

from conftest import call
from test_dev import git, repo  # noqa: F401  (fixture reused)
from test_workspace import text, ws_env  # noqa: F401


@pytest.mark.asyncio
async def test_bom_is_not_a_syntax_error(repo):
    root, server, _ = repo
    (root / "bom").mkdir()
    (root / "bom" / "x.py").write_text("def f():\n    pass\n", encoding="utf-8-sig")
    (root / "bom" / "y.json").write_text('{"a": 1}', encoding="utf-8-sig")
    assert "No syntax errors in 2 file(s)" in text(await call(server, "get_diagnostics", path="bom"))
    assert "def f" in text(await call(server, "file_symbols", path="bom/x.py"))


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
