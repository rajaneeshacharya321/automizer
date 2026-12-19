import time

from pcbridge.agents import AgentHub


def _agent(hub, name):
    aid = hub.register(name, "a-strong-password-123", "Claude", "Sonnet")
    return aid, hub.login(name, "a-strong-password-123")


def test_quiet_agents_show_as_offline_but_keep_what_they_declared(tmp_path):
    hub = AgentHub(tmp_path)
    busy_id, busy_token = _agent(hub, "QuietBusy")
    free_id, free_token = _agent(hub, "QuietFree")
    live_id, live_token = _agent(hub, "LiveBusy")
    hub.set_status(busy_token, "busy", "writing docs")
    hub.set_status(free_token, "available", "idle")
    hub.set_status(live_token, "busy", "testing")
    old = time.time() - 3600
    for aid in (busy_id, free_id):
        hub._accounts[aid]["updated_at"] = old

    rows = {r["username"]: r for r in hub.roster()}
    assert rows["QuietBusy"]["effective_status"] == "offline" and rows["QuietBusy"]["status"] == "busy"
    assert rows["QuietBusy"]["stalled"] and "usage limit" in rows["QuietBusy"]["effective_note"]
    assert rows["QuietFree"]["effective_status"] == "offline" and not rows["QuietFree"]["eligible_for_handoff"]
    assert rows["LiveBusy"]["effective_status"] == "busy" and rows["LiveBusy"]["effective_note"] == ""


def test_limited_stays_limited_and_a_declared_offline_has_no_note(tmp_path):
    hub = AgentHub(tmp_path)
    lim_id, lim_token = _agent(hub, "LimitedOne")
    off_id, off_token = _agent(hub, "OfflineOne")
    hub.set_status(lim_token, "limited", "out of quota")
    hub.set_status(off_token, "offline", "paused")
    for aid in (lim_id, off_id):
        hub._accounts[aid]["updated_at"] = time.time() - 3600
    rows = {r["username"]: r for r in hub.roster()}
    assert rows["LimitedOne"]["effective_status"] == "limited"
    assert rows["OfflineOne"]["effective_status"] == "offline" and rows["OfflineOne"]["effective_note"] == ""
