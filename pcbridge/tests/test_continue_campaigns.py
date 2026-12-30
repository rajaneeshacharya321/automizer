import json

import pytest

from pcbridge.continue_campaigns import CampaignStore, next_prompt, normalize_target


def test_prompt_sequence_then_repeating_prompt():
    target = normalize_target("A", {
        "prompts": ["first", "second", "third"],
        "repeat_prompt": "again",
        "max_sends": 5,
    })
    assert [next_prompt({**target, "sent": n}) for n in range(5)] == [
        "first", "second", "third", "again", "again"
    ]
    assert next_prompt({**target, "sent": 5}) is None


def test_one_shot_and_fixed_repeat_are_both_expressible():
    once = normalize_target("A", {"prompts": ["Continue"], "max_sends": 1})
    repeated = normalize_target("B", {
        "prompts": ["Continue"], "repeat_prompt": "Continue", "max_sends": 4
    })
    repeated_default = normalize_target("C", {"prompts": ["first"], "repeat_prompt": "again"})
    assert next_prompt(once) == "Continue"
    assert next_prompt({**once, "sent": 1}) is None
    assert [next_prompt({**repeated, "sent": n}) for n in range(4)] == ["Continue"] * 4
    assert repeated_default["max_sends"] == 2
    assert [next_prompt({**repeated_default, "sent": n}) for n in range(2)] == ["first", "again"]


@pytest.mark.parametrize("raw", [
    {"prompts": [], "repeat_prompt": ""},
    {"prompts": ["ok"], "max_sends": 0},
    {"prompts": ["ok"], "max_sends": 1001},
    {"prompts": [""]},
    {"prompts": "not-a-list"},
    {"prompts": ["ok"], "delay_seconds": -1},
    {"prompts": ["ok"], "delay_seconds": 0},
    {"prompts": ["x" * 5001]},
    {"prompts": [123]},
])
def test_invalid_campaign_settings_are_rejected(raw):
    with pytest.raises(ValueError):
        normalize_target("A", raw)


def test_claim_is_idempotent_and_persists_before_send(tmp_path):
    path = tmp_path / "campaigns.json"
    store = CampaignStore(path)
    store.configure({"A": {"prompts": ["first", "second"], "max_sends": 2}})
    assert store.claim("A", "response-1", now=10) == "first"
    assert store.claim("A", "response-1", now=11) is None
    assert CampaignStore(path).claim("A", "response-2", now=12) is None
    persisted = json.loads(path.read_text())
    assert persisted["targets"]["A"]["pending_prompt"] == "first"


def test_success_advances_once_and_next_response_gets_next_prompt(tmp_path):
    store = CampaignStore(tmp_path / "campaigns.json")
    store.configure({"A": {"prompts": ["first", "second"], "max_sends": 2}})
    assert store.claim("A", "r1") == "first"
    store.finish("A", "r1", "started")
    assert store.claim("A", "r1") is None
    assert store.claim("A", "r2") == "second"
    store.finish("A", "r2", "started")
    snapshot = store.snapshot()
    assert snapshot["targets"]["A"]["status"] == "completed"
    assert snapshot["enabled"] is False


def test_definite_failure_can_retry_but_ambiguous_send_needs_review(tmp_path):
    store = CampaignStore(tmp_path / "campaigns.json")
    store.configure({"A": {"prompts": ["first"], "max_sends": 1}})
    assert store.claim("A", "r1") == "first"
    store.finish("A", "r1", "no chat box found")
    assert store.claim("A", "r1") == "first"
    store.finish("A", "r1", "not sure it was sent")
    assert store.snapshot()["targets"]["A"]["status"] == "needs_review"
    assert store.claim("A", "r2") is None


def test_stop_and_provider_limit_pause_targets_independently(tmp_path):
    store = CampaignStore(tmp_path / "campaigns.json")
    store.configure({
        "A": {"prompts": ["one"], "max_sends": 1},
        "B": {"prompts": ["one"], "max_sends": 1},
    })
    store.pause("A", "limited")
    assert store.claim("A", "r1") is None
    assert store.claim("B", "r1") == "one"
    pending = store.stop(["B"])
    assert pending["targets"]["B"]["status"] == "stopping"
    assert pending["targets"]["B"]["pending_response_key"] == "r1"
    assert store.claim("B", "r2") is None
    store.finish("B", "r1", "started")
    snapshot = store.snapshot()["targets"]
    assert snapshot["A"]["status"] == "limited"
    assert snapshot["B"]["status"] == "completed"


def test_disabled_campaign_does_not_send(tmp_path):
    store = CampaignStore(tmp_path / "campaigns.json")
    store.configure({"A": {"prompts": ["one"], "max_sends": 1}}, enabled=False)
    assert store.claim("A", "r1") is None


def test_configuring_one_agent_preserves_other_agents_and_their_progress(tmp_path):
    store = CampaignStore(tmp_path / "campaigns.json")
    store.configure({
        "A": {"prompts": ["first", "second"], "max_sends": 2},
        "B": {"prompts": ["old"], "max_sends": 1},
    })
    assert store.claim("A", "a1") == "first"
    store.finish("A", "a1", "started")
    store.configure({"B": {"prompts": ["new"], "max_sends": 1}}, enabled=True)
    targets = store.snapshot()["targets"]
    assert targets["A"]["sent"] == 1
    assert targets["A"]["status"] == "active"
    assert targets["B"]["prompts"] == ["new"]
    assert targets["B"]["sent"] == 0


def test_stopping_one_agent_keeps_other_campaigns_running(tmp_path):
    store = CampaignStore(tmp_path / "campaigns.json")
    store.configure({
        "A": {"prompts": ["one"], "max_sends": 1},
        "B": {"prompts": ["two"], "max_sends": 1},
    })
    data = store.stop(["A"])
    assert data["enabled"] is True
    assert data["targets"]["A"]["status"] == "stopped"
    assert data["targets"]["B"]["status"] == "active"


def test_restart_marks_an_inflight_send_for_manual_review(tmp_path):
    path = tmp_path / "campaigns.json"
    store = CampaignStore(path)
    store.configure({"A": {"prompts": ["first", "second"], "max_sends": 2}})
    assert store.claim("A", "response-1") == "first"

    recovered = CampaignStore(path).recover_inflight()
    target = recovered["targets"]["A"]
    assert target["status"] == "needs_review"
    assert target["sent"] == 0
    assert target["pending_response_key"] == ""
    assert "Verify the chat" in target["last_error"]
    assert CampaignStore(path).claim("A", "response-2") is None


def test_recovering_one_inflight_send_does_not_stop_other_agents(tmp_path):
    store = CampaignStore(tmp_path / "campaigns.json")
    store.configure({
        "A": {"prompts": ["first"], "max_sends": 1},
        "B": {"prompts": ["first"], "max_sends": 1},
    })
    store.claim("A", "a1")
    data = store.recover_inflight()
    assert data["enabled"] is True
    assert data["targets"]["A"]["status"] == "needs_review"
    assert data["targets"]["A"]["uncertain_response_key"] == "a1"
    assert data["targets"]["A"]["uncertain_prompt"] == "first"
    assert data["targets"]["B"]["status"] == "active"


def test_edit_stop_and_resume_cannot_bypass_ambiguous_send_review(tmp_path):
    store = CampaignStore(tmp_path / "campaigns.json")
    store.configure({"A": {"prompts": ["first", "second"], "max_sends": 2}})
    assert store.claim("A", "r1") == "first"
    store.finish("A", "r1", "not sure it was sent")

    edited = store.configure({"A": {"prompts": ["replacement", "next"], "max_sends": 2}})
    assert edited["targets"]["A"]["status"] == "needs_review"
    assert edited["targets"]["A"]["uncertain_prompt"] == "first"
    assert store.stop(["A"])["targets"]["A"]["status"] == "needs_review"
    assert store.start(["A"])["targets"]["A"]["status"] == "needs_review"

    reviewed = store.resolve_review("A", "sent")
    assert reviewed["targets"]["A"]["sent"] == 1
    assert reviewed["targets"]["A"]["status"] == "paused"
    assert reviewed["targets"]["A"]["uncertain_prompt"] == ""
    assert store.start(["A"])["targets"]["A"]["status"] == "active"


def test_review_can_record_uncertain_prompt_not_sent_or_resolve_screen_block(tmp_path):
    store = CampaignStore(tmp_path / "campaigns.json")
    store.configure({
        "A": {"prompts": ["first"], "max_sends": 1},
        "B": {"prompts": ["second"], "max_sends": 1},
        "C": {"prompts": ["third"], "max_sends": 1},
    })
    assert store.claim("A", "a1") == "first"
    store.finish("A", "a1", "pasted, but it did not send")
    assert store.resolve_review("A", "not_sent")["targets"]["A"]["sent"] == 0
    assert store.claim("A", "a2") is None  # still paused until the owner resumes it
    store.start(["A"])
    store.pause("B", "needs_review")
    assert store.resolve_review("B", "resolved")["targets"]["B"]["status"] == "paused"
    store.pause("C", "blocked")
    assert store.resolve_review("C", "resolved")["targets"]["C"]["status"] == "paused"


def test_reconfiguration_waits_for_an_inflight_send_to_finish(tmp_path):
    store = CampaignStore(tmp_path / "campaigns.json")
    store.configure({"A": {"prompts": ["first"], "max_sends": 1}})
    assert store.claim("A", "r1") == "first"
    with pytest.raises(ValueError, match="still being sent"):
        store.configure({"A": {"prompts": ["replacement"], "max_sends": 1}})


def test_pause_during_send_is_applied_after_the_current_prompt_finishes(tmp_path):
    store = CampaignStore(tmp_path / "campaigns.json")
    store.configure({"A": {"prompts": ["first", "second"], "max_sends": 2}})
    assert store.claim("A", "r1") == "first"
    pending = store.pause("A", "paused")
    assert pending["targets"]["A"]["status"] == "pausing"
    assert pending["targets"]["A"]["pending_response_key"] == "r1"
    finished = store.finish("A", "r1", "started")
    assert finished["targets"]["A"]["sent"] == 1
    assert finished["targets"]["A"]["status"] == "paused"
    assert finished["targets"]["A"]["pending_response_key"] == ""


def test_stop_during_send_is_applied_after_the_current_prompt_finishes(tmp_path):
    store = CampaignStore(tmp_path / "campaigns.json")
    store.configure({"A": {"prompts": ["first", "second"], "max_sends": 2}})
    assert store.claim("A", "r1") == "first"
    pending = store.stop(["A"])
    assert pending["targets"]["A"]["status"] == "stopping"
    assert pending["targets"]["A"]["pending_response_key"] == "r1"
    finished = store.finish("A", "r1", "started")
    assert finished["targets"]["A"]["sent"] == 1
    assert finished["targets"]["A"]["status"] == "stopped"
    assert finished["enabled"] is False


def test_limit_detected_during_send_is_not_overwritten_by_send_success(tmp_path):
    store = CampaignStore(tmp_path / "campaigns.json")
    store.configure({"A": {"prompts": ["first", "second"], "max_sends": 2}})
    assert store.claim("A", "r1") == "first"
    pending = store.pause("A", "limited")
    assert pending["targets"]["A"]["status"] == "pausing"
    finished = store.finish("A", "r1", "started")
    assert finished["targets"]["A"]["sent"] == 1
    assert finished["targets"]["A"]["status"] == "limited"
    assert finished["enabled"] is False
    assert store.start(["A"])["targets"]["A"]["status"] == "limited"
