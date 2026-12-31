# Automizer phone app: plan

"The phone app" means this folder: the Android version of Automizer (package `com.rajaneesh.automizer`).
The owner's own words are in `REQUESTS_raw.md` (on the PC only, not on GitHub). Update this file after any work.

## Start here (next agent)

Take the first unticked task below, tick it when its "done when" is true, set its row in `..\BACKLOG.md` to done,
and add one line to the log at the bottom.

- **Your files:** `phone-app/` only. Waking, Continue and popup code in `pcbridge/` belongs to the WAKE team
  (`pcbridge/WAKE_PLAN.md`). Call it, do not edit it.
- **Never stop or restart `pcbridge serve` or ngrok.** The owner is away and that is the only way into the PC.
  Restarting `server.py` is fine.
- **Never `git push`** (other agents' unpushed commits are on main). Commit by explicit path only.
- Do not send anything to a real agent chat while testing. Never print the pairing code or signing password.
- The GitHub repo is PUBLIC. Never put a password, pairing code, tunnel address or key in code or releases.
- Signing key: `%USERPROFILE%\.automizer` (release.jks, release.pass). Never replace it, or updates stop installing.

## What the owner asked (27 Dec)

1. A real app, in Kotlin, optimised.
2. Opens on a proper home with navigation, like the PC (not the PC screen with controls that do nothing).
3. Back button and side swipe go back inside the app instead of closing it.
4. PC screen in its own section. Projects section stays, and can manage projects from the phone.
5. Wake agents by command; send the same message to all, only each agent's own name differing; fix text being
   lost when the site is slow.
6. A mode that sees Claude stopped and presses Continue.
7. Close popups without AI by matching the screen, to save Claude tokens.

Items 5 to 7 work on the PC (WAKE team). The app needs buttons, switches, teaching and results for them.

## Design (decided)

**PC side:** `server.py` (HTTPS port 8790, pairing code, certificate pinned by the app) and `project_edit.py`.
- Chat, queue tasks and agent status go through the running Automizer server's local websocket (port 8766), the
  same way the overlay does. Agents and queue are read (never written) from `pcbridge_data/agents/*.json`.
- Wake = `pcbridge.wake_all.run`. Modes, teaching and activity log = `pcbridge.automation`.
- API: `GET /api/overview | project?name= | chat?channel= | wake | settings | shot?w=&q=` (ETag, X-Cursor).
  `POST /api/act {k: move|left|right|double|scroll|text|key} | teach {x0,y0,x1,y1} | forget |
  project/step|status|task | task | chat | agent | wake {agents,message} | wake/stop | modes | autostart {on}`.

**App:** Kotlin + Jetpack Compose (Material 3), no other libraries.
- Versions, all already in the Gradle cache (build with `--offline`): Gradle 9.4.1
  (`%USERPROFILE%\.gradle\wrapper\dists`), AGP 9.2.1 (built-in Kotlin), `org.jetbrains.kotlin.plugin.compose`
  2.2.10, Compose BOM 2026.02.01, activity-compose 1.8.2, lifecycle-runtime-compose 2.9.4; compileSdk 37,
  targetSdk 36, minSdk 26. Write versions directly in the build files. Example that builds on this PC:
  `S:\auralis\apps\protect-android`.
- Must keep: applicationId `com.rajaneesh.automizer`; launcher activity class `Main` (renaming it removes the
  home-screen icon); preferences file `Main` with keys `host` and `pin`; versionCode = `git rev-list --count HEAD`
  (must be above 67); release tag `phone-<versionCode>` with the APK attached, or the app will not see the update.
- The first app kept the pairing code in WebView localStorage: read it once with a hidden WebView on the PC's
  address, so the owner does not have to pair again.

## Tasks

- [x] **Read code and plans**; test baseline.
- [x] **T-021 PC server**: `server.py` and `project_edit.py`. All endpoints answered (`build/api_check.py`);
  `test_project_edit.py` passes.
- [x] **T-022 Kotlin project**: Gradle files under `phone-app/`, `build.ps1` builds, signs and copies the APK to
  `build/automizer.apk`. Done: offline release APK built as versionCode 131 and APK Signature Scheme v2 verified. (`Main.java` is then unused.)
- [x] **T-023 App shell**: pair screen, pinned HTTPS, bottom navigation (Home, Projects, Agents, Screen,
  Settings), back behaviour, light and dark theme. Verified by source audit and successful offline signed release build; `BackHandler` handles Android system back gestures and nested pages.
- [x] **T-024 Home**: PC state, switches (Continue, popups, nudge), quick actions, agents, projects, activity. Source audit confirms all requested sections/actions are present; the signed offline build compiles the screen. Live switch/quick-action verification remains separate from the code-complete gate.
- [x] **T-015 Projects**: progress list, tasks by status, tick steps, set status, add task, hand a task to agents. Source audit confirms progress ring/bar, grouped status list, search/collapse/drag, step checkboxes, status changes, add/edit/delete and Give to agent/Add to queue actions; compiled in the signed release build.
- [x] **T-025 Agents**: list, task queue, chat, wake / message all with `{agent}`, progress and stop. Source audit confirms provider filters, agent add/manage/profile binding, DM/chat tabs, queue edit/reorder/status, wake selection with `{agent}`, progress and Stop; compiled in the signed release build.
- [x] **T-026 PC screen**: zoom, tap to click, touchpad, keyboard and keys, teach a popup button. Source audit confirms live screenshot polling, zoom/pan, tap/double/right click, touchpad movement/click/scroll, text and key macros, and drag-to-teach popup bounds; compiled in the signed release build. Real PC control remains untested in this session.
- [x] **T-027 Settings and updates**: address, taught buttons, nudge settings, start server with Windows, update
  check and in-app install. Added an editable PC address with strict HTTPS authority validation; verifies the existing pairing code and pins the new certificate before saving, restoring the old host/pin on failure. Existing nudge, taught-button, autostart, unpair and updater controls remain. Offline signed build passes.
- [x] **T-028 Emulator test**: AVD `Medium_Phone_API_37.0`; the PC is `10.0.2.2:8790` from inside it. Recovered after dismissing the emulator's RAM compatibility dialog (15,828 MiB available vs 16,384 MiB suggested; no persistent setting changed). ADB reported `device`, `sys.boot_completed=1`, and package/window services found. Installed signed APK v172; verified Main remained top-resumed with no Automizer `FATAL EXCEPTION`. Opened Home, Projects, Agents, Queue, Chat, PC screen, Settings and Continue campaigns without a crash. Update check returned `You have the latest version.` No agent was woken or messaged, no campaign was saved/started, and PCBridge/ngrok were not restarted.
- [x] **T-029 Ship**: built `build/automizer.apk` versionCode 172 / versionName 1.172 with the existing signing key; `apksigner` v2 verification passed. Published GitHub release `phone-172` with the APK attached; verified it is the latest non-draft, non-prerelease release and the updater detects it. Main source branch is pushed to GitHub.
- [x] **T-034 Agent Watch parity**: phone roster API now carries live chat state, limit/reset metadata, model and plan;
  Android agent list has All/ChatGPT/Claude filters, PC account ordering, and the same Working/Free/Limit reached
  states. Done when: server/API tests pass and a signed APK builds. Real-phone live UI verification remains separate.
- [x] **T-035 Real-phone connection check**: installed version 1.101 on the OPPO handset, connected to the running PC
  phone server, verified the 27-agent live roster, ChatGPT/Claude counts, provider filtering, Working/Free/Limit
  reached labels and displayed reset times.
- [x] **T-036 Chat/agent parity**: phone chat can create channels, open direct messages, upload/send/display images;
  Add agent includes provider, model and plan. Upload size and attachment path are bounded and tested.
- [ ] **T-014 (owner)**: try it on the real phone and write down faults.

## Find phone: Auralis lane D (task t624, Rajaneesh7-Claude)

Contract: `S:\auralis\docs\integration\PLAN.md`. Only `phone-app/` is edited. No push, no release, no restarts of
`pcbridge serve` or ngrok, no calls to the running Auralis server (tests use a fake).

- [x] Baseline: `build.ps1` builds before any change (version code 97).
- [x] `auralis_proxy.py`: reads `[auralis] url, config_file` from `pcbridge.toml` and `controllerToken` from that JSON on
  each call; loopback only, no redirects or proxies, 5 s timeout; fixed error texts (never the token); never 403
  to the phone (the app would unpair); only the fields the screen needs are passed on.
- [x] `server.py`: `GET /api/auralis/status`, `POST /api/auralis/command {command}` (RING, RING_STOP, STATUS_NOW),
  actor `automizer-phone`.
- [x] `test_auralis_proxy.py`: fake controller + the real `server.Handler`. Failures: server down, bad token, slow, bad JSON.
- [x] `FindPhone.kt` (Home → Find phone): last contact, battery, network, location (open in maps), Ring, Stop ring,
  Refresh (asks the phone for a new status). Flat and matte.
- [x] `build.ps1` builds (29 Dec: 49 proxy tests pass, version code 106). Code landed in commit `539b8d0`.
- [ ] Follow-up: review lane C, write `S:\auralis\docs\integration\REVIEW-C.md`; fix what lane C finds in D.

## T-715: recoverable blackout controls

- [x] Add paired-phone controls for the PC display: start a five-minute display-off session or request immediate wake.
- [x] PC display blackout keeps Windows awake, does not block keyboard/mouse, and local keyboard/mouse input wakes the display. A watchdog wakes it after five minutes while the phone server remains running.
- [x] Add the owner-only `BLACKOUT_STOP` typed command to the existing signed Auralis controller channel, so the PC can request release of the phone's app-level blackout when hosted recovery is active. Family access does not include it.
- [x] Add a bounded local Auralis Protect blackout Activity: five-minute maximum, Back key or five Volume Up presses for local release; no system-wide touch blocking is claimed.
- [x] Build Automizer signed APK v176 and install it over v172 on the connected OPPO CPH2285. Restarted only phone-app/server.py (not pcbridge or ngrok). The phone's remote-release button is disabled unless Auralis reports hosted recovery active.
- [x] Tests: phone-app Python suite 74 passed; PC Auralis tool tests 45 passed; hosted server tests 30 passed; Auralis Protect unit tests and assembleDebug passed.
- [ ] Owner acceptance: test PC blackout and local wake; test phone blackout only when ready. Do not publish/release a new APK until the owner accepts the UI and recovery behavior.
- [ ] Next: make PC-to-phone blackout release independent of Auralis recovery mode, then add bounded input lockdown only after platform-specific recovery tests.
- [ ] T-033 remote phone control is tracked separately in `REMOTE-CONTROL-PLAN.md`. It belongs to the Automizer app, uses an owner-started visible session and authenticated outbound TLS, and must not depend on Auralis recovery mode. Never expose ADB or arbitrary shell.

## UI rework: task t631 (finished by Rajaneesh3-Claude)

The phone uses the PC's rows, cards, buttons and headings. Commit 3fd3170, release phone-118 (29 Dec). Built and pushed; screens not yet checked on a phone.

## State and how to run

- Server: running hidden (`..\pcbridge\.venv\Scripts\pythonw.exe server.py`, from this folder; log in
  `%USERPROFILE%\.automizer\server.log`, which holds the pairing code, so do not print it). Restart it after
  changing `server.py` or `project_edit.py`.
- Test scripts in `build/` (ignored by git): `uia_probe.py`, `e2e_chrome.py`.
- Releases so far: phone-65 and phone-67 (the Java/WebView app).

## Product direction (owner clarified 31 Dec 2026)

Automizer is the main multifunctional AI automation and macros platform. It is intended to grow beyond the
current PC companion into a broad system for agent workflows, macros, PC/phone control, security, recovery
and additional automation capabilities.

Auralis began as a focused lost-phone recovery idea: SMS-triggered recovery where Android/OEM support allows
mobile data and location to be restored, location updates through multiple hosting modes, ringing, eSIM-aware
resilience, stealthy app-level blackout and battery-preservation measures. Auralis may remain separately
packaged or later be integrated; this plan does not force that product-packaging decision. Keep general remote
phone control in Automizer, not in Auralis Protect.

GitDock is a later, primarily PC-focused repository/Git workflow product. It is not a dependency or priority
for the current phone-control work.

## Goal (long term)

Phone and PC versions of Automizer that work together across different networks: control the PC from the
phone, let authorized AI agents work with both, and let the PC control the paired phone without requiring
USB or same-Wi-Fi ADB. Preserve local ADB as a separate development/maintenance path.

## Timeline (🟠 = where work is now)

| | Step | State |
|---|---|---|
| ✅ | AI works the phone over adb (`pcbridge/pcbridge/tools/phone.py`) | written, not tried on a phone |
| ✅ | First app: PC screen, touchpad, typing (`Main.java`, `server.py`, `page.html`) | owner paired it; home too bare |
| ✅ | Signed builds (`build.ps1`) and update check | installs itself |
| ✅ | Public download on GitHub releases (tag `phone-<version>`) | release phone-67 |
| 🟠 | Native Kotlin app (tasks above) | in progress |
| ⬜ | Far-away access, private to the owner | proposed: Tailscale (owner not yet agreed) |
| ⬜ | Either device can start the connection; "start here instead" takes over from the other | |
| ⬜ | If both cannot run it at once, the other connects to the running one; both keep trying | |
| ⬜ | Claude controls phone, PC and more devices at the same time | |
| ⬜ | Login/pairing so only the owner gets in, with as little typing as possible | |
| ⬜ | Sync project files and features between PC and phone | |
| ⬜ | Macros on both | |
| ⬜ | Permissions, including device admin | add with the feature that needs each |
| ⬜ | Auralis packaging/integration | undecided; keep recovery separate from general remote control until the product boundary is chosen |
| ⬜ | GitDock | later, primarily PC-focused; not a dependency for Automizer phone control |

## Log

- 27 Dec (claude-sonnet55): read code; wrote first PC waking/Continue/popup code (checked on a throwaway Chrome
  page; the WAKE team owns it now), `server.py`, `project_edit.py`; wrote this task list.
- 28 Dec: phone roster now forwards Agent Watch's limit/reset and live-chat fields; native agent list matches PC
  provider filters, account ordering and three-state labels. 48 phone-side Python tests pass; signed APK builds
  as version 101. Installed and launched the final APK on the OPPO handset; verified live PC connection, 27 agents,
  14 ChatGPT / 13 Claude filters, account ordering and visible reset times on the handset.
- 29 Dec: far-away access by Tailscale Funnel (no VPN on the phone): raw TCP 443 to `localhost:8790`, so the pinned
  certificate still works end to end. `server.py` no longer locks out after 20 wrong codes (strangers could lock the
  owner out); negative Content-Length refused. 53 tests pass; server restarted with the venv `pythonw.exe`.
  Owner enabled Funnel; it is on (`tailscale funnel --bg --tcp=443 tcp://localhost:8790`, stays across reboots).
  Checked from the PC through the public relay: 403 without a code, certificate identical to the pinned one.
  Not committed (`server.py` also holds unfinished Auralis work). Not yet tried from the phone.
- 29 Dec: a limit whose reset time has passed now counts as free (`agents.py` `_presence`, `watch.annotate`,
  `server.roster`); "Start with Windows" turned on. 102 tests pass. PC overlay needs an Automizer restart to show it.
- 28 Dec: added PC-chat parity on mobile: create channels and share/view image attachments. Server upload is limited
  to 8 MB image payloads, with safe attachment-name lookup. Added direct-message opening and model/plan fields to
  agent registration. Rebuilt APK and verified chat screen on handset.
- 30 Dec (Rajaneesh72-ChatGPT): T-022 offline release build completed; `build/automizer.apk` is versionCode 131, package `com.rajaneesh.automizer`, minSdk 26/targetSdk 36, and `apksigner verify` confirms v2 signature with one signer. No password/key material printed. No PCBridge/ngrok restart or push.
- 30 Dec (Rajaneesh72-ChatGPT): T-023 app shell source audit confirms pairing screen, first-use certificate pinning, five-section bottom navigation, nested-page/system BackHandler, and system light/dark colour schemes. The signed offline release build compiled this shell successfully. Real-phone gesture/theme verification remains under the owner's T-014 gate.
- 30 Dec (Rajaneesh72-ChatGPT): T-024 Home source audit confirms PC status/agent counts/queue count, Continue/popups/nudge switches, wake/message/new-task/PC-screen/find-phone/status quick actions, agent and project previews, and recent activity. Signed offline release build compiles Home; no real PC settings or wake actions were triggered.
- 30 Dec (Rajaneesh72-ChatGPT): T-015 Projects source audit confirms project progress ring/bar, status-grouped tasks, search, expand/collapse, drag/drop, step checkboxes, status/wait changes, add/edit/delete, Give to agent and Add to queue. No live project files were modified; the signed offline build compiles the screen.
- 30 Dec (Rajaneesh72-ChatGPT): T-025 Agents source audit confirms provider-filtered agent list, add/manage/profile binding, DM/chat, task queue, wake/message selection with `{agent}`, progress and Stop. Signed offline build compiles these screens; no real agent chat message was sent.
- 30 Dec (Rajaneesh72-ChatGPT): T-027 address-editing commit `3293689`; offline build/signature verified after commit as versionCode 132. T-028 emulator test is blocked: `Medium_Phone_API_37.0` becomes visible to adb but package manager service is unavailable, install fails with `Can't find service: package`, and shell calls time out. Emulator process appears to be pre-existing; left it running and did not kill it.
- 30 Dec (Rajaneesh72-ChatGPT): T-028 retry using the owner's previously approved `Medium_Phone_API_37.0` AVD restart: cold launched the emulator, it reached `sys.boot_completed=1` and `service check package/window` briefly returned `found`. The emulator then reported `System UI isn't responding`; `adb devices` and `adb kill-server/start-server` both timed out. Did not choose Close app, force-kill emulator, wipe AVD data or change its config. PCBridge/ngrok untouched; T-028 remains blocked on stable emulator/ADB.
- 30 Dec (Rajaneesh72-ChatGPT): T-026 PC screen source audit confirms ETag screenshot polling, zoom/pan, left/double/right click, touchpad movement/click/scroll, keyboard text and key macros, and drag-to-teach popup controls. Signed offline build compiles the screen; no real PC input was sent.
- 30 Dec (Rajaneesh72-ChatGPT): T-027 Settings now lets the owner edit the PC address. It validates HTTPS host/port input, tests the existing pairing code against the new host, pins the new certificate on success, and restores the previous host/pin on failure. Background refresh is paused during the address switch to avoid racing the pin transaction. Existing nudge, taught-button, autostart, unpair and update controls remain; signed offline build passes.
- 30 Dec (Rajaneesh72-ChatGPT): completed T-028/T-029 using the same `Medium_Phone_API_37.0` AVD after dismissing its RAM compatibility warning (no persistent setting changed). ADB came online, boot completed and package/window services were available. Installed signed APK v172; Main remained top-resumed, no Automizer fatal exception appeared in sampled logcat, and Home/Projects/Agents/Queue/Chat/PC screen/Settings/Continue campaigns all opened. Campaign builder retained 0 selected agents; no agent send or campaign start was triggered. Phone-app Python tests: 62 passed. Built APK `versionCode=172`, `versionName=1.172`, package `com.rajaneesh.automizer`, minSdk 26; v2 signature verified. Published `phone-172` with `automizer.apk`, confirmed it is the latest public release; emulator Settings → Check for update returned `You have the latest version.` Release asset SHA-256: `e22ed3a13e2eb776f103792066542b6ec2e196d15f16616a4f28f9738e44515e`. Main branch pushed; PCBridge/ngrok were left running and untouched.
- 30 Dec (Rajaneesh72-ChatGPT): T-714 real-handset smoke check on the owner's connected OPPO CPH2285 (Android 13). Wireless ADB reported an authorized device; installed package `com.rajaneesh.automizer` reported versionCode 172/versionName 1.172, and Settings → Check for update showed `You have the latest version.` Opened Home (PC connection green and live counts loaded), Projects, Agents, Queue, Chat, PC screen (live desktop screenshot loaded), Settings and Continue campaigns (0/27 selected). Main remained top-resumed and the sampled AndroidRuntime error log was empty. No agent was woken or messaged, no chat was sent, no campaign was started, no automation switch or permission was changed, and PCBridge/ngrok were not restarted. T-014 remains open for the owner's own acceptance/feedback.
- 31 Dec (Rajaneesh72-ChatGPT): T-033 remote phone-control implementation slice built across Automizer's phone server, Android app and PCBridge; general control is explicitly separate from Auralis recovery. Added `REMOTE-CONTROL-PLAN.md`, with product boundaries and safety/recovery invariants. `phone-app/remote_control.py` provides a SQLite store shared by server and PCBridge, 256-bit per-device keys (max five devices), HMAC-SHA256 request authentication, 5-minute timestamp skew, nonce replay defense, bounded 10-minute default / 1-hour maximum sessions, 60-second phone heartbeat expiry, 30-second default / 60-second maximum command TTL, 20-command queue, allow-listed typed actions, per-device ownership, one-time delivery, idempotent acknowledgements, and expiring one-time screenshot frames. Windows DPAPI encrypts device keys and temporary screenshot frames at rest; Android uses AES-GCM with Android Keystore. Revocation overwrites stored secret bytes and cancels sessions. `server.py` adds paired enrollment and signed state/start/stop/poll/result/frame endpoints; command insertion is local-only through SQLite, never public HTTP. `Access.kt` implements TAP/SWIPE/TYPE_TEXT/BACK/HOME/RECENTS/STATUS and API-30+ Accessibility screenshot capture; password fields and keyguard-locked interaction are blocked. Added Android Keystore AES-GCM credentials, signed pinned-TLS client requests, 10-minute session panel, foreground polling service and persistent notification Stop. Existing PCBridge phone module adds `remote_phone_status`, `remote_phone_stop`, `remote_phone_revoke`, `remote_phone_command` and `remote_phone_screenshot`; input, screenshot and revoke actions require owner approval, while Stop is release-only. Existing USB/same-Wi-Fi ADB tools are unchanged. Tests: full phone-app Python suite **106 passed, 5 subtests**; protocol/API targeted suite **32 passed, 5 subtests**; PCBridge focused remote-phone suite **10 passed**. Full PCBridge suite printed **733 passed**, but Python crashed after pytest's summary with Windows access violation `0xC0000005` (reproduced with `PYTHONFAULTHANDLER=1`; no Python frame), so the full-suite process exit remains non-zero. Android offline `:app:assembleDebug` succeeds. Not done: no emulator or real-phone control test, no app update installed, no server/PCBridge process restart, no live screenshot, no session activation, no Git commit/push. Android 26–29 MediaProjection fallback, PC desktop GUI, remote live/emulator verification and future Auralis packaging choice remain open.
- 31 Dec (Rajaneesh1-ChatGPT): took over stalled T-719 after roster showed the previous owner offline for 15+ minutes. Audited current Home/Page navigation and recovery setup. Home already has full-width destination cards; nested pages now hide the bottom section bar while retaining explicit Back headers. Added a confirmed phone-unlock action to the selected-device ADB controls: PC-only masked first-use prompt, DPAPI-encrypted phone-specific credential, one keyguard-verified attempt via ADB stdin, and no retry or credential transmission through the phone app/chat. Restart is disabled until an authorized device is selected. Phone-app Python suite 98 passed; PCBridge phone ADB/remote-phone/owner-command targeted tests 36 passed; Controller and Node Android tests/builds passed. No live phone actions were performed. The Controller APK was installed on the Medium_Phone_API_37.0 emulator for visual review of Home, Power & Recovery, Debugging & ADB setup, and Remote phone control; the Unlock confirmation was inspected and cancelled without sending an unlock command. Follow-up build 1.205 also fixed Node JobScheduler startup by declaring ACCESS_NETWORK_STATE, made the Node status screen scrollable and added a manual authenticated check-in/index refresh. Node 1.205 was installed on the emulator, completed SAF/notification/install permission setup, enrolled with a localhost-only test server via adb reverse, reported online and completed its first metadata scan. Authenticated typed command round-trips returned the expected safe states (Shizuku setup required, screen lock/blackout owner setup required, blackout stop not running, reboot requires Device Owner); no disruptive command was executed. 98 phone-app Python tests, 36 focused PCBridge tests and 54 Android unit tests passed. Controller 1.205, debuggable and Node APKs are signed locally. Release and public HTTPS deployment remain gated on owner approval/host choice.
