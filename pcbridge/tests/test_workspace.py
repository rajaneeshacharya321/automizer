import pytest

from conftest import call
from pcbridge import config
from pcbridge.server import build


@pytest.fixture
def ws_env(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "a.py").write_text("print('hello')\nx = 1\n", encoding="utf-8")
    (root / "pcbridge.toml").write_text("secret = 'x'\n", encoding="utf-8")
    (root / ".venv").mkdir()
    (root / ".venv" / "skip.py").write_text("hidden", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("nope", encoding="utf-8")
    cfg = config.load(None)
    cfg.data_dir = tmp_path / "data"
    cfg.data_dir.mkdir()
    cfg.server.secret = "s" * 32
    cfg.input.intent_delay_ms = 0
    cfg.workspace.roots = [str(root)]
    server, app, ctx = build(cfg, dry_run=True)
    return root, outside, server, ctx


def text(res):
    return "".join(getattr(c, "text", "") for c in res.content)


@pytest.mark.asyncio
async def test_tools_only_listed_with_roots(env, ws_env):
    _, _, server, _ = ws_env
    names = {t.name for t in await server.list_tools()}
    assert {"fs_read", "fs_edit", "fs_write", "fs_undo", "fs_search", "fs_list"} <= names
    _, plain, _, _ = env
    assert "fs_read" not in {t.name for t in await plain.list_tools()}


@pytest.mark.asyncio
async def test_read_list_search(ws_env):
    root, _, server, _ = ws_env
    assert "1\tprint('hello')" in text(await call(server, "fs_read", path="a.py"))
    listing = text(await call(server, "fs_list"))
    assert "a.py" in listing and "skip.py" not in listing and "pcbridge.toml" not in listing
    assert "a.py:2: x = 1" in text(await call(server, "fs_search", query="x = 1"))


@pytest.mark.asyncio
async def test_edit_write_undo_roundtrip(ws_env):
    root, _, server, _ = ws_env
    await call(server, "fs_edit", path="a.py", old_string="x = 1", new_string="x = 2")
    assert "x = 2" in (root / "a.py").read_text(encoding="utf-8")
    await call(server, "fs_undo", path="a.py")
    assert "x = 1" in (root / "a.py").read_text(encoding="utf-8")
    await call(server, "fs_write", path="new/b.txt", content="hi")
    assert (root / "new" / "b.txt").read_text(encoding="utf-8") == "hi"
    await call(server, "fs_undo", path="new/b.txt")
    assert not (root / "new" / "b.txt").exists()


@pytest.mark.asyncio
async def test_edit_needs_unique_match(ws_env):
    root, _, server, _ = ws_env
    (root / "d.txt").write_text("a\na\n", encoding="utf-8")
    with pytest.raises(Exception, match="matches 2 places"):
        await call(server, "fs_edit", path="d.txt", old_string="a", new_string="b")
    with pytest.raises(Exception, match="not found"):
        await call(server, "fs_edit", path="d.txt", old_string="zzz", new_string="b")


@pytest.mark.asyncio
async def test_boundaries_and_secrets(ws_env):
    root, outside, server, ctx = ws_env
    for bad in (str(outside), "..\\outside.txt", "pcbridge.toml"):
        with pytest.raises(Exception, match="outside|secret"):
            await call(server, "fs_read", path=bad)
    with pytest.raises(Exception, match="secret"):
        await call(server, "fs_write", path=".env", content="X=1")
