# Automizer remote phone control — T-033 design

**Status (31 Dec 2026):** the outbound pinned-TLS app-channel slice is built and fake-tested across the PC server, Automizer Android app and PCBridge. The PCBridge also has a private paired-ADB PC adapter: pairing/connect are approval-gated, limited to private LAN/Tailscale addresses and modern TLS ports, and use a one-time pairing code passed on stdin. The serial selector validates already-connected transports too: USB/emulator/private Wireless Debugging are accepted; public IPs, hostnames, malformed IPv6 and legacy port 5555 are refused. The focused ADB/remote-phone suite passes **53 tests**; the combined Auralis + ADB + remote-phone suite passes **99 tests**. The latest full PCBridge regression completed cleanly: **789 passed, exit code 0** (168.73 s); a previous native shutdown access violation did not reproduce. The full Automizer phone-server suite also passed: **106 passed plus 5 subtests, exit code 0**. The Auralis Protect debug build and unit tests pass, and the hosted release fake suite passes 37 tests. The OPPO CPH2285 is now online on Tailscale (`100.94.156.115`); the PC is `100.113.86.67`. The existing TLS Wireless Debugging service was successfully connected via the phone's Tailscale IP at port `39883`, and read-only ADB checks confirmed model CPH2285/API 33. However, the PC (`192.168.1.68`) and phone (`192.168.1.101`) are currently on the same Wi-Fi subnet, so this validates the Tailscale-address transport but **does not yet prove the different-network/college case**. The Automizer Android app compiles; the pinned-TLS app channel and its fake API tests pass. No Automizer remote-control session, remote screenshot or remote action has been activated, and the new APK has not been installed on the owner's phone.

## Product boundary

- **Automizer** is the main multifunctional AI automation and macros platform. Its Android app can be both a controller for the PC and a remotely controlled endpoint when the owner explicitly enables a session.
- **Auralis** remains the focused lost-device recovery concept: SMS-triggered recovery where supported, reconnecting mobile data/location, live location reports, ringing, hosting modes, stealthy app-level blackout and battery-preservation measures. It may remain separately packaged or later integrate with Automizer; this plan does not force that packaging decision.
- Auralis Protect must not become a general-purpose remote-desktop agent. General remote phone interaction belongs to the Automizer app and its user-approved accessibility capability.
- **GitDock** is a later, primarily PC-focused expansion and is not a dependency for this work.

## Goal

From the trusted PC at home, the owner or an authorized Automizer agent can view the screen and perform defined interactions on the paired Android phone while it is away on another network. Remote transport may be private paired ADB over an owner-controlled VPN/mesh, or the app's outbound pinned-TLS channel. USB ADB remains a local development/maintenance path; same-Wi-Fi is not required for either remote transport.

## Architecture

1. **Transport selection:** Automizer supports two independent remote transports. (a) **Private ADB:** optional modern Android Wireless Debugging, explicitly paired over its TLS-authenticated ADB protocol and reachable only over an owner-controlled private VPN/mesh network such as Tailscale or WireGuard, with device ACLs limited to the owner's PCs. This is a valid option for the owner's own devices; it is not public ADB exposure. Do not use legacy `adb tcpip 5555` or expose ADB ports to the public Internet. (b) **Automizer app channel:** when private ADB is unavailable or not enabled, the phone initiates outbound pinned-TLS connections to the PC endpoint. The PC must be awake and reachable; use a private overlay route or an owner-configured HTTPS relay. Neither transport requires a phone-side public listener.
2. **Transport policy and recovery:** the owner pairs/revokes Wireless Debugging in Android settings and manages which PCs can reach the phone through private-network ACLs. Automizer should prefer the private ADB adapter only while the paired device is reachable on the private network; otherwise it may use the explicitly enrolled outbound app session. Do not silently enable Wireless Debugging, create a public port-forward, or fall back to legacy plaintext ADB. ADB's broader debugging authority is kept distinct from the typed agent-action allow-list; an AI agent must not gain an unrestricted shell merely because the owner paired ADB.
3. **App session:** an owner explicitly enrolls and starts a 10-minute Remote Control session in Automizer. A foreground service polls the paired PC over outbound pinned HTTPS (initially every 1.5 seconds, with bounded retry). A persistent notification has a Stop action. The server session has a hard one-hour maximum and expires after 60 seconds without a phone poll. The service stops on local Stop, PC Stop, session expiry or authentication failure; it does not restart automatically after reboot.
4. **Execution:** for the app channel, the existing Automizer AccessibilityService (`Control`) is the interaction backend in this phase. It acts only after the owner enables Android Accessibility in system settings. It must not pretend to have Device Owner or Device Administrator authority. No lock-screen bypass, protected-screen capture, power-off control, or silent permission escalation.
5. **PC command source:** PCBridge's `remote_phone_command` and `remote_phone_screenshot` insert commands into the same local SQLite store used by the PC HTTPS server. Each AI-originated action asks for approval in the PC overlay. `remote_phone_stop` is a release-only local operation. There is no public HTTP enqueue endpoint; phone-facing start/state/stop/poll/result/frame calls require a per-device HMAC and pinned TLS.
6. **Auralis separation:** Auralis's recovery long-poll remains dedicated to recovery commands and location/status. Protect's blackout release has its own signed, session-bound, location-free long-poll, active only during the bounded blackout and independent of recovery. The new Automizer remote-control session is also independent of Auralis recovery mode.

### Private ADB adapter — PC-side implementation; cross-network verification pending

- Use Android's modern Wireless Debugging pairing flow (TLS-authenticated ADB) and keep its endpoint reachable only over an owner-controlled Tailscale/WireGuard-style private network. Restrict the mesh ACL to the owner's named PC/device identities; revoke pairings and mesh access when a device is retired.
- This is explicitly permitted for the owner's own devices. Do not create a public router port-forward or use legacy `adb tcpip 5555`, which does not provide the modern paired Wireless Debugging security model.
- Automizer should expose transport selection/status (paired, reachable, app-session available) and use private ADB when the owner has enabled it and it is reachable; otherwise use the separately enrolled TLS app channel. Do not silently enable Wireless Debugging or create new pairings.
- The ADB adapter is a transport, not an authorization grant for arbitrary AI shell commands. Agent-originated phone interaction must continue to pass the same typed action policy and PC owner-approval path unless the owner explicitly enters a separate developer/debug session.
- Live transport probes completed: while both devices were on `192.168.1.0/24`, the currently advertised paired TLS endpoint accepted `adb connect 100.94.156.115:37395` over the phone's Tailscale IP; read-only `get-state` and `getprop ro.product.model` / `ro.build.version.sdk` returned `device`, `CPH2285` and `33`. Earlier dynamic ports (`36531`, `39883`) also worked; the Wireless Debugging connect port rotates, so query `adb mdns services` before reconnecting. This proves a real TLS ADB connection over the Tailscale address, but the same-Wi-Fi condition means the separate-network/college test remains open; repeat only when the phone is actually on mobile data or another Wi-Fi network.
- PCBridge exposes `phone_adb_wireless_status`, `phone_adb_wireless_pair`, `phone_adb_wireless_connect` and `phone_adb_wireless_disconnect`. Pair/connect always require overlay owner approval; disconnect is release-only. Endpoints must be literal RFC1918, Tailscale CGNAT (`100.64.0.0/10`) or IPv6 ULA addresses, and port 5555 is rejected. ADB phone actions accept an explicit `device_serial`; automatic selection ignores unsafe public network serials, and an explicitly requested serial is validated before use.

## Authentication and command contract

- The current 40-bit pairing code is bootstrap pairing only; do not treat it as the long-term remote-control credential. Limit active enrollments to five. The local PCBridge `remote_phone_revoke` action requires owner approval, erases the stored key bytes and stops that device's sessions.
- On enrollment, the PC generates a random 256-bit per-device secret (maximum five active enrollments). The secret is returned once over the already-paired HTTPS endpoint; Android encrypts it with an AES-GCM key held in Android Keystore. The PC encrypts device keys with Windows DPAPI in the current user's security scope before storing them in `~/.automizer/remote-control.db`, outside the repository. PCBridge and the phone server must run under the same Windows user account. Never put secrets in a repo, log, screenshot, task note or chat.
- Phone requests authenticate with HMAC-SHA256 over a versioned method/path/timestamp/nonce/body-hash string. Reject stale timestamps, duplicate nonces, wrong device IDs, and invalid MACs. TLS certificate pinning remains mandatory.
- Commands contain a random ID, session ID, increasing per-session sequence, allow-listed action, bounded arguments, issuer, issue time and expiry. Phone requests are authenticated with HMAC-SHA256; HTTPS responses rely on the pinned TLS session. Commands are delivered once and acknowledged by ID; duplicate acknowledgements are idempotent. Text arguments are cleared when acknowledged, expired or cancelled.
- Initial Automizer agent allow-list: `STATUS`, `SCREENSHOT`, `TAP`, `SWIPE`, `TYPE_TEXT`, `BACK`, `HOME`, and `RECENTS`. This is a safe typed-command surface, not a restriction on the owner's own ADB use. Private paired ADB remains an optional owner-operated debugging transport, but it does not automatically authorize unrestricted agent shell execution, arbitrary intents/package launch, power controls, credential capture, or system-wide input lock in T-033.
- Text commands are bounded and refused for password/secure fields. Screens marked secure by Android are not captured. Screenshot bytes have a strict size and image-dimension cap.
- Command TTL defaults to 30 seconds (maximum 60); session duration defaults to 10 minutes (maximum 60 minutes); queue depth is capped at 20; one active session per device; device enrollments capped at five; no phone poll for 60 seconds expires the session. Screenshot JPEGs are capped at 1.5 MB, DPAPI-encrypted while stored on the PC, consumed/deleted after retrieval, unavailable after 60 seconds, and lazily purged after five minutes on the next screenshot-store operation.

## Android compatibility

- Accessibility gestures and node actions require an explicit user-granted AccessibilityService. The feature is unavailable until the service is enabled.
- On Android 11/API 30 and newer, the Automizer AccessibilityService uses `takeScreenshot` with `canTakeScreenshot=true`, rejects capture while keyguard is locked, downsizes and compresses the frame to a bounded JPEG. Android API 26–29 screenshot fallback is not implemented yet; report it as unavailable rather than pretending capture works.
- API 26–29 MediaProjection fallback is deferred. It must use Android's explicit screen-capture consent flow if added later; until then screenshots remain unavailable on those versions.
- The service displays an ongoing notification while remote control is active. Background restrictions, notification permission, process death, battery saver and network transitions must be handled. Reconnect uses bounded exponential backoff; it must not silently restart a stopped session after reboot.



## PC-side phone password unlock over private paired ADB — implemented; live lock-screen test pending

- Added the PCBridge `phone_unlock` action for the already-paired USB/Wireless Debugging transports. It wakes the handset and reads the WindowManager keyguard diagnostic. If the keyguard is already down, it returns `already_unlocked` without loading or requesting a password. If the OEM diagnostic format is unknown, it refuses to send input.
- **Allow everything semantics:** removed the non-bypassable phone-unlock exception and moved the global override ahead of the disconnected-overlay check. When the owner enables `Allow everything`, `phone_unlock` follows that global override like every other tool; there is no extra approval layer. In normal mode it remains subject to the normal PCBridge approval policy.
- The separate setting is named `phone_unlock_password`. Windows does not expose the current Windows sign-in password in plaintext to applications, so Automizer cannot copy it automatically. On first locked-phone use, a masked local prompt asks for the phone password and confirmation; the owner can type the same value as their Windows password. The credential is encrypted using Windows DPAPI for the current user and stored outside the repository under the user's `.automizer` data directory. It is not an MCP argument, chat value, approval detail or log entry. A later PC password change does not change this phone credential; use `phone_unlock(change_password=True)` to replace only the phone value.
- For unlock, the full password is not put in the Windows `adb.exe` command line. It is streamed through the paired ADB shell's stdin; the shell invokes Android's `input text` separately for each printable ASCII character (spaces use a space key event), then Enter. This preserves literal percent-plus-s sequences and shell punctuation. The password is also DPAPI-encrypted at rest; temporary in-memory buffers are cleared as far as Python allows.
- Exactly one submission is permitted per invocation. The tool checks whether Android dismissed the keyguard and never retries; Android's normal credential verification and lockout policy remain in force. Pattern authentication and biometric gestures are not automated; those remain on-device. This first input path supports printable ASCII passwords (4–128 characters).
- The action pauses other PCBridge actions during local password setup/unlock and always resumes in a `finally` path. It uses the paired ADB transport only; no ADB listener or Internet command endpoint is added.
- Tests cover global Allow everything behavior, DPAPI storage format, already-unlocked state, first-time setup, changing the phone-only credential, stdin-only ADB arguments, shell quoting for punctuation/percent/space, cancellation, unknown keyguard diagnostics and one-attempt behavior.
- Verified on the PC: real Windows DPAPI save/load/delete round-trip passed and a test credential was absent from the encrypted file; a harmless `echo` command passed through `adb shell -T` stdin over the paired Tailscale Wireless Debugging connection. The CPH2285 was unlocked during these checks, so no real phone password was entered and no locked-screen attempt was made. Different-network/college connectivity remains unverified.

## Delivery phases

### Phase 1 — server-side protocol and fake tests **Implemented; fake-tested.**
- Added the SQLite command/session store, five-device cap, per-device HMAC keys, timestamp and nonce replay defense, session expiry/heartbeat, command queue limits, one-time delivery, cross-device binding and idempotent acknowledgements.
- Added paired HTTPS enrollment plus signed start/state/stop/poll/result/frame routes. PC commands are inserted locally by PCBridge; no remote enqueue API exists.
- Added fake HTTP, queue, screenshot-frame, replay, ownership, expiry and cleanup tests.

### Phase 2 — Automizer phone foreground service **Implemented; live test pending.**
- Added Android Keystore-encrypted per-device credentials and HMAC-signed pinned-TLS requests.
- Added the explicit enrollment and 10-minute Start/Stop panel in Settings, foreground service, ongoing notification and local Stop action.
- The service validates the server session and uses bounded retries; it is not automatically restarted after reboot. Android build passes. Service lifecycle has not yet been exercised on an emulator or real phone.

### Phase 3 — accessibility execution and screen frames **Implemented; platform verification pending.**
- Added tap, swipe, bounded text entry, Back, Home, Recents and STATUS through the existing AccessibilityService. Input is blocked while the device is keyguard-locked; password fields are refused.
- Added Android 11+ screenshot capture, bounded JPEG upload and one-time PC retrieval. Android 10 and older remain unsupported for screen frames.
- Python protocol tests cover allow-list, normalized coordinates, text/size limits, screenshot ownership and cleanup. Android UI/service behavior and secure-window behavior still need emulator verification.

### Phase 4 — PC controls and end-to-end verification **PCBridge tools implemented; live verification pending.**
- Added `remote_phone_status`, `remote_phone_command`, `remote_phone_screenshot`, `remote_phone_stop` and `remote_phone_revoke` in the existing registered PCBridge phone module. Status lists enrolled device IDs and active sessions; all AI-originated input, screenshots and revocations require overlay approval; Stop is release-only.
- Existing USB/same-Wi-Fi ADB remains supported. Added private Wireless Debugging pair/connect/disconnect tools; this is the PC-side adapter only, not yet proven over the owner's tailnet. Typed phone actions accept an explicit device serial to avoid wrong-device control.
- Full fake test suites and focused transport tests pass. No Automizer PC GUI panel was added yet; PC control is available through PCBridge MCP tools. A real OPPO was checked read-only through its existing local Wireless Debugging connection, but no remote ADB pairing or connection was initiated; the phone is currently offline in Tailscale.

## Safety and recovery invariants

- No remote-control session starts from an SMS, notification content, webpage, or agent command alone. The owner must first enable it in the Automizer app.
- Stop is available locally from the notification and app UI. PCBridge can mark the session stopped immediately in the shared PC store; the phone observes it at its next poll. Local Stop remains available when the network is down.
- No indefinite sessions. An expired session returns to an inactive state; network loss does not leave a hidden active control loop.
- Keep Android lock-screen authentication, emergency calling and secure system surfaces untouched.
- Device revocation is local-PC only, requires owner approval, erases the stored device secret and invalidates that device's sessions. The phone can still be physically recovered using local Android controls; revocation does not lock or wipe it.
- Do not combine T-033 with blackout or input lockdown. Those remain separate, bounded features with their own recovery gates.
- If the PC is asleep/offline or its configured relay is unavailable, remote control is unavailable. A later hosted relay can be evaluated separately; this design does not claim cloud availability.

## Acceptance checklist

- [ ] A paired phone can start and stop a visible remote-control session without USB or same-Wi-Fi ADB. (Android build only; not live-tested.)
- [ ] App-channel phone connections are outbound pinned TLS; no phone-side public listener. If private Wireless Debugging ADB is enabled, verify TLS pairing, owner-only VPN/mesh ACLs, explicit pairing/revocation, and no public ADB listener or legacy `adb tcpip 5555`.
- [ ] PC-originated commands are accepted only from local trusted Automizer/PCBridge processes.
- [x] Wrong-key, stale, replayed, wrong-device, wrong-session, expired and out-of-scope commands are rejected by fake tests.
- [x] Device revocation is approval-gated, clears stored key bytes and stops active sessions in fake tests.
- [x] Each accepted command is delivered once and acknowledged; duplicate acknowledgements are idempotent in tests.
- [ ] Tap, swipe, text, Back, Home, Recents and screenshot work on an emulator with Accessibility granted. (Compiled, not emulator-tested.)
- [x] Password-field refusal is implemented; Android secure-window screenshot behavior still needs device/emulator verification.
- [ ] Persistent notification Stop, app Stop, PC Stop and session expiry all terminate the session. (Fake store tested; lifecycle not device-tested.)
- [ ] Network loss, process death, battery saver and PC restart leave the phone unlocked and locally usable.
- [x] USB ADB and same-network paired Wireless Debugging remain available; OPPO CPH2285/Android 13/API 33 is visible through its existing paired TLS Wireless Debugging serial.
- [ ] Verify modern paired Wireless Debugging over the private VPN across different networks before claiming cross-network ADB support on the owner's OPPO/Android version. Tailscale currently reports the phone offline.
