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

## T-719 takeover checkpoint (31 Dec 2026)
- Audited the native Home and nested Page routes. Home already uses full-width destination cards grouped into Agent actions and Device controls (not page-launch chips). Nested pages have explicit Back headers; the bottom section bar is now hidden while a nested page is open, making each destination read as a full page.
- The Debugging & ADB setup page reports USB/Wireless debugging status where Android exposes it, opens the system Developer Options/Accessibility settings, and gives the owner the pairing-code workflow. It does not claim to grant ADB trust itself.
- Added a confirmed Unlock phone action beside the existing selected-device Wake/Screen off/Restart controls. The PC performs one keyguard-verified attempt using a separate phone password encrypted with the current Windows user's DPAPI. First use opens the masked local PC prompt; the password is never sent through the phone app or chat. Android keyguard state is checked before and after; unknown OEM state fails closed and no retry is made.
- Disabled the Restart phone control when no authorized ADB device is selected. Existing restart/screen-off confirmations and exact serial selection remain.
- Ownership note: T-719 was taken over from a stalled agent. The prior plan records the owner's explicit transfer of T-033/T-718 phone-app shared changes to Rajaneesh1-ChatGPT. Only the transferred phone server/API and owned UI files were changed; unrelated PCBridge dirty files were left untouched.
- Verification: phone-app Python suite 98 passed; PCBridge phone ADB/remote-phone/owner-command targeted suite 36 passed; Android Controller and Node unit tests and signed release builds pass. Installed the Controller APK on the Medium_Phone_API_37.0 emulator and visually checked Home, full-page Power & Recovery, Debugging & ADB setup, and Remote phone control. The Unlock confirmation dialog was opened and cancelled; no unlock command was sent. Nested pages correctly hide the bottom navigation. RemoteControlPanel typography was reduced to fit the mobile page. No real phone unlock, restart, screen-off, screen blackout or remote-control session was triggered.