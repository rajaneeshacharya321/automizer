import pytest

from pcbridge import automation, wake_all
from pcbridge.continue_campaigns import CampaignStore


class CampaignChrome:
    def __init__(self, names=()):
        self.names = list(names)
        self.why = ""

    def dialogs(self, doc):
        return []

    def buttons(self, doc):
        return [(name, name, True) for name in self.names]

    def key(self, button):
        return button

    def press(self, button):
        return True

    def blocked(self, doc, url):
        return self.why

    def window_name(self, hwnd):
        return "Chat - Claude - Google Chrome - Work"


def setup_campaign(monkeypatch, tmp_path, names=("Rajaneesh72-ChatGPT",)):
    now = [1000.0]
    monkeypatch.setattr(automation.time, "time", lambda: now[0])
    monkeypatch.setattr(automation, "idle_seconds", lambda: 999)
    monkeypatch.setattr(automation, "bound_agents", lambda: [
        {"username": name, "provider": "anthropic", "chrome_profile_name": "Work"} for name in names
    ])
    monkeypatch.setattr(automation.chrome_profiles, "windows_in_profile",
                        lambda shown, profile: profile["name"] in shown[0][1])
    sent = []
    monkeypatch.setattr(wake_all, "send_to", lambda hwnd, prompt: sent.append((hwnd, prompt)) or "started")
    chrome = CampaignChrome()
    campaigns = CampaignStore(tmp_path / "campaigns.json")
    watcher = automation.Watcher(chrome=chrome, windows=lambda: [], bound=lambda: {"Work"},
                                 campaign_store=campaigns)
    watcher.campaigns.configure({
        name: {"prompts": ["first", "second"], "repeat_prompt": "again", "max_sends": 4}
        for name in names
    })
    return watcher, chrome, now, sent


def test_campaign_sends_next_prompt_only_after_each_observed_response(monkeypatch, tmp_path):
    watcher, chrome, now, sent = setup_campaign(monkeypatch, tmp_path)
    url = "https://claude.ai/chat/one"

    chrome.names = ["stop response"]
    watcher.page(1, "doc", url, automation.DEFAULTS)
    now[0] += 10
    chrome.names = []
    watcher.page(1, "doc", url, automation.DEFAULTS)
    watcher.page(1, "doc", url, automation.DEFAULTS)
    assert sent == [(1, "first")]

    now[0] += 1
    chrome.names = ["stop response"]
    watcher.page(1, "doc", url, automation.DEFAULTS)
    now[0] += 10
    chrome.names = []
    watcher.page(1, "doc", url, automation.DEFAULTS)
    assert sent == [(1, "first"), (1, "second")]


def test_campaign_waits_until_continue_button_is_gone(monkeypatch, tmp_path):
    watcher, chrome, now, sent = setup_campaign(monkeypatch, tmp_path)
    url = "https://claude.ai/chat/one"
    chrome.names = ["stop response"]
    watcher.page(1, "doc", url, automation.DEFAULTS)
    now[0] += 10
    chrome.names = ["continue"]
    watcher.page(1, "doc", url, automation.DEFAULTS)
    assert sent == []
    chrome.names = []
    watcher.page(1, "doc", url, automation.DEFAULTS)
    assert sent == [(1, "first")]


def test_ambiguous_agents_sharing_one_profile_pause_instead_of_double_send(monkeypatch, tmp_path):
    watcher, chrome, now, sent = setup_campaign(monkeypatch, tmp_path, ("A", "B"))
    url = "https://claude.ai/chat/one"
    chrome.names = ["stop response"]
    watcher.page(1, "doc", url, automation.DEFAULTS)
    now[0] += 10
    chrome.names = []
    watcher.page(1, "doc", url, automation.DEFAULTS)
    assert sent == []
    states = watcher.campaigns.snapshot()["targets"]
    assert states["A"]["status"] == "needs_review"
    assert states["B"]["status"] == "needs_review"


def test_bound_account_limit_pauses_campaign_even_without_a_page_banner(monkeypatch, tmp_path):
    watcher, chrome, now, sent = setup_campaign(monkeypatch, tmp_path)
    monkeypatch.setattr(automation, "bound_agents", lambda: [{
        "username": "Rajaneesh72-ChatGPT", "provider": "anthropic",
        "chrome_profile_name": "Work", "limited": True,
    }])
    url = "https://claude.ai/chat/one"
    chrome.names = ["stop response"]
    watcher.page(1, "doc", url, automation.DEFAULTS)
    assert sent == []
    assert watcher.campaigns.snapshot()["targets"]["Rajaneesh72-ChatGPT"]["status"] == "limited"


def test_approval_or_permission_controls_pause_campaign_for_review(monkeypatch, tmp_path):
    watcher, chrome, now, sent = setup_campaign(monkeypatch, tmp_path)
    url = "https://claude.ai/chat/one"
    chrome.names = ["stop response"]
    watcher.page(1, "doc", url, automation.DEFAULTS)
    now[0] += 10
    chrome.names = ["allow", "approve"]
    watcher.page(1, "doc", url, automation.DEFAULTS)
    assert sent == []
    target = watcher.campaigns.snapshot()["targets"]["Rajaneesh72-ChatGPT"]
    assert target["status"] == "needs_review"
    assert "approval or permission" in target["last_error"] or target["last_error"] == "needs_review"


def test_watcher_recovery_marks_uncertain_send_as_needs_review(monkeypatch, tmp_path):
    path = tmp_path / "campaigns.json"
    store = CampaignStore(path)
    store.configure({"Rajaneesh72-ChatGPT": {"prompts": ["first"], "max_sends": 1}})
    assert store.claim("Rajaneesh72-ChatGPT", "in-flight") == "first"

    watcher = automation.Watcher(chrome=CampaignChrome(), windows=lambda: [], campaign_store=CampaignStore(path),
                                 recover_inflight=True)
    target = watcher.campaigns.snapshot()["targets"]["Rajaneesh72-ChatGPT"]
    assert target["status"] == "needs_review"
    assert target["pending_response_key"] == ""


def test_limit_and_draft_screens_block_campaign_without_sending(monkeypatch, tmp_path):
    watcher, chrome, now, sent = setup_campaign(monkeypatch, tmp_path)
    url = "https://claude.ai/chat/one"
    chrome.names = ["stop response"]
    watcher.page(1, "doc", url, automation.DEFAULTS)
    now[0] += 10
    chrome.names = []
    chrome.why = "limit"
    watcher.page(1, "doc", url, automation.DEFAULTS)
    assert sent == []
    assert watcher.campaigns.snapshot()["targets"]["Rajaneesh72-ChatGPT"]["status"] == "limited"

    watcher, chrome, now, sent = setup_campaign(monkeypatch, tmp_path / "draft")
    chrome.names = ["stop response"]
    watcher.page(1, "doc", url, automation.DEFAULTS)
    now[0] += 10
    chrome.names = ["send message"]
    watcher.page(1, "doc", url, automation.DEFAULTS)
    assert sent == []
    assert watcher.campaigns.snapshot()["targets"]["Rajaneesh72-ChatGPT"]["status"] == "active"
