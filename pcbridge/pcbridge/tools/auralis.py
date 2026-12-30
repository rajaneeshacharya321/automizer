"""Find-my-phone tools for Auralis Protect, through the controller API of the Auralis server on this PC.

Nothing is registered until pcbridge.toml sets both [auralis] url and config_file. The controller token is read from
config_file on every call, sent only to a loopback address, and never handed back: it is cut out of every answer. Only the
four allow-listed commands go out; the phone's location is shown only after the owner approves it in the overlay."""
from __future__ import annotations

import asyncio
import http.client
import ipaddress
import json
from pathlib import Path
from urllib.parse import urlsplit

from mcp.server.mcpserver.exceptions import ToolError

COMMANDS = ("RING", "RING_STOP", "STATUS_NOW", "BLACKOUT_STOP")
API = "/auralis/controller/v1/"
LOCATION = "auralis_location"   # the action name that always asks the owner
TIMEOUT_S = 10.0
MAX_BYTES = 64 * 1024


def _address(url: str) -> tuple[str, int]:
    """(host, port) of the Auralis server. It must be this PC: the controller token never crosses the network."""
    try:
        parts = urlsplit(str(url).strip())
        host, port = parts.hostname or "", parts.port or 80
        host = "127.0.0.1" if host == "localhost" else host          # no name lookup at all
        local = parts.scheme == "http" and ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = False
    if not local:
        raise ToolError("[auralis] url must be this PC over plain http, for example http://127.0.0.1:8787.")
    return host, port


def _late(method: str) -> ToolError:
    maybe = " The command may still have been queued: check auralis_status before sending it again." if method == "POST" else ""
    return ToolError(f"The Auralis server did not answer within {TIMEOUT_S:g} s.{maybe}")


def _controller_token(config_file: str) -> str:
    try:
        token = json.loads(Path(config_file).read_text(encoding="utf-8-sig"))["controllerToken"]
    except OSError:
        raise ToolError("The Auralis config file ([auralis] config_file) cannot be read.") from None
    except (ValueError, KeyError, TypeError):
        raise ToolError("The Auralis config file is not JSON or has no controllerToken.") from None
    # checked here because http.client would quote a value with a line break in its own error message
    if not (isinstance(token, str) and len(token) >= 32 and token.isascii() and token.isprintable() and " " not in token):
        raise ToolError("controllerToken in the Auralis config must be 32 or more characters without spaces.")
    return token


def _request(cfg, method: str, name: str, body: dict | None = None) -> dict:
    """One call to the controller API, returning its JSON object. Every problem is a ToolError without the token."""
    host, port = _address(cfg.url)
    token = _controller_token(cfg.config_file)
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    data = None
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    conn = http.client.HTTPConnection(host, port, timeout=TIMEOUT_S)    # no proxy, no redirects
    try:
        conn.request(method, API + name, body=data, headers=headers)
        response = conn.getresponse()
        status, raw = response.status, response.read(MAX_BYTES + 1)
    except TimeoutError:
        raise _late(method) from None
    except ConnectionRefusedError:
        raise ToolError(f"Nothing is listening on {host}:{port}. Is the Auralis server running?") from None
    except (OSError, http.client.HTTPException):
        maybe = " The command may still have been queued: check auralis_status." if method == "POST" else ""
        raise ToolError(f"The connection to the Auralis server on {host}:{port} failed.{maybe}") from None
    finally:
        conn.close()
    if len(raw) > MAX_BYTES:
        raise ToolError("The Auralis server's answer is too large.")
    try:
        answer = json.loads(raw.decode("utf-8", "replace").replace(token, "[hidden]"))
    except (ValueError, RecursionError):
        answer = None
    if not 200 <= status < 300:
        why = {401: "it refused the controller token. Check controllerToken in the Auralis config.",
               404: "it has no controller API: the server has no controllerToken set, or is an older version.",
               429: "it takes one command every 5 s. Wait a moment and try again."}.get(status)
        if why is None:
            error = answer.get("error") if isinstance(answer, dict) else None
            why = str(error)[:200] if error else "unexpected answer."
        raise ToolError(f"Auralis server error {status}: {why}")
    if not isinstance(answer, dict):
        raise ToolError("The Auralis server sent an answer that is not a JSON object.")
    return answer


def _only(value, keys) -> dict | None:
    """The named plain values of an object. Whatever else a server adds (addresses, map links) stays behind."""
    if not isinstance(value, dict):
        return None
    return {k: value[k] for k in keys if k in value and not isinstance(value[k], (dict, list))}


def _status_view(status: dict, with_location: bool) -> dict:
    where = ("available", "freshness") + (("latitude", "longitude", "accuracyMeters") if with_location else ())
    pending = status.get("pendingCommand")
    blackout_session = status.get("activeBlackoutSession")
    pending_release = status.get("pendingBlackoutRelease")
    return {
        **_only(status, ("lastContactAt", "recoveryActive", "ringActive", "lastBlackoutReleaseContactAt")),
        "battery": _only(status.get("battery"), ("percent",)),
        "network": _only(status.get("network"), ("value", "connected")),
        "location": _only(status.get("location"), where),
        "pendingCommand": pending if isinstance(pending, str) else _only(pending, ("command", "command_id", "expires_at", "actor")),
        "activeBlackoutSession": _only(blackout_session, ("session_id", "started_at", "expires_at")),
        "pendingBlackoutRelease": _only(pending_release, ("command", "command_id", "session_id", "expires_at")),
    }


def register(server, ctx):
    cfg = ctx.cfg.auralis
    if not (str(cfg.url).strip() and str(cfg.config_file).strip()):
        return
    # Where the phone is must always be asked for, even when pcbridge.toml shortens safety.require_approval.
    ctx.safety.ALWAYS_ASK = ctx.safety.ALWAYS_ASK | {LOCATION}
    workspace = getattr(ctx, "workspace", None)
    if workspace is not None:           # that file holds the token and dashboard passwords: keep the file tools out of it
        workspace.blocked.append(Path(cfg.config_file).name.lower())

    async def call(method: str, name: str, body: dict | None = None) -> dict:
        try:                            # the socket timeout is per read, so this also ends a server that only trickles
            return await asyncio.wait_for(ctx.sync(_request, cfg, method, name, body), TIMEOUT_S + 1)
        except TimeoutError:
            raise _late(method) from None

    @server.tool()
    async def auralis_status(include_location: bool = False) -> str:
        """Auralis Protect status: last contact, battery, network, ringing, recovery, blackout session/release state and pending commands.
        include_location=True also gives where it is, after the owner approves in the overlay (ask only when you need it)."""
        name, ask = "auralis_status", None
        if include_location:
            name, ask = LOCATION, "Show the protected phone's location (Auralis) to the AI agent."
        async with ctx.action(name, detail={"location": include_location}, approval=ask):
            return json.dumps(_status_view(await call("GET", "status"), include_location))

    @server.tool()
    async def auralis_command(token: str, command: str) -> str:
        """Send one allow-listed Auralis command: RING, RING_STOP, STATUS_NOW or BLACKOUT_STOP (stopping recovery stays on the dashboard).
        BLACKOUT_STOP releases only the currently active, session-bound blackout and does not start recovery. token: your
        agent_login session token. If the phone is offline, the release expires and auralis_status shows its pending state."""
        command = command.strip().upper()
        if command not in COMMANDS:
            raise ToolError(f"Only {', '.join(COMMANDS)} can be sent from here. Stopping recovery stays on the web dashboard.")
        try:
            actor = ctx.agents.profile(token)["username"]
        except ValueError as e:         # AgentError: not logged in
            raise ToolError(str(e)) from None
        async with ctx.action("auralis_command", detail={"command": command, "actor": actor}):
            if type(ctx.backend).__name__.lower().startswith("dry"):
                return "dry-run: nothing sent to the phone"
            answer = await call("POST", "command", {"command": command, "actor": actor})
            return json.dumps({"command": command, **_only(answer, ("queued", "command_id", "expires_at"))})
