# T-640 live-check follow-up plan — legacy Automizer plugin page

## Scope and ownership
- Task: T-640, Automizer connector maintenance.
- Live inspection was performed only in the owner's own bound Chrome profile `Default` (`Rajaneesh72-ChatGPT`). No other agent profile was opened or inspected.
- Opened ChatGPT settings in a new tab; existing tabs were not closed.
- The page is the personal/legacy `/settings/plugins-settings/...` plugin detail screen for the exact Automizer connector. It visibly contains a Disconnect control, a permission setting currently displaying `Allow all`, and a `Refresh tools` control.
- No permission value was changed, no refresh was clicked, and no disconnect action was taken.
- Existing unrelated dirty files, including `pcbridge/HANDOVER.md`, remain protected.

## Finding
- The live UIA classifier returned `security_confirmation` for this ordinary plugin detail page.
- Root cause: `_SECURITY` matched the standalone `Disconnect` button label as though it were an active destructive confirmation prompt. The page does not show a confirmation dialog.
- This is a false-positive classification bug; it masks the expected personal/legacy plugin state and prevents the assistant from explaining the safe manual fallback.

## Change and tests
- Narrow destructive-word detection to confirmation-context wording, while retaining hard stops for explicit risk/security prompts and broad permissions.
- Add a regression fixture where a normal connector detail screen includes a standalone `Disconnect` control and `Refresh tools`; it must classify as a legacy/personal connector page with manual review only.
- Add/retain a positive fixture for a genuine confirmation prompt such as `Are you sure you want to disconnect this connector?` and explicit security prompts.
- The implementation will still never invoke the legacy page's Refresh control, Disconnect, or permission setting automatically.

## Verification and integration
- Run `tests/test_connector_maintenance.py` and related connector/parser tests.
- Re-run the real own-profile classifier read-only after patch; verify state is `chatgpt_legacy_or_personal_refresh`, `safe_action=manual_review`, exact identity verified.
- No browser clicks or state changes after the inspection; no other profile inspection.
- Commit only the classifier, its test file, this plan, and its evidence note. Push the owned commit; do not stage unrelated dirty paths.
