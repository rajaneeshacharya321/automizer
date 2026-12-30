"""Slash commands the owner types in the Automizer chat: /wake, /send, /auto, /popups, /nudge, /stop, /status, /chats,
/help.

Only the chat window's and the phone app's send path comes here (server.py `chat_send`). An agent's agent_message
never does, so no AI can run these. A command and its answer are stored for the owner only: no agent receives them.
"""
from __future__ import annotations

import re
from datetime import datetime

from . import automation, chats, wake_all, watch
from .continue_campaigns import CampaignStore

DEFAULT_MESSAGE = "{agent}, log in to Automizer as {agent}, check your inbox and tasks, and carry on with your work."
SWITCHES = {"/auto": ("continue", "Auto-Continue"), "/popups": ("popups", "Popup closing"), "/nudge": ("nudge", "Nudge")}
HELP = """/wake @name [message]  reuse that agent's newest saved idle chat, or open a new one if needed. @everyone wakes all eligible agents.
/send @name message  the same with your own message. {agent} becomes each agent's name.
/auto on|off  press Continue when a reply is cut off.
/popups on|off  close harmless popups.
/nudge on|off  type "continue" into an agent chat that has stopped.
/campaign status  show per-agent continuation campaign progress.
/campaign @name [@name|@everyone] <max> [paused] [delay:<seconds>] prompt1 ||| prompt2 ||| repeat:prompt  start or save paused; quiet period is 6–3600 s; repeat is optional.
/campaign pause|resume|stop @name|@everyone  control selected campaigns.
/campaign review-sent|review-not-sent|review-resolved @name  resolve a needs_review campaign after checking its chat.
/campaign stop  stop all campaigns. Use a separate command for each agent's custom sequence.
/stop  end the wake run. /stop all also turns auto-Continue, popups, nudge and campaigns off.
/status  what is running and what is switched on.
/limit <agent> <time>  mark a limit hit on your phone (11:45 PM, or 3h 20m). /free <agent> clears it.
/chats  which agent chats are working, cut off or idle.
/check [keep]  check status of agents: opens closed chats, reads them, closes them again (keep leaves them open)."""


def is_command(text: str) -> bool:
    """One slash word at the start, such as /wake. A path like /usr/bin is ordinary text."""
    return bool(re.match(r"/[A-Za-z]+(\s|$)", str(text).strip()))


def split_targets(rest: str):
    """'@a @b do this' -> (['a', 'b'], 'do this')"""
    names = []
    while match := re.match(r"@([A-Za-z0-9_.\-]+)[,:]?(\s+|$)", rest):
        names.append(match.group(1))
        rest = rest[match.end():]
    return names, rest.strip()


def status(ctx) -> str:
    runner, modes = ctx.wake_runner, automation.load_modes()
    lines = [runner.report() if runner.total else "No wake run since Automizer started."]
    switches = [f"{label} {'on' if modes[key] else 'off'}" for key, label in SWITCHES.values()]
    extras = [name for key, name in (("resend", "resend"), ("extra_enter", "extra Enter")) if modes[key]]
    lines.append(", ".join(switches) + (f". Fallbacks on: {', '.join(extras)}" if extras else "") + ".")
    if ctx.safety.panicked:
        lines.append("Stopped by the panic hotkey: nothing is clicked or typed until you reset it.")
    elif ctx.safety.paused:
        lines.append("Paused: the watcher waits.")
    return "\n".join(lines)


def switch(word: str, rest: str) -> str:
    key, label = SWITCHES[word]
    choice = rest.strip().lower()
    if choice in ("on", "off"):
        automation.save_modes({key: choice == "on"})
        return f"{label} is {choice}."
    if not choice:
        return f"{label} is {'on' if automation.load_modes()[key] else 'off'}. Use {word} on or {word} off."
    return f"Use {word} on or {word} off."


def stop(ctx, rest: str) -> str:
    said = ["Stopping the wake run: agents not reached yet are skipped." if ctx.wake_runner.stop()
            else "No wake run is going."]
    if rest.strip().lower() == "all":
        automation.save_modes({key: False for key, _ in SWITCHES.values()})
        CampaignStore().stop()
        said.append("Auto-Continue, popup closing, nudge and continuation campaigns are off.")
    return " ".join(said)


def wake(word: str, rest: str, ctx, dm_agent: str = "", on_done=None) -> str:
    if ctx.safety.panicked:
        return "Automizer is stopped by the panic hotkey. Reset it first."
    if ctx.wake_runner.busy():
        return "A wake run is already going. /status shows it, /stop ends it."
    names, message = split_targets(rest)
    if word == "/send" and not message:
        return "Use /send @name your message, or /send @everyone your message."
    roster = ctx.agents.roster()
    targets, skipped = wake_all.plan_wake(roster, ctx.limit_switch.excluded,
                                          watch.replying(getattr(ctx, "cfg", None), roster))
    ready = [t for t in targets if t["checked"]]
    if not names and dm_agent:
        names = [dm_agent]
    if not names:                                 # never start a run for people the owner has not seen named
        if not ready:
            return "No agent can be woken: give them a Chrome profile first."
        return (f"Nothing was sent. Say who: {word} @name, or {word} @everyone for "
                f"{', '.join(t['username'] for t in ready)}.")
    wanted = {n.casefold() for n in names}
    chosen = [t for t in targets if (t["checked"] and "everyone" in wanted) or t["username"].casefold() in wanted]
    reasons = {name.casefold(): why for name, why in skipped}
    known = {t["username"].casefold() for t in targets}
    lines = [f"Not woken: {n} ({reasons.get(n.casefold(), 'no such agent')})." for n in names
             if n.casefold() != "everyone" and n.casefold() not in known]
    if not chosen:
        return "\n".join(["Nobody to wake."] + lines)
    lines += [f"Note: {t['username']} {t['note']}." for t in chosen if t["note"]]
    data_dir = getattr(getattr(ctx, "cfg", None), "data_dir", None)
    saved_chat_by_agent, context_by_agent = wake_all.history_for_targets(data_dir, chosen, roster)
    mode_by_agent = wake_all.load_mode_preferences(data_dir)
    if not ctx.wake_runner.start(chosen, message or DEFAULT_MESSAGE, stopped=lambda: ctx.safety.panicked,
                                 on_done=on_done, mode_by_agent=mode_by_agent,
                                 saved_chat_by_agent=saved_chat_by_agent, context_by_agent=context_by_agent):
        return "A wake run is already going. /status shows it, /stop ends it."
    lines.insert(0, f"Waking {', '.join(t['username'] for t in chosen)} (about "
                    f"{wake_all.estimate_seconds(len(chosen))} s). The PC's keyboard and mouse are busy meanwhile.")
    return "\n".join(lines)


def campaign(ctx, rest: str) -> str:
    """Configure and control bounded per-agent prompt sequences from the PC owner chat."""
    store = CampaignStore()
    command = rest.strip()
    action_word, _, action_rest = command.partition(" ")
    if action_word.casefold() in ("review-sent", "review-not-sent", "review-resolved"):
        action, rest = action_word, action_rest
        names, extra = split_targets(rest)
        if not names or extra or "everyone" in {n.casefold() for n in names}:
            return f"Use /campaign {action} @name after checking the corresponding chat."
        outcome = {"review-sent": "sent", "review-not-sent": "not_sent", "review-resolved": "resolved"}[action.casefold()]
        lines = []
        for name in names:
            try:
                store.resolve_review(name, outcome)
                lines.append(f"{name}: review recorded ({outcome}).")
            except ValueError as exc:
                lines.append(f"{name}: {exc}")
        return " ".join(lines)
    if command.casefold() == "status":
        data = store.snapshot()
        targets = data.get("targets", {})
        if not targets:
            return "No continuation campaigns are configured."
        lines = [f"Continuation campaigns {'on' if data.get('enabled') else 'off'}:"]
        for name, target in targets.items():
            lines.append(f"{name}: {target.get('status', 'unknown')} — {target.get('sent', 0)}/{target.get('max_sends', 0)} sent")
            if target.get("last_error"):
                lines.append(f"  {target['last_error']}")
            if target.get("uncertain_prompt"):
                lines.append(f"  Verify whether this prompt was sent: {target['uncertain_prompt'][:200]}")
        return "\n".join(lines)
    if command.casefold().startswith("stop"):
        names, extra = split_targets(command[4:].strip())
        if extra:
            return "Use /campaign stop [@name ...]."
        if any(name.casefold() in ("everyone", "all") for name in names):
            names = list(store.snapshot().get("targets", {}))
        store.stop(names or None)
        return "Stopped " + (", ".join(names) if names else "all continuation campaigns") + "."
    if command.casefold().startswith("pause"):
        names, extra = split_targets(command[5:].strip())
        if not names or extra:
            return "Use /campaign pause @name [@name ...]."
        if any(name.casefold() in ("everyone", "all") for name in names):
            names = list(store.snapshot().get("targets", {}))
        for name in names:
            store.pause(name, "paused")
        return "Paused " + ", ".join(names) + "."
    if command.casefold().startswith("resume"):
        names, extra = split_targets(command[6:].strip())
        if not names or extra:
            return "Use /campaign resume @name [@name ...]."
        if any(name.casefold() in ("everyone", "all") for name in names):
            names = list(store.snapshot().get("targets", {}))
        limited_names = {str(row.get("username") or "") for row in ctx.agents.roster() if row.get("limited")}
        eligible = [name for name in names if name not in limited_names]
        data = store.start(eligible)
        resumed = [name for name in eligible if data.get("targets", {}).get(name, {}).get("status") == "active"]
        blocked = [name for name in names if name not in resumed]
        lines = ["Resumed: " + ", ".join(resumed) + "." if resumed else "No selected campaign could be resumed."]
        if blocked:
            lines.append("Still paused or blocked: " + ", ".join(blocked) + ". Check /campaign status.")
        return " ".join(lines)
    if ctx.safety.panicked:
        return "Automizer is stopped by the panic hotkey. Reset it before starting a campaign."
    names, spec = split_targets(command)
    if not names:
        return ("Use /campaign @name <max> prompt1 ||| prompt2 ||| repeat:prompt, "
                "/campaign @everyone <max> prompt, /campaign status, or /campaign stop.")
    maximum_text, separator, prompt_text = spec.partition(" ")
    try:
        maximum = int(maximum_text)
    except ValueError:
        return "Put a maximum send count (1–1000) after the agent names."
    if not separator or not 1 <= maximum <= 1000:
        return "Use a maximum send count from 1 to 1000, followed by the prompt sequence."
    delay = 6
    saved_paused = False
    first_word, has_more, remainder = prompt_text.strip().partition(" ")
    if first_word.casefold() in ("paused", "save-paused"):
        saved_paused = True
        if not has_more:
            return "Add a prompt after the paused setting."
        prompt_text = remainder
        first_word, has_more, remainder = prompt_text.strip().partition(" ")
    if first_word.casefold().startswith(("delay:", "quiet:")):
        try:
            delay = int(first_word.split(":", 1)[1])
        except ValueError:
            return "Quiet period must be a whole number from 6 to 3600 seconds."
        if not 6 <= delay <= 3600:
            return "Quiet period must be between 6 and 3600 seconds."
        if not has_more:
            return "Add a prompt after the quiet-period setting."
        prompt_text = remainder
    parts = [part.strip() for part in prompt_text.split("|||") if part.strip()]
    repeat = ""
    if parts and parts[-1].casefold().startswith("repeat:"):
        repeat = parts.pop()[7:].strip()
    if not parts and not repeat:
        return "Add a prompt after the maximum send count."
    roster = ctx.agents.roster()
    by_name = {str(row.get("username") or "").casefold(): row for row in roster}
    if any(name.casefold() == "everyone" for name in names):
        chosen = [row for row in roster if row.get("chrome_profile_name") and not row.get("limited")]
    else:
        chosen = [by_name[name.casefold()] for name in names if name.casefold() in by_name]
    skipped = [name for name in names if name.casefold() != "everyone"
               and (name.casefold() not in by_name or by_name[name.casefold()].get("limited")
                    or not by_name[name.casefold()].get("chrome_profile_name"))]
    targets = {
        row["username"]: {
            "enabled": True, "prompts": parts, "repeat_prompt": repeat,
            "max_sends": maximum, "delay_seconds": delay,
        }
        for row in chosen
    }
    if not targets:
        return "No selected agent has an available, bound Chrome profile." + (
            f" Skipped: {', '.join(skipped)}." if skipped else "")
    store.configure(targets, enabled=not saved_paused)
    names_text = ", ".join(targets)
    opening = "Saved a paused" if saved_paused else "Started a"
    message = (f"{opening} continuation campaign for {names_text}: up to {maximum} sends each, "
               f"{len(parts)} ordered prompt(s)" + (", then a repeating prompt." if repeat else "."))
    if skipped:
        message += f" Skipped: {', '.join(skipped)}."
    return message + " Use /campaign status or /campaign stop."


def mark(ctx, word: str, rest: str) -> str:
    """A limit hit on the phone is invisible to Agent Watch: the owner records it, or clears it."""
    name, _, when = rest.strip().partition(" ")
    name, when = name.lstrip("@"), when.strip()
    agent = next((a["username"] for a in ctx.agents.roster() if a["username"].casefold() == name.casefold()), "")
    if not agent:
        return "No such agent. Use: /limit <agent> <time>, or /free <agent>."
    if word == "/free":
        ctx.agents.owner_set_status(agent, "available")
        return f"{agent} is marked available."
    lead = "resets in" if re.match(r"\d+\s*[hm]", when, re.I) else "resets at"
    reset = watch.reset_time(f"{lead} {when}", datetime.now()) if when else ""
    if not reset:
        return "I could not read that time. Try: /limit <agent> 11:45 PM, or /limit <agent> 3h 20m."
    ctx.agents.owner_set_status(agent, "limited", reset, "Marked by the owner")
    return f"{agent} is marked limited until {reset}."



def answer(text: str, ctx, dm_agent: str = "", on_done=None) -> str:
    """Run one command and return what to tell the owner."""
    parts = text.strip().split(maxsplit=1)
    word, rest = parts[0].lower(), parts[1] if len(parts) > 1 else ""
    if word == "/help":
        return HELP
    if word == "/status":
        return status(ctx)
    if word in ("/limit", "/free"):
        return mark(ctx, word, rest)
    if word == "/chats":
        roster = ctx.agents.roster()
        return watch.with_live(chats.look(roster), getattr(ctx, "cfg", None), roster)
    if word == "/check":
        if ctx.safety.panicked:
            return "Automizer is stopped by the panic hotkey. Reset it first."
        if ctx.wake_runner.busy():
            return "A wake run is going. Try /check after it."
        def checked(result: str) -> None:
            # The per-agent result now lives in the roster, not as a wall of text in the channel.
            if on_done:
                if result.startswith("The check stopped:"):
                    on_done(result)
                else:
                    on_done("Status scan finished. See the Agents list for Working, Free and Limit reached, including reset times.")
        return watch.start_check(ctx.cfg, ctx.agents.roster(), ctx.limit_switch.excluded, rest.strip().lower() == "keep",
                                 lambda: ctx.safety.panicked, checked)
    if word == "/stop":
        return stop(ctx, rest)
    if word == "/campaign":
        return campaign(ctx, rest)
    if word in SWITCHES:
        return switch(word, rest)
    if word in ("/wake", "/send"):
        return wake(word, rest, ctx, dm_agent, on_done)
    return f"Unknown command {word}. It was not sent to any agent. /help lists the commands."


def handle(ctx, channel: str, text: str) -> dict:
    """Store the owner's command, run it and post the answer in the same channel. Returns the stored command."""
    hub = ctx.agents
    sent = hub.owner_note(channel, text.strip())

    def say(body: str) -> None:
        hub.owner_note(channel, body, reply=True)
        ctx.bus.publish("chat_update", channel=channel)

    try:
        say(answer(text, ctx, hub.owner_dm_agent(channel), on_done=say))
    except Exception as exc:
        say(f"That command failed: {type(exc).__name__}: {exc}"[:300])
    return sent
