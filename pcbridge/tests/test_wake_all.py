import pytest

from pcbridge import wake_all


def agent(name, provider="Claude", profile="Profile 7", **extra):
    return dict(username=name, provider=provider, chrome_profile_dir=profile, chrome_profile_name=profile, **extra)


def test_plan_skips_agents_that_cannot_be_woken_and_unticks_risky_ones():
    rows = [agent("Zed"), agent("Amy", "ChatGPT", "Profile 3"), agent("NoProfile", profile=""),
            agent("Mystery", provider="Other"), agent("Lim", limited=True), agent("Own", profile="Default")]
    targets, skipped = wake_all.plan_wake(rows, excluded=["default"])
    assert [t["username"] for t in targets] == ["Amy", "Lim", "Own", "Zed"]            # name order
    by = {t["username"]: t for t in targets}
    assert by["Amy"]["url"].startswith("https://chatgpt.com") and by["Zed"]["url"].startswith("https://claude.ai")
    assert by["Amy"]["checked"] and by["Zed"]["checked"]
    assert not by["Lim"]["checked"] and "limit" in by["Lim"]["note"]
    assert not by["Own"]["checked"] and "never-open" in by["Own"]["note"]
    assert dict(skipped) == {"NoProfile": "no Chrome profile set", "Mystery": "unknown provider, no chat page to open"}


def test_prompt_placeholder_and_estimate():
    assert wake_all.prompt_for("Hi {agent}, start. {agent}!", "Ann") == "Hi Ann, start. Ann!"
    assert wake_all.estimate_seconds(5) == 5 * wake_all.SECONDS_PER_AGENT


def test_provider_mode_preferences_load_defaults_and_per_agent_overrides(tmp_path):
    path = tmp_path / "provider_modes.json"
    assert wake_all.load_mode_preferences(tmp_path) == {"claude": "auto", "chatgpt": "auto"}
    path.write_text('{"defaults":{"claude":"high","chatgpt":"think"},'
                    '"agents":{"Ann":"extra","Bo":"standard","Bad":"not-a-mode"}}', encoding="utf-8")
    assert wake_all.load_mode_preferences(tmp_path) == {
        "claude": "high", "chatgpt": "think", "Ann": "extra", "Bo": "standard"
    }


def test_provider_mode_preferences_ignore_invalid_defaults(tmp_path):
    (tmp_path / "provider_modes.json").write_text(
        '{"defaults":{"claude":"opus","chatgpt":"max"},"agents":[]}', encoding="utf-8"
    )
    assert wake_all.load_mode_preferences(tmp_path) == {"claude": "auto", "chatgpt": "auto"}


class FakeOps:
    def __init__(self, appear=True, can_focus=True, lose_focus_at=None):
        self.appear, self.can_focus, self.lose_focus_at = appear, can_focus, lose_focus_at
        self.log, self.windows, self.fg, self.next = [], {1}, 1, 100
        self.clip = ""

    def chrome_windows(self):
        return set(self.windows)

    def launch(self, profile, url):
        self.log.append(("launch", profile, url))
        if self.appear:
            self.next += 1
            self.windows.add(self.next)

    def pick_new(self, new):
        return sorted(new)[-1]

    def foreground(self, hwnd):
        if self.can_focus:
            self.fg = hwnd
        return self.can_focus

    def foreground_window(self):
        return self.fg

    def set_clipboard(self, text):
        self.clip = text
        self.log.append(("clip", text))
        if self.lose_focus_at == "paste":
            self.fg = 1            # another window steals focus right after the clipboard is set

    def paste(self):
        self.log.append(("paste",))
        if self.lose_focus_at == "enter":
            self.fg = 1

    def enter(self):
        self.log.append(("enter",))

    def select_mode(self, hwnd, provider, mode):
        self.log.append(("mode", provider, mode))
        return True


def run(targets, ops, prompt="Work on {agent}", stop_after=None, mode_by_agent=None):
    results, calls = [], {"n": 0}

    def stop():
        return stop_after is not None and calls["n"] >= stop_after
    for delay in wake_all.wake_steps(targets, prompt, ops, results, load_wait=0, should_stop=stop,
                                      mode_by_agent=mode_by_agent):
        assert delay >= 0
        calls["n"] += 1
    return results


def two():
    return [dict(username="Ann", provider="Claude", profile_dir="Profile 1", url="https://claude.ai/new"),
            dict(username="Bo", provider="ChatGPT", profile_dir="Profile 2", url="https://chatgpt.com/")]


def test_wakes_each_agent_in_its_own_window_with_its_own_prompt():
    ops = FakeOps()
    assert run(two(), ops) == [("Ann", "started"), ("Bo", "started")]
    kinds = [x[0] for x in ops.log]
    assert kinds == ["launch", "clip", "paste", "enter"] * 2
    assert [x[1] for x in ops.log if x[0] == "clip"] == ["Work on Ann", "Work on Bo"]
    assert ops.log[0] == ("launch", "Profile 1", "https://claude.ai/new")


def test_explicit_mode_is_selected_before_prompt_is_pasted():
    ops = FakeOps()
    assert run(two()[:1], ops, mode_by_agent={"Ann": "high"}) == [("Ann", "started")]
    kinds = [item[0] for item in ops.log]
    assert kinds.index("mode") < kinds.index("clip") < kinds.index("paste") < kinds.index("enter")
    assert ("mode", "Claude", "high") in ops.log


def test_auto_mode_does_not_touch_provider_controls():
    ops = FakeOps()
    assert run(two()[:1], ops, mode_by_agent={"Ann": "auto"}) == [("Ann", "started")]
    assert not any(item[0] == "mode" for item in ops.log)


def test_explicit_mode_fails_closed_when_selector_is_unavailable():
    ops = FakeOps()
    ops.select_mode = None
    assert "unsupported" in run(two()[:1], ops, mode_by_agent={"Ann": "high"})[0][1]
    assert not any(item[0] in ("clip", "paste", "enter") for item in ops.log)


def test_explicit_mode_fails_closed_when_selection_is_not_verified():
    ops = FakeOps()
    ops.select_mode = lambda hwnd, provider, mode: "visible option was not found"
    result = run(two()[:1], ops, mode_by_agent={"Ann": "high"})[0][1]
    assert "not applied" in result and "visible option was not found" in result
    assert not any(item[0] in ("clip", "paste", "enter") for item in ops.log)


def test_per_provider_default_is_used_when_agent_override_is_absent():
    ops = FakeOps()
    assert run(two()[:1], ops, mode_by_agent={"claude": "medium"}) == [("Ann", "started")]
    assert ("mode", "Claude", "medium") in ops.log


def test_wake_includes_previous_chat_title_link_and_transcript():
    ops = FakeOps()
    results = []
    saved = {
        "title": "Previous planning chat",
        "url": "https://claude.ai/chat/previous-123",
        "context": "user: Keep the queue ordering stable\\n\\nassistant: Use the sidebar rank.",
    }
    targets = [dict(username="Ann", profile_dir="Profile 1", url="https://claude.ai/new")]
    for delay in wake_all.wake_steps(
        targets, "Continue, {agent}.", ops, results, load_wait=0,
        context_by_agent={"Ann": saved},
    ):
        assert delay >= 0
    assert results == [("Ann", "started")]
    pasted = next(item[1] for item in ops.log if item[0] == "clip")
    assert pasted.startswith("Continue, Ann.")
    assert "CONTINUATION CONTEXT FROM YOUR PREVIOUS CHAT" in pasted
    assert "Previous planning chat" in pasted
    assert saved["url"] in pasted
    assert saved["context"] in pasted


def test_nothing_is_pasted_when_the_window_does_not_appear():
    ops = FakeOps(appear=False)
    results = run(two(), ops)
    assert [r[0] for r in results] == ["Ann", "Bo"] and all("did not appear" in r[1] for r in results)
    assert not any(x[0] in ("clip", "paste", "enter") for x in ops.log)


def test_nothing_is_pasted_when_the_window_cannot_be_focused():
    ops = FakeOps(can_focus=False)
    assert all("front" in r[1] for r in run(two(), ops))
    assert not any(x[0] in ("clip", "paste", "enter") for x in ops.log)


def test_focus_lost_before_paste_or_before_enter_is_reported_not_ignored():
    ops = FakeOps(lose_focus_at="paste")
    assert "nothing was pasted" in run(two()[:1], ops)[0][1] and ("paste",) not in ops.log
    ops = FakeOps(lose_focus_at="enter")
    assert "press Enter" in run(two()[:1], ops)[0][1] and ("enter",) not in ops.log


def test_stop_leaves_the_rest_unstarted():
    ops = FakeOps()
    results = run(two(), ops, stop_after=1)
    assert results == [("Ann", "not started (stopped)"), ("Bo", "not started (stopped)")]
    assert not any(x[0] in ("clip", "paste", "enter") for x in ops.log)


def test_launch_error_is_reported_and_the_run_continues():
    ops = FakeOps()
    original = ops.launch

    def flaky(profile, url):
        if profile == "Profile 1":
            raise RuntimeError("Chrome was not found")
        original(profile, url)
    ops.launch = flaky
    results = run(two(), ops)
    assert "could not open Chrome" in results[0][1] and results[1] == ("Bo", "started")


def test_summary_lists_only_problems():
    text = wake_all.summary([("Ann", "started"), ("Bo", "its Chrome window did not appear; nothing was pasted")])
    assert text.startswith("Started 1 of 2") and "Bo: its Chrome" in text and "Ann:" not in text
    assert wake_all.summary([]) == "Nothing was started."


def test_saved_chat_urls_are_provider_specific_and_https_only():
    assert wake_all.saved_chat_url("Claude", "https://claude.ai/chat/abc?foo=1#frag") == "https://claude.ai/chat/abc"
    assert wake_all.saved_chat_url("ChatGPT", "https://chatgpt.com/c/abc") == "https://chatgpt.com/c/abc"
    for provider, url in (
        ("Claude", "https://chatgpt.com/c/abc"),
        ("ChatGPT", "https://claude.ai/chat/abc"),
        ("Claude", "http://claude.ai/chat/abc"),
        ("Claude", "https://evil.example/chat/abc"),
        ("Claude", "https://claude.ai/login"),
        ("Claude", "https://user@claude.ai/chat/abc"),
        ("ChatGPT", "https://chatgpt.com/"),
    ):
        assert wake_all.saved_chat_url(provider, url) == ""
    assert wake_all.same_chat_url("Claude", "https://claude.ai/chat/abc?x=1", "https://claude.ai/chat/abc")
    assert not wake_all.same_chat_url("ChatGPT", "https://chatgpt.com/c/abc", "https://chatgpt.com/c/other")


class SavedChatOps:
    """A tiny UIA-shaped fake for saved/new conversation routing; no real browser or input."""

    SAVED = "https://claude.ai/chat/saved-123"

    def __init__(self, saved_state="idle", blocked_saved="", existing=False, profile="Profile 1"):
        self.saved_state = saved_state
        self.blocked_saved = blocked_saved
        self.existing = existing
        self.existing_profile = profile
        self.urls = {1: self.SAVED} if existing else {}
        self.next = 10
        self.fg = 1 if existing else 0
        self.clip = ""
        self.drafts = {}
        self.launches = []
        self.sent = []
        self.log = []

    def lock(self):
        from contextlib import nullcontext
        return nullcontext(True)

    def chrome_windows(self):
        return set(self.urls)

    def working_windows(self):
        return []

    def find_chat(self, profile_name, url):
        if self.existing and profile_name == self.existing_profile and url == self.SAVED:
            return 1
        return None

    def launch(self, profile, url):
        self.launches.append((profile, url))
        self.next += 1
        self.urls[self.next] = url
        self.fg = self.next

    def pick_new(self, new):
        return sorted(new)[-1]

    def page_url(self, hwnd):
        return self.urls.get(hwnd, "")

    def blocked(self, hwnd):
        return self.blocked_saved if self.page_url(hwnd) == self.SAVED else ""

    def chat_state(self, hwnd):
        return self.saved_state if self.page_url(hwnd) == self.SAVED else "idle"

    def composer(self, hwnd):
        return hwnd if self.page_url(hwnd) else None

    def send_ready(self, hwnd):
        return bool(self.drafts.get(hwnd, ""))

    def box_text(self, box):
        return self.drafts.get(box, "")

    def focus_box(self, box):
        pass

    def foreground(self, hwnd):
        self.fg = hwnd
        return True

    def foreground_window(self):
        return self.fg

    def set_clipboard(self, text):
        self.clip = text
        self.log.append(("clipboard", text))

    def paste(self):
        hwnd = self.fg
        self.drafts[hwnd] = self.clip
        self.log.append(("paste", hwnd))

    def enter(self):
        hwnd = self.fg
        self.sent.append((hwnd, self.drafts.get(hwnd, "")))
        self.drafts[hwnd] = ""
        self.log.append(("enter", hwnd))

    def close_popup(self, hwnd):
        self.log.append(("close-popup", hwnd))


def run_saved(target, ops, saved, context=None, mode=None):
    results = []
    for delay in wake_all.wake_steps(
        [target], "Continue, {agent}.", ops, results, ready_wait=2,
        context_by_agent={"Ann": context} if context else {}, mode_by_agent=mode or {},
        saved_chat_by_agent={"Ann": saved},
    ):
        assert delay >= 0
    return results


def test_reuses_exact_saved_chat_when_idle_and_already_open():
    target = dict(username="Ann", provider="Claude", profile_name="Profile 1",
                  profile_dir="Profile 1", url="https://claude.ai/new")
    ops = SavedChatOps(existing=True)
    result = run_saved(target, ops, {"url": SavedChatOps.SAVED, "title": "Saved work"})
    assert result == [("Ann", "started")]
    assert ops.launches == []
    assert ops.sent == [(1, "Continue, Ann.")]


def test_saved_chat_is_opened_by_link_in_the_bound_profile_when_not_already_open():
    target = dict(username="Ann", provider="Claude", profile_name="Profile 1",
                  profile_dir="Profile 1", url="https://claude.ai/new")
    ops = SavedChatOps(existing=False)
    result = run_saved(target, ops, {"url": SavedChatOps.SAVED, "title": "Saved work"})
    assert result == [("Ann", "started")]
    assert ops.launches == [("Profile 1", SavedChatOps.SAVED)]
    assert ops.sent[0][1] == "Continue, Ann."


def test_no_valid_history_falls_back_to_a_fresh_chat():
    target = dict(username="Ann", provider="Claude", profile_name="Profile 1",
                  profile_dir="Profile 1", url="https://claude.ai/new")
    ops = SavedChatOps(existing=False)
    result = run_saved(target, ops, None)
    assert result == [("Ann", "started")]
    assert ops.launches == [("Profile 1", "https://claude.ai/new")]
    assert ops.sent == [(11, "Continue, Ann.")]


@pytest.mark.parametrize("state", ["working", "reply cut off", "unsent draft", "unreadable"])
def test_saved_chat_that_is_busy_or_has_a_draft_is_never_overwritten(state):
    target = dict(username="Ann", provider="Claude", profile_name="Profile 1",
                  profile_dir="Profile 1", url="https://claude.ai/new")
    ops = SavedChatOps(saved_state=state, existing=True)
    result = run_saved(target, ops, {"url": SavedChatOps.SAVED})
    assert result and result[0][0] == "Ann"
    assert "not reused" in result[0][1] or "still working" in result[0][1]
    assert ops.sent == [] and not any(item[0] in {"paste", "enter"} for item in ops.log)


def test_context_full_chat_falls_back_to_new_chat_with_archived_link_and_transcript():
    target = dict(username="Ann", provider="Claude", profile_name="Profile 1",
                  profile_dir="Profile 1", url="https://claude.ai/new")
    ops = SavedChatOps(blocked_saved="context_limit", existing=True)
    saved = {"url": SavedChatOps.SAVED, "title": "Old project chat"}
    context = {"url": SavedChatOps.SAVED, "title": "Old project chat",
               "context": "user: keep the release plan\n\nassistant: preserve the task sequence"}
    result = run_saved(target, ops, saved, context=context)
    assert result == [("Ann", "started")]
    assert ops.launches == [("Profile 1", "https://claude.ai/new")]
    sent = ops.sent[0][1]
    assert "CONTINUATION CONTEXT FROM YOUR PREVIOUS CHAT" in sent
    assert SavedChatOps.SAVED in sent and "preserve the task sequence" in sent


def test_chatgpt_context_full_chat_falls_back_without_touching_old_conversation():
    target = dict(username="Ann", provider="ChatGPT", profile_name="Profile 1",
                  profile_dir="Profile 1", url="https://chatgpt.com/")
    ops = SavedChatOps(blocked_saved="context_limit", existing=True)
    ops.SAVED = "https://chatgpt.com/c/exhausted-context"
    ops.urls[1] = ops.SAVED
    saved = {"url": ops.SAVED, "title": "Old ChatGPT conversation"}
    context = {"url": ops.SAVED, "title": "Old ChatGPT conversation", "context": "assistant: continue in a new thread"}
    result = run_saved(target, ops, saved, context=context)
    assert result == [("Ann", "started")]
    assert ops.launches == [("Profile 1", "https://chatgpt.com/")]
    assert ops.sent[0][1].startswith("Continue, Ann.")
    assert ops.SAVED in ops.sent[0][1] and "continue in a new thread" in ops.sent[0][1]
    assert not any(item == ("paste", 1) or item == ("enter", 1) for item in ops.log)


def test_account_usage_limit_does_not_trigger_new_chat_or_account_switch():
    target = dict(username="Ann", provider="Claude", profile_name="Profile 1",
                  profile_dir="Profile 1", url="https://claude.ai/new")
    ops = SavedChatOps(blocked_saved="limit", existing=True)
    result = run_saved(target, ops, {"url": SavedChatOps.SAVED})
    assert "limit" in result[0][1]
    assert ops.launches == [] and ops.sent == []


def test_saved_chat_in_wrong_bound_profile_is_not_reused():
    target = dict(username="Ann", provider="Claude", profile_name="Profile 1",
                  profile_dir="Profile 1", url="https://claude.ai/new")
    ops = SavedChatOps(existing=True, profile="Another profile")
    result = run_saved(target, ops, {"url": SavedChatOps.SAVED})
    assert result == [("Ann", "started")]
    assert ops.launches == [("Profile 1", SavedChatOps.SAVED)]
    assert ops.sent[0][0] != 1


def test_history_for_targets_uses_agent_scoped_provider_archive(monkeypatch, tmp_path):
    from pcbridge import watch

    rows = [
        dict(username="Ann", provider="Claude", chrome_email="ann@example.com"),
        dict(username="Bo", provider="ChatGPT", chrome_email="bo@example.com"),
    ]
    targets = [
        dict(username="Ann", provider="Claude"),
        dict(username="Bo", provider="ChatGPT"),
    ]
    looked_up = []

    def latest_context(data_dir, agent_row):
        looked_up.append((data_dir, agent_row["chrome_email"], agent_row["provider"]))
        if agent_row["username"] == "Ann":
            return {"url": SavedChatOps.SAVED, "title": "Ann chat", "context": "Ann transcript"}
        return {"url": "https://claude.ai/chat/wrong-provider", "title": "wrong", "context": "wrong"}

    monkeypatch.setattr(watch, "latest_context", latest_context)
    saved, contexts = wake_all.history_for_targets(tmp_path, targets, rows)
    assert looked_up == [(tmp_path, "ann@example.com", "Claude"), (tmp_path, "bo@example.com", "ChatGPT")]
    assert set(saved) == {"Ann"} and set(contexts) == {"Ann"}
    assert saved["Ann"]["url"] == SavedChatOps.SAVED
