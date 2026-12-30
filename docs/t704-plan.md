# T-704 plan — graphical PC Continue Campaigns panel

## Goal

Add a graphical campaign builder to the PC Agent Chat window so campaign setup and review are discoverable without typing slash commands. T-690 already shipped the campaign engine and full desktop command surface; this follow-up is UI polish and parity with Android.

## Read-only audit findings

- The owner-visible PC chat is AgentChatWindow(QDialog) in pcbridge/pcbridge/overlay/app.py (around lines 1469 onward).
- Its left pane currently has provider tabs and the agent roster, a Manage menu with per-agent actions, then a row containing “Wake all” and “Scan chats”; its right pane is the channel transcript and message composer.
- The Manage menu is created inside AgentChatWindow.__init__; it already includes “Wake selected agent…”, profile management and account controls.
- The application sends owner chat actions through the existing overlay websocket client. chat_send is routed to owner_commands.handle, which already implements /campaign configuration, status, pause, resume, stop and review commands.
- The campaign scheduler and state are in pcbridge/pcbridge/continue_campaigns.py. No new backend endpoint is needed for an initial graphical builder: the dialog can serialize selections to existing /campaign owner commands through self.app.client.send({"type": "chat_send", ...}).
- Current campaign command syntax is /campaign @agent [@agent ...] <max> [delay:<seconds>] prompt1 ||| prompt2 ||| repeat:prompt. Separate commands allow independent per-agent prompt sequences. Android uses a multiline sequence with --- separators.
- Existing Qt test convention: tests use QT_QPA_PLATFORM=offscreen, pytest.importorskip("PySide6"), QApplication, and a small fake websocket client; see pcbridge/tests/test_overlay_target_menu.py.

## Proposed UI

Add a “Continue campaigns…” action to the Agent Chat Manage menu and optionally a small button beside “Wake all” if space remains. Open a separate resizable QDialog rather than expanding the permanent roster.

The dialog should include:
1. Agent checkboxes with select-all/clear, current campaign status and limited-state cues.
2. A shared-settings mode or an individual-settings mode.
3. Per target: ordered prompts, optional repeating prompt, maximum sends (1–1000), and quiet interval (6–3600 seconds).
4. Start, Save paused, Pause, Resume and Stop actions for selected targets and Stop all.
5. Progress/status and last error. Manual review buttons (“Mark sent”, “Mark not sent”, “Blocker resolved”) appear only for targets in the matching review state and use the existing /campaign review-* commands.
6. A short note that the first prompt is sent after the currently observed response finishes and each subsequent prompt waits for its own response to finish.

## Command serialization

- Shared mode: send one /campaign @A @B <max> delay:<s> ... command for the selected targets.
- Individual mode: send one /campaign @A ... command per selected agent, preserving each target's sequence and cap.
- Reuse current chat_send websocket path; do not add a second campaign state store or call the browser/provider directly.
- Refresh progress by requesting /campaign status in the owner channel and rendering its owner reply, or by adding a narrowly scoped read-only snapshot event only after review of the server's existing websocket contract.

## Tests and validation

- Extract command-building helpers into a clean, independently testable module if possible, so the UI file remains small.
- Offscreen Qt tests with a fake websocket client: all/selected targets, shared vs per-agent, prompt order/repeat serialization, delay/max validation, pause/resume/stop, and review actions.
- Run focused campaign + overlay tests, Python compilation, full PCBridge suite, and git diff --check.
- Do not run live provider sends; do not start or restart PCBridge/ngrok; do not push.

## Ownership gate — not cleared

pcbridge/pcbridge/overlay/app.py is currently dirty with another workstream's Wake-selected-agent and elevated-startup UI changes (including the Manage menu and startup controls). The app file is the likely integration point for this dialog. No part of it has been edited for T-704. Implementation must wait until its owner commits/releases the file or the project owner explicitly authorizes taking over the full current diff. Preserve those changes exactly.
