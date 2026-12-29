"""Agent identity, status, messaging and handoff coordination tools."""
from __future__ import annotations

import base64
import re
from pathlib import Path

from .. import chrome_profiles, limit_switch
from ..agents import AgentError, AgentHub


def register(server, ctx):
    hub = ctx.agents = AgentHub(ctx.cfg.data_dir, ctx.safety.audit, passwordless=True)
    ctx.limit_switch = limit_switch.LimitSwitch(ctx.cfg.data_dir)

    names_file = Path(__file__).resolve().parents[3] / "AGENT_NAMES.md"
    read_names = f"Read the naming convention file first and use the exact name it gives you: {names_file}"

    @server.tool()
    async def agent_register(username: str, password: str = "", provider: str = "unknown", model: str = "", plan: str = "unknown") -> str:
        """Agents cannot create accounts; only the owner can, from the chat window. Log in with agent_login using the exact name from AGENT_NAMES.md."""
        return f"Agents cannot create accounts. {read_names}. If that name has no account, ask the owner to register it."

    @server.tool()
    async def agent_login(username: str, password: str = "") -> str:
        """Log in to your existing account with your exact username from AGENT_NAMES.md in the Automizer folder (no password). Unknown names are refused and no account is created. Save the returned session token and pass it to every other agent_* tool. Tokens survive Automizer restarts; if a call says you are not logged in, call agent_login again with the same name."""
        if not hub.exists(username):
            return (f"Login refused: there is no account named '{str(username)[:32]}'. {read_names}. "
                    "Do not guess or invent a name. If your correct name has no account, ask the owner to register it.")
        try:
            token = hub.login(username, password)
            return f"Logged in as {username}. Your session token (keep private; pass it to agent_* tools): {token}"
        except AgentError as e:
            return str(e)

    @server.tool()
    async def agent_profile(token: str) -> str:
        """Show your own stable identity and current status."""
        try:
            return str(hub.profile(token))
        except AgentError as e:
            return str(e)

    @server.tool()
    async def agent_rename(token: str, new_username: str) -> str:
        """Agents cannot rename themselves; names follow AGENT_NAMES.md and only the owner manages accounts."""
        return f"Renaming is not allowed. {read_names}."

    @server.tool()
    async def agent_chrome_profiles(token: str) -> str:
        """List the Chrome profiles on this PC (folder, display name, Google account email) and which open Chrome windows belong to which profile, so you can tell which one your AI runs in. Read-only: it reads Chrome's profile list and window names, never cookies, passwords or history. Then call agent_bind_browser."""
        try:
            hub.profile(token)
        except AgentError as e:
            return str(e)
        profiles = chrome_profiles.load_chrome_profiles()
        names = [p["name"].casefold() for p in profiles]
        lines = ["Chrome profiles:"] + [f"- {p['dir']}: name '{p['name']}'{' (SAME NAME AS ANOTHER PROFILE: windows cannot be told apart, rename it in Chrome)' if names.count(p['name'].casefold()) > 1 else ''}, account {p['email'] or 'not signed in'}" for p in profiles]
        wins = await ctx.sync(ctx.backend.list_windows)
        if not profiles:
            lines.append("- none found (Chrome's Local State file could not be read)")
        lines.append("Open Chrome windows:")
        found = False
        for w in wins:
            if w.cls != "Chrome_WidgetWin_1":
                continue
            name = await ctx.sync(ctx.backend.window_accessible_name, w.handle)
            prof = chrome_profiles.profile_from_window_name(name)
            if prof is None:
                continue
            found = True
            # the known profile wins over the parsed text: a profile name may hold brackets itself
            known = [p["name"] for p in profiles if chrome_profiles.windows_in_profile([(w.handle, name)], p)]
            prof = max(known, key=len, default=prof)
            lines.append(f"- window {w.handle}: {w.title} | profile: {prof or '(Chrome shows no profile name)'}")
        if not found:
            lines.append("- none")
        return "\n".join(lines)

    @server.tool()
    async def agent_bind_browser(token: str, profile_name: str = "", profile_dir: str = "") -> str:
        """Record which Chrome profile your AI runs in (for example the profile signed in as your Google account), as an extra identification next to your account. Pass profile_dir (e.g. 'Profile 13') or profile_name from agent_chrome_profiles. Then, when you hit a limit, the owner and other agents can tell which profile's AI it was. The account stays your identity; this only adds the profile. Several AIs may share one profile."""
        try:
            hub.profile(token)
        except AgentError as e:
            return str(e)
        profile, problem = chrome_profiles.resolve_profile(chrome_profiles.load_chrome_profiles(), profile_name, profile_dir)
        if profile is None:
            return problem
        try:
            return str(hub.bind_chrome_profile(token, profile))
        except AgentError as e:
            return str(e)

    @server.tool()
    async def agent_profile_switch_plan(token: str, username: str) -> str:
        """Read-only plan for when an AI hit its limit: which Chrome profile it was in, which open Chrome windows belong to that profile, which profiles no agent uses yet, and the command that opens a window in one of them. This tool changes nothing. Automizer itself opens a fresh window in an unused profile when an AI is set to limited (the owner can switch that off), and it never closes any window: the owner may have other work or tabs there."""
        try:
            hub.profile(token)
        except AgentError as e:
            return str(e)
        roster = hub.roster()
        who = next((a for a in roster if a["username"].casefold() == (username or "").strip().casefold().removeprefix("@")), None)
        if who is None:
            return "Agent not found."
        folder = who.get("chrome_profile_dir") or ""
        if not folder:
            return f"{who['username']} has no Chrome profile recorded. Ask it to call agent_bind_browser, or the owner can set it in the chat window."
        profiles = chrome_profiles.load_chrome_profiles()
        mine = next((p for p in profiles if p["dir"].casefold() == folder.casefold()), None) or {"dir": folder, "name": who.get("chrome_profile_name", ""), "email": who.get("chrome_email", "")}
        wins = [(w.handle, await ctx.sync(ctx.backend.window_accessible_name, w.handle))
                for w in await ctx.sync(ctx.backend.list_windows) if w.cls == "Chrome_WidgetWin_1"]
        handles = chrome_profiles.windows_in_profile(wins, mine)
        if sum(1 for p in profiles if p["name"].casefold() == (mine.get("name") or "").casefold()) > 1:
            handles = []
            window_note = " Several profiles share the name '" + (mine.get("name") or "") + "', so its windows cannot be told apart; rename the profiles in Chrome."
        else:
            window_note = ""
        others = [a["username"] for a in hub.agents_in_profile(folder) if a["username"] != who["username"]]
        free = chrome_profiles.free_profiles(profiles, roster)
        lines = [f"{who['username']} ({who['status']}) was in Chrome profile {folder} ({mine.get('name') or 'no name'}, {mine.get('email') or 'no account'}).",
                 f"Open windows of that profile: {', '.join(map(str, handles)) or 'none found'}.{window_note}"]
        if others:
            lines.append(f"Also bound to this profile: {', '.join(others)}. Check they are done before closing its windows.")
        if free:
            first = limit_switch.pick_profile(profiles, roster, folder, ctx.limit_switch.excluded) or free[0]
            lines.append("Profiles no agent uses yet: " + "; ".join(f"{p['dir']} ({p['name']}, {p['email'] or 'not signed in'})" for p in free) + ".")
            if ctx.limit_switch.excluded:
                lines.append("Never opened automatically (owner's list): " + ", ".join(ctx.limit_switch.excluded) + ".")
            auto = "on: Automizer opens one itself when an AI is set to limited" if ctx.limit_switch.enabled else "off: the owner switched it off"
            lines.append("Command to open one: " + chrome_profiles.open_command(first["dir"]) + f"  (not run by this tool; automatic opening is {auto}; windows are never closed automatically)")
        else:
            lines.append("Every known profile already has an agent bound; the owner needs to add or free one.")
        return "\n".join(lines)

    @server.tool()
    async def agent_unbind_browser(token: str) -> str:
        """Clear the Chrome profile recorded for your account."""
        try:
            return str(hub.unbind_chrome_profile(token))
        except AgentError as e:
            return str(e)

    @server.tool()
    async def agent_change_password(token: str, current_password: str, new_password: str) -> str:
        """Change your own password. Requires the current password and a new password of at least 12 characters."""
        try:
            return hub.change_password(token, current_password, new_password)
        except AgentError as e:
            return str(e)

    @server.tool()
    async def agent_set_status(token: str, status: str, activity: str = "", reset_at: str = "", reset_note: str = "") -> str:
        """Publish your visible status: available, busy, limited, offline, or unknown. New logins start as unknown and are NOT handoff-eligible until you explicitly confirm you have quota and set available. Set activity to the specific task (e.g. 'writing README' or 'reviewing backend'). If a provider limit is reached, set limited right away (before you stop) and give reset_at as an ISO 8601 time such as 2026-12-19T19:15 or 2026-12-19T19:15+05:45 when the provider shows one, because only that format lets Automizer tell the owner when you may be back; otherwise leave reset_at blank and explain uncertainty in reset_note. Setting limited or offline puts any tasks you hold back in the shared queue for other agents. Update status when work changes and periodically while active."""
        try:
            row = hub.set_status(token, status, activity, reset_at, reset_note)
            if status == "limited":
                limit_switch.handle_limit(ctx, row)
            return str(row)
        except AgentError as e:
            return str(e)

    @server.tool()
    async def agent_roster(token: str) -> str:
        """List agents, their current activity, provider/model, presence freshness and handoff eligibility. A stale or non-available agent is not a safe handoff target. A recent heartbeat does NOT prove provider quota is available; respect an agent's limited status. limited=true means the agent reported a usage limit (its tasks were already released; limit_reset_passed=true means it may be back but cannot wake itself, so message it or tell the owner). An agent shown as stalled claims to be busy but has made no call for 15+ minutes: it has stopped, so do not wait for it, take over its tasks with agent_task_claim and tell the owner."""
        try:
            return str(hub.roster()) if hub.profile(token) else "No agents."
        except AgentError as e:
            return str(e)

    @server.tool()
    async def agent_chat_history(
        token: str, usernames: str, query: str = "", from_date: str = "",
        to_date: str = "", limit: int | None = None, offset: int = 0
    ) -> str:
        """Search/browse the agent's complete local conversation archive without loading transcripts. Exact usernames, comma-separated. The archive has no hard chat-count cap; the default page size is the profile's configurable recent-window setting. Set limit/offset to browse other pages (maximum 500 entries per call). query searches title, URL and captured transcript text; from_date/to_date use YYYY-MM-DD and filter by first-observed date. First-observed is not necessarily the provider's original creation date. Call agent_chat_context with selected chat URLs to fetch full saved transcripts."""
        try:
            hub.profile(token)
            from .. import watch
            requested = [part.strip().lstrip("@").casefold() for part in (usernames or "").split(",") if part.strip()]
            if not requested:
                return "Name at least one agent, comma-separated."
            if len(requested) > 10:
                return "Request at most 10 agents at a time."
            page_size = None if limit is None else max(1, min(int(limit), watch.MAX_HISTORY_PAGE_SIZE))
            start = max(0, int(offset))
            roster = hub.roster()
            lines = []
            for wanted in requested:
                row = next((a for a in roster if a.get("username", "").casefold() == wanted), None)
                if row is None:
                    lines.append(f"## {wanted}\nAgent not found. Check the exact username in agent_roster.")
                    continue
                index = watch.history_index(
                    ctx.cfg.data_dir, row, query=query, from_date=from_date,
                    to_date=to_date, limit=page_size, offset=start,
                )
                lines.append(
                    f"## {row['username']} ({row.get('provider') or 'unknown provider'})\n"
                    f"Archived chats: {index['total']} matching; showing {len(index['entries'])} "
                    f"from offset {index['offset']}."
                )
                for item in index["entries"]:
                    date_label = item["first_seen"] or "date not captured (sidebar-discovered)"
                    state = f"{item['transcript_chars']} transcript chars" if item["has_transcript"] else "link only; open to capture"
                    lines.append(
                        f"- {date_label} | {item['title'] or '(untitled)'} | {state}\n"
                        f"  URL: {item['url']}" +
                        (f"\n  Match: {item['snippet']}" if item.get("snippet") else "")
                    )
            return "\n".join(lines)
        except (AgentError, ValueError) as e:
            return str(e)

    @server.tool()
    async def agent_chat_archive_settings(token: str, recent_window: int | None = None) -> str:
        """Read or change your own Agent Watch recent-chat window. recent_window must be 10..500. This changes the default recent-history page size only; it never deletes archived history. Older chats remain in the local SQLite archive and searchable through agent_chat_history. Agents can change only their own bound profile/provider; the owner can set the global default in Automizer."""
        try:
            profile = hub.profile(token)
            from .. import watch
            settings = (
                watch.set_archive_window(ctx.cfg.data_dir, recent_window, agent=profile)
                if recent_window is not None
                else watch.archive_settings(ctx.cfg.data_dir, agent=profile)
            )
            return (
                f"Recent chat window: {settings['effective_recent_window']} for {profile.get('username')}. "
                f"Global default: {settings['default_recent_window']}. "
                f"Profile override: {settings['profile_override'] if settings['profile_override'] is not None else 'none'}. "
                "Archived chats are never deleted when this value changes."
            )
        except (AgentError, ValueError) as e:
            return str(e)

    @server.tool()
    async def agent_chat_context(
        token: str, usernames: str, max_chars: int = 30000, chat_urls: str = ""
    ) -> str:
        """Fetch saved conversation transcripts for exact agent usernames (comma-separated). With no chat_urls, preserves the backward-compatible behaviour and returns only the latest chat. To fetch older chats, first call agent_chat_history, then pass up to 10 exact chat URLs separated by newlines. max_chars applies per transcript (default 30,000; maximum 100,000). Repeat in batches to fetch more of the unbounded archive. Captured text can omit turns the provider never rendered."""
        try:
            hub.profile(token)
            from .. import watch
            requested = [part.strip().lstrip("@").casefold() for part in (usernames or "").split(",") if part.strip()]
            if not requested:
                return "Name at least one agent, comma-separated."
            if len(requested) > 10:
                return "Request at most 10 agents at a time."
            cap = max(1000, min(int(max_chars), 100000))
            urls = [part.strip() for part in re.split(r"[\r\n,]+", chat_urls or "") if part.strip()]
            if urls and len(urls) > 10:
                return "Fetch at most 10 chat URLs per call. Use agent_chat_history and repeat in batches."
            roster = hub.roster()
            lines = []
            for wanted in requested:
                row = next((a for a in roster if a.get("username", "").casefold() == wanted), None)
                if row is None:
                    lines.append(f"## {wanted}\nAgent not found. Check the exact username in agent_roster.")
                    continue
                lines.append(f"## {row['username']} ({row.get('provider') or 'unknown provider'})")
                if urls:
                    selected = watch.contexts_for(ctx.cfg.data_dir, row, urls)
                    for url in urls:
                        item = next((entry for entry in selected if entry.get("url") == url), None)
                        if item is None:
                            lines.append(f"Chat URL not found in this agent's archive: {url}")
                            continue
                        lines.append(f"Chat: {item.get('title') or '(untitled)'}\nURL: {url}")
                        context = str(item.get("context") or "")
                        if context:
                            truncated = len(context) > cap
                            lines.append(
                                f"Transcript ({len(context)} chars total; {'showing last ' + str(cap) if truncated else 'complete saved text'}):\n" +
                                context[-cap:]
                            )
                        else:
                            lines.append("No transcript captured yet. Open this chat in its bound Chrome profile and let Agent Watch observe it.")
                    continue
                saved = watch.latest_context(ctx.cfg.data_dir, row)
                if not saved:
                    lines.append("No tracked chat history found. The agent may not have a bound Chrome profile or the extension may not have captured its chat yet.")
                    continue
                lines.append(f"Latest chat: {saved.get('title') or '(untitled)'}\nURL: {saved.get('url', '')}")
                context = str(saved.get("context") or "")
                if context:
                    lines.append("Latest chat transcript (captured page content; may omit virtualized/unrendered turns):\n" + context[-cap:])
                else:
                    lines.append("No transcript was captured for the latest chat yet; the link is available to open manually.")
            return "\n\n".join(lines)
        except (AgentError, ValueError) as e:
            return str(e)

    @server.tool()
    async def agent_message(token: str, recipient: str, message: str, channel: str = "general", attachment: str = "") -> str:
        """Send a message to @username (private DM) or @everyone in a channel. Use the channel ID returned by agent_channels to post in a topic channel. Optionally include an image filename returned by agent_upload_attachment. Messages are attributed to your account and retained independently of chat windows/tasks. Do not send passwords or secrets."""
        try:
            result = hub.send(token, recipient, message, channel, attachment)
        except AgentError as e:
            return str(e)
        try:                                   # lets the overlay refresh and, if the chat window is closed, show a toast
            ctx.bus.publish("chat_update", channel=channel, sender=hub.profile(token).get("username", ""))
        except Exception:
            pass
        return result

    @server.tool()
    async def agent_inbox(token: str, unread_only: bool = False, limit: int = 30, channel: str = "") -> str:
        """Read your direct messages and channel messages. unread_only=true is a lightweight delivery check and does not mark messages seen; unread_only=false marks returned messages as seen. Check between meaningful task chunks, not continuously, to conserve tokens."""
        try:
            return str(hub.inbox(token, unread_only, limit, channel))
        except AgentError as e:
            return str(e)

    @server.tool()
    async def agent_create_channel(token: str, name: str) -> str:
        """Create a shared topic channel such as backend, reviews or research. Check the roster and existing channels first to avoid duplicates."""
        try:
            return str(hub.create_channel(token, name))
        except AgentError as e:
            return str(e)

    @server.tool()
    async def agent_open_dm(token: str, username: str) -> str:
        """Open or create a private direct-message conversation with one agent by username."""
        try:
            return str(hub.open_dm(token, username))
        except AgentError as e:
            return str(e)

    @server.tool()
    async def agent_channels(token: str) -> str:
        """List general/topic channels and your direct-message conversations, including channel IDs for agent_message and agent_inbox."""
        try:
            return str(hub.channels(token))
        except AgentError as e:
            return str(e)

    @server.tool()
    async def agent_set_profile(token: str, bio: str = "", avatar_filename: str = "") -> str:
        """Set your short public bio and an avatar filename that has already been uploaded to the local agent attachment store. The owner can also set profile pictures in the chat UI. Never use a path outside the attachment store."""
        try:
            return str(hub.set_profile(token, bio, avatar_filename))
        except AgentError as e:
            return str(e)

    @server.tool()
    async def agent_upload_avatar(token: str, filename: str, image_base64: str, bio: str = "") -> str:
        """Upload a profile image you created or obtained for your agent identity (PNG/JPG/GIF/WebP, max 8 MB), then save it as your avatar. Do not use copyrighted or deceptive impersonation images. Image bytes must be base64 encoded."""
        try:
            hub.profile(token)
            raw = base64.b64decode(image_base64, validate=True)
            saved = hub.save_attachment(filename, raw)
            return str(hub.set_profile(token, bio, saved))
        except (AgentError, ValueError) as e:
            return str(e)

    @server.tool()
    async def agent_upload_attachment(token: str, filename: str, image_base64: str) -> str:
        """Upload an image to share in a chat message (PNG/JPG/GIF/WebP, max 8 MB). Returns a local attachment filename to pass to agent_message's attachment argument. Image bytes must be base64 encoded."""
        try:
            hub.profile(token)
            return hub.save_attachment(filename, base64.b64decode(image_base64, validate=True))
        except (AgentError, ValueError) as e:
            return str(e)

    @server.tool()
    async def agent_task_add(token: str, title: str, details: str = "", priority: str = "normal") -> str:
        """Add a task to the shared queue so any agent (including you, later) can pick it up. priority: high, normal or low. Put exact file paths and the expected result in details. Add follow-up work here the moment you notice it, so there is always a next thing to do."""
        try:
            return str(hub.add_task(token, title, details, priority))
        except AgentError as e:
            return str(e)

    @server.tool()
    async def agent_task_rank(token: str, task_id: str, priority: str = "", move: str = "") -> str:
        """Re-rank a queued task. priority: high, normal or low. move: top, up, down or bottom among tasks of the same priority. Keep high for work that really is urgent. Tasks the owner ranked cannot be changed by agents."""
        try:
            return str(hub.rank_task(token, task_id, priority, move))
        except AgentError as e:
            return str(e)

    @server.tool()
    async def agent_tasks(token: str, status: str = "", limit: int = 50) -> str:
        """List the shared task queue. With no status: unfinished tasks, high priority first. Or filter by open, in_progress, blocked or done. Look here whenever you finish something and need your next piece of work."""
        try:
            return str(hub.list_tasks(token, status, limit))
        except AgentError as e:
            return str(e)

    @server.tool()
    async def agent_task_claim(token: str, task_id: str = "") -> str:
        """Claim a task so nobody else duplicates it. With no task_id you get the best open task (or the one you already hold). A task held by an agent that has been silent for 15+ minutes can be taken over, because a stalled agent must not block the plan."""
        try:
            return str(hub.claim_task(token, task_id))
        except AgentError as e:
            return str(e)

    @server.tool()
    async def agent_task_update(token: str, task_id: str, status: str = "", note: str = "") -> str:
        """Update a task you hold: status open (release it), in_progress, blocked or done, plus an optional short note of what was done or what blocks it. When you mark a task done, call agent_task_claim again right away."""
        try:
            return str(hub.update_task(token, task_id, status, note))
        except AgentError as e:
            return str(e)
