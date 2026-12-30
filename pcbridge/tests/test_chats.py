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


PAGES = {1: ("Work", ["stop response"], "limit"), 2: ("Home", ["continue"], ""), 3: ("Spare", [], ""),
         4: ("Draft", ["send message"], ""), 5: ("Out", [], "limit"),
         6: ("Voice", ["stop dictation"], ""), 7: ("Share", ["stop sharing"], "")}


def test_states_are_read_and_a_working_chat_beats_an_old_notice():
    rows = chats.survey(FakeChrome(PAGES), PAGES)
    assert [r["state"] for r in rows] == ["working", "reply cut off", "idle", "unsent draft", "limit screen", "idle", "idle"]
    assert [h for h, _ in chats.working_windows(FakeChrome(PAGES), PAGES)] == [1]


def test_report_names_agents_and_never_shows_titles():
    agents = [{"username": "Ann", "chrome_profile_name": "Work"}, {"username": "Bo", "chrome_profile_name": "Gone"}]
    text = chats.report(chats.survey(FakeChrome(PAGES), PAGES), agents)
    assert "Ann: claude.ai, working" in text and "no agent: claude.ai, idle" in text
    assert "No open chat seen for: Bo." in text and "Secret" not in text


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
