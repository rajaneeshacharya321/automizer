import time
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from pcbridge import automation, owner_commands, server, wake_all
from pcbridge.agents import AgentHub
from pcbridge.continue_campaigns import CampaignStore


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    monkeypatch.setattr(automation, "MODES_FILE", tmp_path / "modes.json")
    monkeypatch.setattr(automation, "POPUPS", tmp_path / "popups")
    campaign_store = CampaignStore(tmp_path / "campaigns.json")
    monkeypatch.setattr(owner_commands, "CampaignStore", lambda: campaign_store)
    hub = AgentHub(tmp_path, passwordless=True)
    for name, folder, provider in (("Ada", "Profile 1", "Claude"), ("Bob", "Profile 2", "ChatGPT"), ("Cyd", "", "Claude")):
        hub.register(name, "a-strong-password-123", provider, "model")
        if folder:
            hub.owner_bind_chrome_profile(name, {"dir": folder, "name": name})
    runs = []
    mode_runs = []

    def fake_run(targets, prompt, results, should_stop=lambda: False, mode_by_agent=None):
        runs.append(([t["username"] for t in targets], prompt))
        mode_runs.append(mode_by_agent or {})
        results.extend((t["username"], "started") for t in targets)

    monkeypatch.setattr(wake_all, "run", fake_run)
    events = []
    return SimpleNamespace(agents=hub, limit_switch=SimpleNamespace(excluded=[]), wake_runner=wake_all.Runner(),
                           safety=SimpleNamespace(panicked=False, paused=False), runs=runs, mode_runs=mode_runs,
                           cfg=SimpleNamespace(data_dir=tmp_path), events=events,
                           bus=SimpleNamespace(publish=lambda kind, **data: events.append(kind)),
                           campaign_store=campaign_store)


def say(ctx, text, dm=""):
    reply = owner_commands.answer(text, ctx, dm)
    if ctx.wake_runner.thread:
        ctx.wake_runner.thread.join(5)
    return reply


def test_only_a_leading_slash_word_is_a_command():
    assert owner_commands.is_command("/wake") and owner_commands.is_command("  /Status now")
    assert not owner_commands.is_command("/usr/bin/python") and not owner_commands.is_command("run /wake")


def test_wake_without_a_name_only_lists_who_would_be_woken(ctx):
    reply = say(ctx, "/wake")
    assert "Nothing was sent" in reply and "Ada, Bob" in reply and ctx.runs == []


def test_wake_named_agents_and_everyone(ctx):
    assert "Waking Ada" in say(ctx, "/wake @ada")
    assert ctx.runs[-1] == (["Ada"], owner_commands.DEFAULT_MESSAGE)
    say(ctx, "/wake @everyone {agent}, carry on\nwith your task")
    assert ctx.runs[-1] == (["Ada", "Bob"], "{agent}, carry on\nwith your task")
    reply = say(ctx, "/wake @Cyd @Nobody")
    assert "Nobody to wake" in reply and "no Chrome profile" in reply and "no such agent" in reply


def test_send_needs_a_message_and_a_direct_chat_names_its_agent(ctx):
    assert "/send @name" in say(ctx, "/send @Ada") and ctx.runs == []
    say(ctx, "/send hello {agent}", dm="Bob")
    assert ctx.runs == [(["Bob"], "hello {agent}")]


def test_slash_send_uses_saved_provider_defaults_and_per_agent_override(ctx):
    (ctx.cfg.data_dir / "provider_modes.json").write_text(
        '{"defaults":{"claude":"high","chatgpt":"think"},"agents":{"Ada":"extra"}}',
        encoding="utf-8",
    )
    say(ctx, "/send @Ada resume the task")
    assert ctx.mode_runs[-1] == {"claude": "high", "chatgpt": "think", "Ada": "extra"}


def test_nothing_starts_after_the_panic_hotkey(ctx):
    ctx.safety.panicked = True
    assert "panic" in say(ctx, "/wake @everyone") and ctx.runs == []
    assert "panic" in say(ctx, "/status")


def test_switches_stop_status_and_help(ctx):
    for word, key in (("/auto", "continue"), ("/popups", "popups"), ("/nudge", "nudge")):
        assert "off" in say(ctx, word)
        say(ctx, f"{word} on")
        assert automation.load_modes()[key] is True
    assert "Auto-Continue on" in say(ctx, "/status")
    assert "Use /auto on" in say(ctx, "/auto maybe")
    assert "No wake run is going" in say(ctx, "/stop") and automation.load_modes()["nudge"] is True
    say(ctx, "/stop all")
    assert not any(automation.load_modes()[k] for k in ("continue", "popups", "nudge"))
    assert "/status" in say(ctx, "/help") and "not sent to any agent" in say(ctx, "/dance")



def test_campaign_command_supports_sequences_repeats_and_individual_targets(ctx):
    assert "up to 1 sends" in say(ctx, "/campaign @Ada 1 First prompt")
    assert ctx.campaign_store.snapshot()["targets"]["Ada"]["prompts"] == ["First prompt"]
    say(ctx, "/campaign @Bob 5 First ||| Second ||| repeat:Continue")
    targets = ctx.campaign_store.snapshot()["targets"]
    assert targets["Ada"]["max_sends"] == 1
    assert targets["Bob"]["prompts"] == ["First", "Second"]
    assert targets["Bob"]["repeat_prompt"] == "Continue"
    assert targets["Bob"]["max_sends"] == 5
    say(ctx, "/campaign @Ada 4 delay:45 First ||| Second ||| repeat:Continue")
    assert ctx.campaign_store.snapshot()["targets"]["Ada"]["delay_seconds"] == 45
    assert "between 6 and 3600" in say(ctx, "/campaign @Ada 2 delay:2 Continue")


def test_campaign_can_be_saved_paused_without_enabling_scheduler(ctx):
    reply = say(ctx, "/campaign @Ada 3 paused delay:45 First ||| Second ||| repeat:Again")
    snapshot = ctx.campaign_store.snapshot()
    target = snapshot["targets"]["Ada"]
    assert "Saved a paused continuation campaign" in reply
    assert target["status"] == "paused"
    assert target["delay_seconds"] == 45
    assert target["prompts"] == ["First", "Second"]
    assert target["repeat_prompt"] == "Again"
    assert snapshot["enabled"] is False


def test_campaign_everyone_targets_only_bound_agents_and_stop_is_scoped(ctx):
    say(ctx, "/campaign @everyone 2 Continue")
    targets = ctx.campaign_store.snapshot()["targets"]
    assert set(targets) == {"Ada", "Bob"}
    say(ctx, "/campaign stop @Ada")
    targets = ctx.campaign_store.snapshot()["targets"]
    assert targets["Ada"]["status"] == "stopped"
    assert targets["Bob"]["status"] == "active"


def test_campaign_status_and_stop_all_are_available(ctx):
    say(ctx, "/campaign @Ada 2 first ||| repeat:again")
    assert "Ada: active" in say(ctx, "/campaign status")
    say(ctx, "/stop all")
    snapshot = ctx.campaign_store.snapshot()
    assert snapshot["enabled"] is False
    assert snapshot["targets"]["Ada"]["status"] == "stopped"


def test_campaign_cannot_be_started_while_panic_is_active(ctx):
    ctx.safety.panicked = True
    assert "panic hotkey" in say(ctx, "/campaign @Ada 1 continue")
    assert ctx.campaign_store.snapshot()["targets"] == {}


def test_campaign_pause_and_resume_are_per_agent_and_preserve_blockers(ctx, monkeypatch):
    say(ctx, "/campaign @Ada 2 first ||| repeat:again")
    say(ctx, "/campaign @Bob 1 continue")
    assert "Paused Ada" in say(ctx, "/campaign pause @Ada")
    targets = ctx.campaign_store.snapshot()["targets"]
    assert targets["Ada"]["status"] == "paused"
    assert targets["Bob"]["status"] == "active"
    assert "Resumed: Ada" in say(ctx, "/campaign resume @Ada")
    assert ctx.campaign_store.snapshot()["targets"]["Ada"]["status"] == "active"

    ctx.campaign_store.pause("Bob", "limited")
    real_roster = ctx.agents.roster
    monkeypatch.setattr(ctx.agents, "roster", lambda: [
        {**row, "limited": row["username"] == "Bob"} for row in real_roster()
    ])
    assert "Still paused or blocked: Bob" in say(ctx, "/campaign resume @Bob")
    assert ctx.campaign_store.snapshot()["targets"]["Bob"]["status"] == "limited"


def test_campaign_pause_resume_and_stop_can_target_everyone(ctx):
    say(ctx, "/campaign @everyone 2 Continue")
    assert "Paused Ada, Bob" in say(ctx, "/campaign pause @everyone")
    assert ctx.campaign_store.snapshot()["enabled"] is False
    assert "Resumed: Ada, Bob" in say(ctx, "/campaign resume @everyone")
    assert "Stopped Ada, Bob" in say(ctx, "/campaign stop @everyone")
    assert ctx.campaign_store.snapshot()["enabled"] is False


def test_pc_owner_chat_can_resolve_ambiguous_send_after_manual_inspection(ctx):
    say(ctx, "/campaign @Ada 2 first ||| second")
    assert ctx.campaign_store.claim("Ada", "r1") == "first"
    ctx.campaign_store.finish("Ada", "r1", "not sure it was sent")
    assert "Verify whether this prompt was sent" in say(ctx, "/campaign status")
    assert "review recorded (sent)" in say(ctx, "/campaign review-sent @Ada")
    target = ctx.campaign_store.snapshot()["targets"]["Ada"]
    assert target["sent"] == 1 and target["status"] == "paused"
    assert "Resumed: Ada" in say(ctx, "/campaign resume @Ada")
    assert target["uncertain_prompt"] == ""


def test_pc_owner_chat_can_resolve_non_send_review_blockers(ctx):
    say(ctx, "/campaign @Ada 1 Continue")
    ctx.campaign_store.pause("Ada", "needs_review")
    assert "review recorded (resolved)" in say(ctx, "/campaign review-resolved @Ada")
    assert ctx.campaign_store.snapshot()["targets"]["Ada"]["status"] == "paused"


def test_pc_resume_requires_account_limit_to_be_cleared_first(ctx, monkeypatch):
    say(ctx, "/campaign @Ada 1 Continue")
    ctx.campaign_store.pause("Ada", "limited")
    real_roster = ctx.agents.roster
    monkeypatch.setattr(ctx.agents, "roster", lambda: [
        {**row, "limited": row["username"] == "Ada"} for row in real_roster()
    ])
    assert "Still paused or blocked: Ada" in say(ctx, "/campaign resume @Ada")
    assert ctx.campaign_store.snapshot()["targets"]["Ada"]["status"] == "limited"


def test_stop_skips_agents_not_reached_yet(ctx, monkeypatch):
    def slow_run(targets, prompt, results, should_stop=lambda: False, mode_by_agent=None):
        while not should_stop():
            time.sleep(0.01)
        results.extend((t["username"], "not started (stopped)") for t in targets)

    monkeypatch.setattr(wake_all, "run", slow_run)
    owner_commands.answer("/wake @everyone", ctx)
    assert "already going" in owner_commands.answer("/wake @Ada", ctx)
    assert "Stopping" in owner_commands.answer("/stop", ctx)
    ctx.wake_runner.thread.join(5)
    assert not ctx.wake_runner.busy() and "stopped" in ctx.wake_runner.report()


def test_chat_window_runs_commands_and_agents_never_see_or_run_them(ctx, monkeypatch):
    monkeypatch.setattr(server, "ws_allowed", lambda host, origin: True)
    ctx.hotkeys, ctx.target_hwnd, ctx.monitor_info = None, 0, lambda: None
    ctx.bus = SimpleNamespace(publish=lambda kind, **data: None, unsubscribe=lambda q: None,
                              subscribe=lambda: __import__("asyncio").Queue())
    ada = ctx.agents.login("Ada")
    automation.save_modes({"popups": True})
    ctx.agents.send(ada, "@everyone", "/stop all")                 # an agent's message is just text
    assert automation.load_modes()["popups"] is True
    with TestClient(server.overlay_app(ctx)).websocket_connect("/overlay") as ws:
        ws.send_json({"type": "chat_send", "channel": "general", "message": "/wake @Ada"})
        assert ws.receive_json()["type"] == "chat_sent"
        ctx.wake_runner.thread.join(5)
    bodies = [m["body"] for m in ctx.agents.owner_snapshot("general")["messages"]]
    assert "/wake @Ada" in bodies and any(b.startswith("Waking Ada") for b in bodies)
    assert any(b.startswith("Started 1 of 1") for b in bodies)
    assert [m["from"] for m in ctx.agents.inbox(ctx.agents.login("Bob"))] == ["Ada"]   # no command, no answer
