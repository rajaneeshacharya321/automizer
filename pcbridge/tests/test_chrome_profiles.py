import json

from pcbridge import chrome_profiles as cp
from pcbridge.agents import AgentHub
from pcbridge.backends.dry import DryBackend


def local_state(tmp_path, cache):
    path = tmp_path / "Local State"
    path.write_text(json.dumps({"profile": {"info_cache": cache}}), encoding="utf-8")
    return path


CACHE = {
    "Profile 13": {"name": "Rajaneesh", "user_name": "rajaneeshacharya4@gmail.com"},
    "Default": {"name": "Main", "user_name": "main@example.com"},
    "Profile 2": {"name": "Work", "user_name": ""},
}


def test_profile_name_from_window_name():
    assert cp.profile_from_window_name("Chat - Claude - Google Chrome - Rajaneesh") == "Rajaneesh"
    assert cp.profile_from_window_name("Chat - Claude - Google Chrome") == ""
    assert cp.profile_from_window_name("Notepad") is None
    assert cp.profile_from_window_name("") is None


def test_loads_profiles_in_chrome_order(tmp_path):
    rows = cp.load_chrome_profiles(local_state(tmp_path, CACHE))
    assert [r["dir"] for r in rows] == ["Default", "Profile 2", "Profile 13"]
    assert rows[2] == {"dir": "Profile 13", "name": "Rajaneesh", "email": "rajaneeshacharya4@gmail.com"}


def test_missing_or_broken_local_state_gives_empty_list(tmp_path):
    assert cp.load_chrome_profiles(tmp_path / "nope") == []
    bad = tmp_path / "Local State"
    bad.write_text("{not json", encoding="utf-8")
    assert cp.load_chrome_profiles(bad) == []


def test_resolve_profile_by_folder_name_and_ambiguity():
    rows = [{"dir": "Default", "name": "Main", "email": ""}, {"dir": "Profile 1", "name": "Twin", "email": ""},
            {"dir": "Profile 2", "name": "Twin", "email": ""}]
    assert cp.resolve_profile(rows, folder="profile 1")[0]["dir"] == "Profile 1"
    assert cp.resolve_profile(rows, name="main")[0]["dir"] == "Default"
    hit, problem = cp.resolve_profile(rows, name="Twin")
    assert hit is None and "Profile 1" in problem and "Profile 2" in problem
    assert cp.resolve_profile(rows, name="Nobody")[0] is None
    assert cp.resolve_profile(rows)[0] is None
    assert cp.resolve_profile(rows[:1])[0]["dir"] == "Default"


def test_dry_backend_reports_profile_in_window_name():
    backend = DryBackend()
    assert cp.profile_from_window_name(backend.window_accessible_name(100)) == "Rajaneesh"
    assert cp.profile_from_window_name(backend.window_accessible_name(200)) is None


def test_binding_is_extra_identification_and_survives_restart(tmp_path):
    hub = AgentHub(tmp_path)
    hub.register("AgentAlpha", "a-strong-password-123", "Claude")
    hub.register("AgentBeta", "another-strong-password-456", "ChatGPT")
    alpha = hub.login("AgentAlpha", "a-strong-password-123")
    profile = {"dir": "Profile 13", "name": "Rajaneesh", "email": "rajaneeshacharya4@gmail.com"}
    bound = hub.bind_chrome_profile(alpha, profile)
    assert bound["chrome_profile_dir"] == "Profile 13" and bound["chrome_email"] == "rajaneeshacharya4@gmail.com"
    hub.owner_bind_chrome_profile("agentbeta", profile)  # two AIs can share one profile
    assert [a["username"] for a in hub.agents_in_profile("profile 13")] == ["AgentAlpha", "AgentBeta"]
    assert hub.agents_in_profile("Default") == []
    again = AgentHub(tmp_path)
    assert {a["username"]: a["chrome_profile_name"] for a in again.roster()} == {"AgentAlpha": "Rajaneesh", "AgentBeta": "Rajaneesh"}
    assert hub.unbind_chrome_profile(alpha)["chrome_profile_dir"] == ""
    assert [a["username"] for a in hub.agents_in_profile("Profile 13")] == ["AgentBeta"]


def test_limit_roster_shows_which_profile_the_limited_ai_was_in(tmp_path):
    hub = AgentHub(tmp_path)
    hub.register("AgentAlpha", "a-strong-password-123", "Claude")
    alpha = hub.login("AgentAlpha", "a-strong-password-123")
    hub.bind_chrome_profile(alpha, {"dir": "Profile 13", "name": "Rajaneesh", "email": "r@example.com"})
    hub.set_status(alpha, "limited", "Usage limit", "2026-12-19T19:15")
    row = hub.roster()[0]
    assert row["limited"] is True and row["chrome_profile_dir"] == "Profile 13"


def test_switch_plan_helpers():
    profiles = [{"dir": "Default", "name": "Main", "email": ""}, {"dir": "Profile 13", "name": "Rajaneesh", "email": "r@example.com"},
                {"dir": "Profile 14", "name": "Spare", "email": ""}]
    agents = [{"username": "A", "chrome_profile_dir": "profile 13"}, {"username": "B", "chrome_profile_dir": ""}]
    assert [p["dir"] for p in cp.free_profiles(profiles, agents)] == ["Default", "Profile 14"]
    wins = [(1, "Claude - Google Chrome - Rajaneesh"), (2, "Claude - Google Chrome - Spare"), (3, "Notepad"), (4, "x - Google Chrome")]
    assert cp.windows_in_profile(wins, profiles[1]) == [1]
    assert cp.windows_in_profile(wins, {"dir": "Default", "name": ""}) == []
    assert cp.open_command("Profile 14", "https://claude.ai") == 'chrome.exe --profile-directory="Profile 14" https://claude.ai'


def test_real_chrome_name_with_account_and_profile_name():
    assert cp.profile_from_window_name("Chat - Claude - Google Chrome - Rajaneesh (Rajaneesh 2)") == "Rajaneesh 2"
    assert cp.profile_from_window_name("Chat - Claude - Google Chrome - Rajaneesh") == "Rajaneesh"
