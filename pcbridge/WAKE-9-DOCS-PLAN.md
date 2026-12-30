# WAKE-9 documentation verification plan

## Scope
Complete the queued WAKE-9 documentation task without changing wake behavior, provider tabs, shared server processes, or live agent chats.

## Ownership / baseline
- `README.md` already has a Waking agents section and a detailed Agent Watch section. Its only current uncommitted diff is a separate Windows system-control section; preserve that change and append/edit only the wake section if a real gap is found.
- `pcbridge/tools/automation.py` is currently clean and owns the MCP tool descriptions for `wake_agents`, `wake_status`, and `chats_status`.
- `pcbridge/server.py` owns the MCP server-level `INSTRUCTIONS`/`instructions(cfg)` text; inspect before adding the agent hint.
- `WAKE_PLAN.md` records WAKE-9 as done, but the shared task remains open, so verify the current text and make a narrowly scoped documentation-only follow-up if needed.
- Do not touch dirty `pcbridge/tools/__init__.py` or other PCBridge files belonging to concurrent work.

## Steps
1. Inspect `pcbridge/server.py` instruction text and the exact wake/chats behavior in current code.
2. Improve tool docstrings and the server hint so agents prefer `chats_status` / `wake_status` to screenshots, understand read-only visibility and limitations, and do not send or reuse chats outside the owner-approved new-chat wake flow.
3. Update only the existing wake section in README if the wording is materially incomplete; preserve the unrelated dirty Windows system-control addition.
4. Run focused documentation/tool tests and the full PCBridge pytest suite if runtime permits; inspect the explicit diff and commit only owned files.
5. Update WAKE_PLAN.md and task T-618 with exact evidence. No server restart, real provider interaction, or push.

## Acceptance
README, MCP tool descriptions, and server instructions consistently document `chats_status` as the first choice for checking agent chat state, `wake_status` for progress, new-chat-only wake behavior, owner approval, and the fact that UIA reads only visible tabs while Agent Watch can supplement hidden-tab state.
