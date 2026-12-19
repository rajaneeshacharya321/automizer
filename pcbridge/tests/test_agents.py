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
