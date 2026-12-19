from types import SimpleNamespace

from pcbridge import limit_switch as ls

PROFILES = [
    {"dir": "Default", "name": "Main", "email": "main@example.com"},
    {"dir": "Profile 1", "name": "Alpha", "email": "alpha@example.com"},
    {"dir": "Profile 2", "name": "NoLogin", "email": ""},
    {"dir": "Profile 3", "name": "Spare", "email": "spare@example.com"},
]
ROSTER = [{"username": "A", "chrome_profile_dir": "Profile 1"}, {"username": "B", "chrome_profile_dir": "Default"}]
LIMITED = {"id": "x1", "username": "A", "provider": "Claude", "chrome_profile_dir": "Profile 1"}


def make(tmp_path, launched, chrome="C:/chrome.exe", profiles=PROFILES, clock=None):
    return ls.LimitSwitch(tmp_path, launch=lambda *a: launched.append(a), chrome=lambda: chrome,
                          load_profiles=lambda: profiles, clock=clock or (lambda: 1000.0))


def test_picks_first_signed_in_profile_nobody_uses():
    assert ls.pick_profile(PROFILES, ROSTER, "Profile 1")["dir"] == "Profile 3"
    assert ls.pick_profile(PROFILES, [], "Default")["dir"] == "Profile 1"   # never the limited AI's own profile
    assert ls.pick_profile([PROFILES[2]], []) is None                       # a profile with no Google account is skipped


def test_start_page_by_provider():
    assert ls.start_page("Claude") == "https://claude.ai/new"
    assert ls.start_page("ChatGPT") == "https://chatgpt.com/"
    assert ls.start_page("something else") == ""


def test_new_window_is_for_a_different_provider_than_the_limited_one():
    assert ls.handoff_page("Claude", []) == "https://chatgpt.com/"
    assert ls.handoff_page("ChatGPT", []) == "https://claude.ai/new"
    # prefers a provider that a registered agent which is not limited uses
    roster = [{"provider": "Claude", "status": "limited"}, {"provider": "Gemini", "status": "available"}]
    assert ls.handoff_page("Claude", roster) == "https://gemini.google.com/app"
    assert ls.handoff_page("Claude", [{"provider": "Gemini", "status": "limited"}]) == "https://chatgpt.com/"


def test_opens_one_window_in_a_free_profile(tmp_path):
    launched = []
    result = make(tmp_path, launched).on_limited(LIMITED, ROSTER)
    assert result["opened"] is True and result["profile"] == "Profile 3"
    assert launched == [("C:/chrome.exe", "Profile 3", "https://chatgpt.com/")]   # Claude hit its limit: hand off to another provider
    assert "Nothing was closed" in result["message"] and "chatgpt.com" in result["message"]


def test_cooldown_stops_repeat_windows_for_the_same_agent(tmp_path):
    launched, now = [], [1000.0]
    switch = make(tmp_path, launched, clock=lambda: now[0])
    switch.on_limited(LIMITED, ROSTER)
    assert switch.on_limited(LIMITED, ROSTER)["opened"] is False
    now[0] += ls.COOLDOWN_SECONDS + 1
    assert switch.on_limited(LIMITED, ROSTER)["opened"] is True
    assert len(launched) == 2


def test_can_be_switched_off_and_the_choice_is_saved(tmp_path):
    launched = []
    switch = make(tmp_path, launched)
    assert switch.enabled is True
    switch.set_enabled(False)
    assert make(tmp_path, launched).enabled is False
    assert switch.on_limited(LIMITED, ROSTER) == {"opened": False, "message": "", "profile": ""}
    assert launched == []


def test_reports_instead_of_opening_when_chrome_or_a_free_profile_is_missing(tmp_path):
    launched = []
    assert "Chrome was not found" in make(tmp_path, launched, chrome=None).on_limited(LIMITED, ROSTER)["message"]
    full = ROSTER + [{"username": "C", "chrome_profile_dir": "Profile 3"}]
    assert "never-open list" in make(tmp_path, launched).on_limited(LIMITED, full)["message"]
    assert launched == []


def test_never_open_list_is_skipped_saved_and_keeps_the_on_off_choice(tmp_path):
    assert ls.pick_profile(PROFILES, [], "", ["Default", "profile 1"])["dir"] == "Profile 3"   # case-insensitive folder match
    launched = []
    switch = make(tmp_path, launched)
    assert switch.excluded == []
    switch.set_excluded(["Profile 3", " profile 3 ", "", "Default"])
    switch.set_enabled(False)
    again = make(tmp_path, launched)
    assert again.excluded == ["Profile 3", "Default"] and again.enabled is False   # saving one setting keeps the other
    again.set_enabled(True)
    assert again.on_limited(LIMITED, ROSTER)["opened"] is False                      # Profile 3 was the only free one and is excluded
    assert "never-open list" in again.on_limited({**LIMITED, "id": "x2"}, ROSTER)["message"]
    again.set_excluded([])
    assert again.on_limited({**LIMITED, "id": "x3"}, ROSTER)["profile"] == "Profile 3"
    assert len(launched) == 1


def test_a_failed_launch_does_not_raise(tmp_path):
    def boom(*a):
        raise OSError("blocked")
    switch = ls.LimitSwitch(tmp_path, launch=boom, chrome=lambda: "C:/chrome.exe", load_profiles=lambda: PROFILES)
    result = switch.on_limited(LIMITED, ROSTER)
    assert result["opened"] is False and "blocked" in result["message"]


def test_launch_uses_a_plain_argument_list_and_never_a_close_command(monkeypatch):
    seen = {}
    monkeypatch.setattr(ls.subprocess, "Popen", lambda argv, **kw: seen.update(argv=argv))
    ls.launch_window("C:/chrome.exe", "Profile 3", "https://chatgpt.com/")
    assert seen["argv"] == ["C:/chrome.exe", "--profile-directory=Profile 3", "--new-window", "https://chatgpt.com/"]


def test_handle_limit_tells_the_overlay_and_the_audit_log(tmp_path):
    events, audits = [], []
    hub = SimpleNamespace(roster=lambda: ROSTER)
    ctx = SimpleNamespace(agents=hub, limit_switch=make(tmp_path, []),
                          bus=SimpleNamespace(publish=lambda kind, **kw: events.append((kind, kw))),
                          safety=SimpleNamespace(audit=lambda name, **kw: audits.append((name, kw))))
    result = ls.handle_limit(ctx, LIMITED)
    assert result["opened"] is True
    assert events[0][0] == "limit_switch" and events[0][1]["opened"] is True and "Profile 3" in events[0][1]["message"]
    assert audits[0][0] == "limit_window"
