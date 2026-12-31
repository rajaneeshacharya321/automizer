# T-723 — optional Shizuku setup and verified Node readiness

## Goal
Add an optional, truthful Shizuku privilege-bridge setup to the bottom-tier Android Node package. The storage Node remains usable without Shizuku; Shizuku is not a required setup gate and does not grant the Node Controller authority.

## Baseline
- Node flavor package ID: com.rajaneesh.automizer.node.
- Node first-run wizard is in app/src/main/java/com/rajaneesh/automizer/NodeSetup.kt. After required setup it shows a minimal Node splash.
- Node-specific merged manifest is app/src/node/AndroidManifest.xml; do not modify the Controller main manifest or T-719-owned Controller files.
- Android minSdk 26. Shizuku Wireless Debugging bootstrap is supported on Android 11+ (API 30+).
- Shizuku API 13.1.5 and provider artifacts are already present in the local Gradle cache.
- Official Shizuku API docs state that unrooted Shizuku must be manually restarted after each reboot; binder presence and explicit app authorization must be checked independently.

## Owned files
- app/build.gradle.kts (Shizuku API/provider dependencies)
- app/src/node/AndroidManifest.xml (Node-only ShizukuProvider and package visibility)
- app/src/main/java/com/rajaneesh/automizer/NodeSetup.kt (minimal status/setup entry)
- app/src/main/java/com/rajaneesh/automizer/NodeShizuku.kt (new Shizuku integration/policy)
- app/src/test/java/com/rajaneesh/automizer/NodeShizukuPolicyTest.kt (new)
- phone-app/STORAGE-BRIDGE-PLAN.md
- phone-app/NETWORK-SERVER.md if necessary

## Readiness contract
- ready: binder alive, Automizer Node's Shizuku permission granted, and Shizuku.getUid reports a supported UID.
- shizuku_not_authorized: binder alive but permission not granted; show an explicit owner request action.
- shizuku_stopped_after_reboot: Shizuku had been verified ready on a prior boot, current boot count changed, and binder is now unavailable.
- setup_required: manager app absent and no working binder.
- temporarily_unavailable: manager app present but binder unavailable on the same/unknown boot. Do not claim Wireless debugging is off unless Android exposes a reliable signal.
- unsupported: wireless-debugging bootstrap is unavailable on this Android version. A working already-running binder can still be reported ready.

## Safety boundaries
- Use the documented Shizuku.getUid API to distinguish ADB shell UID 2000 from root UID 0. Do not execute a shell command or infer root from permission alone; Shizuku API 13.1.5 marks newProcess private/deprecated.
- Do not add arbitrary shell input, public ADB listeners, remote command routes, adb.shell server grants or remote execution in this milestone.
- Shizuku permission is owner-granted. Do not silently start/restart Shizuku, toggle Developer Options/Wireless debugging, or bypass pairing.
- Keep the Node headless/minimal after setup: only a small status/repair entry point is added to the existing splash.
- Shizuku remains optional and does not block storage enrollment or file transfer.

## Verification
- Pure policy tests for every readiness state and reboot transition.
- Android Node unit tests and signed Node release build; ensure Controller release still compiles.
- Python suite unchanged and passing.
- No live Shizuku pairing or real-phone execution in this milestone; clearly record that limitation.
- Preserve unrelated dirty pcbridge files and all T-719-owned files. Commit only the owned paths; no push or live device actions.
