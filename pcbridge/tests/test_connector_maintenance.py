from pcbridge.connector_maintenance import capability_guidance, classify_screen, refresh_action, write_profile_log


URL = "https://automizer.example/mcp"


def test_chatgpt_workspace_refresh_requires_exact_automizer_identity_and_admin_control():
    result = classify_screen(
        "chatgpt", "https://chatgpt.com/admin/plugins/123", "Manage Legacy Apps",
        ["Enabled", "Automizer", URL, "Tool control", "Refresh"], expected_url=URL,
    )
    assert result["state"] == "chatgpt_workspace_tool_control"
    assert result["safe_action"] == "refresh_tools"
    assert result["identity_verified"] is True


def test_chatgpt_personal_or_legacy_refresh_is_manual_not_automatic():
    result = classify_screen(
        "chatgpt", "https://chatgpt.com/settings/plugins-settings", "Automizer",
        ["Automizer", URL, "Refresh tools"], expected_url=URL,
    )
    assert result["state"] == "chatgpt_legacy_or_personal_refresh"
    assert result["safe_action"] == "manual_review"


def test_chatgpt_legacy_detail_with_disconnect_button_is_not_a_security_prompt():
    result = classify_screen(
        "chatgpt", "https://chatgpt.com/settings/plugins-settings/plugin_123", "Automizer",
        ["Automizer", URL, "Permission", "Allow all", "Disconnect", "Refresh tools"],
        expected_url=URL,
    )
    assert result["state"] == "chatgpt_legacy_or_personal_refresh"
    assert result["safe_action"] == "manual_review"
    assert result["identity_verified"] is True


def test_destructive_connector_confirmation_still_fails_closed():
    result = classify_screen(
        "chatgpt", "https://chatgpt.com/settings/plugins-settings/plugin_123", "Automizer",
        ["Are you sure you want to disconnect this connector?"],
        expected_url=URL,
    )
    assert result["state"] == "security_confirmation"
    assert result["safe_action"] == "none"


def test_claude_connector_tools_page_is_not_misread_as_action_approval():
    result = classify_screen(
        "claude", "https://claude.ai/settings/connectors/automizer", "Automizer",
        ["Automizer", URL, "Tools", "Read-only tools", "Always allow", "Always ask", "Blocked"],
        expected_url=URL,
    )
    assert result["state"] == "claude_connector_tools"
    assert result["safe_action"] == "review_automizer_tools"


def test_action_level_approval_is_distinct_from_connector_permission_settings():
    result = classify_screen(
        "claude", "https://claude.ai/chat/123", "Claude",
        ["Automizer", "Allow always", "wants to use update_task"], expected_url=URL,
    )
    assert result["state"] == "action_level_approval"
    assert result["safe_action"] == "none"


def test_oauth_login_security_and_destructive_prompts_fail_closed():
    cases = [
        ("https://claude.ai/login", "Claude", ["Sign in to continue"], "login_required"),
        ("https://claude.ai/settings/connectors", "Automizer", ["OAuth", "Authorize Automizer"], "oauth_or_authorization"),
        ("https://chatgpt.com/plugins", "Automizer", ["I understand and want to continue"], "security_confirmation"),
        ("https://chatgpt.com/admin/plugins/123", "Automizer", ["Delete app", "Confirm"], "security_confirmation"),
    ]
    for url, title, words, expected in cases:
        result = classify_screen("chatgpt" if "chatgpt" in url else "claude", url, title, words,
                                 expected_url=URL)
        assert result["state"] == expected
        assert result["safe_action"] == "none"


def test_unrelated_or_ambiguous_connector_never_gets_a_safe_action():
    other_name = classify_screen(
        "chatgpt", "https://chatgpt.com/admin/plugins/123", "Manage Legacy Apps",
        ["Automizer Clone", URL, "Tool control", "Refresh"], expected_url=URL,
    )
    wrong_url = classify_screen(
        "chatgpt", "https://chatgpt.com/admin/plugins/123", "Manage Legacy Apps",
        ["Automizer", "https://other.example/mcp", "Tool control", "Refresh"], expected_url=URL,
    )
    assert other_name["state"] == "unrelated_or_unverified_connector"
    assert wrong_url["state"] == "unrelated_or_unverified_connector"
    assert other_name["safe_action"] == wrong_url["safe_action"] == "none"


def test_refresh_action_only_invokes_one_enabled_exact_refresh_on_verified_page():
    clicked = []
    verified = {"state": "chatgpt_workspace_tool_control", "identity_verified": True}
    result = refresh_action(verified, [("refresh-id", "Refresh", True)], lambda element: clicked.append(element) or True)
    assert result["state"] == "refresh_requested"
    assert clicked == ["refresh-id"]


def test_refresh_action_fails_closed_on_unknown_page_duplicate_or_disabled_button():
    clicked = []
    for snapshot, buttons in (
        ({"state": "chatgpt_connector_detail", "identity_verified": True}, [("x", "Refresh", True)]),
        ({"state": "chatgpt_workspace_tool_control", "identity_verified": False}, [("x", "Refresh", True)]),
        ({"state": "chatgpt_workspace_tool_control", "identity_verified": True}, [("x", "Refresh", True), ("y", "Refresh", True)]),
        ({"state": "chatgpt_workspace_tool_control", "identity_verified": True}, [("x", "Refresh", False)]),
    ):
        assert refresh_action(snapshot, buttons, clicked.append)["state"] == "manual_required"
    assert clicked == []


def test_profile_log_records_outcomes_without_urls_or_page_content(tmp_path):
    path = tmp_path / "connector-maintenance.log"
    write_profile_log([{
        "profile": "Agent Profile", "agent": "Rajaneesh1-ChatGPT", "provider": "chatgpt",
        "state": "chatgpt_workspace_tool_control", "safe_action": "refresh_tools",
        "reason": "Exact connector identity matched.",
    }], path)
    saved = path.read_text(encoding="utf-8")
    assert "Agent Profile" in saved and "refresh_tools" in saved
    assert URL not in saved and "reason" not in saved


def test_chatgpt_personal_plans_do_not_assume_custom_mcp_refresh_support():
    for plan in ("Free", "Go", "Plus", "Pro"):
        result = capability_guidance("chatgpt", plan, "owner")
        assert result["supported"] is False
        assert result["action"] == "manual_fallback"


def test_chatgpt_workspace_refresh_requires_the_right_role():
    assert capability_guidance("chatgpt", "Business", "member")["action"] == "ask_workspace_admin"
    assert capability_guidance("chatgpt", "Business", "owner")["action"] == "refresh_tools"
    assert capability_guidance("chatgpt", "Enterprise", "member")["action"] == "request_rbac"
    assert capability_guidance("chatgpt", "Edu", "authorized developer")["action"] == "request_rbac"
    assert capability_guidance("chatgpt", "Edu", "app manager")["action"] == "refresh_tools"


def test_claude_personal_tool_approval_is_not_global_persistent_permission():
    result = capability_guidance("claude", "Pro", "owner")
    assert result["supported"] is True
    assert result["action"] == "per_action_approval"
    assert "Allow always" in result["reason"]


def test_claude_org_tool_controls_require_an_eligible_role():
    assert capability_guidance("claude", "Team", "member")["action"] == "ask_organization_owner"
    assert capability_guidance("claude", "Enterprise", "admin")["action"] == "organization_tools_settings"
