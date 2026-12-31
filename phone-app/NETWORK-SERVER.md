# Automizer Network Server

The Android Node does not pair to one Controller PC. It enrolls with a separate
Network Server and maintains an authenticated outbound connection to that server.
Controllers are separate identities and must receive individual capability grants
for each Node.

## What is implemented in this checkpoint

- Standalone Python network_server.py service and SQLite device registry.
- Server-generated Android Node identity and per-device 256-bit secret.
- HMAC-authenticated Node and Controller requests, five-minute timestamp window,
  nonce replay rejection, and TLS requirement for non-localhost binds.
- Server-issued immutable Node tier (0). Controllers have tier 100.
- Explicit per-controller/per-node grants for storage.read, storage.sync,
  device.bridge.status, device.screen.lock and device.screen.blackout. Screen lock is a
  single fixed Android DevicePolicyManager action; blackout uses a dedicated, non-reading
  AccessibilityService overlay with a local escape and hard five-minute timeout.
- Node heartbeats, online/offline presence, typed storage.scan, storage.transfer.prepare,
  device.bridge.status, device.screen.lock and device.screen.blackout command queue,
  result acknowledgements and retry of unacknowledged delivered commands.
- Metadata-only storage snapshots and paged folder listing. Incomplete scans do
  not delete old index rows; explicitly inaccessible subtrees are preserved.
- Android Node schedules a network-constrained check-in at Android's 15-minute
  JobScheduler minimum and a daily update check. It schedules both after boot or
  package replacement. Android and OEM policy can defer these jobs.
- Android Node encrypts the issued device secret with an Android Keystore AES-GCM
  key. It will not use plaintext HTTP except for localhost.

## Start a local development server

From the phone-app folder on Windows:

    ..\pcbridge\.venv\Scripts\python.exe network_server.py

This binds only to 127.0.0.1:8791, which is suitable for local testing from
the same computer. The Android phone cannot use the PC's localhost address.

On first start, the server creates:

    %USERPROFILE%\.automizer-network\server.json

It contains two private values: enrollment_code and admin_token.
Use --show-credentials in a local terminal to display them again:

    ..\pcbridge\.venv\Scripts\python.exe network_server.py --show-credentials

Keep this file private. The enrollment code authorizes adding Nodes; the admin
token can create Controller identities and grant access.

## Make it reachable by a phone

For use outside localhost, serve the Network Server behind HTTPS with a
certificate trusted by Android. A self-signed certificate is not silently
trusted by this app. A reverse proxy (or a private HTTPS hostname with a valid
certificate) can terminate TLS and forward to the local server.

For direct TLS termination by the Python service:

    ..\pcbridge\.venv\Scripts\python.exe network_server.py --host 0.0.0.0 --port 8791 --cert C:\path\to\fullchain.pem --key C:\path\to\private-key.pem

Do not expose an HTTP listener or Android ADB port to the public internet.
Configure your firewall/tunnel to expose only the HTTPS Network Server endpoint.
The server deliberately refuses a non-localhost bind without both certificate
and key files.

## Enroll the Android Node

In Automizer Node setup, choose the user-accessible shared folder, complete the
Android update-install permission step, then enter:

- Network Server URL: the HTTPS base URL reachable from the phone, e.g.
  https://network.example.com
- Enrollment code: the enrollment_code from server.json (reusable until rotated by the server owner)

The app requests enrollment once. The server creates a node-... identity and
returns its secret. The app encrypts that secret with Android Keystore and then
checks in. After setup, the Node uses scheduled jobs rather than showing a
Controller dashboard.

The initial metadata scan is bounded to 5,000 entries per selected tree. Larger
or partially inaccessible trees are marked incomplete; they do not remove older
index entries. A successful first check-in uploads names, paths, types, sizes,
modified timestamps and MIME types only. File contents are not uploaded.

## Create a Controller identity and grant access

Run the owner CLI on the same computer that has the server credentials:

    ..\pcbridge\.venv\Scripts\python.exe network_admin.py --server https://network.example.com create-controller --name "Main PC"

It saves the Controller secret to a private JSON file beneath
%USERPROFILE%\.automizer-network\controllers\. Keep this file private.
Then grant a specific Node:

    ..\pcbridge\.venv\Scripts\python.exe network_admin.py --server https://network.example.com grant --controller-file "$env:USERPROFILE\.automizer-network\controllers\<controller-id>.json" --node-id <node-id> --capabilities storage.read storage.sync

The CLI can list enrolled Nodes visible to that Controller, browse a folder, queue a
storage scan, remove an individual grant, or revoke a Node/Controller identity:

    ..\pcbridge\.venv\Scripts\python.exe network_admin.py --server https://network.example.com nodes --controller-file <controller-file>

    ..\pcbridge\.venv\Scripts\python.exe network_admin.py --server https://network.example.com storage --controller-file <controller-file> --node-id <node-id> --volume selected-folder --parent Download

    ..\pcbridge\.venv\Scripts\python.exe network_admin.py --server https://network.example.com scan --controller-file <controller-file> --node-id <node-id>

Grant the narrowly scoped bridge-status capability (separate from storage permissions):

    ..\pcbridge\.venv\Scripts\python.exe network_admin.py --server https://network.example.com grant --controller-file <controller-file> --node-id <node-id> --capabilities device.bridge.status

Request the Node's current Shizuku state and actual privilege UID:

    ..\pcbridge\.venv\Scripts\python.exe network_admin.py --server https://network.example.com bridge-status --controller-file <controller-file> --node-id <node-id>

Grant the separate screen-lock capability and request a one-shot lock:

    ..\pcbridge\.venv\Scripts\python.exe network_admin.py --server https://network.example.com grant --controller-file <controller-file> --node-id <node-id> --capabilities device.screen.lock

    ..\pcbridge\.venv\Scripts\python.exe network_admin.py --server https://network.example.com screen-lock --controller-file <controller-file> --node-id <node-id>

The Node executes Android DevicePolicyManager.lockNow only after the phone owner has
explicitly enabled the Automizer Device Administrator permission. Android requires
the normal strong authentication (PIN, pattern or password) to unlock afterwards.
Automizer does not bypass the lock screen or remotely recover the credential. The
Controller must hold the separate device.screen.lock grant; the command expires after
60 seconds and is removed immediately when that grant is revoked.

Grant the separate blackout capability and enable the dedicated Accessibility service
on the phone through Android Settings:

    ..\pcbridge\.venv\Scripts\python.exe network_admin.py --server https://network.example.com grant --controller-file <controller-file> --node-id <node-id> --capabilities device.screen.blackout

Start a temporary phone display blackout (30–300 seconds; default 300):

    ..\pcbridge\.venv\Scripts\python.exe network_admin.py --server https://network.example.com screen-blackout --controller-file <controller-file> --node-id <node-id> --seconds 300

Restore the phone display:

    ..\pcbridge\.venv\Scripts\python.exe network_admin.py --server https://network.example.com screen-wake --controller-file <controller-file> --node-id <node-id>

The Node's dedicated accessibility service cannot retrieve window content, perform gestures
or type. The blackout overlay displays an Automizer label; tapping anywhere on the phone
restores the display immediately, and a five-minute watchdog restores it even if the
Controller disconnects. The operation requires the phone owner to enable the service in
Android Accessibility Settings and the Controller to hold the separate grant. Revocation
cancels queued start/stop requests; an already-active overlay remains locally dismissible
and self-expires.

Remote device reboot is available only on devices where Automizer Node is already provisioned
as the Android Device Owner. Ordinary Device Administrator activation is not sufficient:

    ..\pcbridge\.venv\Scripts\python.exe network_admin.py --server https://network.example.com grant --controller-file <controller-file> --node-id <node-id> --capabilities device.reboot

    ..\pcbridge\.venv\Scripts\python.exe network_admin.py --server https://network.example.com device-reboot --controller-file <controller-file> --node-id <node-id>

Android restricts DevicePolicyManager.reboot to Device Owner or a privileged system app.
Most personally configured phones cannot grant this role from the app; device-owner
provisioning is an administrator-managed setup step and may require a fresh device.
If the Node is not Device Owner, the request returns needs_device_owner and does not
attempt shell-based reboot. The command is HMAC-authenticated, has a 60-second expiry
and is removed when its separate grant is revoked.

The request is HMAC-authenticated, bound to the requesting Controller and Node,
expires after two minutes, and returns one of the Node's readiness states plus UID 2000
(ADB shell) or UID 0 (root) when available. The Node re-checks its local Shizuku binder
and permission at execution time. Revoking device.bridge.status removes its queued requests
and blocks status polling. This grant does not authorize a shell command.

Download a file from an indexed Node path to a destination beneath an explicit local root:

    ..\pcbridge\.venv\Scripts\python.exe network_admin.py --server https://network.example.com download --controller-file <controller-file> --node-id <node-id> --volume selected-folder --path Download/report.pdf --destination-root "$env:USERPROFILE\Downloads\Automizer-Node" --destination report.pdf

The download waits for the Node's authenticated outbound check-in, then retrieves the
completed file in bounded chunks. If the CLI times out, rerun it with --job-id <job-id>
from the timeout message to resume the same transfer rather than create another one.
It refuses path traversal and overwrites unless --overwrite is supplied. The Node reads
only from the owner's persisted read-only SAF tree grant; PC files are not uploaded to the phone.

    ..\pcbridge\.venv\Scripts\python.exe network_admin.py --server https://network.example.com remove-grant --controller-file <controller-file> --node-id <node-id> --capabilities storage.read

    ..\pcbridge\.venv\Scripts\python.exe network_admin.py --server https://network.example.com revoke-node --node-id <node-id>

    ..\pcbridge\.venv\Scripts\python.exe network_admin.py --server https://network.example.com revoke-controller --controller-id <controller-id>

Revocation erases the server-side device secret and removes grants/queued commands. A revoked
Android Node must reset its local enrollment and enrol again with a valid server code.

The CLI is a minimal integration/test client; it is not yet the full Automizer
Controller UI. The Controller desktop/mobile apps still need their own Network
Server identity settings and storage browser before they can use these endpoints
inside their normal interfaces.

## Explicit limits

The Network Server now supports read-only Node-to-Controller file export with
256 KiB chunks, sequential resume after an interrupted Node upload, per-chunk
and whole-file SHA-256 verification, 120 chunk requests/minute per identity,
bounded file/concurrency/spool quotas, job expiry, cancellation, and server-side
staging cleanup. The typed Node commands are storage.scan, storage.transfer.prepare and
device.bridge.status, device.screen.lock, device.screen.blackout and device.reboot;
each is scoped to the Controller's individual grant for that Node. Bridge status is
informational only. Screen lock uses the Android Device Administrator API. Screen blackout
uses a dedicated AccessibilityService that cannot inspect screen content or inject input.
Device reboot returns needs_device_owner unless the Node was provisioned as Android Device Owner.

Still not implemented: two-way sync or remote writes/deletes, Controller
desktop/mobile UI integration, arbitrary remote screen/accessibility control, allowlisted
Shizuku command execution beyond the status query, remote unlock, controller-to-controller mutual links,
ownership/account federation, and a server management dashboard. The CLI is the current minimal
Controller transfer client. A Node cannot browse, control, or send commands to
another Node; only the server routes a Controller's separately authorized requests.
