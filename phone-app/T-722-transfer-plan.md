# T-722 — authenticated resumable Node file transfers

## Goal
Implement the next bottom-tier Android Phone Node storage milestone without changing the Node's headless-after-setup product contract. The Node remains a tier-0 data provider; Controllers initiate and inspect transfers through the Network Server, and each operation is checked against the individual Controller-to-Node grant.

## Baseline inspected
- `network_server.py`: independent SQLite Network Server, HMAC-authenticated Node/Controller routes, replay protection, per-pair grants, typed `storage.scan` queue, and metadata index.
- `NodeNetwork.kt`: Android Keystore-backed node identity, signed JSON requests, JobScheduler check-ins, and metadata-only SAF scanning.
- `storage_bridge.py`: normalized relative paths and partial-scan-safe metadata index.
- `NETWORK-SERVER.md` and `STORAGE-BRIDGE-PLAN.md`: explicitly state file bytes and resumable transfer are not implemented.
- Current repository status: the 19 dirty/untracked paths are all in `pcbridge/` or root BACKLOG and belong to separate ongoing work. They must remain untouched. The phone-app source paths are clean.
- The full Controller integration task T-719 is held by Rajaneesh72-ChatGPT. Avoid its listed files and the existing `server.py` Controller API.

## Owned files
- `phone-app/network_server.py`
- `phone-app/test_network_server.py`
- `phone-app/network_admin.py`
- `phone-app/test_storage_transfers.py` (new)
- `phone-app/NETWORK-SERVER.md`
- `phone-app/STORAGE-BRIDGE-PLAN.md`
- If the initial server-side protocol is sound and time permits: `phone-app/app/src/main/java/com/rajaneesh/automizer/NodeNetwork.kt` and its focused Android tests. These are the bottom-tier Node package, not T-719's Controller UI.

## Protocol design
1. Add transfer-job rows to the Network Server's SQLite database. Every job is bound to one enrolled Node, one Controller, one volume/path, one direction, a bounded byte count, expected SHA-256, creation/expiry, and a state.
2. Keep the initial supported direction strictly Node-to-Controller (read-only export). Require the requesting Controller's `storage.read` grant; the Node's SAF tree remains read-only. Do not implement remote writes/deletes or two-way sync in this milestone.
3. The Controller creates a transfer request for a normalized indexed file path. The server verifies the current grant and indexed metadata, then enqueues a typed `storage.transfer.prepare` command. No arbitrary shell or path outside the selected SAF tree.
4. The Node revalidates the path against its persisted SAF tree grant, reads via ContentResolver streams, and uploads bounded binary chunks to a server-issued job. Each chunk uses the existing Node HMAC identity plus job/device binding, fixed chunk index/offset, length cap and SHA-256.
5. The server writes chunks to a private temporary spool under its data directory, supports idempotent retries of an identical chunk, rejects gaps/overlaps/conflicting bytes, and finalizes only after total length and whole-file SHA-256 match the indexed/declared values.
6. The Controller downloads the completed artifact through authenticated chunk reads. The CLI writes to a caller-selected destination contained under an explicit destination root, uses a temporary sibling file, verifies the whole-file hash, then atomically renames. No traversal, symlink escape, overwrite without explicit opt-in, or unbounded allocation.
7. Enforce maximum file size, chunk size, concurrent jobs per Node/Controller, job expiry, spool quota, request size, cancellation and cleanup. Revocation cancels affected jobs and removes temporary bytes. Never log file contents or secrets.

## Verification
- Unit tests for authorization, path normalization, grant revocation during transfer, exact chunk ordering, duplicate retry, conflicting retry, offset/length limits, truncated/oversized content, checksum mismatch, expiry, quota, cancellation, and spool cleanup.
- HTTP round-trip tests using a temporary local server and fake Node/Controller identities; no real device or public deployment.
- Run all phone-app Python tests and Android `:app:testDebugUnitTest` plus signed/offline Node build if Android source changes.
- Record what remains for the next milestone: Controller UI integration, reverse direction (only if separately granted), schedules, Shizuku/typed device commands, controller peer links and account federation.
- Do not touch unrelated dirty files, restart PCBridge/ngrok, print server credentials, publish a release, or push without explicit owner approval.
