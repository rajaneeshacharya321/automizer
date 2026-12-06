"""Live check of the overlay websocket against a running dry-run server (start one first, or let this script do it).
Checks: a plain client connects and gets the pin state; forget_pin is answered with a pin event;
a request with a browser-style Origin header is refused. Run: .venv\\Scripts\\python.exe scripts\\ws_live_test.py"""
import asyncio
import json
import socket
import subprocess
import sys
import time
from pathlib import Path

import websockets

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pcbridge import config

cfg = config.load(ROOT / "pcbridge.toml")
URL = f"ws://127.0.0.1:{cfg.server.overlay_port}/overlay"


def listening():
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", cfg.server.overlay_port)) == 0


if listening():
    sys.exit("A server is already running on the overlay port. Stop it and rerun (this test must use --dry-run).")
proc = subprocess.Popen([sys.executable, "-m", "pcbridge", "serve", "--dry-run"], cwd=ROOT,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)
fails = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        fails.append(msg)


async def main():
    for _ in range(60):
        if listening():
            break
        await asyncio.sleep(0.25)
    async with websockets.connect(URL) as ws:
        first = json.loads(await asyncio.wait_for(ws.recv(), 5))
        check(first.get("type") == "pin" and "hwnd" in first, f"connect -> pin state {first.get('type')}")
        await ws.send(json.dumps({"type": "forget_pin"}))
        second = json.loads(await asyncio.wait_for(ws.recv(), 5))
        check(second.get("type") == "pin" and second.get("hwnd") == 0, "forget_pin -> pin event with hwnd 0")
    try:
        async with websockets.connect(URL, origin="https://evil.example") as ws:
            try:
                await asyncio.wait_for(ws.recv(), 3)
                check(False, "browser-style Origin was refused")
            except websockets.ConnectionClosed:
                check(True, "browser-style Origin was refused (closed)")
    except Exception as e:                                     # refused during the handshake is also fine
        check(True, f"browser-style Origin was refused ({type(e).__name__})")


try:
    asyncio.run(main())
finally:
    proc.terminate()
    time.sleep(1)
    proc.kill()
print("FAILED" if fails else "ALL PASSED")
sys.exit(1 if fails else 0)
