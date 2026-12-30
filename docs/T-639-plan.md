# T-639 plan — reliable auto-continue

## Goal
Fix the existing nudge state machine so it continues a bound agent chat after a response actually finishes, without repeatedly sending prompts to a chat that was already idle before the watcher started.

## Evidence / diagnosis
- `pcbridge/pcbridge/automation.py` has separate `continue` and `nudge` modes.
- `continue` presses a visible Continue button with a per-window rate limit.
- `nudge()` currently initializes `busy_at` on the first quiet scan (`setdefault`), so an already-idle chat can receive a prompt even if this watcher never observed a response.
- After sending, `busy_at` is reset but there is no state that requires a new Stop-response/busy observation before another nudge. The `nudge_max` cap then permanently stops the chat after three prompts.
- Current saved config has `continue=true`, `nudge=true`, one-minute delay, and `nudge_max=3`.
- Existing safety checks cover agent-bound profiles, login/verification/limit screens, unsent drafts, and user inactivity.

## Planned change
1. Treat a visible Stop-response button as the only evidence that a response is active; record its timestamp and clear the per-response sent flag.
2. After Stop disappears, wait the configured delay, preserve existing owner-idle/draft/profile/blocked-screen checks, and send exactly one nudge for that completed response.
3. Require another observed response before another nudge. This removes the arbitrary three-nudge lifetime cap without sending a prompt every minute to a quiet chat.
4. Keep the existing explicit Continue-button behavior and default-off safety model.
5. Add unit tests for idle-before-watcher, one nudge per response, indefinite multi-response cycles, bound-profile-only sending, and blocked/draft/user-active safeguards.
6. Update the local saved configuration to unlimited response cycles (represented by zero) and a useful CMAT continuation prompt. Do not alter dirty overlay/README/shortcuts work owned by others.

## Files owned
- `pcbridge/pcbridge/automation.py`
- `pcbridge/tests/test_automation.py`
- `docs/T-639-plan.md`
- `docs/T-639.md`

## Verification
Run focused pytest for `tests/test_automation.py`, then the relevant watcher/owner-command tests. Review exact git paths before commit. No push.

## Limitations
This is still polling-based UI observation, not a provider-native event callback. It can only observe visible browser UI controls and cannot guarantee detection during hidden tabs or provider-side background activity.
