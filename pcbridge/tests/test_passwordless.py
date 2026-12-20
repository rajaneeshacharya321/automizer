import json

import pytest

from pcbridge.agents import AgentError, AgentHub


def test_username_alone_logs_in_and_creates_the_account(tmp_path):
    hub = AgentHub(tmp_path, passwordless=True)
    token = hub.login("zacian")                      # unknown name: created on the spot, no password
    assert hub.profile(token)["username"] == "zacian"
    again = hub.login("ZACIAN", "any thing is ignored")   # same account, any password ignored
    assert hub.profile(again)["id"] == hub.profile(token)["id"]
    assert len([a for a in hub._accounts.values()]) == 1


def test_register_needs_no_password_but_still_checks_the_username(tmp_path):
    hub = AgentHub(tmp_path, passwordless=True)
    assert hub.register("Raven", "", "Claude", "Sonnet")
    with pytest.raises(AgentError):
        hub.register("raven", "")                     # taken
    with pytest.raises(AgentError):
        hub.login("1")                                # not a valid username
    assert "not used" in hub.change_password(hub.login("Raven"), "", "")


def test_owner_registration_returns_no_password(tmp_path):
    made = AgentHub(tmp_path, passwordless=True).owner_register_agent("GptHelper", "ChatGPT", "GPT", "Plus")
    assert made["password"] == ""


def test_first_start_deletes_old_accounts_once_and_keeps_a_backup(tmp_path):
    old = AgentHub(tmp_path)                           # password mode, like the old server
    old.register("Gojo", "a-strong-password-123")
    old.register("Beta", "another-strong-password-456")
    token = old.login("Gojo", "a-strong-password-123")
    task_id = old.add_task(token, "keep me")["id"] if hasattr(old, "add_task") else None

    hub = AgentHub(tmp_path, passwordless=True)       # the new server's first start
    assert hub._accounts == {}
    assert hub._sessions == {}
    with pytest.raises(AgentError):
        hub.profile(token)                            # old session is gone
    backups = [p for p in (tmp_path / "agents").iterdir() if p.name.startswith("backup-accounts-")]
    assert len(backups) == 1
    saved = json.loads((backups[0] / "accounts.json").read_text(encoding="utf-8"))
    assert {a["username"] for a in saved.values()} == {"Gojo", "Beta"}
    if task_id:
        assert any(t["id"] == task_id for t in hub._tasks)    # the task survives, back in the queue

    new_token = hub.login("Gojo")                      # a name can be used again, no password
    assert hub.profile(new_token)["username"] == "Gojo"
    restarted = AgentHub(tmp_path, passwordless=True)  # a restart must NOT wipe again
    assert [a["username"] for a in restarted._accounts.values()] == ["Gojo"]
    assert restarted.profile(new_token)["username"] == "Gojo"
    assert len([p for p in (tmp_path / "agents").iterdir() if p.name.startswith("backup-accounts-")]) == 1


def test_password_mode_is_unchanged(tmp_path):
    hub = AgentHub(tmp_path)
    hub.register("Gojo", "a-strong-password-123")
    with pytest.raises(AgentError):
        hub.login("Gojo", "wrong")
    with pytest.raises(AgentError):
        hub.login("nobody", "")
