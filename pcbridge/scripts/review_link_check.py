"""End to end without Chrome: Review Scout's real background.js (in node, fake chrome) <-> the real ReviewHub and review_* tools
over a real websocket. Run by hand: .venv\\Scripts\\python.exe scripts\\review_link_check.py [path to tools\\review-scout]
Writes only into a temp folder. Approvals are stubbed; the overlay is not involved."""
import asyncio
import json
import socket
import sys
import tempfile
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from conftest import call  # noqa: E402
from pcbridge.scout import scout_app  # noqa: E402
from test_scout import approve_all, make_env  # noqa: E402
from test_workspace import text  # noqa: E402

EXT_DIR = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "Downloads" / "CMAT" / "tools" / "review-scout"


async def main(tmp: Path) -> None:
    _root, cfg, server, ctx = make_env(tmp)
    cfg.scout.review_dir = str(tmp / "out")
    approve_all(ctx)
    hub = ctx.review
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    web = uvicorn.Server(uvicorn.Config(scout_app(ctx.scout, hub), host="127.0.0.1", port=port, log_level="warning"))
    serving = asyncio.create_task(web.serve())
    node = await asyncio.create_subprocess_exec("node", str(EXT_DIR / "test-link.js"), "--live", str(port), hub.token,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)

    async def tool(name, **args):
        out = text(await call(server, name, **args))
        print(f"--- {name}\n{out}")
        return out

    try:
        for _ in range(200):
            if hub.connected:
                break
            await asyncio.sleep(0.05)
        assert hub.connected, "the extension did not connect"
        await asyncio.sleep(0.5)
        assert "1 states" in await tool("review_status")
        await tool("review_save", site="example.com")
        files = tmp / "out" / "example.com"
        assert (files / "summary.md").read_text(encoding="utf-8").startswith("# Review Scout: example.com")
        assert json.loads((files / "pages.ndjson").read_text(encoding="utf-8"))["p"] == "/dashboard"
        assert "GET /api/me" in json.loads((files / "api.json").read_text(encoding="utf-8"))
        assert "RISKY" in await tool("review_links", site="example.com")
        assert "1 page(s)" in await tool("review_walk", site="example.com", urls=["/history", "/exam/start"])
        for _ in range(30):
            await asyncio.sleep(1)
            if "Walking" not in text(await call(server, "review_status")):
                break
        await tool("review_snapshot", site="example.com", html=True)
        assert (files / "html" / "dashboard.html").is_file()
        assert "is off" in await tool("review_record", site="example.com", on=False)
    finally:
        if hub.sock is not None:
            await hub.sock.close()
        try:
            out, err = await asyncio.wait_for(node.communicate(), 15)
        except asyncio.TimeoutError:
            node.kill()
            out, err = await node.communicate()
        print("--- extension side:", out.decode().strip(), err.decode().strip())
        web.should_exit = True
        await serving
    result = json.loads(out.decode().strip().splitlines()[-1])
    assert result == {"downloads": 0, "visited": ["https://example.com/history"]}, result
    print("PASS: linked, saved through pcbridge with 0 downloads, walked, snapshot, switched off")


with tempfile.TemporaryDirectory() as d:
    asyncio.run(main(Path(d)))
