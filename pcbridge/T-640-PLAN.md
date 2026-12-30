# T-640 — trusted connector tool refresh and permission setup assistant

## Task boundary
- Automizer PCBridge only. Preserve all existing dirty files from concurrent work: `README.md`, `HANDOVER.md`, `pcbridge/overlay/app.py`, `pcbridge/overlay/shortcuts.py`, `pcbridge/tools/__init__.py`, untracked `reconnect_connectors.py`, `reconnect_report.txt`, and the untracked `system_*` modules/startup files.
- Do not open or change provider pages during implementation; no live profile actions, approvals, connector deletion/recreation, login/OAuth, or permission grants without a separately approved live run.
- No PCBridge/ngrok restart, no push. Write tests using synthetic UIA fixtures and explicit dry-run.

## Baseline findings
- Existing `pcbridge/reconnect.py` is a legacy remove-and-recreate workflow. It navigates to broad plugin routes, deletes any matching `Automizer` entry, creates a new connector, and clicks a ChatGPT risk acknowledgement. This is not a safe refresh-only workflow and must not be reused as an automatic permission grant.
- Existing `reconnect_connectors.py` and `reconnect_report.txt` are untracked; ownership is unknown, so leave them untouched.
- `pcbridge/tools/automation.py` has an existing reconnect tool that invokes the legacy runner. Do not change it until the safe replacement contract is clear.
- Existing dirty `pcbridge/tools/__init__.py` belongs to concurrent system-tool work; do not edit it. New tool registration must be coordinated or added through a clean owned module only after inspecting registration boundaries.

## Provider capability research (30 Dec 2026)
- OpenAI Help Center says custom remote MCP apps are available on ChatGPT Business and Enterprise/Edu web; Business creation/publishing is restricted to admins/owners; Enterprise/Edu can grant create permission via RBAC. Business and Enterprise/Edu admins can refresh an existing published app's tool list if they can manage it and the server connection is valid. Enterprise/Edu adds per-tool controls and workspace access controls. Personal Free/Plus/Pro accounts are not listed as supported for custom MCP app creation/refresh in this official guidance.
- Anthropic Help Center says remote MCP custom connectors are available on Free, Pro, Max, Ultra, Team and Enterprise; Free is limited to one custom connector. Personal users can add/connect their own custom connector, while Team/Enterprise org permissions govern who may add connectors. Claude recommends reviewing tool permissions and only using "Allow always" for a trusted server/tool; org-level connector Tools controls are separate from per-action approvals.
- Therefore never infer that a provider action prompt means a connector setup permission. Distinguish app/connector setup, per-tool invocation approval, OAuth/login, destructive/security warnings and unrelated app prompts. Do not click "Allow always" or "Enable all tools" globally.

## Implementation plan
1. Inspect current UIA primitives, Chrome profile mapping, task/action approval patterns and tests; map the exact supported screens and exact control labels available in source.
2. Define a fail-closed parser/state machine for provider, account capability, exact Automizer identity/server URL, page type, tool list/refresh controls, and prompt category. Ambiguous or unexpected screens return `manual_required` without clicking.
3. Add a pure parser with positive/negative fixtures. Ensure action-level approvals, OAuth/login, destructive confirmations, broad OS/browser permissions, and non-Automizer connectors are always classified as stop/manual.
4. Add an explicit dry-run-first maintenance runner that can only refresh a verified existing Automizer tool list where the provider exposes a documented supported control and the caller has the required role. No connector removal/recreation and no blanket allow-all. Log per-profile outcomes without secrets.
5. Add per-profile permission/setup report and least-manual fallback messages for unsupported personal plans, missing admin role, missing Refresh control, invalid connection, or Claude UI that only exposes per-action approvals.
6. Integrate through a dedicated tool only if the clean tool-registration boundary permits it without touching another agent's dirty `tools/__init__.py`; otherwise document the exact owner handoff required.
7. Run focused parser/UIA tests, full PCBridge tests, py_compile, diff checks; commit only exact owned paths. No real provider interaction or restart.

## Acceptance gates
- No generic or substring-only app matching; require exact Automizer name plus expected server URL/identity.
- No deletion/recreation or blanket permission grant.
- Every unknown/changed screen fails closed.
- Dry-run produces a per-profile report without touching provider UI.
- Tool refresh only occurs on a documented supported provider screen and with verified permission; unsupported plans/roles get a truthful manual fallback.
- Synthetic positive/negative tests prove setup prompts are distinct from action approvals, OAuth, security/destructive confirmations and unrelated apps.
