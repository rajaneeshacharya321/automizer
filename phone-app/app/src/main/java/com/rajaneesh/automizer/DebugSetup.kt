package com.rajaneesh.automizer

import android.content.Context
import android.content.Intent
import android.provider.Settings
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import kotlinx.coroutines.delay

data class AndroidDebuggingStatus(
    val usbDebugging: Boolean?,
    val wirelessDebugging: Boolean?,
)

fun parseAndroidDebuggingStatus(usb: Int?, wireless: Int?): AndroidDebuggingStatus =
    AndroidDebuggingStatus(
        usbDebugging = usb?.let { it != 0 },
        wirelessDebugging = wireless?.let { it != 0 },
    )

private fun readAndroidDebuggingStatus(context: Context): AndroidDebuggingStatus {
    fun read(key: String): Int? = try {
        Settings.Global.getInt(context.contentResolver, key)
    } catch (_: Exception) {
        null
    }
    return parseAndroidDebuggingStatus(
        read(Settings.Global.ADB_ENABLED),
        read("adb_wifi_enabled"),
    )
}

private fun debuggingLabel(value: Boolean?): String = when (value) {
    true -> "On"
    false -> "Off"
    null -> "Unavailable on this Android build"
}

@Composable
fun RemotePhoneScreen() {
    PageList {
        item { Header("Remote phone control", back = true) }
        item {
            Panel {
                PanelTitle("Control this phone from the PC")
                Muted(
                    "Register this phone with the paired PC, then start a visible 10-minute session. " +
                        "The PC can send approved taps, swipes, text entry and navigation commands. " +
                        "The persistent notification always has a Stop action."
                )
            }
        }
        item { RemoteControlPanel() }
        item {
            Panel {
                PanelTitle("ADB power and recovery")
                Text(
                    "Phone restart and ADB screen-off/wake are separate PCBridge actions. " +
                        "They require this phone to be paired through Android Wireless debugging or USB debugging.",
                    style = MaterialTheme.typography.bodySmall,
                )
                Outline("Set up debugging", Modifier.fillMaxWidth()) {
                    AppState.push(Page.DebugSetupPage)
                }
            }
        }
    }
}

@Composable
fun DebugSetupScreen() {
    val context = LocalContext.current
    var refresh by remember { mutableStateOf(0) }
    var status by remember { mutableStateOf(readAndroidDebuggingStatus(context)) }

    LiveEffect(refresh) {
        status = readAndroidDebuggingStatus(context)
    }

    fun openDeveloperOptions() {
        try {
            context.startActivity(
                Intent(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            )
        } catch (_: Exception) {
            AppState.notice = "Android could not open Developer options. Open Settings and search for Developer options."
        }
    }

    fun openAccessibility() {
        try {
            context.startActivity(
                Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            )
        } catch (_: Exception) {
            AppState.notice = "Android could not open Accessibility settings."
        }
    }

    PageList {
        item { Header("Debugging & ADB setup", back = true) }
        item {
            Panel {
                PanelTitle("Android debugging status")
                DebugStatusRow("USB debugging", debuggingLabel(status.usbDebugging))
                DebugStatusRow("Wireless debugging", debuggingLabel(status.wirelessDebugging))
                Outline("Refresh status", Modifier.fillMaxWidth()) { refresh++ }
                Primary("Open Developer options", Modifier.fillMaxWidth(), onClick = ::openDeveloperOptions)
                Outline("Try Wireless debugging recovery macro", Modifier.fillMaxWidth()) {
                    AppState.scope.launch {
                        if (!Control.enabled(context)) {
                            AppState.notice = "Enable Automizer Accessibility first. Opening its Android settings."
                            openAccessibility()
                            return@launch
                        }
                        openDeveloperOptions()
                        delay(1_200)
                        val result = Control.enableWirelessDebuggingFromSettings()
                        AppState.notice = result.message
                        delay(800)
                        status = readAndroidDebuggingStatus(context)
                    }
                }
                Muted(
                    "If debugging is off, this owner-started macro uses Automizer Accessibility to find the Wireless debugging controls in Android Settings. It never uses blind coordinates. Android may still show a confirmation that you must approve. If the layout or switch cannot be identified, turn it on manually."
                )
            }
        }
        item { PhoneAdbControls() }
        item {
            Panel {
                PanelTitle("Recommended: Wireless debugging")
                Text("1. If Developer options are missing, open Settings → About device → Version and tap Build number seven times. Android may ask for your screen-lock PIN.")
                Text("2. Return to Settings → System settings / Additional settings → Developer options → Wireless debugging, then turn it on.")
                Text("3. Choose Pair device with pairing code. Keep that screen open while pairing.")
                Text("4. On the PC, use PCBridge phone_adb_wireless_pair with the displayed IP address, pairing port and temporary code. Then use phone_adb_wireless_connect with the separate connection port.")
                Muted("The temporary pairing code is only for the local PC pairing flow. Do not send it in chat or share it with anyone.")
                Outline("Open Developer options", Modifier.fillMaxWidth(), onClick = ::openDeveloperOptions)
            }
        }
        item {
            Panel {
                PanelTitle("USB debugging")
                Text("For a USB cable, enable USB debugging in Developer options, connect the phone to the PC, and approve the RSA fingerprint prompt on the phone. Select “Always allow from this computer” only if this is your own trusted PC.")
                Muted("Wireless debugging is preferable when using the phone over your private network. Never enable legacy ADB over TCP/IP on a public network.")
            }
        }
        item {
            Panel {
                PanelTitle("PC-side phone recovery tools")
                Text("After ADB pairing, these commands are available through PCBridge on the PC:")
                Text("phone_restart — restart the selected phone (owner approval required).")
                Text("phone_screen_off — turn off the display (owner approval required).")
                Text("phone_screen_wake — wake the display; it does not bypass the lock screen.")
                Text("phone_unlock — wake and unlock using the separately encrypted phone credential on the PC.")
                Muted("These are PCBridge actions, not Android app permissions. The recovery macro above can help open and enable Wireless debugging when Android exposes the expected Settings controls; it cannot bypass pairing or system confirmation.")
            }
        }
        item {
            Panel {
                PanelTitle("Automizer Accessibility")
                Text("Remote taps, swipes, Back, Home, Recents and safe text entry use Android Accessibility. This is separate from ADB debugging.")
                Outline("Open Accessibility settings", Modifier.fillMaxWidth(), onClick = ::openAccessibility)
                Muted("Enable the Automizer service yourself in Android settings. Android requires explicit user approval for this powerful access.")
            }
        }
    }
}

@Composable
private fun PhoneAdbControls() {
    var devices by remember { mutableStateOf<List<Pair<String, String>>>(emptyList()) }
    var selected by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var confirm by remember { mutableStateOf<String?>(null) }

    fun refresh() {
        busy = true
        AppState.scope.launch {
            try {
                val rows = Api.get("/api/phone-adb").optJSONArray("devices")
                val parsed = (0 until (rows?.length() ?: 0)).mapNotNull { index ->
                    rows?.optJSONObject(index)?.let { it.optString("serial") to it.optString("state") }
                }
                devices = parsed
                if (selected !in parsed.filter { it.second == "device" }.map { it.first }) {
                    selected = parsed.singleOrNull { it.second == "device" }?.first.orEmpty()
                }
                error = null
            } catch (e: ApiError) {
                error = e.message
            } finally {
                busy = false
            }
        }
    }

    fun run(action: String) {
        val serial = selected
        busy = true
        AppState.scope.launch {
            try {
                val response = if (action == "unlock") {
                    Api.postLong("/api/phone-adb", "action" to action, "serial" to serial)
                } else {
                    Api.post("/api/phone-adb", "action" to action, "serial" to serial)
                }
                AppState.notice = when (action) {
                    "restart" -> "Phone restart requested for $serial."
                    "screen_off" -> "Phone display-off requested for $serial."
                    "unlock" -> when {
                        response.optBoolean("unlocked") -> "Phone lock screen dismissed for $serial."
                        response.optBoolean("cancelled") -> "Phone unlock cancelled on the PC."
                        else -> response.optString("message", "Phone unlock was not confirmed.")
                    }
                    else -> "Phone wake requested for $serial."
                }
                error = null
            } catch (e: ApiError) {
                error = e.message
            } finally {
                busy = false
                if (action != "restart") refresh()
            }
        }
    }

    androidx.compose.runtime.LaunchedEffect(Unit) { refresh() }
    Panel {
        PanelTitle("ADB phone controls")
        Text("Once this PC is paired and authorized, these controls work directly from the app.")
        if (devices.isEmpty()) Muted("No authorized ADB phone is currently listed. Enable USB or Wireless debugging, pair the PC, then refresh.")
        devices.forEach { (serial, state) ->
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                androidx.compose.material3.RadioButton(
                    selected = selected == serial,
                    onClick = { if (state == "device") selected = serial },
                    enabled = state == "device"
                )
                Column(Modifier.weight(1f)) {
                    Text(serial)
                    Muted(if (state == "device") "Authorized and connected" else "ADB state: $state")
                }
            }
        }
        error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        Outline("Refresh connected phones", Modifier.fillMaxWidth(), enabled = !busy, onClick = ::refresh)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Outline("Wake screen", enabled = !busy && selected.isNotBlank(), onClick = { run("screen_wake") })
            Outline("Screen off", enabled = !busy && selected.isNotBlank(), onClick = { confirm = "screen_off" })
            Outline("Unlock phone", enabled = !busy && selected.isNotBlank(), onClick = { confirm = "unlock" })
        }
        Outline(
            "Restart phone",
            enabled = !busy && selected.isNotBlank(),
            color = MaterialTheme.colorScheme.error,
            onClick = { confirm = "restart" },
        )
        Muted("Restart and screen-off ask for confirmation. Screen wake does not unlock the phone. If more than one phone is connected, select the intended device.")
        PanelTitle("Unlock the phone")
        Text(
            "Phone unlock is a separate PCBridge action. After Wireless ADB pairing, ask the PC-side Automizer agent to use phone_unlock for the selected serial. The first use opens a masked password setup prompt on the PC; the credential is stored separately with Windows DPAPI, never sent through this phone app or chat. It supports a 4–128 character printable-ASCII PIN/password, not a swipe pattern. Android checks the keyguard before and after, and the tool makes one attempt only."
        )
        Muted("Unlock is owner-approved and requires the phone's actual credential. It cannot bypass a PIN, pattern or password that you have not configured on the PC.")
    }
    confirm?.let { action ->
        androidx.compose.material3.AlertDialog(
            onDismissRequest = { confirm = null },
            title = {
                Text(when (action) {
                    "restart" -> "Restart this phone?"
                    "unlock" -> "Unlock this phone?"
                    else -> "Turn off this phone's display?"
                })
            },
            text = {
                Text(when (action) {
                    "restart" -> "The selected phone will reboot. Unsaved work may be lost."
                    "unlock" -> "The PC uses a separate phone PIN/password encrypted with Windows DPAPI. If it has not been set, a masked setup prompt appears on the PC. Only 4–128 character printable-ASCII PINs/passwords are supported, not swipe patterns. Android receives one attempt only; the credential is never sent through this phone app or chat."
                    else -> "The display will turn off; the phone remains powered on."
                })
            },
            confirmButton = {
                androidx.compose.material3.TextButton(onClick = { confirm = null; run(action) }) {
                    Text(when (action) {
                        "restart" -> "Restart"
                        "unlock" -> "Unlock"
                        else -> "Turn off"
                    })
                }
            },
            dismissButton = {
                androidx.compose.material3.TextButton(onClick = { confirm = null }) { Text("Cancel") }
            }
        )
    }
}

@Composable
private fun DebugStatusRow(label: String, value: String) {
    Row(
        Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Text(label)
        Text(
            value,
            color = when (value) {
                "On" -> MaterialTheme.colorScheme.primary
                "Off" -> MaterialTheme.colorScheme.onSurfaceVariant
                else -> MaterialTheme.colorScheme.error
            },
            style = MaterialTheme.typography.labelLarge,
        )
    }
}