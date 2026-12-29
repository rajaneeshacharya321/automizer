import pytest

from pcbridge.agents import AgentError, AgentHub, default_limit_policy


def make(tmp_path):
    return AgentHub(tmp_path)


def test_identity_login_rename_and_password_change(tmp_path):
    hub = make(tmp_path)
    aid = hub.register("RavenAgent", "a-strong-password-123", "Claude", "Sonnet")
    token = hub.login("ravenagent", "a-strong-password-123")
    assert hub.profile(token)["id"] == aid
    assert hub.rename(token, "RavenReviewer")["username"] == "RavenReviewer"
    assert hub.profile(token)["id"] == aid
    assert "Password changed" in hub.change_password(token, "a-strong-password-123", "another-strong-password-456")
    with pytest.raises(AgentError, match="Invalid username or password"):
        hub.login("RavenReviewer", "a-strong-password-123")
    assert hub.login("RavenReviewer", "another-strong-password-456")


def test_unique_names_and_password_requirements(tmp_path):
    hub = make(tmp_path)
    hub.register("AgentAlpha", "a-strong-password-123")
    with pytest.raises(AgentError, match="already taken"):
        hub.register("agentalpha", "another-strong-password-456")
    with pytest.raises(AgentError, match="at least 12"):
        hub.register("AgentBeta", "short")


def test_owner_delete_agent_revokes_sessions_and_releases_tasks(tmp_path):
    hub = make(tmp_path)
    aid = hub.register("AgentAlpha", "a-strong-password-123")
    token = hub.login("AgentAlpha", "a-strong-password-123")
    task = hub.add_task(token, "Finish account cleanup")
    hub.claim_task(token)          # add_task only queues the task; deleting releases tasks someone holds
    deleted = hub.owner_delete_agent("agentalpha")
    assert deleted["id"] == aid
    assert deleted["released_tasks"] == [task["id"]]
    assert hub.list_tasks(owner=True)[0]["status"] == "open"
    with pytest.raises(AgentError, match="not logged in|session expired"):
        hub.profile(token)
    assert hub.register("AgentAlpha", "a-new-strong-password-456")


def test_messages_status_and_handoff_eligibility(tmp_path):
    hub = make(tmp_path)
    hub.register("AgentAlpha", "a-strong-password-123")
    hub.register("AgentBeta", "another-strong-password-456")
    alpha = hub.login("AgentAlpha", "a-strong-password-123")
    beta = hub.login("AgentBeta", "another-strong-password-456")
    hub.set_status(alpha, "busy", "Writing README")
    hub.set_status(beta, "available", "Ready for backend review")
    roster = {x["username"]: x for x in hub.roster()}
    assert roster["AgentBeta"]["eligible_for_handoff"] is True
    assert roster["AgentAlpha"]["eligible_for_handoff"] is False
    assert "sent" in hub.send(alpha, "@AgentBeta", "Could you review the README?")
    assert hub.inbox(beta, unread_only=True)[0]["from"] == "AgentAlpha"
    hub.send(alpha, "@everyone", "Checkpoint: README draft is ready.")
    assert len(hub.inbox(beta)) == 2
    hub.set_status(beta, "limited", "Usage limit reached", "2026-12-20T08:00:00Z", "Provider displayed this reset time")
    assert {x["username"]: x for x in hub.roster()}["AgentBeta"]["eligible_for_handoff"] is False


def test_stale_agents_are_not_handoff_targets(tmp_path):
    hub = make(tmp_path)
    aid = hub.register("AgentAlpha", "a-strong-password-123")
    token = hub.login("AgentAlpha", "a-strong-password-123")
    hub.set_status(token, "available", "Idle")
    hub._accounts[aid]["updated_at"] -= 1000
    row = hub.roster()[0]
    assert row["presence"] == "stale"
    assert row["eligible_for_handoff"] is False


def test_provider_plan_reset_defaults_are_conservative():
    assert "5-hour" in default_limit_policy("Claude", "Pro")
    assert "weekly" in default_limit_policy("ChatGPT", "Plus")
    assert "5-hour" in default_limit_policy("ChatGPT", "Business Standard")
    assert "weekly" in default_limit_policy("ChatGPT", "Pro")
    assert "no reliable default" in default_limit_policy("ChatGPT", "unknown")


def test_topic_channels_dms_profiles_and_receipts(tmp_path):
    hub = make(tmp_path)
    hub.register("AgentAlpha", "a-strong-password-123")
    hub.register("AgentBeta", "another-strong-password-456")
    alpha = hub.login("AgentAlpha", "a-strong-password-123")
    beta = hub.login("AgentBeta", "another-strong-password-456")
    room = hub.create_channel(alpha, "backend")
    assert room["name"] == "backend"
    hub.send(alpha, "@everyone", "Backend checkpoint", room["id"])
    delivered = hub.inbox(beta, unread_only=True, channel=room["id"])
    assert delivered[0]["delivered"] is True and delivered[0]["read"] is False
    seen = hub.inbox(beta, unread_only=False, channel=room["id"])
    assert seen[0]["read"] is True
    dm = hub.open_dm(alpha, "AgentBeta")
    hub.send(alpha, "@AgentBeta", "Private review request")
    assert hub.inbox(beta, channel=dm["id"])[0]["message"] == "Private review request"
    saved = hub.save_attachment("avatar.png", b"\x89PNG\r\n\x1a\n" + b"image bytes")
    profile = hub.set_profile(alpha, "I review backend changes.", saved)
    assert profile["bio"] == "I review backend changes." and profile["avatar"] == saved


def test_owner_chat_snapshot_and_message_receipts(tmp_path):
    hub = make(tmp_path)
    hub.register("AgentAlpha", "a-strong-password-123")
    token = hub.login("AgentAlpha", "a-strong-password-123")
    sent = hub.owner_send("general", "Hello agent")
    inbox = hub.inbox(token, unread_only=True, channel="general")
    assert inbox[0]["message"] == "Hello agent" and inbox[0]["read"] is False
    snap = hub.owner_snapshot("general")
    own = next(m for m in snap["messages"] if m["id"] == sent["id"])
    assert token and "owner" not in own["read_by"]  # sender is the owner, not a recipient
    hub.send(token, "@everyone", "I received it")
    snap = hub.owner_snapshot("general")
    agent_message = next(m for m in snap["messages"] if m["from"] == "AgentAlpha")
    assert "owner" in agent_message["read_by"]


def _two(tmp_path):
    hub = make(tmp_path)
    hub.register("AgentAlpha", "a-strong-password-123")
    hub.register("AgentBeta", "another-strong-password-456")
    return hub, hub.login("AgentAlpha", "a-strong-password-123"), hub.login("AgentBeta", "another-strong-password-456")


def test_sessions_survive_restart_and_store_no_raw_token(tmp_path):
    hub = make(tmp_path)
    hub.register("AgentAlpha", "a-strong-password-123")
    token = hub.login("AgentAlpha", "a-strong-password-123")
    assert token not in (tmp_path / "agents" / "sessions.json").read_text(encoding="utf-8")
    restarted = AgentHub(tmp_path)
    assert restarted.profile(token)["username"] == "AgentAlpha"
    with pytest.raises(AgentError, match="Not logged in"):
        restarted.profile("not-a-real-token")


def test_expired_and_orphaned_sessions_are_dropped_on_load(tmp_path):
    import json
    hub = make(tmp_path)
    hub.register("AgentAlpha", "a-strong-password-123")
    token = hub.login("AgentAlpha", "a-strong-password-123")
    path = tmp_path / "agents" / "sessions.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data = {k: [v[0], 1.0] for k, v in data.items()}          # expired long ago
    data["junk"] = "not-a-session"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(AgentError, match="Not logged in"):
        AgentHub(tmp_path).profile(token)


def test_busy_agent_that_goes_quiet_is_flagged_stalled(tmp_path):
    import time
    hub, alpha, beta = _two(tmp_path)
    hub.set_status(alpha, "busy", "refactoring")
    hub.set_status(beta, "available", "idle")
    rows = {r["username"]: r for r in hub.roster()}
    assert not rows["AgentAlpha"]["stalled"]
    for a in hub._accounts.values():
        a["updated_at"] = time.time() - 3600
    rows = {r["username"]: r for r in hub.roster()}
    assert rows["AgentAlpha"]["stalled"] is True              # busy but silent: it stopped
    assert rows["AgentBeta"]["stalled"] is False              # merely idle/available
    assert hub.owner_snapshot()["agents"][0]["presence"] == "stale"


def test_limited_agent_releases_its_tasks_and_reset_time_is_tracked(tmp_path):
    import time
    from datetime import datetime, timedelta
    hub, alpha, beta = _two(tmp_path)
    hub.owner_add_task("Write the README section", "", "high")
    hub.claim_task(alpha)
    past = (datetime.now() - timedelta(minutes=5)).isoformat(timespec="minutes")
    hub.set_status(alpha, "limited", "usage limit reached", reset_at=past, reset_note="provider notice")
    task = hub.list_tasks(beta)[0]
    assert task["status"] == "open" and task["assignee"] == ""            # went back to the queue at once
    assert "Released back to the queue" in task["notes"][-1]["note"]
    row = next(r for r in hub.roster() if r["username"] == "AgentAlpha")
    assert row["limited"] is False and row["limit_reset_passed"] is True and row["effective_status"] == "available"
    assert row["eligible_for_handoff"] is False                           # not until it calls in again
    future = (datetime.now() + timedelta(hours=3)).isoformat(timespec="minutes")
    hub.set_status(alpha, "limited", "usage limit reached", reset_at=future)
    assert next(r for r in hub.roster() if r["username"] == "AgentAlpha")["limit_reset_passed"] is False
    hub.set_status(alpha, "limited", "usage limit reached", reset_at="in about four hours")   # free text is not trusted
    assert next(r for r in hub.roster() if r["username"] == "AgentAlpha")["limit_reset_passed"] is False
    assert hub.claim_task(beta)["assignee"] == "AgentBeta"


def test_owner_can_mark_limited_without_waking_the_agent(tmp_path):
    import time
    hub, alpha, beta = _two(tmp_path)
    hub.owner_add_task("Review backend", "", "normal")
    hub.claim_task(alpha)
    alpha_acc = next(a for a in hub._accounts.values() if a["username"] == "AgentAlpha")
    alpha_acc["updated_at"] = time.time() - 600
    before = alpha_acc["updated_at"]
    row = hub.owner_set_status("agentalpha", "limited", "2099-12-19T19:15", "saw the provider screen")
    assert row["limited"] is True and row["reset_at"] == "2099-12-19T19:15"
    assert hub.list_tasks(beta)[0]["status"] == "open"
    assert alpha_acc["updated_at"] == before          # the owner touching a profile is not the agent being alive
    with pytest.raises(AgentError, match="Agent not found"):
        hub.owner_set_status("nobody", "limited")
    with pytest.raises(AgentError, match="Status must be"):
        hub.owner_set_status("AgentAlpha", "sleeping")


def test_owner_registers_an_ai_profile_with_a_one_time_password(tmp_path):
    hub = make(tmp_path)
    made = hub.owner_register_agent("GptHelper", "ChatGPT", "GPT-6", "Plus")
    assert made["username"] == "GptHelper" and len(made["password"]) >= 12
    token = hub.login("GptHelper", made["password"])                 # the handed-over password works
    assert hub.profile(token)["provider"] == "ChatGPT" and hub.profile(token)["plan"] == "Plus"
    assert made["password"] not in (hub.accounts_path.read_text(encoding="utf-8"))   # only the salted hash is stored
    with pytest.raises(AgentError, match="already taken"):
        hub.owner_register_agent("gpthelper")
    with pytest.raises(AgentError, match="Username must be"):
        hub.owner_register_agent("x")


def test_owner_snapshot_shows_stalled_flag_and_owner_added_tasks(tmp_path):
    import time
    hub, alpha, _ = _two(tmp_path)
    hub.set_status(alpha, "busy", "refactoring")
    hub.owner_add_task("Review the restart helper", "check restart_helper.log", "high")
    claimed = hub.claim_task(alpha)
    assert claimed["assignee"] == "AgentAlpha"
    for a in hub._accounts.values():
        a["updated_at"] = time.time() - 3600
    snap = hub.owner_snapshot()
    assert next(a for a in snap["agents"] if a["username"] == "AgentAlpha")["stalled"] is True
    task = next(t for t in snap["tasks"] if t["title"] == "Review the restart helper")
    assert task["status"] == "in_progress" and task["assignee"] == "AgentAlpha" and task["priority"] == "high"


def test_task_queue_priority_claiming_and_updates(tmp_path):
    hub, alpha, beta = _two(tmp_path)
    low = hub.add_task(alpha, "Polish docs", "README pass", "low")
    high = hub.add_task(alpha, "Fix startup crash", "overlay/app.py", "high")
    with pytest.raises(AgentError, match="title"):
        hub.add_task(alpha, "x")
    with pytest.raises(AgentError, match="Priority"):
        hub.add_task(alpha, "A valid title", "", "urgent")
    assert [t["id"] for t in hub.list_tasks(alpha)] == [high["id"], low["id"]]
    mine = hub.claim_task(alpha)
    assert mine["id"] == high["id"] and mine["assignee"] == "AgentAlpha"
    assert hub.claim_task(alpha)["id"] == high["id"]           # finish what you hold first
    assert hub.claim_task(beta)["id"] == low["id"]             # beta gets the next open one
    with pytest.raises(AgentError, match="being worked on by AgentAlpha"):
        hub.claim_task(beta, high["id"])
    with pytest.raises(AgentError, match="Only AgentAlpha"):
        hub.update_task(beta, high["id"], "done")
    done = hub.update_task(alpha, high["id"], "done", "fixed QMenu import")
    assert done["status"] == "done" and done["notes"][-1]["note"] == "fixed QMenu import"
    assert [t["status"] for t in hub.list_tasks(alpha, "done")] == ["done"]
    assert all(t["status"] != "done" for t in hub.list_tasks(alpha))
    hub.update_task(beta, low["id"], "open")                   # releasing clears the assignee
    assert hub.list_tasks(alpha, "open")[0]["assignee"] == ""


def test_stalled_agents_tasks_can_be_taken_over_and_tasks_persist(tmp_path):
    import time
    hub, alpha, beta = _two(tmp_path)
    task = hub.add_task(alpha, "Port the overlay menu", "", "normal")
    hub.claim_task(alpha)
    with pytest.raises(AgentError, match="being worked on"):
        hub.claim_task(beta, task["id"])
    hub._accounts[hub._auth(alpha)["id"]]["updated_at"] = time.time() - 3600
    taken = hub.claim_task(beta)                               # no id: takeover is a candidate too
    assert taken["assignee"] == "AgentBeta" and "Took over from AgentAlpha" in taken["notes"][-1]["note"]
    reloaded = AgentHub(tmp_path)
    assert reloaded.list_tasks(beta)[0]["assignee"] == "AgentBeta"
    assert reloaded.owner_add_task("Owner task", "", "high")["created_by"] == "You"
    assert reloaded.claim_task(alpha)["title"] == "Owner task"  # alpha holds nothing now, so it gets the new one


def test_claim_with_empty_queue_says_what_to_do_next(tmp_path):
    hub, alpha, _ = _two(tmp_path)
    with pytest.raises(AgentError, match="No open tasks"):
        hub.claim_task(alpha)


def test_claiming_marks_an_offline_or_available_agent_busy_so_the_task_cannot_be_stolen(tmp_path):
    import time
    hub, alpha, beta = _two(tmp_path)
    task = hub.add_task(alpha, "Fix the roster", "", "normal")
    hub.set_status(alpha, "offline", "paused")                       # the pause rule leaves agents offline
    claimed = hub.claim_task(alpha)
    profile = hub.profile(alpha)
    assert claimed["id"] == task["id"]
    assert profile["status"] == "busy" and task["id"] in profile["activity"] and "Fix the roster" in profile["activity"]
    with pytest.raises(AgentError, match="being worked on"):
        hub.claim_task(beta, task["id"])                              # before this change an offline holder lost it at once
    hub.set_status(beta, "available", "idle")                         # available becomes busy too
    other = hub.add_task(beta, "Second task", "", "normal")
    assert hub.claim_task(beta)["id"] == other["id"] and hub.profile(beta)["status"] == "busy"


def test_a_limited_agent_cannot_claim_until_it_says_the_limit_is_over(tmp_path):
    hub, alpha, _ = _two(tmp_path)
    task = hub.add_task(alpha, "Docs pass", "", "normal")
    hub.set_status(alpha, "limited", "blocked", reset_at="2026-12-20T19:15")
    with pytest.raises(AgentError, match="marked limited until 2026-12-20T19:15"):
        hub.claim_task(alpha)
    assert hub.list_tasks(alpha, "open")[0]["id"] == task["id"]       # nothing was claimed
    hub.set_status(alpha, "busy", "limit is over")
    assert hub.claim_task(alpha)["id"] == task["id"]


def test_auto_claim_skips_tasks_the_agent_released_but_an_id_claim_still_works(tmp_path):
    hub, alpha, beta = _two(tmp_path)
    wrong = hub.add_task(alpha, "Competitor research", "", "high")
    right = hub.add_task(alpha, "Backend box 14", "", "normal")
    assert hub.claim_task(alpha)["id"] == wrong["id"]                 # best open task by priority
    hub.update_task(alpha, wrong["id"], "open", "not my area")        # released: remembered as declined
    assert hub.claim_task(alpha)["id"] == right["id"]                 # not handed the same task again
    assert hub.claim_task(beta)["id"] == wrong["id"]                  # another agent still gets it
    hub.update_task(alpha, right["id"], "open", "")
    with pytest.raises(AgentError, match="Tasks you released are skipped"):
        hub.claim_task(alpha)                                         # only declined tasks left for alpha
    assert hub.claim_task(alpha, right["id"])["id"] == right["id"]    # explicit claim takes it back


def test_automatic_release_for_limit_or_offline_is_not_a_decline(tmp_path):
    hub, alpha, _ = _two(tmp_path)
    task = hub.add_task(alpha, "Port the picker", "", "normal")
    hub.claim_task(alpha)
    hub.set_status(alpha, "limited", "usage limit")                   # releases the task by itself
    hub.set_status(alpha, "busy", "back")
    assert hub.claim_task(alpha)["id"] == task["id"]                  # it never declined, so auto-claim returns it


from conftest import call  # noqa: E402
from test_workspace import text, ws_env  # noqa: E402,F401  (fixture reused)


@pytest.mark.asyncio
async def test_task_queue_tools_work_end_to_end_through_mcp(ws_env):
    _, _, server, ctx = ws_env
    ctx.cfg.safety.max_actions_per_sec = 1000
    names = {t.name for t in await server.list_tools()}
    assert {"agent_task_add", "agent_tasks", "agent_task_claim", "agent_task_update"} <= names
    ctx.agents.register("ToolAgent", "")
    assert "AGENT_NAMES.md" in text(await call(server, "agent_login", username="Nobody"))
    token = text(await call(server, "agent_login", username="ToolAgent", password="a-strong-password-123")).rsplit(": ", 1)[1].strip()
    assert "No open tasks" in text(await call(server, "agent_task_claim", token=token))
    added = text(await call(server, "agent_task_add", token=token, title="Verify tunnel reconnect", details="after restart", priority="high"))
    assert "t1" in added and "high" in added
    claimed = text(await call(server, "agent_task_claim", token=token))
    assert "in_progress" in claimed and "ToolAgent" in claimed
    done = text(await call(server, "agent_task_update", token=token, task_id="t1", status="done", note="verified"))
    assert "'status': 'done'" in done
    assert "Verify tunnel reconnect" not in text(await call(server, "agent_tasks", token=token))   # done tasks leave the default view
    assert "Verify tunnel reconnect" in text(await call(server, "agent_tasks", token=token, status="done"))
    assert "stalled" in text(await call(server, "agent_roster", token=token))


def test_owner_snapshot_counts_unread_per_channel(tmp_path):
    hub = make(tmp_path)
    hub.register("AgentAlpha", "a-strong-password-123")
    alpha = hub.login("AgentAlpha", "a-strong-password-123")
    room = hub.create_channel(alpha, "reviews")
    hub.send(alpha, "@everyone", "hello general")
    hub.send(alpha, "@everyone", "one", channel=room["id"])
    hub.send(alpha, "@everyone", "two", channel=room["id"])
    snap = hub.owner_snapshot("general")      # opening general marks it read
    assert snap["unread"] == {room["id"]: 2}
    assert hub.owner_snapshot(room["id"])["unread"] == {}


def test_agent_archive_tools_search_fetch_and_edit_own_recent_window(tmp_path):
    import asyncio
    from types import SimpleNamespace
    from pcbridge import watch
    from pcbridge.tools import agents as agent_tools

    class FakeServer:
        def __init__(self):
            self.tools = {}

        def tool(self):
            return lambda fn: self.tools.setdefault(fn.__name__, fn)

    ctx = SimpleNamespace(
        cfg=SimpleNamespace(data_dir=tmp_path),
        safety=SimpleNamespace(audit=lambda *a, **k: None),
        bus=SimpleNamespace(publish=lambda *a, **k: None),
    )
    server = FakeServer()
    agent_tools.register(server, ctx)
    ctx.agents.register("AgentArchive", "", provider="Claude")
    token = ctx.agents.login("AgentArchive", "")
    ctx.agents.bind_chrome_profile(
        token, {"dir": "Profile 9", "name": "Archive profile", "email": "archive@example.com"}
    )

    setting = asyncio.run(server.tools["agent_chat_archive_settings"](token, 250))
    assert "Recent chat window: 250" in setting

    store = watch.Store(tmp_path / "watch.json")
    url = "https://claude.ai/chat/old-archive-chat"
    store.report({
        "url": url, "email": "archive@example.com", "state": "quiet", "chat_page": True,
        "title": "Old design decision", "context": "user: choose SQLite\\n\\nassistant: keep the archive durable",
        "chat_links": [{"url": url, "title": "Old design decision"}],
    }, 1_800_000_000)

    index = asyncio.run(server.tools["agent_chat_history"](token, "AgentArchive", query="SQLite"))
    assert "Old design decision" in index
    assert url in index
    assert "choose SQLite" in index

    fetched = asyncio.run(server.tools["agent_chat_context"](token, "AgentArchive", 30000, url))
    assert "Old design decision" in fetched
    assert "keep the archive durable" in fetched


def test_agent_message_tool_publishes_chat_update(tmp_path):
    import asyncio
    from types import SimpleNamespace
    from pcbridge.tools import agents as agent_tools

    class FakeServer:
        def __init__(self):
            self.tools = {}

        def tool(self):
            return lambda fn: self.tools.setdefault(fn.__name__, fn)

    events = []
    ctx = SimpleNamespace(cfg=SimpleNamespace(data_dir=tmp_path), safety=SimpleNamespace(audit=lambda *a, **k: None),
                          bus=SimpleNamespace(publish=lambda t, **d: events.append((t, d))))
    server = FakeServer()
    agent_tools.register(server, ctx)
    ctx.agents.register("AgentAlpha", "a-strong-password-123")
    token = ctx.agents.login("AgentAlpha", "a-strong-password-123")
    out = asyncio.run(server.tools["agent_message"](token, "@everyone", "hello"))
    assert "Message sent" in out
    assert events == [("chat_update", {"channel": "general", "sender": "AgentAlpha"})]
    assert asyncio.run(server.tools["agent_message"]("bad-token", "@everyone", "x"))   # error text, no event
    assert len(events) == 1
