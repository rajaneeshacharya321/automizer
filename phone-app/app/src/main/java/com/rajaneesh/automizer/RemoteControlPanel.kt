package com.rajaneesh.automizer

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.Text
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch

/** Owner-controlled enrollment and start/stop UI for a phone's remote-control endpoint. */
@Composable
fun RemoteControlPanel() {
    val context = LocalContext.current.applicationContext
    var enrolled by remember { mutableStateOf(RemoteControlCredentials.load(context) != null) }
    var sessionId by remember { mutableStateOf(RemoteControlCredentials.sessionId(context).orEmpty()) }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf<String?>(null) }
    val accessibilityEnabled = Control.enabled(context)
    val notificationsAllowed = Build.VERSION.SDK_INT < 33 ||
        context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED
    val requestNotifications = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        message = if (granted) "Notifications enabled. You can start a session." else
            "Notification permission is needed so the active session and Stop action remain visible."
    }

    LaunchedEffect(Unit) {
        val credentials = RemoteControlCredentials.load(context)
        enrolled = credentials != null
        sessionId = RemoteControlCredentials.sessionId(context).orEmpty()
        val savedSession = sessionId
        if (credentials != null && savedSession.isNotBlank()) {
            try {
                val state = Api.remotePost(
                    "/api/remote-control/state", credentials,
                    "session_id" to savedSession
                )
                if (state.optString("state") != "active") {
                    RemoteControlCredentials.clearSessionId(context)
                    sessionId = ""
                    message = "The previous remote-control session has ended."
                } else {
                    message = "Remote-control session is active."
                }
            } catch (error: Exception) {
                message = "The saved session could not be verified. Local Stop remains available. ${error.message.orEmpty()}"
            } finally {
                credentials.secret.fill(0)
            }
        }
    }

    fun enroll() {
        busy = true
        message = null
        AppState.scope.launch {
            try {
                val response = Api.enrollRemoteControl()
                RemoteControlCredentials.save(
                    context,
                    response.getString("device_id"),
                    response.getString("secret")
                )
                enrolled = true
                message = "This phone is registered with the paired PC."
            } catch (error: Exception) {
                message = error.message ?: "Phone registration failed."
            } finally {
                busy = false
            }
        }
    }

    fun startSession() {
        if (!Control.enabled(context)) {
            message = "Enable Automizer Accessibility first. Android will show the system permission screen."
            return
        }
        if (!notificationsAllowed) {
            message = "Grant notification permission before starting remote control."
            return
        }
        val credentials = RemoteControlCredentials.load(context)
        if (credentials == null) {
            enrolled = false
            message = "Register this phone first."
            return
        }
        busy = true
        message = null
        AppState.scope.launch {
            var startedSession = ""
            try {
                val response = Api.remotePost(
                    "/api/remote-control/start", credentials,
                    "owner" to "Phone owner",
                    "duration_seconds" to 600
                )
                startedSession = response.getString("session_id")
                val expiresAt = (response.getDouble("expires_at") * 1000.0).toLong()
                RemoteControlCredentials.saveSessionId(context, startedSession)
                try {
                    RemoteControlSessionService.start(context, startedSession, expiresAt)
                    sessionId = startedSession
                    message = "Remote-control session started. Use the persistent notification to Stop it."
                } catch (error: Exception) {
                    Api.remotePost("/api/remote-control/stop", credentials, "session_id" to startedSession)
                    RemoteControlCredentials.clearSessionId(context)
                    throw error
                }
            } catch (error: Exception) {
                message = error.message ?: "Could not start remote control."
                if (startedSession.isNotBlank()) RemoteControlCredentials.clearSessionId(context)
            } finally {
                credentials.secret.fill(0)
                busy = false
            }
        }
    }

    fun stopSession() {
        val credentials = RemoteControlCredentials.load(context)
        val activeId = sessionId.ifBlank { RemoteControlCredentials.sessionId(context).orEmpty() }
        if (credentials == null || activeId.isBlank()) {
            context.stopService(Intent(context, RemoteControlSessionService::class.java))
            RemoteControlCredentials.clearSessionId(context)
            sessionId = ""
            message = "Local remote-control state cleared."
            return
        }
        busy = true
        AppState.scope.launch {
            try {
                Api.remotePost("/api/remote-control/stop", credentials, "session_id" to activeId)
                message = "Remote-control session stopped."
            } catch (error: Exception) {
                message = "Stop sent locally; server session will expire automatically. ${error.message.orEmpty()}"
            } finally {
                credentials.secret.fill(0)
                context.stopService(Intent(context, RemoteControlSessionService::class.java))
                RemoteControlCredentials.clearSessionId(context)
                sessionId = ""
                busy = false
            }
        }
    }

    Sheet {
        PanelTitle("Registration & permissions")
        Text(
            "Control this phone from the paired PC across networks. The phone makes the connection; no ADB or " +
                "same-Wi-Fi connection is required. Each session is visible, owner-started and limited to 10 minutes.",
            style = MaterialTheme.typography.bodyMedium,
        )
        Text(
            if (enrolled) "Device registered with the PC." else "This phone has not been registered yet.",
            style = MaterialTheme.typography.bodySmall,
        )
        Text(
            if (accessibilityEnabled) "Accessibility: enabled" else
                "Accessibility: required for taps, swipes, navigation and text entry.",
            style = MaterialTheme.typography.bodySmall,
        )
        Text(
            if (notificationsAllowed) "Notifications: enabled" else
                "Notifications must be enabled so the active session and Stop action are visible.",
            style = MaterialTheme.typography.bodySmall,
        )
        if (sessionId.isNotBlank()) {
            Text("A remote-control session is recorded as active on this phone.",
                style = MaterialTheme.typography.bodySmall)
        }
        message?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (!enrolled) {
                Primary("Register this phone", enabled = !busy && Store.host.isNotBlank() && Store.code.isNotBlank()) {
                    enroll()
                }
            } else if (sessionId.isBlank()) {
                Primary("Start 10-minute session", enabled = !busy && accessibilityEnabled && notificationsAllowed) {
                    startSession()
                }
            } else {
                Danger("Stop session") { stopSession() }
            }
            if (!accessibilityEnabled) {
                Outline("Open Accessibility settings") {
                    context.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                }
            }
            if (!notificationsAllowed) {
                Outline("Grant notifications") {
                    requestNotifications.launch(Manifest.permission.POST_NOTIFICATIONS)
                }
            }
        }
    }
}
