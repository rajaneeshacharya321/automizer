@file:OptIn(ExperimentalLayoutApi::class)

package com.rajaneesh.automizer

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter

/** Null times mean that no one-shot hibernate window is currently recorded. */
data class PcPowerState(val sleepAt: String?, val wakeAt: String?, val unlock: Boolean)

fun parsePcPowerState(json: JSONObject): PcPowerState = parsePcPowerState(
    json.optString("sleepAt").takeUnless { it.isBlank() || it == "null" },
    json.optString("wakeAt").takeUnless { it.isBlank() || it == "null" },
    json.optBoolean("unlock"),
)

fun parsePcPowerState(sleepAt: String?, wakeAt: String?, unlock: Boolean): PcPowerState =
    PcPowerState(sleepAt, wakeAt, unlock)

fun hibernateMinutes(hoursText: String, minutesText: String): Int? {
    val hours = hoursText.toIntOrNull() ?: 0
    val minutes = minutesText.toIntOrNull() ?: 0
    if (hours < 0 || minutes < 0 || minutes > 59) return null
    val total = hours * 60 + minutes
    return total.takeIf { it in 2..1440 }
}

private fun powerTimeLabel(raw: String?): String? {
    if (raw == null) return null
    return try {
        LocalDateTime.parse(raw).format(DateTimeFormatter.ofPattern("EEE, d MMM · HH:mm"))
    } catch (_: Exception) {
        raw
    }
}

/** PC power and bounded recovery controls, sent only through the already-paired PC API. */
@Composable
fun PowerScreen() {
    var state by remember { mutableStateOf<PcPowerState?>(null) }
    var powerError by remember { mutableStateOf<String?>(null) }
    var blackoutActive by remember { mutableStateOf(false) }
    var blackoutLoaded by remember { mutableStateOf(false) }
    var blackoutError by remember { mutableStateOf<String?>(null) }
    var unlockAfter by remember { mutableStateOf(true) }
    var initialStateLoaded by remember { mutableStateOf(false) }
    var hours by remember { mutableStateOf("0") }
    var minutes by remember { mutableStateOf("30") }
    var sleepFrom by remember { mutableStateOf("23:00") }
    var wakeAt by remember { mutableStateOf("07:00") }
    var busy by remember { mutableStateOf(false) }
    var blackoutBusy by remember { mutableStateOf(false) }
    var reload by remember { mutableIntStateOf(0) }
    var confirm by remember { mutableStateOf<String?>(null) }
    var confirmBlackout by remember { mutableStateOf(false) }

    LiveEffect(reload) {
        try {
            val refreshed = parsePcPowerState(Api.get("/api/power"))
            state = refreshed
            powerError = null
            if (!initialStateLoaded) {
                if (refreshed.wakeAt != null) unlockAfter = refreshed.unlock
                initialStateLoaded = true
            }
        } catch (e: ApiError) {
            powerError = e.message
        }
        try {
            blackoutActive = Api.get("/api/blackout").optBoolean("active")
            blackoutError = null
            blackoutLoaded = true
        } catch (e: ApiError) {
            blackoutError = e.message
            blackoutLoaded = true
        }
    }

    fun sendPower(action: String, extra: List<Pair<String, Any>> = emptyList()) {
        if (busy) return
        busy = true
        AppState.scope.launch {
            try {
                val fields = mutableListOf<Pair<String, Any>>(
                    "action" to action,
                    "unlock" to unlockAfter,
                )
                fields.addAll(extra)
                Api.post("/api/power", *fields.toTypedArray())
                AppState.notice = when (action) {
                    "unlock" -> "Windows unlock requested."
                    "restart" -> "PC restart queued. The PC will restart in a few seconds."
                    "hibernate" -> "Hibernation queued. The PC will wake at the scheduled time."
                    "window" -> "The next hibernation window was scheduled."
                    "cancel" -> "Scheduled hibernation cancelled."
                    else -> "Power command sent."
                }
                kotlinx.coroutines.delay(900)
                reload++
            } catch (e: ApiError) {
                AppState.notice = e.message
            } finally {
                busy = false
            }
        }
    }

    fun setBlackout(action: String) {
        if (blackoutBusy) return
        blackoutBusy = true
        AppState.scope.launch {
            try {
                val result = if (action == "start") {
                    Api.post("/api/blackout", "action" to action, "seconds" to 300)
                } else {
                    Api.post("/api/blackout", "action" to action)
                }
                blackoutActive = result.optBoolean("active")
                blackoutError = null
            blackoutLoaded = true
                AppState.notice = if (action == "start") {
                    "PC display blacked out for up to five minutes. Windows remains awake."
                } else {
                    "PC display wake requested."
                }
            } catch (e: ApiError) {
                blackoutError = e.message
            blackoutLoaded = true
                AppState.notice = e.message
            } finally {
                blackoutBusy = false
                reload++
            }
        }
    }

    val totalMinutes = hibernateMinutes(hours, minutes)
    val timePattern = Regex("([01]\\d|2[0-3]):[0-5]\\d")
    val windowValid = timePattern.matches(sleepFrom) && timePattern.matches(wakeAt) && sleepFrom != wakeAt
    val sleep = powerTimeLabel(state?.sleepAt)
    val wake = powerTimeLabel(state?.wakeAt)

    PageList {
        item { Header("Power & Recovery", back = true) }
        item {
            Panel {
                PanelTitle("PC power status")
                when {
                    powerError != null -> Text(powerError.orEmpty(), color = MaterialTheme.colorScheme.error)
                    state == null -> Loading()
                    sleep != null && wake != null -> {
                        Text("Next sleep: $sleep")
                        Text("Scheduled wake: $wake")
                    }
                    wake != null -> Text("PC is hibernating or waiting for its scheduled wake at $wake.")
                    else -> Text("No hibernation schedule is active.")
                }
                Outline("Refresh status", enabled = !busy) { reload++ }
            }
        }
        item {
            Panel {
                PanelTitle("Windows lock screen")
                Text("Unlock Windows now using the encrypted credential configured on the PC.")
                Primary("Unlock Windows", Modifier.fillMaxWidth(), enabled = !busy && state != null && powerError == null) {
                    sendPower("unlock")
                }
                Muted("Windows unlocking must first be configured on the PC by an administrator. The password stays encrypted on the PC; it is never entered or sent from this phone.")
            }
        }
        item {
            Panel {
                PanelTitle("Hibernate and wake")
                Muted("Hibernate for 2 minutes to 24 hours. The PC will automatically wake at the end of the timer when its hardware and power settings support wake timers.")
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(hours, { hours = it.filter(Char::isDigit).take(2) },
                        modifier = Modifier.weight(1f), label = { Text("Hours") }, singleLine = true,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
                    OutlinedTextField(minutes, { minutes = it.filter(Char::isDigit).take(2) },
                        modifier = Modifier.weight(1f), label = { Text("Minutes") }, singleLine = true,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
                }
                val duration = totalMinutes
                if (duration == null) {
                    Muted("Enter a duration from 2 minutes to 24 hours.")
                } else {
                    Muted("Total: $duration minutes")
                }
                Primary("Hibernate PC", Modifier.fillMaxWidth(), enabled = !busy && state != null && powerError == null && duration != null) {
                    confirm = "hibernate"
                }
                HorizontalDivider()
                PanelTitle("Next sleep window")
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(sleepFrom, { sleepFrom = it.take(5) },
                        modifier = Modifier.weight(1f), label = { Text("Sleep (HH:mm)") }, singleLine = true)
                    OutlinedTextField(wakeAt, { wakeAt = it.take(5) },
                        modifier = Modifier.weight(1f), label = { Text("Wake (HH:mm)") }, singleLine = true)
                }
                Muted("Uses the PC's local clock. This schedules the next window once; if the start time has passed, it starts tomorrow. The wake time may cross midnight.")
                Outline("Schedule next window", Modifier.fillMaxWidth(),
                    enabled = !busy && state != null && powerError == null && windowValid) { confirm = "window" }
                Outline("Cancel scheduled hibernation", Modifier.fillMaxWidth(),
                    enabled = !busy && powerError == null && state?.wakeAt != null) {
                    sendPower("cancel")
                }
            }
        }
        item {
            Panel {
                PanelTitle("Restart PC")
                Text("Restart Windows now. Save open work first.")
                Primary("Restart PC", Modifier.fillMaxWidth(), enabled = !busy && state != null && powerError == null) {
                    confirm = "restart"
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Switch(unlockAfter, { unlockAfter = it })
                    Column(Modifier.padding(start = 8.dp)) {
                        Text("Unlock after scheduled wake or restart")
                        Muted("Requires the encrypted Windows credential to be set up on the PC.")
                    }
                }
            }
        }
        item {
            Panel {
                PanelTitle("PC display blackout")
                Text(if (blackoutActive) "Blackout active · Windows remains awake" else "Display awake")
                blackoutError?.let { Text(it, color = MaterialTheme.colorScheme.error) }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Primary("Black out for 5 min", enabled = !blackoutBusy && blackoutLoaded && !blackoutActive && blackoutError == null) {
                        confirmBlackout = true
                    }
                    Outline("Wake display", enabled = !blackoutBusy && blackoutLoaded && blackoutError == null) {
                        setBlackout("stop")
                    }
                }
                Muted("Only the PC display turns off. Windows and background work continue. Local keyboard or mouse input wakes it immediately; the five-minute watchdog is the fallback.")
            }
        }
    }

    val pending = confirm
    if (pending != null) {
        val title = when (pending) {
            "restart" -> "Restart the PC now?"
            "hibernate" -> "Hibernate the PC?"
            else -> "Schedule the next hibernation window?"
        }
        val details = when (pending) {
            "restart" -> "The PC will restart after a short delay. Open work may be lost. Automatic unlock is ${if (unlockAfter) "enabled" else "off"}."
            "hibernate" -> "The PC will hibernate for ${totalMinutes ?: 0} minutes and then request a scheduled wake. Automatic unlock is ${if (unlockAfter) "enabled" else "off"}."
            else -> "The PC will hibernate at $sleepFrom and wake at $wakeAt, using the PC's local clock. Automatic unlock is ${if (unlockAfter) "enabled" else "off"}."
        }
        AlertDialog(
            onDismissRequest = { confirm = null },
            title = { Text(title) },
            text = { Text(details) },
            confirmButton = {
                TextButton(onClick = {
                    confirm = null
                    when (pending) {
                        "restart" -> sendPower("restart")
                        "hibernate" -> totalMinutes?.let { sendPower("hibernate", listOf("minutes" to it)) }
                        "window" -> sendPower("window", listOf("from" to sleepFrom, "to" to wakeAt))
                    }
                }) { Text(when (pending) { "restart" -> "Restart"; "hibernate" -> "Hibernate"; else -> "Schedule" }) }
            },
            dismissButton = { TextButton(onClick = { confirm = null }) { Text("Cancel") } },
        )
    }
    if (confirmBlackout) {
        AlertDialog(
            onDismissRequest = { confirmBlackout = false },
            title = { Text("Black out the PC display?") },
            text = { Text("Windows remains awake. Local keyboard or mouse input wakes the display, and the five-minute watchdog restores it if the phone disconnects.") },
            confirmButton = {
                TextButton(onClick = {
                    confirmBlackout = false
                    setBlackout("start")
                }) { Text("Start blackout") }
            },
            dismissButton = { TextButton(onClick = { confirmBlackout = false }) { Text("Cancel") } },
        )
    }
}