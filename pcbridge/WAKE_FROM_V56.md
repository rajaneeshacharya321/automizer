# What waking agents can reuse from the v56 AutoHotkey script

Written 27 Dec 2026 from reading the code. Nothing here has been run or changed.
Source: the v56 `PHONE_SPECIAL_KEYS.ahk` in Downloads; Automizer `wake_all.py`, `automation.py`, `input_lock.py`, `WAKE_PLAN.md`.

## Bottom line
- Owner decision (27 Dec): port **all** v56 features. Automizer's current approach stays the main one; the v56 methods sit dormant as fallbacks.
- One real gap to fix: `_send_checked` reports "started" when the page can no longer be read.

## 1. How v56 works, per prompt
`GenerateOneUntilValid` runs:

| Step | Function | What it does | Timing |
|---|---|---|---|
| Already answered? | `TryCaptureVisibleBeforePrompt` | If the latest reply already matches this item and validates, save it and do not send | once |
| Record intent | `MarkPendingPrompt` | Writes item, attempt and time to `progress.ini` (shown in status only) | - |
| Ready? | `WaitForChatGPTReadyBeforePrompt` | Sends nothing while a Stop button shows | poll 2 s, max 90 s |
| Paste and send | `PastePromptIntoChatGPT` | Clicks box, Ctrl+A, Backspace, pastes in 12,000-character chunks, Enter | - |
| Was it sent? | `ConfirmPromptSentAfterEnter`, `WaitUntilPromptSent` | Proof = box empty, or Stop button, or the expected reply visible | first check 5 s, poll 3 s, max 45 s; one more Enter, then 20 s |
| Finished? | `DynamicWaitCaptureValidateSave` | Reads latest reply until it validates | min 10 s, poll 5 s, default max 50 s |
| Valid? | `ValidateCapture` | Right item number, all required blocks, end marker on the last line | - |
| Failed? | `TryCaptureValidateSave`, then visible check again | 5 retries 6 s apart, then resend after 8 s | **no limit on resends** |

### Page checks (JavaScript "bookmarklets")
| Function | Returns |
|---|---|
| `CaptureChatGPTReadyStateViaJS` | `CHATGPT_READY_STATUS`: stop, url |
| `CaptureComposerStatusViaJS` | `CHATGPT_COMPOSER_STATUS`: stop, empty, length, first 500 characters |
| `CaptureGenerationStateViaJS` | `CHATGPT_AUTOMATION_STATUS`: done (= no Stop button), length, latest reply |
| `CaptureLatestAssistantViaJS` | latest reply text only |

Each result starts with a fixed header and is matched strictly, so stale clipboard text is rejected. If the ready check fails to return, the composer check and then the generation check are tried.

### Address bar guardrails (`ExecuteAddressBarBookmarkletTail`)
1. Activate a supported browser (`ActivateChatGPTBrowserForAutomation`), else abort.
2. Ctrl+L, copy, and require a `chatgpt.com` URL **before typing anything**. This stops text landing in the chat box.
3. Type `java`, paste the rest (`script:...`), because Chrome strips a pasted `javascript:` prefix.
4. Select all, copy back, require it to start with `javascript:` (else Enter would run a web search).
5. Require an expected token, so a half paste is never run.
6. Only then Enter; wait for the clipboard with a timeout; restore the old clipboard in `finally`.
7. Every failure presses Esc, logs why and returns empty.

### Keeping the run alive and stoppable
- `WaitWithAbort`: all sleeps in slices of 500 ms or less that honour stop, pause and skip.
- `CheckPause`, `TogglePause`: pause at checkpoints.
- `CP_ShouldAbortForStopAfterCurrent`, `CP_CheckDeferredStopPause`: finish the current item, then stop.
- `SafeStop`, `CP_Float_EmergencyStop`: immediate stop at the next checkpoint.
- `ClearPendingPrompt`, skip-if-already-valid in `GenerateRange`: resume without redoing finished work.
- Logging (`LogMsg`) of each abort reason; floating panel showing stage and detail.

## 2. Dormant fallbacks
All are **off by default** and switched on by the owner, one at a time, only when the main approach fails. None of them runs on its own.

| Fallback from v56 | Use when | Suggested guard |
|---|---|---|
| Address-bar JavaScript page checks | UI Automation cannot read the page | All seven address-bar guardrails; require a `claude.ai` URL |
| Clipboard reading of replies | As above | Strict header match; restore the clipboard |
| Click at a fixed point (760,706 in v56) | The message box cannot be found | Point taught by the owner; check window and URL first |
| Ctrl+A, Backspace before pasting | Leftover text blocks sending | Only if the text is what Automizer itself pasted |
| Activate any supported browser | The expected window cannot be found | Still require the right profile and URL before typing |
| "Any stop button means busy" | The exact `stop response` name changes | Only ever makes Automizer wait |
| Resend until it works | A send keeps failing | Set a maximum (suggest 3); stop on login, verification or usage limit |
| Message box on failure | The owner is watching | Never in unattended runs |
| Skip the current wait | The owner is watching | Manual only; still no sending while a reply is running |

The v56 page checks are written for ChatGPT, so they must be rewritten for claude.ai and tested before they can serve as a fallback.

## 3. What Automizer has and lacks
| v56 idea | Automizer today | To do |
|---|---|---|
| Verify page before acting | `is_new_chat`, foreground window check | Re-check URL right before paste and before Enter, also in nudge (`send_to`) |
| Ready check | Nudge skips on Stop or Send button | Use one shared state function |
| Proof of send | Box no longer holds the text | Fix below |
| Check before resend | None across restarts | Save a pending record per agent; if present, read the chat before sending |
| Bounded waits, stop | `should_stop`, input lock | Also check stop inside `_send_checked` loops |
| Valid end marker | None | Optional: ask agents to set status with `agent_set_status` instead of reading replies |

## 4. Integration

### 4.1 One state function (WAKE-8 / T-008; its dependency T-004 is done)
```python
def chat_state(readable: bool, blocked: str, buttons) -> str:
    """buttons: (element, lower-case name, enabled), as Chrome.buttons returns."""
    if not readable:
        return "unknown"            # never treat as idle
    if blocked:
        return "blocked:" + blocked  # login, verification, limit: leave alone
    on = {name for _, name, enabled in buttons if enabled}
    if "stop response" in on:
        return "working"
    if on & {"continue", "continue generating"}:
        return "cut_off"
    if any(SEND.match(n) for n in on):
        return "draft"
    return "idle"
```
Use it in `chats_status`, nudge and reuse of open chats (WAKE-7). Act on `idle` or `cut_off` only after two matching reads a few seconds apart. `unknown` and `draft` mean do nothing. A `retry` button is not used here: check first whether claude.ai shows it on normal replies.

### 4.2 Fix proof of send in `_send_checked`
Today `now is None` returns "started". Instead:

| Seen after Enter | Result |
|---|---|
| `stop response` button | started |
| Page readable, same window, box no longer holds the text, no Send button | sent |
| Page or box unreadable | unknown: report it, do not resend |
| Text still in the box | press Enter once more, after re-checking URL and foreground |

For a new chat, a URL change from `/new` to `/chat/...` is useful extra proof. A short reply may finish before the first read, so the Stop button cannot be the only proof.

### 4.3 URLs and redirects
Main approach: keep opening pages with `limit_switch.launch_window` (URL given to Chrome at launch). Address-bar typing is a dormant fallback only. Before every action require: expected window in front, expected URL, no blocked screen.

### 4.4 Order
To be decided as work goes on.

Keep the rules in `WAKE_PLAN.md`: modes off by default, never click approval or payment buttons, a usage limit is a stop.

## Untested and limits
- No live send has been tried (WAKE_PLAN says the same for WAKE-2).
- UI Automation reads only the visible tab of each window.
- A long paste may become an attachment; not yet seen.
- v56 was read for its checking, sending and stop logic, not its Word-filling code.
- Anthropic's consumer terms restrict automated use of claude.ai. Check them before running unattended waking, as the account could be restricted.
