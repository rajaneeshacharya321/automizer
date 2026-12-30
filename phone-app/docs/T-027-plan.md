# T-027 plan — Settings and updates

## Scope
Work only in `phone-app/`. Do not restart PCBridge/ngrok, do not send to real agent chats, do not print signing material, and do not push.

## Audit
- `Settings.kt` already exposes nudge settings, taught popup count/forget, Teach on PC screen, Start with Windows, connection display/unpair, version and manual update.
- `Updater.kt` checks the public GitHub latest release, downloads the release asset, installs via PackageInstaller and handles pending user action/errors.
- Gap: Settings shows the current PC host but does not let the owner edit it. The pairing screen can change the host, but that requires leaving Settings and re-entering the pairing flow.

## Plan
1. Add a PC address editor to Settings, prefilled with `Store.host`.
2. Normalize only HTTPS host/address input, default port 8790 when omitted, reject blank/path/query/fragment and malformed values.
3. On save, temporarily use the new host and clear the old certificate pin, then verify with `GET /api/settings` using the existing pairing code. On failure restore the old host and pin; on success keep the new host and the newly pinned certificate.
4. Keep the existing nudge, taught-button, autostart, unpair and updater controls unchanged.
5. Build the signed release APK offline and verify package/version/signature. No live PC API changes or PCBridge restart.

## Acceptance
- Address can be edited in Settings without exposing or changing the pairing code.
- A changed host is accepted only after the existing pairing code succeeds over the new pinned HTTPS connection.
- Failed host changes restore the previous host and certificate pin.

## Implementation checkpoint — 30 Dec 2026
- Added `normalizePcAddress`: HTTPS-only, rejects paths/query/fragments/userinfo/whitespace and invalid ports; defaults host-only inputs to port 8790 and accepts bracketed IPv6 with explicit or default port.
- Added Settings address editor. It tests the new host with the existing pairing code before accepting it, saves the new certificate pin only on successful verification, and restores the previous host/pin on failure.
- Paused periodic Settings and Shell refresh while the host/pin transaction runs, avoiding a concurrent refresh that could unpair or race the pin update.
- Existing nudge, taught-button, autostart, unpair and updater controls are unchanged.
- `build.ps1` passed offline after the change; final `build/automizer.apk` is 1,416,766 bytes, package `com.rajaneesh.automizer`, versionCode 132, minSdk 26 / targetSdk 36. `apksigner verify --verbose` confirms APK Signature Scheme v2 with one signer.
- Existing settings and update controls still compile and remain present.
