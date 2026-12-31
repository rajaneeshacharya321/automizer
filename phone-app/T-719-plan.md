# T-719 — Phone/PC recovery controls and mobile navigation

## Verified baseline
- Existing PC controls in Power & Recovery use the paired phone API: Windows unlock, restart, timed hibernation/scheduled wake, cancellation, and five-minute PC display blackout/wake.
- Existing Find phone page exposes Auralis status/ring/location and only a release command for an active phone recovery blackout. Auralis proxy intentionally does not expose remote blackout start.
- T-033 remote phone control exists in the current working tree: owner-started 10-minute visible session, Accessibility actions (tap/swipe/text/Back/Home/Recents), notification Stop, and separate Android 11+ screenshot capture path. PCBridge has status/command/screenshot/stop/revoke tools.
- The screenshot command is handled directly by RemoteControlSessionService through Control.captureRemoteScreenshot; the old SCREENSHOT branch in performRemote is not used by that service path.
- Android ordinary apps cannot silently enable USB/Wireless debugging or grant ADB trust. Android must show Developer Options and the user must enable Wireless debugging and approve the pairing code. Android ordinary apps also cannot reboot the device without paired ADB, root, or Device Owner privileges.

## Owned implementation
- Replace Home's wrapping page-launch button row with full-width destination cards, grouped into Agent actions and Device controls.
- Add explicit Remote phone control and Debugging & ADB setup page routes.
- Add read-only USB/Wireless debugging status and a Developer Options shortcut with exact Wireless Debugging pairing steps.
- Add PCBridge phone_restart (approval-gated), phone_screen_off (approval-gated), and phone_screen_wake (release-only) using exact selected ADB serials.
- Add focused Kotlin and Python tests.

## Owner transfer and completed integration
- The owner explicitly transferred the existing T-033/T-718 phone-app shared changes to Rajaneesh1-ChatGPT on 2026-12-31; task T-720 tracks this integration.
- Keep the visible, owner-started 10-minute remote-control session, HMAC-authenticated phone polling, Accessibility actions, Android 11+ screenshot return path, and persistent notification Stop action.
- Add pairing-code-authenticated /api/phone-adb status/action routes. The app lists connected ADB devices, requires an explicit target when multiple devices are present, confirms restart/screen-off in-app, and exposes wake as a recovery action.
- PCBridge phone restart and screen-off remain separately approval-gated; wake is recovery-only. The Android app cannot silently enable debugging or approve the ADB RSA/pairing prompt.

## Verification
- Android :app:testDebugUnitTest.
- Phone-app remote API/power tests and PCBridge phone ADB/remote-control tests.
- Signed release build, package/version/signature/hash verification.
- No live reboot, screen-off, unlock, hibernate or blackout tests. Physical-device UI verification requires an online ADB device.