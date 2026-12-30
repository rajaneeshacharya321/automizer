"""Wake other agents without screenshots: Automizer opens their chats, waits for the page, types and sends itself.

The owner approves every run (unless "Allow everything" is on), matching wake_all's rule that the owner confirms first.
The auto-Continue and popup modes are the owner's switches (phone app), so no tool turns them on.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from .. import chats, reconnect, wake_all, watch


def register(server, ctx):
    runner = ctx.wake_runner = wake_all.Runner()      # also used by the owner's /wake and /stop in the chat

    @server.tool()
    async def wake_agents(token: str, message: str, agents: list[str] | None = None) -> str:
        """Wake other AI agents without using screenshots: opens each one's chat page in its bound Chrome profile, waits for the message box, types `message` ({agent} becomes that agent's name), sends it and checks it left. agents: usernames (default: every agent that can be woken, except you, limited ones and never-open profiles). The owner approves first. Returns at once: call wake_status later for the outcome."""
        try:
            me = ctx.agents.profile(token)["username"].casefold()
        except Exception as exc:
            return str(exc)
        if not message.strip():
            return "The message is empty."
        if runner.busy():
            return "A wake run is already going; see wake_status."
        roster = ctx.agents.roster()
        targets, skipped = wake_all.plan_wake(roster, ctx.limit_switch.excluded, watch.replying(ctx.cfg, roster))
        wanted = {a.casefold() for a in agents or []}
        chosen = [t for t in targets if t["username"].casefold() != me
                  and (t["username"].casefold() in wanted if wanted else t["checked"])]
        if not chosen:
            return f"Nobody to wake. Cannot be woken: {skipped or 'none'}"
        names = ", ".join(t["username"] for t in chosen)
        async with ctx.action("wake_agents", detail={"agents": names[:200]},
                              approval=f"Wake {names} with this message:\n{message[:500]}"):
            if not runner.start(chosen, message, stopped=lambda: ctx.safety.panicked):
                return "A wake run is already going; see wake_status."
        return f"Waking {names} (about {wake_all.estimate_seconds(len(chosen))} s). Call wake_status for the outcome."

    @server.tool()
    async def wake_status() -> str:
        """How the last wake_agents run went."""
        return runner.report()

    reconnector = reconnect.Runner()

    @server.tool()
    async def reconnect_connectors(url: str = "", agents: list[str] | None = None, sites: list[str] | None = None) -> str:
        """Replace the Automizer connector for every Claude and ChatGPT agent: in each bound Chrome profile it removes the old one and adds `url` with no sign-in, using the pages' own buttons (keyboard and mouse are busy meanwhile). url: the new https://.../mcp address (default: this PC's configured one). agents: profile names or usernames (default all). sites: claude and/or chatgpt. The owner approves first. Returns at once: see reconnect_status."""
        if reconnector.busy() or runner.busy():
            return "A run is already going; see reconnect_status."
        address = url.strip() or reconnect.configured_url()
        todo = reconnect.pick(agents or (), sites or ())
        if not todo:
            return "No matching agents."
        async with ctx.action("reconnect_connectors", detail={"logins": len(todo)},
                              approval=f"Remove the Automizer connector and add this one in {len(todo)} agent logins:\n{address}"):
            if not reconnector.start(address, todo, stopped=lambda: ctx.safety.panicked):
                return "A run is already going; see reconnect_status."
        return f"Reconnecting {len(todo)} logins. Leave the mouse and keyboard alone; call reconnect_status for progress."

    @server.tool()
    async def reconnect_status() -> str:
        """Progress of the last reconnect_connectors run."""
        return reconnector.report()

    @server.tool()
    async def chats_status() -> str:
        """Who is working, cut off or idle: reads the open AI chats as text, so no screenshot is needed. Use this instead of taking screenshots to check on other agents."""
        try:
            roster = ctx.agents.roster()
            watch_rows = list(watch.Store(Path(ctx.cfg.data_dir) / "watch.json").chats.values())
            text = await asyncio.to_thread(chats.look, roster, watch_rows)
        except Exception as exc:
            return f"The chats could not be read: {type(exc).__name__}: {exc}"[:300]
        return watch.with_live(text, ctx.cfg, roster)
