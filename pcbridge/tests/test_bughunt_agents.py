import pytest

from pcbridge.agents import AgentError, AgentHub


@pytest.fixture
def two(tmp_path):
    hub = AgentHub(tmp_path, passwordless=True)
    return hub, hub.login("Alpha"), hub.login("Beta")


def _silence(hub, name):
    for a in hub._accounts.values():
        if a["username"] == name:
            a["updated_at"] -= 3600


def test_inbox_marks_only_the_messages_it_returns(two):
    hub, alpha, beta = two
    for i in range(5):
        hub.send(alpha, "@Beta", f"m{i}")
    dm = hub.open_dm(beta, "Alpha")["id"]
    assert [m["message"] for m in hub.inbox(beta, limit=2, channel=dm)] == ["m3", "m4"]
    left = hub.inbox(beta, unread_only=True, channel=dm)
    assert [m["message"] for m in left] == ["m0", "m1", "m2"]


def test_a_note_on_a_quiet_agents_task_does_not_take_it_over(two):
    hub, alpha, beta = two
    task = hub.add_task(alpha, "Finished work")
    hub.claim_task(alpha, task["id"])
    hub.update_task(alpha, task["id"], "done")
    _silence(hub, "Alpha")
    assert hub.update_task(beta, task["id"], note="reviewed")["assignee"] == "Alpha"
    assert hub.update_task(beta, task["id"], "done")["assignee"] == "Alpha"
    half = hub.add_task(beta, "Half done")
    hub.claim_task(alpha, half["id"])
    _silence(hub, "Alpha")
    assert hub.update_task(beta, half["id"], note="are you there?")["assignee"] == "Alpha"
    assert hub.update_task(beta, half["id"], "in_progress")["assignee"] == "Beta"


def test_a_blocked_task_of_an_active_agent_cannot_be_claimed(two):
    hub, alpha, beta = two
    task = hub.add_task(alpha, "Waiting on the owner")
    hub.claim_task(alpha, task["id"])
    hub.update_task(alpha, task["id"], "blocked", "need a key")
    with pytest.raises(AgentError, match="being worked on"):
        hub.claim_task(beta, task["id"])
    _silence(hub, "Alpha")
    assert hub.claim_task(beta, task["id"])["assignee"] == "Beta"


@pytest.mark.parametrize("name", ["../accounts.json", "..\\accounts.json", "ABSOLUTE"])
def test_attachment_and_avatar_names_cannot_leave_the_store(two, name):
    hub, alpha, _ = two
    if name == "ABSOLUTE":
        name = str(hub.accounts_path)
    with pytest.raises(AgentError):
        hub.send(alpha, "@everyone", "hi", attachment=name)
    with pytest.raises(AgentError):
        hub.set_profile(alpha, avatar=name)
    with pytest.raises(AgentError):
        hub.owner_send("general", "hi", name)
    with pytest.raises(AgentError):
        hub.owner_set_profile("Alpha", "", name)


def test_a_stored_attachment_still_works(two):
    hub, alpha, _ = two
    name = hub.save_attachment("x.png", b"\x89PNG\r\n\x1a\nrest")
    assert "sent" in hub.send(alpha, "@everyone", "", attachment=name)
    assert hub.set_profile(alpha, avatar=name)["avatar"] == name
