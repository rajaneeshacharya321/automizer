from __future__ import annotations

import asyncio
import json
import sys

import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from .backends import make_backend
from .context import Ctx
from .events import EventBus
from .guard import AuthGuard
from .safety import Safety
from .tools import register_all

INSTRUCTIONS = (
    "You control the user's PC through screenshots, mouse, keyboard and window tools. "
    "Take a screenshot before acting and after each meaningful step. Coordinates refer to the most recent screenshot. "
    "If a tool says the user paused or stopped you, stop and wait; do not retry in a loop. "
    "Ask before anything irreversible (sending, deleting, buying)."
)
BROWSER_HINT = (
    " For websites, prefer the browser_* tools: they drive a separate automation browser (not the user's own, no logins) "
    "and browser_snapshot gives a cheap text outline instead of a screenshot. claude.ai is never reachable there."
)
UIA_HINT = " For native apps, window_controls lists buttons and fields with exact click points; try it before a screenshot."
WORKSPACE_HINT = (
    " For coding work use the workspace tools instead of the screen: fs_roots shows the allowed folders, then fs_list/fs_read/fs_search to look, "
    "fs_edit (small changes), fs_patch (several files) or fs_write to change, fs_undo to revert; git_* for git, run_tests and run_command for "
    "finite commands, start_process + read_process_output/read_terminal for dev servers, http_request to test them. "
    "get_diagnostics, file_symbols and the lsp_* tools use VS Code when its bridge is connected."
)


def instructions(cfg) -> str:
    has_workspace = any(str(r).strip() for r in cfg.workspace.roots)
    return (INSTRUCTIONS + UIA_HINT + (WORKSPACE_HINT if has_workspace else "")
            + (BROWSER_HINT if cfg.browser.enabled else ""))


def build(cfg, dry_run=False):
    bus = EventBus()
    safety = Safety(cfg, bus)
    backend = make_backend(cfg, dry_run)
    ctx = Ctx(cfg, backend, safety, bus)

    server = MCPServer("pcbridge", instructions=instructions(cfg))
    register_all(server, ctx)

    if not cfg.server.secret:
        raise SystemExit("No secret set. Run: python -m pcbridge init")
    if cfg.server.public_host and len(cfg.server.secret) < 24:
        raise SystemExit("The URL secret is too short for a public tunnel. Run: python -m pcbridge rotate-secret")
    if cfg.server.overlay_port == cfg.server.port:
        raise SystemExit("server.overlay_port must differ from server.port (the overlay port is never tunneled).")
    if cfg.scout.enabled and cfg.scout.port in (cfg.server.port, cfg.server.overlay_port):
        raise SystemExit("scout.port must differ from server.port and server.overlay_port.")
    path = f"/{cfg.server.secret}/mcp"
    mcp_app = server.streamable_http_app(
        streamable_http_path=path,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=cfg.server.allowed_hosts,
            allowed_origins=cfg.server.allowed_origins),
    )
    guarded = AuthGuard(mcp_app, cfg.server.secret, cfg.server.max_bad_requests, safety.audit)
    return server, guarded, ctx


def ws_allowed(client_host: str | None, origin: str | None) -> bool:
    """Overlay websocket gate: loopback callers only, and never a browser.
    Browsers always send an Origin header on WebSockets, so any web page you visit could otherwise connect to
    ws://127.0.0.1:<overlay_port>, read events and answer approval prompts. Our own overlay sends no Origin."""
    return client_host in ("127.0.0.1", "::1") and not origin


def overlay_app(ctx: Ctx) -> Starlette:
    """Local-only websocket: streams events to the overlay, receives approvals, pause and panic commands."""

    async def ws(sock: WebSocket):
        if not ws_allowed(sock.client.host if sock.client else None, sock.headers.get("origin")):
            ctx.safety.audit("overlay_ws_refused", origin=(sock.headers.get("origin") or "")[:60])
            await sock.close(code=1008)
            return
        await sock.accept()
        q = ctx.bus.subscribe()
        info = ctx.monitor_info()
        if info:                                   # so the overlay covers the monitor Claude is controlling
            await sock.send_text(json.dumps({"type": "monitor", **info}))
        if getattr(ctx, "hotkeys", None):          # tell a freshly connected overlay which window is pinned
            await sock.send_text(json.dumps({"type": "pin", **ctx.hotkeys.pin_info()}))

        async def pump():
            while True:
                await sock.send_text(json.dumps(await q.get()))

        task = asyncio.create_task(pump())
        try:
            while True:
                msg = json.loads(await sock.receive_text())
                kind = msg.get("type")
                if kind == "approval":
                    ctx.safety.answer_approval(msg.get("id", ""), bool(msg.get("ok")))
                elif kind == "pause":
                    ctx.safety.pause("user prompt box open")
                elif kind == "resume":
                    ctx.safety.resume()
                elif kind == "panic":
                    ctx.safety.panic("overlay")
                elif kind == "reset":
                    ctx.safety.reset()
                elif kind == "forget_pin" and getattr(ctx, "hotkeys", None):
                    ctx.hotkeys.forget_pin()
        except (WebSocketDisconnect, json.JSONDecodeError):
            pass
        finally:
            task.cancel()
            ctx.bus.unsubscribe(q)

    return Starlette(routes=[WebSocketRoute("/overlay", ws)])


async def serve(cfg, dry_run=False):
    server, mcp_app, ctx = build(cfg, dry_run)
    ctx.bus.bind_loop(asyncio.get_running_loop())

    if cfg.hotkeys.enabled and sys.platform == "win32":   # hotkeys only move windows, so they also run in --dry-run
        from .hotkeys import Hotkeys
        ctx.hotkeys = Hotkeys(cfg, ctx)
        ctx.hotkeys.start()

    main = uvicorn.Server(uvicorn.Config(mcp_app, host=cfg.server.host, port=cfg.server.port, log_level="warning"))
    side = uvicorn.Server(uvicorn.Config(overlay_app(ctx), host="127.0.0.1", port=cfg.server.overlay_port,
                                         log_level="warning"))
    servers = [main.serve(), side.serve()]
    hub = getattr(ctx, "scout", None)
    if hub is not None:                            # Manga Scout extension link: loopback only, its own port
        from .scout import scout_app
        servers.append(uvicorn.Server(uvicorn.Config(scout_app(hub), host="127.0.0.1", port=cfg.scout.port, log_level="warning")).serve())
    print(f"pcbridge up. MCP path: http://{cfg.server.host}:{cfg.server.port}/<secret>/mcp  "
          f"(overlay ws on 127.0.0.1:{cfg.server.overlay_port}"
          + (f", Manga Scout ws on 127.0.0.1:{cfg.scout.port}" if hub is not None else "") + ")")
    try:
        await asyncio.gather(*servers)
    finally:
        if getattr(ctx, "browser", None):          # close Chromium cleanly instead of leaving it to the job object
            await ctx.browser.close()