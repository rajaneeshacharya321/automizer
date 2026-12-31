# Automizer Storage Bridge and device hierarchy

Status: architecture and first persistence/policy layer. No phone scanner, network routes,
transfer engine or management UI is enabled yet.

## Product model

Automizer is a multi-device ecosystem. Devices have stable IDs, platform, trust tier,
display name, presence/last-seen state, and explicit relationship grants. The network
connection is authenticated per device; the HTTP caller's declared tier is never trusted.

### Current tiers

| Tier | Name | Variants | Authority |
|---:|---|---|---|
| 100 | Controller | Existing full PC Automizer and full Android Automizer | Can manage lower-tier nodes within owner-approved grants. Controllers can mutually manage one another only after both sides accept a peer link and agree on scopes. |
| 0 | Node | Headless PC Node and headless Android Phone Node | Can only provide the services/data granted by a controller and execute authorized typed commands from it. Cannot control devices, issue peer commands or read controller/peer data. |

Tier 50 is reserved for a future middle tier but is not accepted by the current protocol.

### Relationship rules

- Controller -> node: one-way control and data access, limited to scopes approved by the
  node's owner. The node may make authenticated outbound check-ins and return requested
  data; this transport direction does not grant the node authority over the controller.
- Controller <-> controller: mutual relationship. Neither side can inspect or control the
  other until both have approved the connection and the relevant scopes.
- Node <-> node: denied, even when both are the same platform or owner account.
- Node -> controller: no control, browsing, or data-read authority.
- Tier and permissions are stored server-side at enrollment/approval. A client cannot
  promote itself or widen its own grants. Revocation removes the relationship and pending
  commands/jobs.
- Storage access, device control, storage write and background sync are separate grants.
  Read-only storage access is the initial default; destructive operations require an
  additional grant and explicit confirmation at the controller.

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
- A browser shows every paired device, its tier and online/last-seen status, volumes,
  folder tree, metadata, scan completeness and last successful scan.
- Queue entries identify source device/volume/path, PC destination, schedule, filtering,
  retention and conflict policy. Offline devices leave jobs pending; reconnecting resumes
  them. Chunked transfers use hashes, temporary files and atomic final rename.
- Sync defaults to non-destructive phone-to-PC copy. Mirror deletion and two-way sync are
  opt-in, previewable and versioned; no remote delete occurs merely because an incomplete
  scan omitted a path.

## Delivery sequence

1. **Foundation (current):** hierarchy policy module/tests and SQLite metadata index/tests.
2. **Pairing/registry:** stable device identity, labels, platform, immutable initial tier,
   controller-approved grants, online heartbeats, mutual controller invitations and revoke.
3. **Phone indexing:** permission onboarding, volume discovery, scanner, incremental scan,
   authenticated index upload and scan completeness reporting.
4. **PC browser:** device list, online status, volumes, expandable tree, search, preview and
   selection. Keep it separate from the current phone remote-control session UI.
5. **Transfer engine:** authenticated manifest/chunk protocol, resumable transfers, queue,
   per-device quotas, integrity verification, safe destination containment and atomic writes.
6. **Scheduler:** reconnect trigger, daily/weekly schedules, filters, retries and conflict
   policy. Default to copy-only and phone-to-PC.
7. **Node variants:** PC Node and Android Phone Node, with no general control UI. Keep only
   enrollment/permission/recovery surfaces required by the owner and OS. The full controller
   variants remain unchanged as top-tier apps.
8. **Controller peer links:** two-sided invitations/approval and scoped mutual access.
9. **Later:** middle tiers, group policy, delegated controllers and more advanced two-way sync.

## Security and reliability invariants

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

## First-layer implementation

- `device_hierarchy.py` defines the controller/node authorization rules and reserves tier 50.
- `storage_bridge.py` stores per-device/per-volume metadata snapshots. Incomplete scans do
  not delete old entries; completed scans preserve explicitly inaccessible subtrees.
- Tests cover tier denial, mutual peer approval, path traversal rejection, device/volume
  isolation and partial-scan safety.

The API endpoints, Android scanner, transfer bytes, schedules and user interfaces remain
future delivery steps and must not be represented as working until implemented and tested.
