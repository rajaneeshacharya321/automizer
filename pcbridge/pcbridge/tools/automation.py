"""Wake other agents without screenshots: Automizer opens their chats, waits for the page, types and sends itself.

The owner approves every run (unless "Allow everything" is on), matching wake_all's rule that the owner confirms first.
The auto-Continue and popup modes are the owner's switches (phone app), so no tool turns them on.
"""
from __future__ import annotations

import threading

from .. import wake_all


def register(server, ctx):
    run = {"results": [], "thread": None, "total": 0}

    def work(targets, message):
        try:
            wake_all.run(targets, message, run["results"], should_stop=lambda: ctx.safety.panicked)
        except Exception as exc:
            run["results"].append(("automizer", f"the run stopped: {type(exc).__name__}: {exc}"[:200]))

    @server.tool()
    async def wake_agents(token: str, message: str, agents: list[str] | None = None) -> str:
        """Wake other AI agents without using screenshots: opens each one's chat page in its bound Chrome profile, waits for the message box, types `message` ({agent} becomes that agent's name), sends it and checks it left. agents: usernames (default: every agent that can be woken, except you, limited ones and never-open profiles). The owner approves first. Returns at once: call wake_status later for the outcome."""
        try:
            me = ctx.agents.profile(token)["username"].casefold()
        except Exception as exc:
            return str(exc)
        if not message.strip():
            return "The message is empty."
        if run["thread"] and run["thread"].is_alive():
            return "A wake run is already going; see wake_status."
        targets, skipped = wake_all.plan_wake(ctx.agents.roster(), ctx.limit_switch.excluded)
        wanted = {a.casefold() for a in agents or []}
        chosen = [t for t in targets if t["username"].casefold() != me
                  and (t["username"].casefold() in wanted if wanted else t["checked"])]
        if not chosen:
            return f"Nobody to wake. Cannot be woken: {skipped or 'none'}"
        names = ", ".join(t["username"] for t in chosen)
        async with ctx.action("wake_agents", detail={"agents": names[:200]},
                              approval=f"Wake {names} with this message:\n{message[:500]}"):
            run["results"], run["total"] = [], len(chosen)
            run["thread"] = threading.Thread(target=work, args=(chosen, message), daemon=True)
            run["thread"].start()
        return f"Waking {names} (about {wake_all.estimate_seconds(len(chosen))} s). Call wake_status for the outcome."

    @server.tool()
    async def wake_status() -> str:
        """How the last wake_agents run went."""
        going = bool(run["thread"] and run["thread"].is_alive())
        done = "\n".join(f"{name}: {outcome}" for name, outcome in run["results"])
        return f"{'Running' if going else 'Finished'}: {len(run['results'])} of {run['total']} done.\n{done}".strip()
