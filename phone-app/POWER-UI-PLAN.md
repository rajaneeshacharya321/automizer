# T-718 — Android Power & Recovery UI plan

## Existing capability verified
- phone-app/server.py already exposes authenticated GET/POST /api/power and GET/POST /api/blackout.
- PC-side AutomizerPower and AutomizerUnlock scheduled tasks are installed and Ready.
- pcbridge/unlock/power.ps1 owns the bounded one-shot hibernate/wake schedule and restart dispatch; unlock.ps1 owns Windows lock-screen credential entry. These files and server.py are outside this UI change and remain untouched.
- Existing app Find phone page already has the bounded five-minute PC display blackout/wake client.

## Implementation scope
- Add a native Compose Power & Recovery page, reached from a visible Home shortcut.
- Use the existing paired, certificate-pinned Api.get / Api.post transport only.
- Expose current schedule, Windows unlock, restart with explicit confirmation, hibernate for 2–1440 minutes with scheduled wake, schedule/cancel a one-shot sleep window, and five-minute PC display blackout/wake.
- Make the "unlock after wake/restart" choice visible. Explain that Windows unlock requires the encrypted credential configured on the PC; never collect or transmit the Windows password in the phone app.
- Avoid edits to dirty shared server/settings/API/PCBridge files.

## Verification
- Unit-test JSON state parsing and duration validation.
- Run the existing phone-app power backend validation (test_power.py).
- Run Android unit tests and signed release build.
- Verify package/version/signature/hash and publish a new phone-N release only after scoped source commit and push.
- Never trigger restart, hibernation, unlock or blackout on the live PC as a test.