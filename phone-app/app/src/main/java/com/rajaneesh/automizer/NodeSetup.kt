package com.rajaneesh.automizer

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private const val NODE_PREFS = "automizer_node_setup"
private const val KEY_TREE_URI = "read_tree_uri"
private const val KEY_SETUP_COMPLETE = "setup_complete"

data class NodeSetupSnapshot(
    val storageRead: Boolean,
    val notifications: Boolean,
    val batteryUnrestricted: Boolean,
    val canInstallUpdates: Boolean,
    val updateJobScheduled: Boolean,
    val syncJobScheduled: Boolean,
    val serverEnrolled: Boolean,
) {
    val requiredReady: Boolean get() = NodeSetupPolicy.canFinish(storageRead, canInstallUpdates, serverEnrolled)
}

object NodeSetupPolicy {
    /** A Node may finish local setup only when its selected read-only storage grant persists
     * and Android allows this package to request its own updates. */
    fun canFinish(storageRead: Boolean, canInstallUpdates: Boolean, serverEnrolled: Boolean): Boolean =
        storageRead && canInstallUpdates && serverEnrolled
}

object NodeSetupStore {
    private fun prefs(context: Context) = context.getSharedPreferences(NODE_PREFS, Context.MODE_PRIVATE)

    fun isComplete(context: Context): Boolean = prefs(context).getBoolean(KEY_SETUP_COMPLETE, false)

    fun setComplete(context: Context, complete: Boolean) {
        prefs(context).edit().putBoolean(KEY_SETUP_COMPLETE, complete).apply()
    }

    fun saveReadFolder(context: Context, uri: Uri): Boolean = try {
        context.contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
        prefs(context).edit().putString(KEY_TREE_URI, uri.toString()).apply()
        true
    } catch (_: SecurityException) {
        false
    } catch (_: IllegalArgumentException) {
        false
    }

    fun selectedFolder(context: Context): Uri? = prefs(context).getString(KEY_TREE_URI, null)?.let(Uri::parse)

    fun snapshot(context: Context): NodeSetupSnapshot {
        val selected = selectedFolder(context)
        val persisted = selected != null && context.contentResolver.persistedUriPermissions.any {
            it.uri == selected && it.isReadPermission
        }
        val notifications = Build.VERSION.SDK_INT < 33 || context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED
        val power = context.getSystemService(PowerManager::class.java)
        val unrestricted = Build.VERSION.SDK_INT < 23 || power?.isIgnoringBatteryOptimizations(context.packageName) == true
        val canInstall = Build.VERSION.SDK_INT < 26 || context.packageManager.canRequestPackageInstalls()
        val jobs = context.getSystemService(android.app.job.JobScheduler::class.java)
        val updateScheduled = jobs?.getPendingJob(NodeMaintenance.UPDATE_JOB_ID) != null
        val syncScheduled = jobs?.getPendingJob(NodeMaintenance.SYNC_JOB_ID) != null
        return NodeSetupSnapshot(persisted, notifications, unrestricted, canInstall,
            updateScheduled, syncScheduled, NodeNetwork.isEnrolled(context))
    }
}

@Composable
fun NodeRoot() {
    val context = LocalContext.current
    var complete by remember { mutableStateOf(NodeSetupStore.isComplete(context) && NodeSetupStore.snapshot(context).requiredReady) }
    var step by remember { mutableStateOf(0) }
    var refresh by remember { mutableStateOf(0) }
    var message by remember { mutableStateOf<String?>(null) }
    var serverUrl by remember { mutableStateOf(NodeNetwork.serverUrl(context)) }
    var enrollmentCode by remember { mutableStateOf("") }
    var enrolling by remember { mutableStateOf(false) }
    var confirmResetEnrollment by remember { mutableStateOf(false) }
    val snapshot = remember(refresh) { NodeSetupStore.snapshot(context) }
    val lifecycle = LocalLifecycleOwner.current
    val scope = rememberCoroutineScope()

    DisposableEffect(lifecycle) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) {
                refresh++
                if (!NodeSetupStore.snapshot(context).requiredReady) complete = false
            }
        }
        lifecycle.lifecycle.addObserver(observer)
        onDispose { lifecycle.lifecycle.removeObserver(observer) }
    }

    val folderPicker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri ->
        if (uri != null) {
            message = if (NodeSetupStore.saveReadFolder(context, uri)) {
                "Read-only access to the selected folder was saved."
            } else {
                "Android did not provide a persistent folder grant. Choose the folder again."
            }
            refresh++
        }
    }
    val permissionLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
        refresh++
    }
    val settingsLauncher = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        refresh++
    }

    LaunchedEffect(Unit) {
        NodeMaintenance.schedule(context)
        refresh++
        Updater.check(context, manual = false)
        if (NodeSetupStore.isComplete(context) && NodeNetwork.isEnrolled(context)) {
            runCatching { NodeNetwork.sync(context) }
            refresh++
        }
    }
    LaunchedEffect(complete) {
        while (complete) {
            delay(15_000L)
            refresh++
        }
    }

    if (complete) {
        NodeSplash(
            snapshot = snapshot,
            updateStatus = Updater.status,
            onRepair = { step = 0; complete = false },
            onUpdate = { scope.launch { Updater.check(context, manual = true); refresh++ } },
        )
        return
    }

    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 22.dp, vertical = 26.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Text("AUTOMIZER NODE", style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary,
            fontWeight = FontWeight.Bold)
        Text("Device setup", style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
        Text("Step ${step + 1} of 6", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        androidx.compose.material3.LinearProgressIndicator(
            progress = { (step + 1) / 6f }, modifier = Modifier.fillMaxWidth())

        when (step) {
            0 -> {
                NodeSetupCard("A separate, limited-purpose app", "Automizer Node is the bottom-tier device package. It does not contain the Controller dashboard and cannot manage other devices.")
                NodeSetupCard("What this setup does", "Choose exactly which shared folder the Node may read, enable update installation, and review background reliability settings. You approve each Android permission yourself.")
                NodeSetupCard("What core setup does not require", "Storage enrollment does not require Accessibility, Device Administrator, contacts, microphone, camera, location or broad all-files permission. Screen blackout and remote lock are separate optional features later in setup.")
            }
            1 -> {
                NodeSetupCard("Choose a folder the Node may read", "Android's document picker grants access only to the folder you select. The Node stores a persistent read-only grant; it does not gain access to app-private or protected Android directories.")
                NodeStatusRow("Selected folder", if (snapshot.storageRead) "Granted" else "Required")
                NodeSetupStore.selectedFolder(context)?.let { Text(it.lastPathSegment ?: it.toString(), style = MaterialTheme.typography.bodySmall) }
                Primary("Choose shared folder", Modifier.fillMaxWidth()) { folderPicker.launch(null) }
            }
            2 -> {
                NodeSetupCard("Notifications", "Allow notifications so the Node can show update and maintenance results. You can still finish without them, but Android may hide background status messages.")
                NodeStatusRow("Notifications", if (snapshot.notifications) "Allowed" else "Not allowed")
                if (Build.VERSION.SDK_INT >= 33 && !snapshot.notifications) {
                    Primary("Allow notifications", Modifier.fillMaxWidth()) {
                        permissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                    }
                }
                NodeSetupCard("Battery and background operation", "Android and some phone manufacturers may delay background work. Removing battery restrictions improves the chance of timely update checks, but cannot override every OEM power manager.")
                NodeStatusRow("Battery restrictions", if (snapshot.batteryUnrestricted) "Unrestricted" else "May be delayed")
                Outline("Review battery settings", Modifier.fillMaxWidth()) {
                    val intent = if (Build.VERSION.SDK_INT >= 23) Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS)
                        .setData(Uri.parse("package:${context.packageName}"))
                    else Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS)
                    runCatching { settingsLauncher.launch(intent) }.onFailure { message = "Android could not open battery settings." }
                }
            }
            3 -> {
                NodeSetupCard("Allow Automizer Node to install its own updates", "This is the Android 'Install unknown apps' permission for this package. It is required for the Node's direct APK update path. Android may still require your approval for an individual update on some devices or OS versions.")
                NodeStatusRow("Install updates", if (snapshot.canInstallUpdates) "Allowed" else "Required")
                if (!snapshot.canInstallUpdates) {
                    Primary("Allow app updates", Modifier.fillMaxWidth()) {
                        val intent = Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES)
                            .setData(Uri.parse("package:${context.packageName}"))
                        runCatching { settingsLauncher.launch(intent) }
                            .onFailure { message = "Android could not open the app-install permission screen." }
                    }
                }
                Spacer(Modifier.height(4.dp))
                NodeSetupCard("Final permission check", "The folder grant and update-install permission are required to finish. Notifications and battery exemption are recommended but remain optional. The app checks the real Android states again when you return.")
                NodeStatusRow("Storage read", if (snapshot.storageRead) "Ready" else "Missing")
                NodeStatusRow("Install updates", if (snapshot.canInstallUpdates) "Ready" else "Missing")
                NodeStatusRow("Notifications", if (snapshot.notifications) "Ready" else "Optional" )
                NodeStatusRow("Background battery policy", if (snapshot.batteryUnrestricted) "Recommended" else "May defer jobs")
            }
            4 -> {
                NodeSetupCard("Connect to the Automizer Network Server",
                    "The Network Server is a separate service, not the Controller app. It issues this phone a permanent bottom-tier Node identity. Controllers can access the Node only after the server owner grants their individual capabilities.")
                OutlinedTextField(serverUrl, { serverUrl = it.trim() },
                    label = { Text("Network Server URL (HTTPS)") }, singleLine = true,
                    modifier = Modifier.fillMaxWidth())
                OutlinedTextField(enrollmentCode, { enrollmentCode = it.take(160) },
                    label = { Text("Enrollment code") }, singleLine = true,
                    modifier = Modifier.fillMaxWidth())
                NodeStatusRow("Server enrollment", if (snapshot.serverEnrolled) "Enrolled" else "Required")
                if (snapshot.serverEnrolled) {
                    Text("Node ID: ${NodeNetwork.deviceId(context)}", style = MaterialTheme.typography.bodySmall)
                    Text("Server: ${NodeNetwork.serverUrl(context)}", style = MaterialTheme.typography.bodySmall)
                    Text("If this identity was revoked or you need another server, reset the local enrollment and enter a valid enrollment code.", style = MaterialTheme.typography.bodySmall)
                    Outline("Reset server enrollment", Modifier.fillMaxWidth()) { confirmResetEnrollment = true }
                } else {
                    Primary(if (enrolling) "Enrolling…" else "Enroll this phone", Modifier.fillMaxWidth(),
                        enabled = !enrolling && serverUrl.isNotBlank() && enrollmentCode.isNotBlank()) {
                        scope.launch {
                            enrolling = true
                            message = null
                            try {
                                val identity = NodeNetwork.enroll(context, serverUrl, enrollmentCode, Build.MODEL.ifBlank { "Android Phone" })
                                enrollmentCode = ""
                                message = "Enrolled as ${identity.optString("device_id")}. The server assigned Node tier 0."
                                NodeMaintenance.schedule(context)
                                refresh++
                            } catch (error: Exception) {
                                message = "Enrollment failed: ${error.message ?: error.javaClass.simpleName}"
                            } finally {
                                enrolling = false
                            }
                        }
                    }
                }
                NodeSetupCard("Security", "The Node identity secret is encrypted with an Android Keystore key. Network traffic is authenticated per device. Use HTTPS for every server outside localhost; the app refuses remote plaintext HTTP URLs.")
            }
            5 -> {
                NodeSetupCard("Optional Shizuku status bridge",
                    "Shizuku lets Automizer verify whether its bridge is running and whether it has ADB-shell or root identity. This optional check does not enable remote shell commands; storage indexing and file export work without it.")
                NodeSetupCard("Owner-controlled setup",
                    "On Android 11+, open Shizuku and follow its Wireless debugging pairing and start instructions. Then explicitly authorize Automizer Node. The app cannot silently enable debugging, pair devices or restart Shizuku after a reboot.")
                NodeSetupCard("What this check does",
                    "Automizer checks the real Shizuku binder and its permission, then reads the actual privilege UID through the Shizuku API. This does not execute a shell command or enable arbitrary remote shell access.")
                NodeShizukuPanel()
                NodeDeviceLockPanel()
                NodeBlackoutPermissionPanel()
                Text("You can finish Node setup without Shizuku. You can return to this status from the Node home screen later.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }

        message?.let { Text(it, color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.bodySmall) }
        if (step > 0) Outline("Back", Modifier.fillMaxWidth()) { step-- }
        if (step < 5) {
            Primary("Continue", Modifier.fillMaxWidth(), enabled = (step != 1 || snapshot.storageRead) && (step != 3 || snapshot.canInstallUpdates)) { step++ }
        } else {
            Primary("Finish Node setup", Modifier.fillMaxWidth(), enabled = snapshot.requiredReady) {
                NodeSetupStore.setComplete(context, true)
                NodeMaintenance.schedule(context)
                complete = true
                scope.launch {
                    message = "Node setup completed. Connecting and indexing the selected folder…"
                    try {
                        NodeNetwork.sync(context, forceScan = true)
                        message = "Node is enrolled and its first storage index was uploaded."
                    } catch (error: Exception) {
                        message = "Node enrolled; first connection will retry automatically: ${error.message ?: error.javaClass.simpleName}"
                    }
                    refresh++
                }
            }
            if (!snapshot.requiredReady) {
                Text("Select a folder, allow app updates and enroll with the Network Server before finishing.", color = MaterialTheme.colorScheme.error,
                    style = MaterialTheme.typography.bodySmall)
            }
        }
        Text("Remote control and destructive storage access are separate capabilities. They are not enabled by this setup and require server-side grants.",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
    if (confirmResetEnrollment) {
        AlertDialog(
            onDismissRequest = { confirmResetEnrollment = false },
            title = { Text("Reset Node enrollment?") },
            text = { Text("This removes the server URL and credentials stored on this phone. It does not revoke or delete the old identity on the server. The server owner should revoke the old Node before you enrol again.") },
            confirmButton = {
                TextButton(onClick = {
                    confirmResetEnrollment = false
                    NodeNetwork.forgetEnrollment(context)
                    NodeSetupStore.setComplete(context, false)
                    complete = false
                    step = 4
                    message = "Local enrollment removed. Enter the intended Network Server URL and enrollment code."
                    refresh++
                }) { Text("Reset enrollment") }
            },
            dismissButton = {
                TextButton(onClick = { confirmResetEnrollment = false }) { Text("Cancel") }
            }
        )
    }
}

@Composable
private fun NodeSplash(
    snapshot: NodeSetupSnapshot,
    updateStatus: String?,
    onRepair: () -> Unit,
    onUpdate: () -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var checkInBusy by remember { mutableStateOf(false) }
    var checkInMessage by remember { mutableStateOf<String?>(null) }
    val networkStatus = NodeNetwork.status(context)
    val networkLabel = networkStatus.lastStatus.substringBefore(" · ")
    val networkDetail = networkStatus.lastStatus.substringAfter(" · ", "")
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(28.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Top,
    ) {
        Text("A", style = MaterialTheme.typography.displayLarge, color = MaterialTheme.colorScheme.primary,
            fontWeight = FontWeight.Black)
        Text("AUTOMIZER NODE", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
        Spacer(Modifier.height(8.dp))
        Text("Bottom-tier device package", color = MaterialTheme.colorScheme.onSurfaceVariant)
        Spacer(Modifier.height(26.dp))
        NodeStatusRow("Local setup", if (snapshot.requiredReady) "Ready" else "Repair needed")
        NodeStatusRow("Storage read grant", if (snapshot.storageRead) "Ready" else "Missing")
        NodeStatusRow("Network Server enrollment", if (snapshot.serverEnrolled) "Enrolled" else "Missing")
        NodeStatusRow("Automatic update schedule", if (snapshot.updateJobScheduled) "Scheduled" else "Not scheduled")
        NodeStatusRow("Background check-in", if (snapshot.syncJobScheduled) "Scheduled" else "Not scheduled")
        NodeStatusRow("Install permission", if (snapshot.canInstallUpdates) "Allowed" else "Missing")
        NodeStatusRow("Network service", networkLabel)
        if (networkDetail.isNotBlank()) {
            Text(networkDetail, style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Text(NodeNetwork.serverUrl(LocalContext.current), style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
        NodeShizukuPanel()
        NodeDeviceLockPanel()
        NodeBlackoutPermissionPanel()
        updateStatus?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
        checkInMessage?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
        Spacer(Modifier.height(26.dp))
        Primary(
            if (checkInBusy) "Checking in…" else "Check in & refresh storage index",
            Modifier.fillMaxWidth(),
            enabled = !checkInBusy && NodeNetwork.isEnrolled(context),
        ) {
            scope.launch {
                checkInBusy = true
                checkInMessage = "Sending authenticated check-in and refreshing the metadata index…"
                try {
                    NodeNetwork.sync(context, forceScan = true)
                    checkInMessage = "Connected. Storage metadata index refreshed."
                } catch (error: Exception) {
                    checkInMessage = "Check-in failed; background retry remains scheduled: ${error.message ?: error.javaClass.simpleName}"
                } finally {
                    checkInBusy = false
                }
            }
        }
        Outline("Check for updates", Modifier.fillMaxWidth(), onClick = onUpdate)
        TextButton(onClick = onRepair) { Text("Setup and permission repair") }
        Spacer(Modifier.height(12.dp))
        Text("The Node checks in to its Network Server and publishes a read-only storage index. File export requires a Controller's storage.read grant. Remote screen/device control remains a separate capability.",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
private fun NodeShizukuPanel() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var status by remember { mutableStateOf(NodeShizuku.inspect(context)) }
    var message by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(Unit) {
        while (true) {
            delay(3_000L)
            status = NodeShizuku.inspect(context)
            when (NodeShizuku.consumePermissionRequestResult()) {
                true -> if (status.readiness == NodeShizukuReadiness.READY) message = "Shizuku permission granted."
                false -> if (status.readiness == NodeShizukuReadiness.SHIZUKU_NOT_AUTHORIZED) message = "Shizuku permission was not granted."
                null -> Unit
            }
        }
    }

    Panel {
        Text("Optional Shizuku bridge", style = MaterialTheme.typography.titleMedium)
        NodeStatusRow("Readiness", status.label)
        Text(status.detail, style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
        Outline(
            if (status.readiness == NodeShizukuReadiness.SETUP_REQUIRED) "Install Shizuku" else "Open Shizuku",
            Modifier.fillMaxWidth(),
        ) {
            runCatching { NodeShizuku.openSetup(context) }
                .onFailure { message = "Android could not open Shizuku or its setup page." }
        }
        if (status.readiness == NodeShizukuReadiness.SHIZUKU_NOT_AUTHORIZED) {
            Primary("Request Automizer Node access", Modifier.fillMaxWidth()) {
                runCatching { NodeShizuku.requestPermission() }
                    .onFailure { message = "Shizuku permission request failed: ${it.message}" }
                status = NodeShizuku.inspect(context)
            }
        }
        if (status.readiness == NodeShizukuReadiness.READY) {
            Outline("Verify Shizuku identity", Modifier.fillMaxWidth()) {
                scope.launch {
                    message = "Checking the Shizuku privilege identity…"
                    message = runCatching { NodeShizuku.verifyShellIdentity(context) }
                        .getOrElse { "Shizuku verification failed: ${it.message ?: it.javaClass.simpleName}" }
                    status = NodeShizuku.inspect(context)
                }
            }
        }
        message?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
    }
}

@Composable
private fun NodeDeviceLockPanel() {
    val context = LocalContext.current
    var active by remember { mutableStateOf(NodeDeviceActions.isLockPermissionActive(context)) }
    var deviceOwner by remember { mutableStateOf(NodeDeviceActions.isDeviceOwner(context)) }
    LaunchedEffect(Unit) {
        while (true) {
            delay(3_000L)
            active = NodeDeviceActions.isLockPermissionActive(context)
            deviceOwner = NodeDeviceActions.isDeviceOwner(context)
        }
    }
    Panel {
        Text("Optional remote screen lock", style = MaterialTheme.typography.titleMedium)
        NodeStatusRow("Device Administrator", if (active) "Granted" else "Not enabled")
        Text(
            if (active) {
                "A Controller still needs the separate device.screen.lock grant before it can request a screen lock. Unlocking always requires the phone's normal PIN, pattern or password."
            } else {
                "Enable only if you want an individually authorized Controller to lock this phone. Android will show its own confirmation. Automizer cannot remotely bypass your lock screen."
            },
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        if (!active) {
            Outline("Enable Device Administrator", Modifier.fillMaxWidth()) {
                runCatching { context.startActivity(NodeDeviceActions.lockSetupIntent(context)) }
            }
        }
        Spacer(Modifier.height(8.dp))
        Text("Optional remote device restart", style = MaterialTheme.typography.titleMedium)
        NodeStatusRow("Device Owner", if (deviceOwner) "Provisioned" else "Not provisioned")
        Text(
            if (deviceOwner) {
                "This phone is provisioned as a Device Owner. A Controller still needs the separate device.reboot grant before it can request a restart."
            } else {
                "Android permits app-requested device reboot only for a fully provisioned Device Owner or privileged system app. Enabling ordinary Device Administrator is not enough. Standard personal-phone setup cannot grant this role from inside the app."
            },
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

@Composable
private fun NodeBlackoutPermissionPanel() {
    val context = LocalContext.current
    var enabled by remember { mutableStateOf(NodeBlackoutService.isEnabled(context)) }
    LaunchedEffect(Unit) {
        while (true) {
            delay(3_000L)
            enabled = NodeBlackoutService.isEnabled(context)
        }
    }
    Panel {
        Text("Optional temporary screen blackout", style = MaterialTheme.typography.titleMedium)
        NodeStatusRow("Accessibility service", if (enabled) "Granted" else "Not enabled")
        Text(
            "Allows a separately authorized Controller to black out this phone's display for up to five minutes. Tap anywhere on the phone to restore it immediately. This service cannot read screen content, perform gestures or type.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        if (!enabled) {
            Outline("Enable blackout service", Modifier.fillMaxWidth()) {
                runCatching { NodeBlackoutService.openSettings(context) }
            }
        }
    }
}

@Composable
private fun NodeSetupCard(title: String, body: String) {
    Panel {
        Text(title, style = MaterialTheme.typography.titleMedium)
        Text(body, style = MaterialTheme.typography.bodyMedium)
    }
}

@Composable
private fun NodeStatusRow(title: String, status: String) {
    Row(Modifier.fillMaxWidth().padding(vertical = 3.dp), horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically) {
        Text(title, style = MaterialTheme.typography.bodyMedium)
        Text(status, style = MaterialTheme.typography.labelLarge, color = when (status) {
            "Ready", "Granted", "Allowed", "Unrestricted", "Scheduled", "Connected" -> MaterialTheme.colorScheme.primary
            "Missing", "Required", "Offline" -> MaterialTheme.colorScheme.error
            else -> MaterialTheme.colorScheme.onSurfaceVariant
        })
    }
}
