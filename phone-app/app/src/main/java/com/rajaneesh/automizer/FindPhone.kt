@file:OptIn(ExperimentalLayoutApi::class)

package com.rajaneesh.automizer

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.util.Locale

/** What Auralis on the PC last heard from the protected phone (GET /api/auralis/status). -1 = not known. */
data class PhoneStatus(
    val sinceContact: Long, val recovery: Boolean, val ringing: Boolean, val battery: Int, val network: String,
    val connected: Boolean, val location: PhoneLocation?, val pending: String,
)

data class PhoneLocation(val latitude: Double, val longitude: Double, val accuracy: Double, val freshness: String)

fun parsePhoneStatus(j: JSONObject): PhoneStatus {
    val network = j.optJSONObject("network") ?: JSONObject()
    val at = j.optJSONObject("location")?.takeIf { it.optBoolean("available") }
    return PhoneStatus(
        sinceContact = j.optLong("secondsSinceContact", -1),
        recovery = j.optBoolean("recoveryActive"),
        ringing = j.optBoolean("ringActive"),
        battery = j.optJSONObject("battery")?.optInt("percent", -1) ?: -1,
        network = network.text("value"),
        connected = network.optBoolean("connected", true),
        location = at?.let {
            PhoneLocation(it.optDouble("latitude"), it.optDouble("longitude"), it.optDouble("accuracyMeters", -1.0),
                it.text("freshness"))
        },
        pending = j.text("pendingCommand"),
    )
}

private fun ago(seconds: Long): String = when {
    seconds < 60 -> "just now"
    seconds < 3600 -> "${seconds / 60} min ago"
    seconds < 86400 -> "${seconds / 3600} h ago"
    seconds < 172800 -> "1 day ago"
    else -> "${seconds / 86400} days ago"
}

private fun commandName(command: String) = when (command) {
    "RING" -> "Ring"
    "RING_STOP" -> "Stop ring"
    "STATUS_NOW" -> "Refresh"
    "BLACKOUT_STOP" -> "Release phone blackout"
    "STOP_RECOVERY" -> "Stop recovery"
    else -> command
}

private fun coordinate(value: Double) = String.format(Locale.US, "%.5f", value)   // a point, whatever the language

private fun openMap(context: Context, at: PhoneLocation) {
    val point = "${coordinate(at.latitude)},${coordinate(at.longitude)}"
    val links = listOf("geo:$point?q=$point(${Uri.encode("My phone")})",
        "https://www.google.com/maps/search/?api=1&query=$point")     // for a phone without a map app
    for (link in links) {
        try {
            context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(link)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            return
        } catch (e: ActivityNotFoundException) {
            // try the next one
        }
    }
    AppState.notice = "No app on this phone can show a map."
}

/** The owner's protected phone through Auralis: where it is, and ring it. Reloads while it is on screen. */
@Composable
fun FindPhoneScreen() {
    val context = LocalContext.current.applicationContext
    var phone by remember { mutableStateOf<PhoneStatus?>(null) }
    var failed by remember { mutableStateOf<String?>(null) }
    var sending by remember { mutableStateOf(false) }
    var reload by remember { mutableStateOf(0) }
    var pcBlackoutActive by remember { mutableStateOf(false) }
    var pcBlackoutError by remember { mutableStateOf<String?>(null) }
    var sendingPcBlackout by remember { mutableStateOf(false) }
    var confirmPcBlackout by remember { mutableStateOf(false) }

    LiveEffect(reload) {
        try {
            phone = parsePhoneStatus(Api.get("/api/auralis/status"))
            failed = null
        } catch (e: ApiError) {
            failed = if (e.status == 404) "Restart the phone server on the PC: it is older than this app." else e.message
        }
        try {
            pcBlackoutActive = Api.get("/api/blackout").optBoolean("active")
            pcBlackoutError = null
        } catch (e: ApiError) {
            pcBlackoutError = e.message
        }
    }

    fun send(command: String, done: String) {
        sending = true
        AppState.scope.launch {
            try {
                Api.post("/api/auralis/command", "command" to command)
                AppState.notice = done
            } catch (e: ApiError) {
                AppState.notice = e.message
            }
            sending = false
            reload++
        }
    }

    fun setPcBlackout(action: String) {
        sendingPcBlackout = true
        AppState.scope.launch {
            try {
                val state = Api.post("/api/blackout", "action" to action)
                pcBlackoutActive = state.optBoolean("active")
                pcBlackoutError = null
                AppState.notice = if (action == "start") {
                    "PC display is black. Windows stays awake; local keyboard or mouse wakes the display."
                } else {
                    "PC display wake requested."
                }
            } catch (e: ApiError) {
                pcBlackoutError = e.message
                AppState.notice = e.message
            }
            sendingPcBlackout = false
            reload++
        }
    }

    PageList {
        item { Header("Find phone", back = true) }
        item {
            Panel {
                PanelTitle("PC display")
                Text(if (pcBlackoutActive) "Blackout active · Windows remains awake" else "Display awake")
                pcBlackoutError?.let { Text(it, color = MaterialTheme.colorScheme.error) }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Primary("Black out for 5 min", enabled = !sendingPcBlackout && !pcBlackoutActive && pcBlackoutError == null) {
                        confirmPcBlackout = true
                    }
                    Outline("Wake PC", enabled = !sendingPcBlackout && (pcBlackoutActive || pcBlackoutError == null)) {
                        setPcBlackout("stop")
                    }
                }
                Muted("The PC display powers off; Windows and background work continue. Keyboard or mouse input at the PC wakes it immediately. Automatic wake after five minutes is the fallback.")
            }
        }
        failed?.let { item { Panel { Text(it, color = MaterialTheme.colorScheme.error) } } }
        val now = phone
        if (now == null) {
            if (failed == null) item { Loading() }
        } else {
            item { ContactPanel(now) }
            item {
                Panel {
                    PanelTitle("Location")
                    val at = now.location
                    if (at == null) {
                        Muted("No location from the phone yet. Refresh asks it for a new one.")
                    } else {
                        Text("${coordinate(at.latitude)}, ${coordinate(at.longitude)}")
                        val about = listOf(if (at.accuracy >= 0) "within about ${at.accuracy.toInt()} m" else "",
                            at.freshness).filter { it.isNotBlank() }
                        if (about.isNotEmpty()) Muted(about.joinToString(" · "))
                        Outline("Open in maps") { openMap(context, at) }
                    }
                }
            }
            item {
                Panel {
                    val ready = !sending && failed == null
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Primary("Ring", enabled = ready) {
                            send("RING", "Ring sent. The phone rings when it next checks in.")
                        }
                        Outline("Stop ring", enabled = ready) {
                            send("RING_STOP", "Stop sent.")
                        }
                        Outline("Refresh", enabled = ready) {
                            send("STATUS_NOW", "Asked the phone for a new status.")
                        }
                        Outline("Release phone blackout", enabled = ready && now.recovery) {
                            send("BLACKOUT_STOP", "Asked the protected phone to exit screen blackout.")
                        }
                    }
                    Muted(if (now.recovery) "A command waits for the phone’s next check-in, and is dropped after 10 minutes." else "Remote phone blackout release is available while hosted recovery is active. The phone still has its local escape and five-minute auto-exit.")
                }
            }
        }
    }

    if (confirmPcBlackout) {
        AlertDialog(
            onDismissRequest = { confirmPcBlackout = false },
            title = { Text("Black out the PC display?") },
            text = { Text("Windows will remain awake. The PC's keyboard or mouse can wake the display, and it will automatically wake after five minutes even if the phone disconnects.") },
            confirmButton = {
                TextButton(onClick = {
                    confirmPcBlackout = false
                    setPcBlackout("start")
                }) { Text("Start blackout") }
            },
            dismissButton = { TextButton(onClick = { confirmPcBlackout = false }) { Text("Cancel") } }
        )
    }
}

@Composable
private fun ContactPanel(now: PhoneStatus) = Panel {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        // green while the phone is checking in, amber when it has been quiet a while, grey when it is out of touch
        Dot(if (now.sinceContact < 0 || now.sinceContact >= 900) Grey else if (now.sinceContact < 90) Green else Amber)
        PanelTitle(if (now.sinceContact < 0) "No contact yet" else "Last contact ${ago(now.sinceContact)}")
    }
    if (now.battery >= 0) Text("Battery ${now.battery}%", color = if (now.battery <= 15) Red else MaterialTheme.colorScheme.onSurface)
    if (now.network.isNotBlank()) Text("Network: ${now.network}" + if (now.connected) "" else " · not connected")
    if (now.ringing) Text("Ringing now", color = Amber)
    if (now.recovery) Text("Recovery mode is on", color = Amber)
    if (now.pending.isNotBlank()) Muted("Waiting for the phone: ${commandName(now.pending)}")
}
