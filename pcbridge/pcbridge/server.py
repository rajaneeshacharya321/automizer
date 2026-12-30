from __future__ import annotations

import asyncio
import base64
import json
import sys
from pathlib import Path

import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from . import owner_commands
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
    "and browser_snapshot gives a cheap text outline instead of a screenshot. The Claude chat website is allowed."
)
UIA_HINT = " For native apps, window_controls lists buttons and fields with exact click points; try it before a screenshot."
WAKE_HINT = (
    " For AI-agent coordination, call chats_status first for a read-only text summary of open chats; do not take screenshots just to check "
    "whether an agent is working, cut off, waiting, limited or idle. It reads only the visible tab of each browser window; Agent Watch can "
    "supplement hidden-tab state, so treat UIA/Agent Watch conflicts as uncertain rather than guessing. Use wake_status to poll an existing "
    "wake run. Only call wake_agents when the owner has requested/approved a wake; it reuses the target agent's newest archived conversation "
    "only when its provider URL and bound profile match and the visible chat is idle with no draft. Working chats and drafts are never "
    "overwritten. A conversation-context limit falls back to a new chat with its archived link/transcript; account usage limits, login and "
    "verification screens remain hard stops. Never send a test prompt to a real agent."
)
CONNECTOR_HINT = (
    " For connector maintenance, run connector_maintenance_status with dry_run=true first. It only inspects currently open windows in bound "
    "profiles and logs state without storing page text or secrets; it never clicks, types, refreshes or changes permissions. Never use the legacy "
    "reconnect_connectors flow as a tool refresh: it removes and recreates connectors. Do not infer personal-plan support or auto-approve "
    "OAuth, action-level approvals, security warnings, destructive prompts, or broad OS/browser permissions."
)
WORKSPACE_HINT = (
    " For coding work use the workspace tools instead of the screen: fs_roots shows the allowed folders, then fs_list/fs_read/fs_search to look, "
    "fs_edit (small changes), fs_patch (several files) or fs_write to change, fs_undo to revert; git_* for git, run_tests and run_command for "
    "finite commands, start_process + read_process_output/read_terminal for dev servers, http_request to test them. "
    "get_diagnostics, file_symbols and the lsp_* tools use VS Code when its bridge is connected."
)


WINDOW_HINT = (
    " To work in a window, call window_target first: it names the window the user marked for you (marking never locks it). "
    "With no mark, find it by title with window_list. Then window_restore it if it is minimized, window_maximize it, "
    "and read it before you click."
)


# The user's own rule for showing progress, sent to every Claude that connects. Edit the file, then restart.
TASK_DISPLAY = Path(__file__).resolve().parent.parent / "TASK_DISPLAY.md"


def display_rules() -> str:
    try:
        text = TASK_DISPLAY.read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeError):
        return ""
    return f"\n\n{text}" if text else ""


def instructions(cfg) -> str:
    has_workspace = any(str(r).strip() for r in cfg.workspace.roots)
    return (INSTRUCTIONS + UIA_HINT + WINDOW_HINT + WAKE_HINT + CONNECTOR_HINT + (WORKSPACE_HINT if has_workspace else "")
            + (BROWSER_HINT if cfg.browser.enabled else "") + display_rules())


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
        if ctx.target_hwnd:                        # and which window the user marked as the target
            target = await ctx.target_info()
            await sock.send_text(json.dumps({"type": "target", **target}))

        async def pump():
            while True:
                await sock.send_text(json.dumps(await q.get()))

        task = asyncio.create_task(pump())
        try:
            while True:
                msg = json.loads(await sock.receive_text())
                kind = msg.get("type")
                if kind == "approval":
                    ctx.safety.answer_approval(msg.get("id", ""), bool(msg.get("ok")),
                                                "all" if msg.get("remember") == "all" else bool(msg.get("remember")))
                elif kind == "pause":
                    ctx.safety.pause("user prompt box open")
                elif kind == "resume":
                    ctx.safety.resume()
                elif kind == "panic":
                    ctx.safety.panic("overlay")
                elif kind == "reset":
                    ctx.safety.reset()
                elif kind == "allow_all":
                    ctx.safety.set_allow_all(msg.get("on") is True)
                elif kind == "forget_pin" and getattr(ctx, "hotkeys", None):
                    ctx.hotkeys.forget_pin()
                elif kind in ("set_target", "clear_target"):
                    await ctx.on_target_message(msg)
                elif kind == "chat_snapshot":
                    hub = getattr(ctx, "agents", None)
                    if hub is not None:
                        channel = str(msg.get("channel") or "general")
                        try:
                            switch = getattr(ctx, "limit_switch", None)
                            await sock.send_text(json.dumps({"type":"chat_snapshot","request_id":msg.get("request_id"),
                                                             "auto_open": switch.enabled if switch else True,
                                                             "never_open_profiles": switch.excluded if switch else [],**hub.owner_snapshot(channel)}))
                        except Exception as exc:
                            await sock.send_text(json.dumps({"type":"chat_error","message":str(exc)}))
                elif kind == "chat_send":
                    hub = getattr(ctx, "agents", None)
                    if hub is not None:
                        try:
                            channel = str(msg.get("channel") or "general")
                            text, attachment = str(msg.get("message") or ""), str(msg.get("attachment") or "")
                            if owner_commands.is_command(text) and not attachment:
                                result = owner_commands.handle(ctx, channel, text)
                            else:
                                result = hub.owner_send(channel, text, attachment)
                            ctx.bus.publish("chat_update", channel=result["channel"])
                            await sock.send_text(json.dumps({"type":"chat_sent","id":result["id"]}))
                        except Exception as exc:
                            await sock.send_text(json.dumps({"type":"chat_error","message":str(exc)}))
                elif kind == "chat_create_channel":
                    hub = getattr(ctx, "agents", None)
                    if hub is not None:
                        try:
                            room = hub.owner_create_channel(str(msg.get("name") or ""))
                            ctx.bus.publish("chat_update", channel=room["id"])
                        except Exception as exc:
                            await sock.send_text(json.dumps({"type":"chat_error","message":str(exc)}))
                elif kind == "chat_add_task":
                    hub = getattr(ctx, "agents", None)
                    if hub is not None:
                        try:
                            hub.owner_add_task(str(msg.get("title") or ""), str(msg.get("details") or ""), str(msg.get("priority") or "normal"))
                            ctx.bus.publish("chat_update", tasks=True)
                        except Exception as exc:
                            await sock.send_text(json.dumps({"type":"chat_error","message":str(exc)}))
                elif kind == "chat_rank_task":
                    hub = getattr(ctx, "agents", None)
                    if hub is not None:
                        try:
                            hub.owner_rank_task(str(msg.get("id") or ""), str(msg.get("priority") or ""), str(msg.get("move") or ""))
                            ctx.bus.publish("chat_update", tasks=True)
                        except Exception as exc:
                            await sock.send_text(json.dumps({"type":"chat_error","message":str(exc)}))
                elif kind == "chat_register_agent":
                    hub = getattr(ctx, "agents", None)
                    if hub is not None:
                        try:
                            made = hub.owner_register_agent(str(msg.get("username") or ""), str(msg.get("provider") or "unknown"),
                                                            str(msg.get("model") or ""), str(msg.get("plan") or "unknown"))
                            ctx.bus.publish("chat_update", profile=True)
                            await sock.send_text(json.dumps({"type":"chat_agent_registered", **made}))
                        except Exception as exc:
                            await sock.send_text(json.dumps({"type":"chat_error","message":str(exc)}))
                elif kind == "chat_task_edit":
                    hub = getattr(ctx, "agents", None)
                    if hub is not None:
                        try:
                            op, ids = str(msg.get("op") or ""), msg.get("ids") or []
                            if op == "delete":
                                hub.owner_delete_tasks(ids)
                            elif op == "place":
                                hub.owner_place_task(str(ids[0]), str(msg.get("priority") or ""), str(msg.get("before") or ""))
                            else:
                                hub.owner_edit_tasks(ids, str(msg.get("title") or ""), msg.get("details"),
                                                     str(msg.get("priority") or ""), str(msg.get("status") or ""))
                            ctx.bus.publish("chat_update", tasks=True)
                        except Exception as exc:
                            await sock.send_text(json.dumps({"type":"chat_error","message":str(exc)}))
                elif kind == "chat_delete_agent":
                    hub = getattr(ctx, "agents", None)
                    if hub is not None:
                        try:
                            deleted = hub.owner_delete_agent(str(msg.get("username") or ""))
                            ctx.bus.publish("chat_update", profile=True, tasks=True)
                            await sock.send_text(json.dumps({"type":"chat_agent_deleted", **deleted}))
                        except Exception as exc:
                            await sock.send_text(json.dumps({"type":"chat_error","message":str(exc)}))
                elif kind == "chat_set_agent_status":
                    hub = getattr(ctx, "agents", None)
                    if hub is not None:
                        try:
                            row = hub.owner_set_status(str(msg.get("username") or ""), str(msg.get("status") or ""),
                                                       str(msg.get("reset_at") or ""), str(msg.get("reset_note") or ""))
                            ctx.bus.publish("chat_update", profile=True)
                            if str(msg.get("status") or "") == "limited":
                                from . import limit_switch
                                limit_switch.handle_limit(ctx, row)
                        except Exception as exc:
                            await sock.send_text(json.dumps({"type":"chat_error","message":str(exc)}))
                elif kind == "chat_set_auto_open":
                    switch = getattr(ctx, "limit_switch", None)
                    if switch is not None:
                        try:
                            switch.set_enabled(msg.get("on") is True)
                            ctx.bus.publish("chat_update", profile=True)
                        except Exception as exc:
                            await sock.send_text(json.dumps({"type":"chat_error","message":str(exc)}))
                elif kind == "chat_set_never_open":
                    switch = getattr(ctx, "limit_switch", None)
                    if switch is not None:
                        try:
                            dirs = msg.get("profiles")
                            switch.set_excluded(dirs if isinstance(dirs, list) else [])
                            ctx.bus.publish("chat_update", profile=True)
                        except Exception as exc:
                            await sock.send_text(json.dumps({"type":"chat_error","message":str(exc)}))
                elif kind == "chat_bind_chrome":
                    hub = getattr(ctx, "agents", None)
                    if hub is not None:
                        try:
                            from . import chrome_profiles
                            known = chrome_profiles.load_chrome_profiles()
                            if msg.get("clear"):
                                profile = {}
                            else:
                                profile, problem = chrome_profiles.resolve_profile(known, str(msg.get("profile_name") or ""), str(msg.get("profile_dir") or ""))
                                if profile is None:
                                    raise ValueError(problem)
                            hub.owner_bind_chrome_profile(str(msg.get("username") or ""), profile)
                            ctx.bus.publish("chat_update", profile=True)
                        except Exception as exc:
                            await sock.send_text(json.dumps({"type":"chat_error","message":str(exc)}))
                elif kind == "chat_chrome_profiles":
                    try:
                        from . import chrome_profiles
                        await sock.send_text(json.dumps({"type":"chat_chrome_profiles","profiles":chrome_profiles.load_chrome_profiles()}))
                    except Exception as exc:
                        await sock.send_text(json.dumps({"type":"chat_error","message":str(exc)}))
                elif kind == "chat_open_dm":
                    hub = getattr(ctx, "agents", None)
                    if hub is not None:
                        try:
                            room = hub.owner_create_dm(str(msg.get("username") or ""))
                            await sock.send_text(json.dumps({"type":"chat_dm_opened","channel":room["id"]}))
                        except Exception as exc:
                            await sock.send_text(json.dumps({"type":"chat_error","message":str(exc)}))
                elif kind == "chat_upload":
                    hub = getattr(ctx, "agents", None)
                    if hub is not None:
                        try:
                            raw = base64.b64decode(str(msg.get("data") or ""), validate=True)
                            name = hub.save_attachment(str(msg.get("filename") or "image.png"), raw)
                            if msg.get("purpose") == "avatar":
                                hub.owner_set_profile(str(msg.get("username") or ""), str(msg.get("bio") or ""), name)
                                ctx.bus.publish("chat_update", profile=True)
                                await sock.send_text(json.dumps({"type":"chat_profile_saved","filename":name}))
                            else:
                                await sock.send_text(json.dumps({"type":"chat_uploaded","filename":name}))
                        except Exception as exc:
                            await sock.send_text(json.dumps({"type":"chat_error","message":str(exc)}))
                elif kind == "chat_set_profile":
                    hub = getattr(ctx, "agents", None)
                    if hub is not None:
                        try:
                            hub.owner_set_profile(str(msg.get("username") or ""), str(msg.get("bio") or ""), str(msg.get("avatar") or ""))
                            ctx.bus.publish("chat_update", profile=True)
                        except Exception as exc:
                            await sock.send_text(json.dumps({"type":"chat_error","message":str(exc)}))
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
    if sys.platform == "win32" and not dry_run:    # WAKE-5: the watcher also runs here and obeys pause and panic
        from . import automation
        automation.start_watcher()

        async def mirror_pause():
            while True:
                automation.set_hold(ctx.safety.paused or ctx.safety.panicked)
                await asyncio.sleep(1)
        servers.append(mirror_pause())
    hub = getattr(ctx, "scout", None)
    if hub is not None:                            # Manga Scout extension link: loopback only, its own port
        from .scout import scout_app
        from .watch import WatchHub
        watch = WatchHub(cfg, ctx.safety.audit, ctx.agents)
        app = scout_app(hub, getattr(ctx, "review", None), watch)      # /review and /watch share the port
        servers.append(uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=cfg.scout.port, log_level="warning")).serve())
    print(f"pcbridge up. MCP path: http://{cfg.server.host}:{cfg.server.port}/<secret>/mcp  "
          f"(overlay ws on 127.0.0.1:{cfg.server.overlay_port}"
          + (f", Manga Scout ws on 127.0.0.1:{cfg.scout.port}" if hub is not None else "") + ")")
    try:
        await asyncio.gather(*servers)
    finally:
        if getattr(ctx, "browser", None):          # close Chromium cleanly instead of leaving it to the job object
            await ctx.browser.close()