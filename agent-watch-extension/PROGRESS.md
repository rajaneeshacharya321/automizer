# Agent Watch: exact reset time

- [x] Cause found: a notice already on screen was never trusted; dates and 24-hour times were ignored
- [x] Exact time from the site's data (reset_hook.js, checked against the screen in watch.py)
- [x] Screen text fallback: dates, 24-hour times, live banners already on screen
- [x] Extension reloads itself when its version changes
- [x] Unit tests pass
- [x] Open tabs keep reporting after the extension reloads (0.3.1; they went silent before)
- 🟠 Live check: restart Automizer once, then compare the limited chats with `python -m pcbridge.watch`
  (2026-12-28: Rajaneesh 3 and 4 showed a limit screen that was not reported, likely for the reason above)
- [ ] If the time is missing or wrong, save that page's HTML and see where the site keeps it
- [ ] Commit the Agent Watch wiring that sits in files shared with other work

## Now (2026-12-29 session)
- [x] Claude split-link limit notice detection retained; extension version bumped to 0.3.14
- [x] Keep an unbounded local SQLite archive per profile/provider, up to 100,000 characters per transcript. Browser reports up to 100 sidebar links per page; no chat-count retention cap.
- [x] Use provider sidebar ordering to avoid promoting an already-recorded older chat when it is opened for reference
- [x] Add optional per-agent previous-chat context to Wake Agents; the prompt includes the saved chat link
- [x] Track active response-generation time over a rolling five-hour window and reset the baseline at the provider reset time
- [x] Previous full Python suite reported 544 passed; Windows exited 0xC0000005 after the pass summary. Current focused Agent Watch + agent-tool regression suites: 60 passed with clean exit; Python compilation and JavaScript syntax/manifest 0.3.14 checks pass
- [x] Restart PC Bridge to load the Python backend changes; live ChatGPT capture and transcript persistence verified
- [x] Live Claude capture on Rajaneesh 1: reloaded the unpacked extension, added current user-message / assistant-message selectors and stable data-turn-key; saved 2 user and 3 assistant turns from the existing rendered chat
- [x] Fresh Claude response test on Rajaneesh 4: a separate new chat captured the exact CLAUDE CAPTURE TEST prompt and completed PINEAPPLE response; confirmed through agent_chat_context and watch_history.json
- [x] Verify Claude provider sidebar ordering: opening the older `Continue conversation` chat did not promote it over the newer `Streaming conversation capture test` entries
- [x] Verify Claude virtualized-turn recovery: scrolled the older chat to its oldest rendered row; 0.3.12 captured all 4 user and 4 assistant rows, including a `Pasted text, 87 lines` attachment omitted by the old inner-bubble-only parser
- [ ] Some provider-hidden history remains unrecoverable until the provider actually mounts it in the DOM; capture is limited to rendered/observed turns
- [x] Live streaming growth test on Claude Rajaneesh2: transcript grew from 5,679 to 6,503 characters over about 3 seconds; first snapshot ended mid-section 8 and later snapshot contained all 8 section markers plus summary
- [x] Live streaming growth test on ChatGPT Rajaneesh72: transcript grew from 6,938 to 15,932 characters over about 2 seconds; first snapshot ended mid-explanation and later snapshot contained all 8 section markers plus summary
- [x] Previous-chat continuation injection test: used Rajaneesh2-Claude's actual saved 4,612-character transcript; wake_steps prompt contained the continuation header, previous-chat title/URL and full prior transcript
- [x] Toggle-tested the actual Wake All context checkbox off/on; it defaulted checked with 13 saved contexts available
- [x] End-to-end Wake All handover on Rajaneesh2-Claude with only one agent selected: new chat correctly reported previous title `Streaming conversation capture test`, marker `[CLAUDE-STREAM-08]`, and exact prior chat URL from the injected transcript
- [x] Add agent_chat_history MCP tool: searchable/paginated metadata index over the full SQLite archive with title, URL, first-observed date, transcript size and content-match snippet
- [x] Extend agent_chat_context to fetch up to 10 explicitly selected chat URLs per call while preserving latest-chat default; agents can repeat batches to fetch older/all archived transcripts
- [x] Agent chat-context lookup is read-only, exact-username based, bounded to 10 agents per request and 100,000 chars per transcript
- [x] Update ChatGPT capture for the current DOM: user bubbles use `data-user-message-bubble` plus stable prompt/search IDs; assistant replies use `data-dil-message-id` UUIDs
- [x] Merge captured turns by stable ID and document order rather than visible DOM indexes, retaining already-seen turns through DOM virtualization
- [x] Preserve the previous non-empty transcript when unchanged heartbeat reports send an empty context; added regression coverage
- [x] Live ChatGPT test on Rajaneesh 1: first visible prompt and assistant response saved to the local history, then verified still present after a later heartbeat
- [x] End-to-end ChatGPT test on a new conversation: initial prompt plus second and third user/assistant exchanges retained through repeat `agent_chat_context` reads (third-turn transcript persisted at 16,807 characters)
- [x] Verify the refreshed Claude content-script path in Rajaneesh 1 Profile 1; stale loaded content.js syntax error cleared and the current Claude transcript was saved
- [x] Scoped Agent Watch commit `e204207` created with implementation, regression tests and README/pcbridge handover updates; no push performed
- [x] Agent Watch 0.3.14: browser reports up to 100 sidebar links; full transcript history is unbounded in local SQLite `watch_archive.sqlite3`; legacy JSON history imports automatically. Live migration verified 195 records / 14 profile-provider keys / 26 transcripts; SQLite DB 225,280 bytes. Legacy JSON re-imports if the old bridge updates it during upgrade.
- [x] Owner-editable global recent-window default in the Automizer tray menu; each agent can override its own profile/provider window through `agent_chat_archive_settings` (10..500). This only changes default page size; older records remain in SQLite.
- [x] `agent_chat_history` browses the full SQLite archive with configurable default page size and explicit limit/offset; `agent_chat_context` fetches selected old transcripts in batches of 10
- [x] Archive tests cover retention beyond 100 (105-chat fixture), SQLite persistence/reopen, legacy JSON migration and changed-file re-import during upgrade, date/content search, pagination, selected transcript fetch ordering, per-profile recent-window overrides, and proof that reducing the recent window never deletes old chats
- [x] MCP integration test covers agent_chat_archive_settings, agent_chat_history search and selected agent_chat_context fetch
- [ ] Activate 0.3.14: restart PC Bridge to register `agent_chat_history` / `agent_chat_archive_settings` and reload the unpacked extension in agent Chrome profiles. Deferred while other agents have active chats to avoid interrupting them.
