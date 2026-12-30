import time

from pcbridge import chats, wake_all


class FakeChrome:
    def __init__(self, pages):
        self.pages = pages          # hwnd -> (profile, buttons, blocked)

    def window_name(self, hwnd):
        return f"Secret title - Google Chrome - {self.pages[hwnd][0]}"

    def documents(self, hwnd):
        return [(hwnd, "https://claude.ai/chat/abc")]

    def buttons(self, doc):
        return [(None, name, True) for name in self.pages[doc][1]]

    def blocked(self, doc, url):
        return self.pages[doc][2]

    def has_composer(self, doc):
        return self.pages[doc][3] if len(self.pages[doc]) > 3 else True


PAGES = {1: ("Work", ["stop response"], "limit"), 2: ("Home", ["continue"], ""), 3: ("Spare", [], ""),
         4: ("Draft", ["send message"], ""), 5: ("Out", [], "limit"),
         6: ("Voice", ["stop dictation"], ""), 7: ("Share", ["stop sharing"], ""),
         8: ("No box", [], "", False)}


def test_states_are_read_and_a_working_chat_beats_an_old_notice():
    rows = chats.survey(FakeChrome(PAGES), PAGES)
    assert [r["state"] for r in rows] == ["working", "reply cut off", "idle", "unsent draft", "limit screen", "idle", "idle", "no chat box"]
    assert [h for h, _ in chats.working_windows(FakeChrome(PAGES), PAGES)] == [1]


def test_report_names_agents_and_never_shows_titles():
    agents = [{"username": "Ann", "chrome_profile_name": "Work"}, {"username": "Bo", "chrome_profile_name": "Gone"}]
    text = chats.report(chats.survey(FakeChrome(PAGES), PAGES), agents)
    assert "Ann: claude.ai, working" in text and "no agent: claude.ai, idle" in text
    assert "No open chat seen for: Bo." in text and "Secret" not in text



def test_report_exposes_exact_tab_watch_conflict_without_chat_text():
    rows = chats.survey(FakeChrome({1: ("Work", ["stop response"], "")}), {1: 1})
    agents = [{"username": "Ann", "chrome_profile_name": "Work",
               "chrome_email": "ann@example.com", "provider": "anthropic"}]
    reports = [{"email": "ann@example.com", "site": "claude", "url": "https://claude.ai/chat/abc",
                "state": "quiet", "seen": time.time() - 10, "context": "private conversation text"}]
    text = chats.report(rows, agents, reports)
    assert "UIA / Agent Watch exact-tab cross-check:" in text
    assert "UIA=working" in text and "AgentWatch=quiet" in text and "verdict=conflict" in text
    assert "private conversation text" not in text



def test_compare_watch_flags_fresh_quiet_report_against_uia_stop():
    rows = chats.survey(FakeChrome({1: ("Work", ["stop response"], "")}), {1: 1})
    agents = [{"username": "Ann-Claude", "chrome_profile_name": "Work",
               "chrome_email": "ann@example.com", "provider": "anthropic"}]
    reports = [{"email": "ANN@example.com", "site": "claude", "url": "https://claude.ai/chat/abc",
                "state": "quiet", "seen": 990}]
    check = chats.compare_watch(rows, agents, reports, now=1000)[0]
    assert check["verdict"] == "conflict"
    assert check["uia_stop_controls"] == ["stop response"]
    assert check["watch_state"] == "quiet" and check["watch_age_seconds"] == 10


def test_compare_watch_distinguishes_stale_and_missing_exact_tab_reports():
    rows = chats.survey(FakeChrome({1: ("Work", ["stop response"], "")}), {1: 1})
    agents = [{"username": "Ann-Claude", "chrome_profile_name": "Work",
               "chrome_email": "ann@example.com", "provider": "anthropic"}]
    stale = [{"email": "ann@example.com", "site": "claude", "url": "https://claude.ai/chat/abc",
              "state": "quiet", "seen": 800}]
    assert chats.compare_watch(rows, agents, stale, now=1000)[0]["verdict"] == "stale"
    wrong_url = [{"email": "ann@example.com", "site": "claude", "url": "https://claude.ai/chat/other",
                  "state": "quiet", "seen": 999}]
    assert chats.compare_watch(rows, agents, wrong_url, now=1000)[0]["verdict"] == "missing"


def test_compare_watch_keeps_fresh_replying_and_provider_isolation():
    rows = chats.survey(FakeChrome({1: ("Work", ["stop response"], "")}), {1: 1})
    agents = [{"username": "Ann-Claude", "chrome_profile_name": "Work",
               "chrome_email": "ann@example.com", "provider": "anthropic"}]
    wrong_provider = [{"email": "ann@example.com", "site": "chatgpt", "url": "https://claude.ai/chat/abc",
                       "state": "quiet", "seen": 999}]
    assert chats.compare_watch(rows, agents, wrong_provider, now=1000)[0]["verdict"] == "missing"
    replying = [{"email": "ann@example.com", "site": "claude", "url": "https://claude.ai/chat/abc",
                 "state": "replying", "seen": 999}]
    assert chats.compare_watch(rows, agents, replying, now=1000)[0]["verdict"] == "agree-working"


def test_wake_leaves_an_agent_with_a_working_chat_alone():
    class Ops:
        def chrome_windows(self):
            return set()

        def working_windows(self):
            return [(1, "x - Google Chrome - Work")]

        def launch(self, profile, url):
            raise RuntimeError("opened " + profile)

    targets = [{"username": "Ann", "profile_name": "Work", "profile_dir": "P1", "url": "u"},
               {"username": "Bo", "profile_name": "Home", "profile_dir": "P2", "url": "u"}]
    results = []
    list(wake_all.wake_steps(targets, "hi", Ops(), results))
    assert results == [("Ann", "a chat in its Chrome profile is still working; not woken"),
                       ("Bo", "could not open Chrome: opened P2")]
