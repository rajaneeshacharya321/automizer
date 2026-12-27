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
- [ ] **T-022 Kotlin project**: Gradle files under `phone-app/`, `build.ps1` builds, signs and copies the APK to
  `build/automizer.apk`. Done when: a signed release APK builds offline. (`Main.java` is then unused.)
- [ ] **T-023 App shell**: pair screen, pinned HTTPS, bottom navigation (Home, Projects, Agents, Screen,
  Settings), back behaviour, light and dark theme.
- [ ] **T-024 Home**: PC state, switches (Continue, popups, nudge), quick actions, agents, projects, activity.
- [ ] **T-015 Projects**: progress list, tasks by status, tick steps, set status, add task, hand a task to agents.
- [ ] **T-025 Agents**: list, task queue, chat, wake / message all with `{agent}`, progress and stop.
- [ ] **T-026 PC screen**: zoom, tap to click, touchpad, keyboard and keys, teach a popup button.
- [ ] **T-027 Settings and updates**: address, taught buttons, nudge settings, start server with Windows, update
  check and in-app install.
- [ ] **T-028 Emulator test**: AVD `Medium_Phone_API_37.0`; the PC is `10.0.2.2:8790` from inside it.
- [ ] **T-029 Ship**: start `server.py` hidden, commit `phone-app/` only, publish the APK as release `phone-<n>`
  with `gh release create` (no push), update this file, README and BACKLOG.
- [ ] **T-014 (owner)**: try it on the real phone and write down faults.

## State and how to run

- Server: running hidden (`..\pcbridge\.venv\Scripts\pythonw.exe server.py`, from this folder; log in
  `%USERPROFILE%\.automizer\server.log`, which holds the pairing code, so do not print it). Restart it after
  changing `server.py` or `project_edit.py`.
- Test scripts in `build/` (ignored by git): `uia_probe.py`, `e2e_chrome.py`.
- Releases so far: phone-65 and phone-67 (the Java/WebView app).

## Goal (long term)

Phone and PC versions of Automizer that work together: control the PC from the phone, let AI (Claude) work on
both, from anywhere, with several devices at once.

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
| ⬜ | Maybe merge Auralis into it | undecided |

## Log

- 27 Dec (claude-sonnet55): read code; wrote first PC waking/Continue/popup code (checked on a throwaway Chrome
  page; the WAKE team owns it now), `server.py`, `project_edit.py`; wrote this task list.
