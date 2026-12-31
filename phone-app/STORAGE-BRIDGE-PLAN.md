# Automizer Storage Bridge and device hierarchy

Status: architecture, local persistence/policy layer, standalone Android Node package,
authenticated Node metadata transport, read-only resumable Node-to-Controller file export,
optional local Shizuku readiness/setup, server-routed typed Shizuku status reporting,
a separately granted one-shot Android screen-lock operation, bounded locally dismissible
phone screen blackout, and a Device Owner-gated remote reboot action are present. The Controller
desktop/mobile UIs are not yet integrated with the new Network Server. Remote Shizuku shell
commands, remote unlock, two-way sync and other remote device-control routes are not enabled.

## Node product experience (owner clarification, 31 Dec 2026)

The bottom-tier app is not a reduced controller. It is an **enrollment/setup shell that
becomes a headless node**. It never exposes operational device controls, storage browsing,
controller dashboards or commands to other nodes.

### Two phases

1. **Setup / enrollment:** a guided, one-time wizard identifies the device, explains the
   capabilities the owner selected for it, requests each required Android/Windows permission
   through the official OS flow, enrolls it with the Automizer Network Server, records the
   server-issued identity and approved scopes, and verifies the resulting capability state.
   The wizard distinguishes required, optional,
   denied, unavailable and later-revoked capabilities. It must never claim that a permission
   was granted merely because its settings page was opened.
2. **Headless node:** after enrollment, the launcher Activity becomes a quiet, branded static
   Automizer Node splash with no operational controls. The worker/service components operate
   independently of that Activity. Opening the app does not expose a controller UI. A setup
   entry point is available only for re-enrollment or permission repair when explicitly
   needed (for example, following a reset or revoked permission); it does not grant new
   authority without controller/owner approval.

The launcher may use a distinctive abstract image or Automizer Node artwork, but must not
impersonate an unrelated game or app. The user should always be able to identify which
software is installed, which Automizer Network Server it is enrolled with, and which account
owns the enrollment.

### Permission and capability onboarding

- Show a capability checklist based on the actual grants requested by the controller and
  the node's platform. Do not request every permission in the manifest indiscriminately.
- Explain purpose, data exposed, and effect before opening the system's permission/settings
  screen. Re-check the system state on return and show the exact result.
- **Storage read:** prefer Android Storage Access Framework tree grants for selected areas.
  Where broad shared-storage indexing is an essential, disclosed backup/file-management core
  function, offer the `MANAGE_EXTERNAL_STORAGE` Settings grant and report its remaining
  protected paths accurately. All-files access does not unlock app-private data or every
  protected Android directory.
- **Storage write/delete:** a separate scope from reading. Default to read-only and
  phone-to-PC copy. Do not request destructive access unless the owner explicitly enables a
  controller feature that needs it.
- **Background execution:** explain battery optimization and network constraints. Use
  WorkManager for deferrable scans/sync; show pending/deferred status honestly. If a truly
  continuous operation needs a foreground service, it must display the OS-required ongoing
  notification and be started within Android's allowed conditions.
- **Notifications:** request notification permission when needed for visible transfer status,
  failure alerts or foreground-service notifications.
- **Device Admin / Device Owner:** optional and only when a named device-policy capability
  actually requires it. Explain the exact policy actions. Ordinary Device Admin activation
  requires an explicit user confirmation and is not equivalent to fully managed Device Owner.
- **Accessibility:** never treat this as a generic automation permission or request it for
  storage syncing. Only include it where the product has a legitimate accessibility use,
  explains it transparently, and satisfies the platform's accessibility-service policy.
- **Automatic updates:** enable the supported self-update path where Android permits it;
  retain a clear recovery/update path and handle `STATUS_PENDING_USER_ACTION` when the OS
  requires the owner to approve installation.
- ADB / Developer Options are development and maintenance paths, not prerequisites for the
  production node's normal storage bridge.

### No-controller-authority invariant

The node package has no device picker for managing peers, no outbound command composer,
no node-to-node discovery/control feature and no role switch. Its outbound network client
may only check in with its configured Automizer Network Server, send the data the owner
granted, receive authenticated instructions routed by that server from an eligible controller,
and report execution/results. It has no direct controller or peer authority. Tier is bound to
its server-side enrollment record; a client cannot self-promote.

For Android, use a distinct Node application ID/build flavor from the full Controller app so
the two can coexist and update independently. Do not convert an installed Controller into a
Node through an ordinary updater package. Apply the analogous separation to PC Controller
and PC Node installation/service packages.

## Product model

Automizer is a server-centred, multi-controller and multi-node ecosystem. The Automizer
Network Server is the shared authority for account membership, device identity, tier, grants,
presence, command routing, transfer jobs, concurrency arbitration and audit history. The
server is not one of the controllers and is not permanently owned by a particular PC or phone.
It may be hosted or self-hosted; clients use an explicitly configured server URL and trust
identity.

The existing full PC app and full phone app remain top-tier Controllers. Additional PC and
phone Controller variants may join the same server. Separate PC Node and Phone Node variants
enroll with that server as bottom-tier clients. A controller is never the server merely because
it initiated enrollment. Every device has a stable server-issued ID, platform, trust tier,
display name, presence/last-seen state and explicit per-controller grants. The network
connection is authenticated per device; a caller-declared tier is never trusted.

### Server and controller model

- Controllers and nodes independently authenticate to the same configured Network Server.
  Nodes are enrolled to the owner's server/account, not paired permanently to one controller.
- The server stores the authoritative device registry, owner/account membership, controller
  peer approvals, per-controller-to-node scopes, revocations, presence, audit events, pending
  commands and transfer/schedule state. A client-side cache is not authoritative.
- Any eligible Controller may manage an enrolled Node only within that Controller's own
  approved scopes. Two controllers can operate on the same node without granting either
  controller the other's private permissions or session keys.
- Simultaneous requests are arbitrated by the server. Read-only operations may coexist;
  conflicting writes, deletes, settings changes and exclusive remote-control sessions use
  leases/serialization and report which controller currently owns the operation.
- Controller-to-controller access is server-mediated and requires both controllers to approve
  the peer link and the exact scopes. Neither approval implies node access beyond that
  controller's separately granted node scopes.
- If a controller disconnects, other eligible controllers continue to work. If the server is
  unreachable, clients keep only bounded, signed/queued work that is safe to defer; no device
  elects itself server or silently widens authority. Revocations and destructive actions must
  fail closed until server authorization can be checked.
- Server URL changes, account recovery, certificate/key rotation and server migration are
  explicit owner-controlled flows. Never silently enroll a device with a different server.

### Current tiers

| Tier | Name | Variants | Authority |
|---:|---|---|---|
| 100 | Controller | Existing full PC Automizer and full Android Automizer | Can manage lower-tier nodes within owner-approved grants. Controllers can mutually manage one another only after both sides accept a peer link and agree on scopes. |
| 0 | Node | Headless PC Node and headless Android Phone Node | Can only provide the services/data granted by a controller and execute authorized typed commands from it. Cannot control devices, issue peer commands or read controller/peer data. |

Tier 50 is reserved for a future middle tier but is not accepted by the current protocol.

### Relationship rules

- Controller -> node: server-routed, one-way control and data access, limited to scopes
  approved for that specific controller/node pair by the owner. Nodes check in with the server
  and execute only authenticated, authorized typed requests routed by it.
- Controller <-> controller: mutual, server-mediated relationship. Neither side can inspect
  or control the other until both have approved the peer link and relevant scopes.
- Node <-> node: denied, even when both are the same platform or owner account. Nodes have no
  peer discovery, peer command or peer data-read authority.
- Node -> controller: no control, browsing, or data-read authority.
- Tier and permissions are stored server-side at enrollment/approval. A client cannot promote
  itself or widen its own grants. Revocation stops future command delivery and cancels pending
  jobs for the revoked scope.
- Storage read, storage write/delete, device control, ADB bridge, remote UI/accessibility,
  background sync and file transfer are separate grants. Read-only storage access is the
  initial default; destructive operations require an additional grant and explicit confirmation.

## Remote ADB Bridge

### Preferred design: on-device Shizuku bridge through the Network Server

The default remote-command path should not expose Android's ADB TCP port to the internet.
Instead, initialize an on-device privilege bridge during Phone Node enrollment:

1. On Android 11+, guide the owner through Developer Options -> Wireless debugging and
   Shizuku's pairing-code flow on the same phone. Shizuku's documented flow pairs its local
   service with the phone's own Wireless Debugging pairing service; no PC needs to be beside
   the phone for this local bootstrap.
2. The owner explicitly starts Shizuku and authorizes the Automizer Node package in Shizuku.
   The node checks the actual Shizuku binder/service state and records whether it is connected,
   stopped, unsupported or revoked. Opening the Settings screen is not proof of readiness.
3. While available, the node executes approved shell-level operations locally through the
   Shizuku API. The PC/phone Controller sends a typed request to the Automizer Network Server;
   the server verifies that Controller's individual `adb.shell` grant for this Node, then
   routes the request over the Node's authenticated outbound server session. The node validates
   it again locally, executes it and returns bounded output/status.
4. This is a remote ADB-powered command bridge, not a remote USB connection and not a claim
   that the PC has a raw ADB transport to the phone. Host-side ADB features such as
   `adb install`, `adb pull` and `adb push` must use dedicated, separately implemented
   transfer/install workflows; they must not be falsely represented as shell commands.
5. The bridge works across networks because the Node initiates its encrypted connection to
   the configured server. A private mesh VPN (for example, a Tailscale/WireGuard-style network)
   may additionally be offered for diagnostics or a future direct ADB transport, but it is
   not required for the server-routed command path.

### Wireless debugging persistence and honest availability

- The owner may leave Android Wireless debugging enabled. The setup guide should show the
  exact Developer Options path, the per-device "Disable adb authorization timeout" option
  where available, and the vendor-specific background/battery settings that may be needed.
- When both ADB transports are off, the Phone app offers an owner-started recovery macro. If
  Automizer Accessibility is enabled, it opens Android Developer options and locates the
  Wireless debugging controls by their visible accessibility labels. It must not use fixed
  screen coordinates. It checks the resulting setting after the attempt and reports whether
  it was enabled, already on, not found or requires manual action. Android confirmation and
  pairing prompts remain owner-controlled. If Accessibility is unavailable or the OEM Settings
  layout cannot be identified safely, the app opens the relevant settings page and the owner
  can enable Wireless debugging manually. This is a recovery convenience, not an ADB bypass.
- Do not silently toggle Developer Options, USB debugging or Wireless debugging. A normal
  third-party app cannot promise it can re-enable these protected settings after Android or
  an OEM disables them. The macro is only a visible, owner-invoked accessibility interaction.
- Important limitation: Shizuku documents that its wireless-debugging startup steps must be
  repeated after every reboot. Leaving the Wireless debugging toggle on does not by itself
  prove that the Shizuku service is running. On an unrooted stock device, the node must report
  `shizuku_stopped_after_reboot` and guide the owner back through Shizuku's on-device
  wireless-debugging startup flow; never claim unattended shell access until the service is
  verified running.
- Rooted/system-managed devices may offer a separate startup integration, but that is an
  optional device-specific path and must never be assumed or silently enabled. Device Admin
  alone is not equivalent to root and must not be advertised as an ADB persistence solution.
- Display precise readiness states: `unsupported`, `setup_required`,
  `wireless_debugging_off`, `pairing_required`, `shizuku_not_authorized`,
  `shizuku_stopped_after_reboot`, `ready`, `temporarily_unavailable` and `revoked`. Keep
  Wireless debugging state separate from Shizuku service state: enabling the former does not
  automatically mean the latter is running or paired.

### References

- Shizuku setup and reboot behaviour: https://shizuku.rikka.app/guide/setup/
- Shizuku API and shell-identity integration: https://github.com/RikkaApps/Shizuku-API
- Android ADB pairing and Wireless debugging requirements: https://developer.android.com/tools/adb

### Command safety

- The normal API accepts command IDs and typed arguments, not arbitrary shell strings.
  Maintain a server-side allowlist of supported operations and validate arguments, target,
  timeout, output size and required capability on both server and node.
- A separately named unrestricted shell grant may be added only as an advanced owner-enabled
  scope with a clear warning, per-controller authorization, visible audit trail, short-lived
  session token and immediate revocation. It is off by default.
- Never accept a command from one Node and execute it on another Node. The node only executes
  requests authenticated and routed by the Network Server.
- Do not queue interactive or destructive shell requests while the node is offline. Expire
  stale commands; require a fresh server authorization when the node reconnects.

## Storage Bridge

### Phone scanner

- User explicitly grants Android's broad shared-storage access where available. Use the
  Storage Access Framework for additional directories that need a tree-specific grant.
- Enumerate accessible internal/shared/removable volumes; report inaccessible roots and
  protected areas rather than pretending the index is complete.
- Never claim access to Android's protected app-private/system data. The initial scope is
  user-accessible files, not bypassing Android sandbox restrictions.
- Produce stable relative paths, kind, size, modification timestamp, MIME type and optional
  SHA-256. Hashing large files is lazy/streamed and is not required for every scan.
- Initial full scan, then incremental scans. A partial/permission-denied scan must not
  delete old entries. A completed scan reconciles only the accessible portion; explicitly
  inaccessible subtrees retain their last known entries.
- Run opportunistically on reconnection and on a configurable schedule. Android may defer
  background jobs under power/network restrictions; show pending/deferred status honestly.

### PC index and browser

- A per-device, per-volume directory tree is stored in a local SQLite database under the
  user's Automizer data directory, outside the repository.
- The index is metadata-only. File bytes are copied only by explicit transfer jobs or
  selected recurring backup rules.
- A browser shows every enrolled device, its tier and online/last-seen status, volumes,
  folder tree, metadata, scan completeness and last successful scan.
- Queue entries identify source device/volume/path, PC destination, schedule, filtering,
  retention and conflict policy. Offline devices leave jobs pending; reconnecting resumes
  them. Chunked transfers use hashes, temporary files and atomic final rename.
- Sync defaults to non-destructive phone-to-PC copy. Mirror deletion and two-way sync are
  opt-in, previewable and versioned; no remote delete occurs merely because an incomplete
  scan omitted a path.

## Delivery sequence

1. **Foundation (current):** hierarchy policy module/tests and SQLite metadata index/tests.
2. **Network Server and registry:** server identity/configuration, account membership, stable
   device enrollment, immutable initial tier, per-controller grants, heartbeats/presence,
   revocation, audit and controller peer invitations/approval. Build the server before
   treating any client as an authority.
3. **Authenticated client transport:** outbound node/controller sessions, reconnect/backoff,
   message expiry, key rotation, server routing and concurrency leases. No inbound public ADB
   port is required for routine remote commands.
4. **ADB privilege bridge:** guided Shizuku setup, capability verification, readiness state,
   typed command protocol and audited execution through each node's authenticated server
   session. Add optional private-VPN direct ADB diagnostics only after testing actual Android
   interface binding, port discovery, host-key pairing and OEM behaviour.
5. **Phone indexing:** permission onboarding, volume discovery, scanner, incremental scan,
   authenticated index upload and scan completeness reporting.
6. **PC browser:** show all enrolled devices, online/last-seen status, volumes, expandable
   storage tree, search, preview and selection. Keep it separate from the current phone
   remote-control session UI.
7. **Transfer engine:** authenticated manifest/chunk protocol, resumable transfers, queue,
   per-device quotas, integrity verification, safe destination containment and atomic writes.
8. **Scheduler:** reconnect trigger, daily/weekly schedules, filters, retries and conflict
   policy. Default to copy-only and phone-to-PC.
9. **Node variants:** separate PC Node and Android Phone Node packages. Implement guided
   first-run server enrollment, permission/capability verification, then switch to a static
   branded launcher and headless workers. No general control UI or impersonation of another
   app. Full controller variants remain top-tier clients.
10. **Controller peer links:** two-sided invitations/approval and scoped mutual access.
11. **Later:** middle tiers, group policy, delegated controllers and advanced two-way sync.

## Security and reliability invariants

- The Network Server is the authority, not any controller. Controllers and nodes authenticate
  independently; node enrollment is account/server-scoped, not controller-owned.
- Do not expose the Android ADB listener on a public IP or forward its port from a router.
  Routine remote operations use the node's authenticated outbound server session and local
  Shizuku bridge. Any future direct ADB-over-VPN mode must use private addressing, encrypted
  ADB Wi-Fi transport, explicit host-key trust and a verified interface/port reachability test.
- Server authorization is per Controller -> Node pair and per operation. A grant to one
  controller does not automatically grant the same access to another controller.
- Remote ADB readiness is determined by a live Shizuku service check, not by the Wireless
  debugging toggle alone. Reboot-related unavailability must be visible and fail closed.
- Authenticate every device request with a per-device key, timestamp, nonce/replay guard and
  TLS certificate pinning. Do not use the shared first-pairing code as a long-term storage API.
- Enforce tier and scope checks on every server operation, including file metadata, chunks,
  remote commands and agent-mediated requests. UI hiding is not authorization.
- Bind every transfer to an enrolled device, authorized path, destination root and job ID.
  Reject traversal, symlinks escaping a granted tree, oversized manifests and unexpected
  chunk offsets. Stream files; never base64-encode whole large files into JSON.
- Apply per-device storage quotas, rate limits, file-size limits and cancellation. Record
  who requested each job and its result without logging file contents or credentials.
- Revoking a device immediately stops command delivery and transfer jobs; it does not
  silently delete local backup copies.
- Only devices under the same owner/account trust domain are paired. An online device is
  not automatically trusted merely because it is on the same Wi-Fi.
- The node's minimal launcher appearance is not a mechanism for hiding its identity or
  bypassing platform permission/notification requirements. OS-visible permission prompts,
  admin activation and foreground-service notices remain explicit and truthful.

## First-layer implementation

- `device_hierarchy.py` defines the controller/node authorization rules and reserves tier 50.
- `storage_bridge.py` stores per-device/per-volume metadata snapshots. Incomplete scans do
  not delete old entries; completed scans preserve explicitly inaccessible subtrees.
- Tests cover tier denial, mutual peer approval, path traversal rejection, device/volume
  isolation and partial-scan safety.

## Android Node package checkpoint (31 Dec 2026)

- Gradle now builds a separate `node` flavor with application ID
  `com.rajaneesh.automizer.node`; the existing Controller keeps
  `com.rajaneesh.automizer` and its current launcher flow.
- The Node manifest removes Controller-only camera, microphone, contact, phone, location,
  broad-storage, overlay, usage, secure-settings, Accessibility, notification-listener,
  device-admin and remote-session components. It uses a persistent read-only Storage Access
  Framework tree grant instead of requesting all-files access.
- First launch guides the owner through storage selection, notifications, battery background
  guidance and Android's per-package install permission. Required grants are checked against
  Android's actual state before local setup can be marked complete.
- After setup, the launcher is a minimal Automizer Node splash with a repair entry point.
- A persistent Android JobScheduler job checks GitHub Releases daily when network access is
  available. A boot/package-replaced receiver ensures the job is scheduled after reboot and
  app replacement. The updater selects `automizer-node.apk` for this package.
- Android can still defer jobs or require owner approval for an APK installation. The app
  cannot guarantee force-stop immunity, OEM autostart behaviour or silent installation on
  every device. Battery exemption improves reliability but is not a universal guarantee.
- At the time of this initial package checkpoint, Network Server enrollment and storage
  indexing were not yet wired. The later Network Server checkpoint below supersedes that
  limitation and records the implemented enrollment/metadata path.

## Network Server and live Node storage metadata checkpoint (31 Dec 2026)

- `network_server.py` is an independent Python service with its own SQLite device registry,
  Controller registry, per-Controller/per-Node grants, command queue and persistent storage
  metadata index. It is not the phone Controller's local pairing server.
- A Node enrolls with a server-issued `node-*` identity and secret. Server tier is fixed to 0;
  the client cannot select or promote its tier. The Android app encrypts its secret with an
  Android Keystore AES-GCM key.
- Node/Controller requests use HMAC signatures, timestamps, random nonces and replay rejection.
  Non-localhost server binds require HTTPS certificate/key files. The app and admin CLI refuse
  remote plaintext HTTP.
- The Node now runs network-constrained JobScheduler check-ins (15-minute minimum period),
  daily metadata scans, and daily updater checks. JobScheduler may defer execution according to
  Android/OEM policy. The selected SAF folder is read-only: metadata is indexed, and file bytes
  leave the phone only for a Controller-requested export with an active storage.read grant.
- Controllers can be provisioned and granted access through network_admin.py. Only
  storage.read and storage.sync grants are enabled. Supported remote actions are the
  typed storage.scan and storage.transfer.prepare commands; arbitrary shell strings are
  never accepted.
- The controller API exposes granted-node listing and paged storage metadata browsing.
  The command queue retries delivered commands after a lease timeout if no result arrives.
- Python tests cover enrollment, tier assignment, bad enrollment codes, HMAC/replay checks,
  per-controller storage grants, typed command authorization and metadata upload.
- This still is not the completed end-to-end Automizer network product: the existing Controller
  UIs do not yet store Network Server identities or expose the new storage browser. Remote
  screen/device control, Shizuku, ADB, controller peer links and server account federation
  remain unimplemented. Read-only file export is now available through the Network Server
  API and minimal owner CLI, but not through the normal Controller UI.

The hierarchy policy, local metadata index, Android SAF scanner, Node enrollment/check-in
client and server metadata API are implemented and tested in this checkpoint. Controller
desktop/mobile storage browser, remote device control, Shizuku/ADB, controller peer links
and account federation remain future delivery steps and must not be represented as working
until implemented and tested.

## Resumable read-only file export checkpoint (31 Dec 2026)

- Added a disk-backed transfer ledger and staging store in storage_transfers.py.
  Jobs are bound to one Node, one Controller, one indexed relative path and a 24-hour
  expiry. File size is capped at 512 MiB; chunks are 256 KiB; active jobs and reserved
  spool bytes are quota-limited, and chunk requests are rate-limited per identity.
- Network Server routes authorize transfer creation against the exact Controller's
  storage.read grant and the Node's current indexed file metadata. The Node receives
  only a typed storage.transfer.prepare job; no arbitrary path or shell command is
  accepted from the Controller.
- The Node uploads sequential chunks using its existing HMAC-authenticated identity.
  Repeated identical chunks are idempotent; gaps, conflicting retries, wrong Node IDs,
  invalid offsets and oversized chunks are rejected. A final SHA-256 check is required
  before the staged file becomes downloadable.
- Controllers can inspect job state and retrieve bounded chunks only when the same
  Controller/Node storage.read grant is still active. Revoking that grant or either
  identity cancels jobs and removes staged bytes.
- The Android Node resolves the indexed relative path inside its persisted read-only SAF
  tree, streams the file, resumes at the server-confirmed chunk boundary, verifies
  indexed size/hash and reports completion. Failed network operations leave the command
  unacknowledged so the server can redeliver it.
- network_admin.py download waits for completion, verifies each chunk and the final hash,
  rejects destination traversal/symlinks and writes through a temporary sibling before
  atomic replacement. This is a minimal CLI client, not yet the normal Controller UI.
- Fake/unit coverage includes transfer resume, retries, integrity, quotas, cancellation,
  revocation, path safety and a complete authenticated Node-to-Controller route round-trip.
  The OPPO device and public HTTPS server have not been used for a live transfer.

## Optional Shizuku setup checkpoint (31 Dec 2026)

- Added the Shizuku API/provider dependency and Node-flavor-only ShizukuProvider declaration.
  The Controller main manifest remains unchanged.
- The Node setup wizard now has an optional Shizuku step after Network Server enrollment.
  The storage Node can finish without Shizuku; the post-setup splash retains only a small
  readiness/repair panel rather than a full control dashboard.
- Readiness checks require a live Shizuku binder and the owner's explicit Automizer Node
  permission. The app records the boot count when readiness is verified and reports
  shizuku_stopped_after_reboot only when a previously verified service is absent on a new boot.
  It reports temporarily_unavailable when it cannot distinguish why the binder is absent.
- The UI guides the owner to install/open Shizuku, use its own on-device Wireless Debugging
  pairing/start flow, and explicitly authorize Automizer Node. It never toggles protected
  debugging settings or silently starts Shizuku.
- Privilege identity uses Shizuku.getUid: UID 2000 is ADB shell and UID 0 is root. No shell
  command is run. The API's newProcess entry point is not used.
- Pure readiness policy tests cover setup required, unsupported, temporary unavailability,
  permission denial, ready state and reboot transition. Node unit tests, signed Node release
  build and Controller release build pass. No live Shizuku pairing/service test was run.
- Added a server-routed typed device.bridge.status command and separate per-Controller
  device.bridge.status grant. The Controller CLI queues the exact empty-argument operation,
  polls its owner-bound result and reports readiness plus UID. Commands expire after two
  minutes, are delivered only over the Node's authenticated HMAC session, and are removed
  when that Controller's status grant is revoked.
- The Node independently checks its live Shizuku binder and permission when handling the
  request. The response contains a readiness enum and UID 0/2000 where available. No shell
  command string, arbitrary argument, remote reboot, unlock or arbitrary screen-input
  action is accepted. The separately scoped device.screen.lock operation is implemented
  in the next checkpoint.
- Server tests cover missing grant, malformed arguments, command delivery/result, ownership,
  expiry and revocation; CLI tests cover typed request and result polling. Full Python suite
  passes. Android Node and Controller release builds pass. No live phone/server request was
  performed. The normal Controller UI remains unintegrated.

## Owner-approved one-shot screen-lock checkpoint (31 Dec 2026)

- Re-enabled the existing DeviceAdminReceiver only in the Node manifest, using the
  existing force-lock admin policy. Controller manifest and admin settings remain unchanged.
- Node setup/splash explains the optional permission and opens Android's own Device
  Administrator confirmation screen. It is never activated silently.
- Added the exact typed action device.screen.lock with no arguments. It requires a separate
  per-Controller grant and expires after 60 seconds. Revocation removes queued lock requests.
- The Node independently checks Device Administrator activation and calls only
  DevicePolicyManager.lockNow. Missing owner activation returns needs_owner_setup; Android
  permission errors are reported rather than hidden. No arbitrary shell command is involved.
- Android requires strong authentication (PIN, pattern or password) after a lock. Remote
  unlock/bypass is not implemented and is not promised. If no secure lock method is configured,
  Android may only put the device to sleep; the phone owner must configure its own lock screen.
- CLI: network_admin.py screen-lock. Fake tests cover separate grant, exact empty arguments,
  short expiry, revocation and CLI result polling. No live phone action or Device Admin
  activation was performed.


## Owner-approved bounded phone blackout checkpoint (31 Dec 2026)

- Added a Node-only AccessibilityService with no window-content retrieval, gesture injection,
  key filtering or touch exploration. Its only job is a temporary black display overlay.
- The owner enables it manually through Android Accessibility Settings. The setup/splash
  panel explains the exact purpose and the local escape before opening system settings.
- The overlay is limited to 30–300 seconds, defaults to five minutes, and can be dismissed
  immediately by tapping anywhere on the phone. A main-thread watchdog restores the display
  even if the Controller or Network Server disconnects. The overlay includes an Automizer
  identity label and does not lock the phone or prevent normal authentication.
- Added exact typed commands device.screen.blackout (only integer seconds) and
  device.screen.blackout.stop (no arguments), protected by the separate per-Controller
  device.screen.blackout grant. Requests expire after 60 seconds; revocation removes queued
  start/stop requests. An active overlay remains locally dismissible and self-expires.
- CLI: screen-blackout and screen-wake. Tests cover duration validation, separate grant,
  expiry, revocation and typed CLI requests. Full Python suite and Android Node/Controller
  release builds pass. No live phone permission activation or overlay test was performed.

## Device Owner-gated reboot checkpoint (31 Dec 2026)

- Added the exact typed device.reboot command, separate per-Controller grant, 60-second
  expiry, command-result polling, immediate queue cancellation on grant revocation and CLI.
- The Node calls DevicePolicyManager.reboot only if Android reports the app is already the
  Device Owner. Ordinary Device Administrator is not sufficient. If not provisioned, it
  returns needs_device_owner and never attempts an arbitrary shell reboot.
- Android's Device Owner role is established during managed-device provisioning, not by
  an in-app permission prompt. This feature is therefore available only on suitably
  provisioned devices; normal personal-phone installs will report it unavailable.
- The command is owner-authorized and can reboot immediately; a busy-call state is reported.
  No live reboot was performed. Unlock remains manual through the phone's normal credential.

## Android 15 emulator integration smoke test (31 Dec 2026)

- First launch exposed a missing Node-flavor ACCESS_NETWORK_STATE permission required by
  JobScheduler connectivity constraints. Added the normal permission to the Node-only
  manifest; the Controller manifest is unchanged. Node then launched successfully.
- Completed the six-step Node wizard on Medium_Phone_API_37.0: selected the Documents
  SAF tree read-only, allowed notifications and install-unknown-apps for the test package,
  enrolled through a local-only Network Server using adb reverse, and finished setup
  without Shizuku, Device Administrator, Device Owner or Accessibility privileges.
- The local test server issued a tier-0 Node identity and recorded it online. The first
  storage metadata scan completed with one root directory entry and zero files. No file
  contents were read or uploaded.
- Created a temporary Controller and granted bridge-status, screen-lock, screen-blackout,
  reboot and storage.read capabilities. Real authenticated Node command round-trips returned:
  bridge status=setup_required; screen lock=needs_owner_setup; blackout=needs_owner_setup;
  blackout stop=not_running; reboot=needs_device_owner. No lock, blackout or reboot action
  was executed. This verifies delivery, Node-side checks, result posting and Controller polling.
- Added a manual "Check in & refresh storage index" button for immediate owner-triggered
  heartbeat, command polling and metadata refresh. Made the Node status screen vertically
  scrollable so its optional permissions and check-in/update controls remain reachable.
  The Network Server remains localhost-only for this test; no public HTTPS deployment was performed.
- The emulator's battery exemption was not enabled. Android/OEM power policy may still defer
  periodic jobs; the wizard explains this. No physical OPPO test has been performed.
- Final signed Node APK 1.205 SHA-256:
  07658C99F9F996974D59780C440EDEC8F5C7AEE607CCE240D96C77D6B441E5C5.
  Controller APK 1.205 SHA-256:
  850D9A0B15366408EEAB5148E33ECE31FB294AECFC9090A198EB7A33A0A94BBC.
  Both are local build artifacts; neither is a published GitHub release.
