# Automizer phone app: plan

"The phone app" means this folder: the Android version of Automizer (package `com.rajaneesh.automizer`).
The owner's own words are in `REQUESTS_raw.md` (on the PC only, not on GitHub). Update this file after any work.

## Goal
Phone and PC versions of Automizer that work together: control the PC from the phone, let AI (Claude) work on
both, from anywhere, with several devices at once.

## Timeline (🟠 = where work is now)

| | Step | State |
|---|---|---|
| ✅ | AI works the phone over adb (`pcbridge/pcbridge/tools/phone.py`) | written, not tried on a phone |
| ✅ | First app: PC screen, touchpad, typing (`Main.java`, `server.py`, `page.html`) | built, not run |
| ✅ | Signed builds (`build.ps1`) and update check | installs itself; not tried |
| ✅ | Public download on GitHub releases (tag `phone-<version>`) | release phone-65 |
| 🟠 | Try all of the above on the real phone and PC | next |
| ⬜ | Far-away access, private to the owner | proposed: Tailscale (owner not yet agreed) |
| ⬜ | Either device can start the connection; "start here instead" takes over from the other | |
| ⬜ | If both cannot run it at once, the other connects to the running one; both keep trying | |
| ⬜ | Claude controls phone, PC and more devices at the same time | |
| ⬜ | Login/pairing so only the owner gets in, with as little typing as possible | |
| ⬜ | Sync project files and features between PC and phone | |
| ⬜ | Macros on both | |
| ⬜ | Permissions, including device admin | add with the feature that needs each |
| ⬜ | Maybe merge Auralis into it | undecided |

## Rules for agents
- The GitHub repo is PUBLIC. Never put a password, pairing code, tunnel address or key in code or releases.
- Signing key: `%USERPROFILE%\.automizer` (release.jks, release.pass). Never replace it, or updates stop installing.
- Build: `build.ps1` (version = git commit count). Release the APK as tag `phone-<that number>`, or the app
  will not see the update.

Asked later on 2026-12-27: home screen like the PC, projects and project management (list only so far), wake agents and message all except self (not built; wake fails when the page loads slowly), auto Continue and popup closing without AI tokens (first version: exact-picture auto-click).
