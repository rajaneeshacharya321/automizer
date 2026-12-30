"""Wake other agents without screenshots: Automizer opens their chats, waits for the page, types and sends itself.

The owner approves every run (unless "Allow everything" is on), matching wake_all's rule that the owner confirms first.
The auto-Continue and popup modes are the owner's switches (phone app), so no tool turns them on.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from .. import chats, connector_maintenance, reconnect, wake_all, watch


def register(server, ctx):
    runner = ctx.wake_runner = wake_all.Runner()      # also used by the owner's /wake and /stop in the chat

    @server.tool()
    async def wake_agents(token: str, message: str, agents: list[str] | None = None) -> str:
        """Owner-approved wake: reuse the target agent's newest saved provider conversation when its exact URL/profile is verified and the chat is idle with no draft; otherwise open a new chat. A working chat or draft is never overwritten. If a conversation is context-full, leave it intact and continue in a fresh chat with its archived link/transcript; provider account limits, login and verification screens remain hard stops. `{agent}` becomes each agent's username. `agents` is an optional username allow-list (default: all eligible agents except the caller). This sends real provider messages, so do not use it for tests or without the owner's explicit request/approval. The run is asynchronous; poll `wake_status` for sent/skipped/failed results."""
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
        saved_chat_by_agent, context_by_agent = wake_all.history_for_targets(ctx.cfg.data_dir, chosen, roster)
        async with ctx.action("wake_agents", detail={"agents": names[:200]},
                              approval=f"Wake {names} with this message:\n{message[:500]}"):
            mode_by_agent = wake_all.load_mode_preferences(ctx.cfg.data_dir)
            if not runner.start(chosen, message, stopped=lambda: ctx.safety.panicked,
                                mode_by_agent=mode_by_agent, saved_chat_by_agent=saved_chat_by_agent,
                                context_by_agent=context_by_agent):
                return "A wake run is already going; see wake_status."
        return f"Waking {names} (about {wake_all.estimate_seconds(len(chosen))} s). Call wake_status for the outcome."

    @server.tool()
    async def wake_status() -> str:
        """Read-only progress and final sent/skipped/failed report for the current or most recent `wake_agents` run. Poll this instead of taking screenshots to check a wake operation."""
        return runner.report()

    reconnector = reconnect.Runner()

    @server.tool()
    async def reconnect_connectors(url: str = "", agents: list[str] | None = None, sites: list[str] | None = None) -> str:
        """Legacy connector replacement, NOT a tool-list refresh: removes the existing Automizer connector and creates it again in selected bound profiles. Use only when the owner explicitly requests replacement of the connector URL; this is disruptive and may require setup/authorization again. It does not enable all tools or refresh an existing catalog. For read-only discovery use connector_maintenance_status(dry_run=true). The owner approves before replacement; returns at once, then poll reconnect_status."""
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
        """Read-only text status for open AI chats: working/replying, reply cut off (Continue available), unsent draft, limit/blocked, missing chat/composer, or idle, with Agent Watch cross-checks where available. Use this before any screenshot when checking agent state. UI Automation sees only the visible tab in each browser window; hidden-tab reports depend on Agent Watch freshness, and conflicts are reported as uncertain rather than silently resolved. This tool never sends messages, clicks Continue, or changes chat state."""
        try:
            roster = ctx.agents.roster()
            watch_rows = list(watch.Store(Path(ctx.cfg.data_dir) / "watch.json").chats.values())
            text = await asyncio.to_thread(chats.look, roster, watch_rows)
        except Exception as exc:
            return f"The chats could not be read: {type(exc).__name__}: {exc}"[:300]
        return watch.with_live(text, ctx.cfg, roster)

    @server.tool()
    async def connector_maintenance_status(token: str, dry_run: bool = True) -> str:
        """Inspect bound Claude/ChatGPT profiles for the exact Automizer connector setup or tool-control screen. Dry-run is read-only and defaults to true: it never opens/focuses windows, clicks, types, refreshes tools, changes permissions or returns the connector URL. Results are logged per profile without secrets. Use connector_maintenance_apply for a separately approved ChatGPT workspace refresh; Claude persistent tool permissions and unsupported ChatGPT personal plans receive manual guidance."""
        try:
            ctx.agents.profile(token)
        except Exception as exc:
            return str(exc)
        if not dry_run:
            return "Only read-only dry-run inspection is implemented. No provider page or permission was changed."
        try:
            rows = await asyncio.to_thread(connector_maintenance.inspect_bound_profiles)
            connector_maintenance.write_profile_log(rows)
        except Exception as exc:
            return f"Connector inspection failed safely: {type(exc).__name__}: {exc}"[:300]
        if not rows:
            return "No provider profiles are bound to Automizer agents."
        return "Read-only connector inspection (no changes made):\n" + "\n".join(
            f"{r['profile']} / {r['agent']} / {r['provider']}: {r['state']} — {r['reason']}"
            for r in rows
        )

    @server.tool()
    async def connector_maintenance_apply(token: str, provider: str, agent: str, plan: str = "unknown",
                                          role: str = "member", dry_run: bool = True) -> str:
        """Dry-run by default. ChatGPT: refresh the existing Automizer tool list only when the selected bound profile is on a verified workspace Tool control page and the caller declares an eligible Business/Enterprise/Edu admin role; applying asks the owner first. Claude: report the documented organization-level/manual path; never click an individual chat's Allow always prompt or bulk-change permissions automatically. No connector is deleted or recreated."""
        try:
            ctx.agents.profile(token)
        except Exception as exc:
            return str(exc)
        provider = (provider or "").strip().casefold()
        guidance = connector_maintenance.capability_guidance(provider, plan, role)
        if provider == "claude":
            if guidance["action"] == "organization_tools_settings":
                return ("Manual organization setting required: open Organization settings > Connectors > Automizer > Tools, "
                        "then review the Automizer tool categories/individual tools. Apply Always allow only to the exact "
                        "Automizer connector and only if the owner wants those tools trusted. This assistant will not "
                        "bulk-toggle Claude permissions because the current UI controls are not safely verified. " + guidance["reason"])
            return guidance["reason"] + " Use the per-action approval flow deliberately; it is not a global connector permission."
        if provider != "chatgpt":
            return guidance["reason"]
        if not guidance["supported"]:
            return guidance["reason"]
        if dry_run:
            rows = await asyncio.to_thread(connector_maintenance.inspect_bound_profiles)
            selected = [r for r in rows if r["agent"].casefold() == agent.casefold() and r["provider"] == "chatgpt"]
            if not selected:
                return "No matching bound ChatGPT profile was found. No changes made."
            return "Dry-run only: " + "; ".join(f"{r['state']}: {r['reason']}" for r in selected) + " No refresh was clicked."
        async with ctx.action("connector_maintenance_refresh", detail={"provider": "chatgpt", "agent": agent},
                              approval=f"Refresh the existing Automizer tool list for ChatGPT agent {agent}? This will not enable new tools or change permissions."):
            result = await asyncio.to_thread(connector_maintenance.refresh_chatgpt_tools, agent)
        connector_maintenance.write_profile_log([{"profile": agent, "agent": agent, "provider": "chatgpt",
                                                   "state": result.get("state", "unknown"), "safe_action": "refresh_tools"}])
        return f"{result.get('state')}: {result.get('reason')}"
