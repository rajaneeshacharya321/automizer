# T-640 live inspection and classifier regression evidence

## Live own-profile inspection (2026-12-30)
- Profile: the owner's own bound Chrome profile `Default` / `Rajaneesh 72`, agent `Rajaneesh72-ChatGPT`.
- Preserved the pre-existing browser tabs by opening ChatGPT in a new tab.
- Navigated Settings > Plugins > Automizer. The page identifies the exact Automizer plugin and displays a permission setting currently reading `Allow all`, a separate `Disconnect` control, and a `Refresh tools` control.
- No permission setting was changed. Neither `Disconnect` nor `Refresh tools` was clicked. No OAuth/login, broad OS/browser permission, or action-level approval was accepted.
- Read-only local UI Automation/classifier run was scoped to the single own agent and the one open window in its bound profile. It returned `chatgpt_legacy_or_personal_refresh`, `manual_review`, `identity_verified=True`.
- The settings page is a personal/legacy Plugins route (`/settings/plugins-settings/...`), not the workspace Admin Console > Plugins > Manage Legacy Apps > Tool control path. The official OpenAI guide documents custom MCP connections and tool refresh for Business and Enterprise/Edu workspace administrators/owners with permission to manage the app. The presence of a legacy/personal UI control is not sufficient to infer that workspace refresh is supported for this profile.
- No other agent's profile/window was opened or scanned.

## Defect found and fixed
- Before the fix, the real own-profile page classified as `security_confirmation`.
- Root cause: the security regex treated the page's ordinary standalone `Disconnect` button as if the browser were displaying a destructive confirmation prompt.
- Updated `_SECURITY` so destructive verbs such as disconnect/remove/delete/revoke require confirmation-context language; explicit risk, security, and broad-permission warnings remain fail-closed.
- Added regression tests:
  - A connector detail page containing a standalone `Disconnect` control and `Refresh tools` classifies as legacy/personal manual review.
  - An explicit `Are you sure you want to disconnect this connector?` prompt still classifies as `security_confirmation`.
  - Existing multi-line `Delete app` + `Confirm` warning fixture remains blocked.

## Verification
- `.venv\\Scripts\\python.exe -m pytest -q tests/test_connector_maintenance.py tests/test_automation.py`: **38 passed**, exit 0.
- `.venv\\Scripts\\python.exe -m py_compile pcbridge/connector_maintenance.py tests/test_connector_maintenance.py`: passed.
- Scoped `git diff --check` for the classifier, test and evidence-plan files: passed (Git only emitted line-ending normalization warnings).
- Re-ran the read-only live own-profile classifier after the fix: `chatgpt_legacy_or_personal_refresh`, `manual_review`, exact connector identity verified.

## Scope left unchanged
- The `Refresh tools` control was observed but not invoked during the read-only live check.
- The permission value was already `Allow all`; it was not changed.
- No connector disconnect/reconnect, account login, OAuth, provider action approval, other-agent profile inspection, or PCBridge restart was performed.
- `pcbridge/HANDOVER.md` and other unrelated dirty paths belong to another workstream and remain unstaged/untouched.
