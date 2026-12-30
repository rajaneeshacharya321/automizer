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
