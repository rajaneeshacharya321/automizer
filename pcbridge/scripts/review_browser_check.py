"""Review Scout in a REAL Chromium (Playwright, throwaway profile, headless) against the real ReviewHub and tools, on a local page.
Run by hand: .venv\\Scripts\\python.exe -B scripts\\review_browser_check.py [path to tools\\review-scout]
Touches neither the user's Chrome nor the running pcbridge. Approvals are stubbed."""
import asyncio
import json
import socket
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import uvicorn
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from conftest import call  # noqa: E402
from pcbridge.scout import scout_app  # noqa: E402
from test_scout import approve_all, make_env  # noqa: E402
from test_workspace import text  # noqa: E402

EXT_DIR = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "Downloads" / "CMAT" / "tools" / "review-scout"


class Site(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/api/"):
            body, kind = json.dumps({"name": "x", "score": 4}), "application/json"
        else:
            body, kind = (f"<!doctype html><html lang=en><title>Page {self.path}</title><h1>Page {self.path}</h1>"
                          "<nav><a href=/history>History</a> <a href=/logout>Log out</a></nav>"
                          "<script>fetch('/api/me').then(r=>r.json())</script>"), "text/html"
        data = body.encode()
        self.send_response(200)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def until(what, check, seconds=30):
    for _ in range(int(seconds * 4)):
        if await check():
            return
        await asyncio.sleep(0.25)
    raise AssertionError("timed out waiting for " + what)


async def main(tmp: Path) -> None:
    _root, cfg, server, ctx = make_env(tmp)
    cfg.scout.review_dir = str(tmp / "out")
    approve_all(ctx)
    hub, port = ctx.review, free_port()
    web = uvicorn.Server(uvicorn.Config(scout_app(ctx.scout, hub), host="127.0.0.1", port=port, log_level="warning"))
    serving = asyncio.create_task(web.serve())
    site = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=site.serve_forever, daemon=True).start()
    url = f"http://localhost:{site.server_port}"
    files = tmp / "out" / "localhost"

    async def tool(name, **args):
        out = text(await call(server, name, **args))
        print(f"--- {name}\n{out}")
        return out

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch_persistent_context(
                str(tmp / "profile"), channel="chromium", headless=True,
                args=[f"--disable-extensions-except={EXT_DIR}", f"--load-extension={EXT_DIR}"])
            try:
                sw = browser.service_workers[0] if browser.service_workers else await browser.wait_for_event("serviceworker")
                ext_id = sw.url.split("/")[2]
                await sw.evaluate("([t, p]) => chrome.storage.local.set({pcbridgeToken: t, pcbridgePort: p})", [hub.token, port])

                async def linked():
                    return hub.connected
                await until("the link", linked, 15)
                page = browser.pages[0] if browser.pages else await browser.new_page()
                await page.goto(url + "/dashboard")
                await tool("review_record", site="localhost", reload=True)

                async def recorded():
                    s = text(await call(server, "review_status"))
                    return "1 states" in s and "1 API endpoints" in s
                await until("the first page to be recorded", recorded)
                links = await tool("review_links", site="localhost")
                assert "/history" in links and "RISKY" in links
                await tool("review_walk", site="localhost", urls=[url + "/history", url + "/logout"])

                async def walked():
                    s = text(await call(server, "review_status"))
                    return "Walking" not in s and "2 states" in s
                await until("the walk", walked, 45)
                await tool("review_snapshot", site="localhost", html=True)
                await tool("review_save", site="localhost")
                summary = (files / "summary.md").read_text(encoding="utf-8")
                assert "/history" in summary and "GET /api/me" in summary, summary
                assert list((files / "html").glob("*.html"))

                popup = await browser.new_page()
                errors = []
                popup.on("pageerror", lambda e: errors.append(str(e)))
                await popup.goto(f"chrome-extension://{ext_id}/popup.html")

                async def shown():
                    return "connected" in await popup.inner_text("#linkst")
                await until("the popup to show the link", shown, 10)
                assert not errors, errors
                await tool("review_record", site="localhost", on=False)
                downloads = await sw.evaluate("async () => (await chrome.downloads.search({})).length")
                assert downloads == 0, downloads
                print("PASS: real Chromium, extension", ext_id, "- recorded, walked, saved through pcbridge, 0 downloads")
            finally:
                await browser.close()
    finally:
        site.shutdown()
        web.should_exit = True
        await serving


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
    asyncio.run(main(Path(d)))
