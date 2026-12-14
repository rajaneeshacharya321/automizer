"""Live overlay demo. Plays a scripted event sequence to the overlay on its websocket port.
Stop the real pcbridge server first (same port). Start this, then `python -m pcbridge.overlay`.
Nothing is clicked or typed: it only sends display events."""
import asyncio
import ctypes
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import websockets

from pcbridge import config

ctypes.windll.user32.SetProcessDPIAware()
W, H = ctypes.windll.user32.GetSystemMetrics(0), ctypes.windll.user32.GetSystemMetrics(1)
cfg = config.load("pcbridge.toml")


def ev(type, **kw):
    return json.dumps({"type": type, "ts": time.time(), **kw})


async def play(ws):
    async def send(delay, type, **kw):
        await asyncio.sleep(delay)
        await ws.send(ev(type, **kw))

    await asyncio.sleep(2.5)                                   # time to get ready after the overlay connects
    await send(0, "intent", tool="screenshot", target=None)
    await send(0.4, "done", tool="screenshot")
    for fx, fy in ((.5, .5), (.25, .3), (.75, .65)):
        await send(0.6, "intent", tool="mouse_click", target={"x": int(W * fx), "y": int(H * fy)})
        await send(0.3, "done", tool="mouse_click")
    await send(0.8, "intent", tool="key_type", target=None, text="<12 chars>")
    await send(0.6, "done", tool="key_type")
    await send(1.0, "blocked", tool="mouse_click", reason="Input refused: the focused window looks sensitive")
    await send(4.0, "prompt_open", hwnd=ctypes.windll.user32.GetForegroundWindow())   # dims all but the focused window
    await send(5.0, "prompt_closed", sent=True)
    await send(1.0, "panic", source="demo")
    await send(5.0, "reset")
    await asyncio.sleep(15)


async def handler(ws, *_):
    try:
        await play(ws)
    except websockets.ConnectionClosed:
        pass


async def main():
    async with websockets.serve(handler, "127.0.0.1", cfg.server.overlay_port):
        print("demo server up; start the overlay now. Ctrl+C to stop.", flush=True)
        await asyncio.Future()


asyncio.run(main())
