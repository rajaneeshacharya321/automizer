@file:OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)

package com.rajaneesh.automizer

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import java.net.URI

private fun normalizePcAddress(raw: String): String? {
    var authority = raw.trim()
    if (authority.startsWith("http://", ignoreCase = true)) return null
    if (authority.startsWith("https://", ignoreCase = true)) authority = authority.substring(8)
    if (authority.isBlank() || authority.any(Char::isWhitespace) ||
        authority.any { it in "/?#@" }) return null
    if (authority.startsWith("[")) {
        val close = authority.indexOf(']')
        if (close < 0) return null
        val suffix = authority.substring(close + 1)
        if (suffix.isEmpty()) authority += ":8790"
        else if (!suffix.matches(Regex(":\\d+"))) return null
    } else {
        val colons = authority.count { it == ':' }
        if (colons == 0) authority += ":8790"
        else if (colons != 1) return null
    }
    return try {
        val uri = URI("https://$authority")
        authority.takeIf { uri.host != null && uri.port in 1..65535 && uri.rawPath.isNullOrEmpty() }
    } catch (_: Exception) { null }
}

@Composable
fun SettingsScreen() {
    val context = LocalContext.current.applicationContext
    var reload by remember { mutableStateOf(0) }
    var pictures by remember { mutableStateOf(0) }
    var autostart by remember { mutableStateOf(false) }
    var log by remember { mutableStateOf(emptyList<String>()) }
    var minutes by remember { mutableStateOf("") }
    var most by remember { mutableStateOf("") }
    var text by remember { mutableStateOf("") }
    var confirm by remember { mutableStateOf<String?>(null) }
    var seen by remember { mutableStateOf(Triple("", "", "")) }   // the nudge values last read from the PC
    var address by remember { mutableStateOf(Store.host) }
    var addressError by remember { mutableStateOf<String?>(null) }
    var addressSaving by remember { mutableStateOf(false) }

    LiveEffect(reload to addressSaving) {
        if (!addressSaving) try {
            val j = Api.get("/api/settings")
            pictures = j.optInt("pictures")
            autostart = j.optBoolean("autostart")
            log = j.optJSONArray("log")?.let { a -> (0 until a.length()).map { a.getString(it) } }.orEmpty()
            val modes = parseModes(j.getJSONObject("modes"))
            // A field you are editing is left as you typed it.
            val now = Triple(modes.nudgeMinutes.toString(), modes.nudgeMax.toString(), modes.nudgeText)
            if (minutes == seen.first) minutes = now.first
            if (most == seen.second) most = now.second
            if (text == seen.third) text = now.third
            seen = now
        } catch (e: ApiError) {
            if (AppState.problem == null) AppState.notice = e.message
        }
    }

    fun save(done: String, path: String, vararg fields: Pair<String, Any>) =
        AppState.change(done, after = {
            if (path == "/api/modes") seen = Triple(minutes, most, text)
            reload++
        }) { Api.post(path, *fields) }

    fun saveAddress() {
        val next = normalizePcAddress(address)
        if (next == null) {
            addressError = "Enter a valid HTTPS host or address, optionally with :port."
            return
        }
        if (next == Store.host) {
            addressError = null
            return
        }
        val (oldHost, oldPin) = Store.host to Store.pin
        addressSaving = true
        AppState.changingAddress = true
        addressError = null
        AppState.scope.launch {
            Store.host = next
            Store.pin = null
            try {
                Api.get("/api/settings")
                address = next
                AppState.notice = "PC address updated and certificate pinned."
                reload++
            } catch (e: ApiError) {
                Store.host = oldHost
                Store.pin = oldPin
                addressError = e.message
            } finally {
                addressSaving = false
                AppState.changingAddress = false
            }
        }
    }

    PageList {
        item { Header("Settings") }
        item { AccessPanel() }
        item { RemoteControlPanel() }
        item {
            Panel {
                PanelTitle("Nudge")
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    NumberField("Idle minutes", minutes, Modifier.weight(1f)) { minutes = it }
                    NumberField("Most per chat", most, Modifier.weight(1f)) { most = it }
                }
                OutlinedTextField(text, { text = it.take(500) }, label = { Text("Message") }, modifier = Modifier.fillMaxWidth())
                Primary("Save", enabled = minutes.toIntOrNull() != null && most.toIntOrNull() != null) {
                    save("Saved", "/api/modes", "nudge_minutes" to (minutes.toIntOrNull() ?: 3),
                        "nudge_max" to (most.toIntOrNull() ?: 3), "nudge_text" to text)
                }
            }
        }
        item {
            Panel {
                PanelTitle("Popup buttons")
                Muted("$pictures taught buttons. While Close popups is on, a taught button is clicked when it shows in an AI chat.")
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Outline("Teach on PC screen") { AppState.go(Section.Screen) }
                    if (pictures > 0) Danger("Forget all") { confirm = "forget" }
                }
            }
        }
        item {
            Panel {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        PanelTitle("Start with Windows")
                        Muted("Starts the phone server when you sign in to the PC.")
                    }
                    Switch(autostart, { on -> save(if (on) "Will start with Windows" else "Will not start by itself",
                        "/api/autostart", "on" to on) })
                }
            }
        }
        item {
            Panel {
                PanelTitle("Connection")
                OutlinedTextField(address, { address = it; addressError = null },
                    label = { Text("PC address") }, placeholder = { Text("192.168.1.5 or host:8790") },
                    singleLine = true, enabled = !addressSaving, modifier = Modifier.fillMaxWidth(), colors = fieldColors())
                Muted("The existing pairing code verifies the new PC. Its HTTPS certificate is pinned before the address is saved.")
                addressError?.let { Text(it, color = MaterialTheme.colorScheme.error) }
                Primary(if (addressSaving) "Verifying…" else "Save address", enabled = !addressSaving && address.isNotBlank()) {
                    saveAddress()
                }
                Outline("Unpair") { confirm = "unpair" }
            }
        }
        item {
            Panel {
                PanelTitle("App")
                Muted("Version code ${Updater.version(context)}")
                Outline("Check for update") { AppState.scope.launch { Updater.check(context, manual = true) } }
                Updater.status?.let { Muted(it) }
            }
        }
        if (log.isNotEmpty()) item {
            Panel {
                PanelTitle("Activity log")
                log.forEach { Muted(it) }
            }
        }
    }

    confirm?.let { what ->
        val unpair = what == "unpair"
        AlertDialog(
            onDismissRequest = { confirm = null },
            title = { Text(if (unpair) "Unpair this phone?" else "Forget all taught buttons?") },
            text = { Text(if (unpair) "You will need the pairing code to connect again." else "They are deleted from the PC.") },
            confirmButton = {
                Primary(if (unpair) "Unpair" else "Forget") {
                    confirm = null
                    if (unpair) AppState.unpair() else save("Forgotten", "/api/forget")
                }
            },
            dismissButton = { Outline("Cancel") { confirm = null } },
        )
    }
}

@Composable
private fun NumberField(label: String, value: String, modifier: Modifier, change: (String) -> Unit) =
    OutlinedTextField(value, { change(it.filter(Char::isDigit).take(2)) }, modifier, label = { Text(label) },
        singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
