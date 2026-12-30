"""Fail-closed classification of provider connector setup and permission screens.

This module deliberately does not click or approve anything. It identifies the narrow
screens on which a separately approved maintenance action could be considered.
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from urllib.parse import urlsplit

AUTOMIZER = "Automizer"

_LOGIN = re.compile(r"/(?:login|log-in|signin|sign-in|auth)(?:/|$)", re.I)
_OAUTH = re.compile(r"\b(?:oauth|authorize|authorization|sign in to|connect your account)\b", re.I)
# A standalone Disconnect/Delete control can appear on an ordinary connector details page.
# Treat destructive actions as a security prompt only when the UI also presents confirmation
# language; broad OS/security permission warnings remain hard stops on their own.
_SECURITY = re.compile(
    r"\b(?:i understand and want to continue|risk warning|grant access|allow access to all|"
    r"screen recording|accessibility permission|full disk access|administrator permission|"
    r"security confirmation)\b"
    r"|\b(?:are you sure|confirm(?:ation)?|this cannot be undone|permanently)\b[\s\S]{0,120}"
    r"\b(?:delete|remove|disconnect|revoke)\b"
    r"|\b(?:delete|remove|disconnect|revoke)\b[\s\S]{0,120}"
    r"\b(?:confirm(?:ation)?|are you sure|permanently|cannot be undone|will be deleted|"
    r"will be removed|will be disconnected)\b", re.I)
_ACTION_APPROVAL = re.compile(
    r"\b(?:allow once|allow always|always allow|approve this action|wants to use|tool call|tool approval|"
    r"needs your approval|run this tool)\b", re.I)
_URL = re.compile(r"https://[^\s\"'<>]+", re.I)


def _text(value) -> str:
    if isinstance(value, (list, tuple, set)):
        value = "\n".join(str(part).strip() for part in value)
    return "\n".join(line.strip() for line in str(value or "").splitlines() if line.strip())


def _same_connector(text: str, expected_name: str, expected_url: str) -> tuple[bool, str]:
    # Require a UIA item/title that is exactly the connector name; a word inside "Automizer Clone" is not enough.
    names = re.findall(r"(?m)^\s*" + re.escape(expected_name) + r"\s*$", text, re.I)
    if not names:
        return False, "The exact connector name is not visible."
    if expected_url:
        candidates = [u.rstrip(".,);]") for u in _URL.findall(text)]
        if expected_url.rstrip("/") not in {u.rstrip("/") for u in candidates}:
            return False, "The expected Automizer server URL is not visible; identity is not verified."
    return True, "Exact connector name and server URL matched."


def classify_screen(provider: str, url: str, title: str, text, *,
                    expected_name: str = AUTOMIZER, expected_url: str = "") -> dict:
    """Classify a UIA page snapshot. Unknown or risky screens always fail closed.

    Returns {state, safe_action, reason, identity_verified}. `safe_action` is advisory only;
    the caller must still obtain owner approval before any UI change.
    """
    provider = (provider or "").strip().casefold()
    url = _text(url)
    title = _text(title)
    body = _text(text)
    whole = f"{title}\n{body}"
    path = urlsplit(url).path.casefold() if "://" in url else url.casefold()
    out = {"state": "unknown", "safe_action": "none", "reason": "Unrecognized screen; leave it untouched.",
           "identity_verified": False}
    if provider not in {"chatgpt", "claude"}:
        out["reason"] = "Provider is not recognized."
        return out
    if _LOGIN.search(path) or re.search(r"\b(?:log in|sign in) to continue\b", whole, re.I):
        out.update(state="login_required", reason="Login/authentication is required; never automate credentials.")
        return out
    if _OAUTH.search(whole):
        out.update(state="oauth_or_authorization", reason="OAuth/account authorization is separate from connector setup; owner must complete it.")
        return out
    if _SECURITY.search(whole):
        out.update(state="security_confirmation", reason="Security, destructive, or broad OS/browser permission prompt; stop for owner review.")
        return out
    claude_tools_context = (provider == "claude" and
                            ("/settings/connectors" in path or "/plugins" in path or "organization settings" in whole.casefold()) and
                            "tools" in whole.casefold())
    if _ACTION_APPROVAL.search(whole) and not claude_tools_context:
        out.update(state="action_level_approval", reason="This is an individual tool/action approval, not connector setup. Do not blanket-approve it.")
        return out

    connector_route = ((provider == "chatgpt" and ("/admin/" in path or path.startswith("/plugins") or
                        "plugins-settings" in path)) or
                       (provider == "claude" and ("/settings/connectors" in path or "/plugins" in path or
                        "organization settings" in whole.casefold())))
    if not connector_route:
        out.update(state="not_connector_settings", reason="This is an ordinary provider page, not a connector setup or tool-permission screen.")
        return out

    identity, identity_reason = _same_connector(whole, expected_name, expected_url)
    if not identity:
        out.update(state="unrelated_or_unverified_connector", reason=identity_reason)
        return out
    out["identity_verified"] = True

    labels = {x.casefold() for x in re.findall(r"[A-Za-z][A-Za-z0-9 -]{1,48}", body)}
    if provider == "chatgpt":
        admin_context = ("manage legacy apps" in whole.casefold() or "admin console" in whole.casefold()
                         or "/admin/" in path)
        refresh_visible = bool(re.search(r"\brefresh\b", whole, re.I))
        if admin_context and refresh_visible and "tool control" in whole.casefold():
            out.update(state="chatgpt_workspace_tool_control", safe_action="refresh_tools",
                       reason="Exact Automizer connector is shown in workspace tool controls with Refresh. Requires an authorized workspace admin and owner approval.")
            return out
        if refresh_visible and "plugins-settings" in path:
            out.update(state="chatgpt_legacy_or_personal_refresh", safe_action="manual_review",
                       reason="A legacy/personal refresh control is visible, but current official custom-MCP guidance documents workspace-admin refresh only. Do not assume this account/role is supported.")
            return out
        if "create as a plugin" in whole.casefold() or "add custom mcp server" in whole.casefold():
            out.update(state="connector_creation", reason="This is connector creation, not a tool refresh. Do not delete/recreate or accept setup warnings automatically.")
            return out
        out.update(state="chatgpt_connector_detail", safe_action="manual_review",
                   reason="Automizer identity is visible, but a supported workspace Refresh control was not verified.")
        return out

    claude_settings = ("/settings/connectors" in path or "/plugins" in path or "organization settings" in whole.casefold())
    if claude_settings and "tools" in whole.casefold() and re.search(r"\b(always allow|always ask|blocked)\b", whole, re.I):
        out.update(state="claude_connector_tools", safe_action="review_automizer_tools",
                   reason="Automizer-specific tool permissions are visible. Review per-tool/category controls; do not change unrelated connectors or action-level prompts.")
        return out
    if claude_settings:
        out.update(state="claude_connector_detail", safe_action="manual_review",
                   reason="Automizer connector is visible, but its Tools permission controls were not verified.")
        return out
    out.update(state="unverified_provider_screen", reason="The connector identity is visible outside a supported settings route; leave it untouched.")
    return out


def capability_guidance(provider: str, plan: str, role: str = "member") -> dict:
    """Provider-plan guidance based on documented controls; never infer a role from UI labels."""
    provider, plan, role = (provider or "").casefold(), (plan or "").casefold(), (role or "member").casefold()
    if provider == "chatgpt":
        if plan in {"free", "go", "plus", "pro", "personal"}:
            return {"supported": False, "action": "manual_fallback",
                    "reason": "Current official custom-MCP guidance lists Business and Enterprise/Edu workspaces, not personal plans. No personal-account refresh or persistent allow-all flow is assumed."}
        if plan == "business":
            allowed = role in {"admin", "owner", "workspace admin", "workspace owner"}
            return {"supported": allowed, "action": "refresh_tools" if allowed else "ask_workspace_admin",
                    "reason": "Business workspace app creation and refresh are admin/owner controlled; members must ask a workspace admin/owner."}
        if plan in {"enterprise", "edu"}:
            allowed = role in {"admin", "owner", "app manager", "workspace app manager", "mcp app manager"}
            return {"supported": allowed, "action": "refresh_tools" if allowed else "request_rbac",
                    "reason": "Enterprise/Edu admins/owners manage apps; an authorized member needs the workspace RBAC permission to create/manage custom MCP apps."}
        return {"supported": False, "action": "manual_fallback", "reason": "Unknown ChatGPT plan; do not infer custom-MCP support."}
    if provider == "claude":
        if plan in {"free", "pro", "max", "ultra", "personal"}:
            return {"supported": True, "action": "per_action_approval",
                    "reason": "Remote MCP connectors are supported, but the documented persistent connector Tools controls are organization-level. Review each action approval; do not treat Allow always as a global connector setting."}
        if plan in {"team", "enterprise"}:
            allowed = role in {"owner", "primary owner", "admin", "custom role: manage access to libraries"}
            return {"supported": allowed, "action": "organization_tools_settings" if allowed else "ask_organization_owner",
                    "reason": "Organization Settings > Connectors > Tools provides category/per-tool controls; connector creation and management depend on organization role."}
        return {"supported": False, "action": "manual_fallback", "reason": "Unknown Claude plan; do not infer persistent connector permission controls."}
    return {"supported": False, "action": "manual_fallback", "reason": "Unknown provider; no connector action is safe."}


def refresh_action(snapshot: dict, buttons: list[tuple], press) -> dict:
    """Press one exact Refresh control only on a previously verified ChatGPT workspace tool-control page."""
    if snapshot.get("state") != "chatgpt_workspace_tool_control" or not snapshot.get("identity_verified"):
        return {"state": "manual_required", "reason": "The exact Automizer workspace tool-control screen was not verified."}
    matches = [(element, enabled) for element, name, enabled in buttons if (name or "").strip().casefold() == "refresh"]
    if len(matches) != 1 or not matches[0][1]:
        return {"state": "manual_required", "reason": "Expected exactly one enabled Refresh control; the page may have changed."}
    if not press(matches[0][0]):
        return {"state": "refresh_failed", "reason": "The verified Refresh control could not be invoked."}
    return {"state": "refresh_requested", "reason": "Refresh was invoked on the verified Automizer workspace tool-control page; review the provider's result."}


def refresh_chatgpt_tools(username: str, expected_url: str = "") -> dict:
    """Refresh one existing ChatGPT workspace app, only on a currently open exact Automizer admin page."""
    from . import automation, chrome_profiles, reconnect

    expected_url = expected_url or reconnect.configured_url()
    target = [row for row in reconnect.agents() if row[3].casefold() == username.casefold() and row[2] == "chatgpt"]
    if len(target) != 1:
        return {"state": "manual_required", "reason": "Specify one exact bound ChatGPT agent username."}
    folder, profile_name, _, _ = target[0]
    profile = next((p for p in chrome_profiles.load_chrome_profiles() if p["dir"].casefold() == folder.casefold()), None)
    if not profile:
        return {"state": "manual_required", "reason": "The agent's bound Chrome profile is not present in Chrome Local State."}
    chrome = automation.Chrome()
    windows = [(hwnd, chrome.window_name(hwnd)) for hwnd in automation.chrome_windows()]
    handles = chrome_profiles.windows_in_profile(windows, profile)
    if not handles:
        return {"state": "manual_required", "reason": "No open window exists for the selected agent profile; dry-run inspection never opens one."}
    with chrome.com():
        for hwnd in handles:
            for doc, url in chrome.documents(hwnd):
                try:
                    title = doc.CurrentName or ""
                except Exception:
                    title = ""
                buttons = chrome.buttons(doc)
                body = chrome.words(doc) + "\n" + chrome.text(doc) + "\n" + "\n".join(name for _, name, _ in buttons)
                snapshot = classify_screen("chatgpt", url, title, body, expected_url=expected_url)
                if snapshot["state"] != "chatgpt_workspace_tool_control":
                    continue
                return refresh_action(snapshot, buttons, chrome.press)
    return {"state": "manual_required", "reason": "No verified Automizer workspace Tool control page is open in the selected profile. Open that page manually and rerun dry-run."}


def inspect_bound_profiles(expected_url: str = "") -> list[dict]:
    """Read-only UIA scan of currently open provider tabs in profiles bound to Automizer agents.

    Never opens a window, changes focus, clicks, types, or returns the connector URL.
    """
    from . import automation, chrome_profiles, reconnect

    expected_url = expected_url or reconnect.configured_url()
    bound = reconnect.agents()
    profiles = {p["dir"].casefold(): p for p in chrome_profiles.load_chrome_profiles()}
    chrome = automation.Chrome()
    windows = [(hwnd, chrome.window_name(hwnd)) for hwnd in automation.chrome_windows()]
    report = []
    seen = set()

    def add(row):
        key = (row.get("profile"), row.get("provider"), row.get("state"), row.get("safe_action"))
        if key not in seen:
            seen.add(key)
            report.append(row)

    with chrome.com():
        for folder, profile_name, provider, username in bound:
            profile = profiles.get(folder.casefold())
            if not profile:
                add({"profile": profile_name or folder, "agent": username, "provider": provider,
                               "state": "profile_unresolved", "safe_action": "none",
                               "reason": "The bound Chrome profile is not present in Chrome Local State."})
                continue
            handles = chrome_profiles.windows_in_profile(windows, profile)
            if not handles:
                add({"profile": profile_name or profile["name"], "agent": username, "provider": provider,
                               "state": "no_open_window", "safe_action": "none",
                               "reason": "No currently open Chrome window belongs to this bound profile."})
                continue
            seen_page = False
            for hwnd in handles:
                for doc, url in chrome.documents(hwnd):
                    seen_page = True
                    try:
                        title = doc.CurrentName or ""
                    except Exception:
                        title = ""
                    try:
                        buttons = chrome.buttons(doc)
                        content = chrome.words(doc) + "\n" + chrome.text(doc) + "\n" + "\n".join(name for _, name, _ in buttons)
                    except Exception:
                        content = ""
                    result = classify_screen(provider, url, title, content, expected_url=expected_url)
                    add({"profile": profile_name or profile["name"], "agent": username, "provider": provider,
                                   **result})
            if not seen_page:
                add({"profile": profile_name or profile["name"], "agent": username, "provider": provider,
                               "state": "no_provider_page", "safe_action": "none",
                               "reason": "No Claude or ChatGPT page is currently exposed to UI Automation in this profile."})
    return report


def write_profile_log(report: list[dict], path: Path | None = None) -> None:
    """Append a per-profile result without storing connector URLs, page text, or credentials."""
    path = path or (Path.home() / ".automizer" / "connector-maintenance.log")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            for row in report:
                f.write("\t".join((time.strftime("%Y-%m-%d %H:%M:%S"), row.get("provider", ""),
                                  row.get("profile", ""), row.get("agent", ""), row.get("state", ""),
                                  row.get("safe_action", "none"))) + "\n")
    except (OSError, UnicodeError):
        pass
