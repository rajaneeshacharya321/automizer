"""http_request paths, fallback symbols, git_diff and git_log of deleted files (t142)."""
import subprocess
from pathlib import Path

import pytest

from conftest import call
from test_workspace import text, ws_env  # noqa: F401  (fixture reused)
from pcbridge.tools.code import simple_symbols
from pcbridge.tools.system import local_target


def test_url_with_spaces_and_non_ascii_is_encoded_once():
    assert local_target("http://localhost:3000/café a?q=%20x&y=1", set())[3] == "/caf%C3%A9%20a?q=%20x&y=1"


def test_symbols_of_default_exports_and_generators():
    code = "export default function Page() {}\nexport default class A {}\nfunction* gen() {}\n"
    assert [r.split()[1] for r in simple_symbols(Path("a.ts"), code)] == ["Page", "A", "gen"]


@pytest.mark.asyncio
async def test_deleted_file_has_a_diff_and_a_log(ws_env):
    root, _, server, _ = ws_env

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root, check=True,
                       capture_output=True)

    git("init", "-q", "-b", "main")
    (root / "gone").mkdir()
    (root / "gone" / "f.txt").write_text("bye\n", encoding="utf-8")
    git("add", "gone/f.txt")
    git("commit", "-q", "-m", "had a file")
    (root / "gone" / "f.txt").unlink()
    (root / "gone").rmdir()
    assert "-bye" in text(await call(server, "git_diff", path="gone/f.txt"))
    assert "had a file" in text(await call(server, "git_log", path="gone/f.txt"))
    with pytest.raises(Exception, match="does not exist"):
        await call(server, "git_log", path="never.txt")
