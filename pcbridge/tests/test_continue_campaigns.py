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
    assert next_prompt(once) == "Continue"
    assert next_prompt({**once, "sent": 1}) is None
    assert [next_prompt({**repeated, "sent": n}) for n in range(4)] == ["Continue"] * 4


@pytest.mark.parametrize("raw", [
    {"prompts": [], "repeat_prompt": ""},
    {"prompts": ["ok"], "max_sends": 0},
    {"prompts": ["ok"], "max_sends": 1001},
    {"prompts": [""]},
    {"prompts": "not-a-list"},
    {"prompts": ["ok"], "delay_seconds": -1},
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
    assert store.snapshot()["targets"]["A"]["status"] == "completed"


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
    store.stop(["B"])
    assert store.claim("B", "r2") is None
    snapshot = store.snapshot()["targets"]
    assert snapshot["A"]["status"] == "limited"
    assert snapshot["B"]["status"] == "stopped"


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
