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

    LiveEffect(reload) {
        try {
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

    PageList {
        item { Header("Settings") }
        item { AccessPanel() }
        item {
            Panel {
                PanelTitle("Nudge")
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    NumberField("Idle minutes", minutes, Modifier.weight(1f)) { minutes = it }
                    NumberField("Most per chat", most, Modifier.weight(1f)) { most = it }
                }
                OutlinedTextField(text, { text = it.take(500) }, label = { Text("Message") }, modifier = Modifier.fillMaxWidth())
                Button(enabled = minutes.toIntOrNull() != null && most.toIntOrNull() != null, onClick = {
                    save("Saved", "/api/modes", "nudge_minutes" to (minutes.toIntOrNull() ?: 3),
                        "nudge_max" to (most.toIntOrNull() ?: 3), "nudge_text" to text)
                }) { Text("Save") }
            }
        }
        item {
            Panel {
                PanelTitle("Popup buttons")
                Muted("$pictures taught buttons. While Close popups is on, a taught button is clicked when it shows in an AI chat.")
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { AppState.go(Section.Screen) }) { Text("Teach on PC screen") }
                    if (pictures > 0) TextButton(onClick = { confirm = "forget" }) { Text("Forget all") }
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
                Muted("PC at ${Store.host}. The PC’s certificate is pinned.")
                OutlinedButton(onClick = { confirm = "unpair" }) { Text("Unpair") }
            }
        }
        item {
            Panel {
                PanelTitle("App")
                Muted("Version code ${Updater.version(context)}")
                Button(onClick = { AppState.scope.launch { Updater.check(context, manual = true) } }) {
                    Text("Check for update")
                }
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
                TextButton(onClick = {
                    confirm = null
                    if (unpair) AppState.unpair() else save("Forgotten", "/api/forget")
                }) { Text(if (unpair) "Unpair" else "Forget") }
            },
            dismissButton = { TextButton(onClick = { confirm = null }) { Text("Cancel") } },
        )
    }
}

@Composable
private fun NumberField(label: String, value: String, modifier: Modifier, change: (String) -> Unit) =
    OutlinedTextField(value, { change(it.filter(Char::isDigit).take(2)) }, modifier, label = { Text(label) },
        singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
