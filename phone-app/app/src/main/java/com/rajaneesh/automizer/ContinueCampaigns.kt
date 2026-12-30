@file:OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)

package com.rajaneesh.automizer

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

private class CampaignDraft(
    sequence: String = "Continue with the next task",
    repeat: String = "",
    maximum: String = "",
    delay: String = "6",
) {
    var sequence by mutableStateOf(sequence)
    var repeat by mutableStateOf(repeat)
    var maximum by mutableStateOf(maximum)
    var delay by mutableStateOf(delay)
}

private fun promptParts(raw: String): List<String> =
    raw.split(Regex("(?m)^---\\s*$")).map(String::trim).filter(String::isNotEmpty)

@Composable
fun ContinueCampaignScreen() {
    val agents = AppState.overview?.agents.orEmpty()
    val selected = remember { mutableStateListOf<String>() }
    val drafts = remember { mutableStateMapOf<String, CampaignDraft>() }
    var shared by remember { mutableStateOf(CampaignDraft()) }
    var individual by remember { mutableStateOf(false) }
    var progress by remember { mutableStateOf<JSONObject?>(null) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()

    fun refresh() {
        scope.launch {
            try {
                progress = Api.get("/api/continue-campaigns").optJSONObject("campaigns")
                error = null
            } catch (e: ApiError) {
                error = e.message
            }
        }
    }

    LaunchedEffect(Unit) {
        try {
            val response = Api.get("/api/continue-campaigns")
            progress = response.optJSONObject("campaigns")
            val targets = progress?.optJSONObject("targets")
            if (targets != null) {
                val iterator = targets.keys()
                while (iterator.hasNext()) {
                    val name = iterator.next()
                    val item = targets.optJSONObject(name) ?: continue
                    val sequence = item.optJSONArray("prompts")
                    val raw = (0 until (sequence?.length() ?: 0)).joinToString("\n---\n") { sequence!!.optString(it) }
                    drafts[name] = CampaignDraft(
                        raw.ifBlank { "Continue with the next task" },
                        item.optString("repeat_prompt"),
                        item.optInt("max_sends", 1).toString(),
                        item.optInt("delay_seconds", 6).toString(),
                    )
                    if (item.optBoolean("enabled")) selected.add(name)
                }
                if (targets.length() > 0) individual = true
            }
        } catch (e: ApiError) {
            error = e.message
        }
    }

    LiveEffect(true) {
        try {
            progress = Api.get("/api/continue-campaigns").optJSONObject("campaigns")
        } catch (e: ApiError) {
            error = e.message
        }
    }

    fun buildTarget(draft: CampaignDraft): JSONObject {
        val prompts = promptParts(draft.sequence)
        require(prompts.isNotEmpty() || draft.repeat.isNotBlank()) { "Each target needs at least one prompt." }
        val repeat = draft.repeat.trim()
        val maximum = draft.maximum.toIntOrNull() ?: (prompts.size + if (repeat.isNotEmpty()) 1 else 0).coerceAtLeast(1)
        val delay = draft.delay.toIntOrNull() ?: 6
        require(maximum in 1..1000) { "Maximum sends must be between 1 and 1000." }
        require(delay in 6..3600) { "The quiet period must be between 6 and 3600 seconds." }
        return JSONObject()
            .put("enabled", true)
            .put("prompts", JSONArray(prompts))
            .put("repeat_prompt", repeat)
            .put("max_sends", maximum)
            .put("delay_seconds", delay)
    }

    fun save(start: Boolean) {
        if (selected.isEmpty()) {
            error = "Select at least one agent."
            return
        }
        try {
            val targets = JSONObject()
            selected.forEach { name ->
                val draft = if (individual) drafts.getOrPut(name) { CampaignDraft() } else shared
                targets.put(name, buildTarget(draft))
            }
            busy = true
            error = null
            scope.launch {
                try {
                    Api.post("/api/continue-campaigns", "op" to "configure", "targets" to targets, "enabled" to start)
                    progress = Api.get("/api/continue-campaigns").optJSONObject("campaigns")
                    AppState.notice = if (start) "Continue campaign started." else "Campaign saved and paused."
                } catch (e: ApiError) {
                    error = e.message
                } finally {
                    busy = false
                }
            }
        } catch (e: IllegalArgumentException) {
            error = e.message
        }
    }

    PageList {
        item {
            Header("Continue campaigns", back = true) {
                IconButton(onClick = { refresh() }) { Icon(Glyphs.Refresh, "Refresh") }
            }
        }
        item {
            Panel {
                PanelTitle("Choose agents")
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Selected: ${selected.size} of ${agents.size}", Modifier.weight(1f))
                    Outline("Select all") { selected.clear(); selected.addAll(agents.map { it.name }) }
                    Outline("Clear") { selected.clear() }
                }
                agents.forEach { agent ->
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(
                            checked = agent.name in selected,
                            onCheckedChange = { checked ->
                                if (checked && agent.name !in selected) selected.add(agent.name)
                                if (!checked) selected.remove(agent.name)
                            },
                        )
                        Column(Modifier.weight(1f)) {
                            Text(agent.name, style = MaterialTheme.typography.bodyMedium)
                            Muted(agentState(agent))
                        }
                    }
                }
            }
        }
        item {
            Panel {
                PanelTitle("Prompt settings")
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        PanelTitle("Individual settings")
                        Muted("Turn on to give each selected agent its own sequence and send limit.")
                    }
                    Switch(individual, { individual = it })
                }
                if (!individual) DraftFields(shared)
                else {
                    selected.forEach { name ->
                        val draft = drafts.getOrPut(name) { CampaignDraft() }
                        HorizontalDivider()
                        PanelTitle(name)
                        DraftFields(draft)
                    }
                }
            }
        }
        item {
            Panel {
                PanelTitle("How it works")
                Muted("The first listed prompt is sent after the currently open response finishes. Later prompts follow in order after each response. If a repeating prompt is set, it starts after the listed prompts. The maximum is a hard per-agent send cap. A provider limit, verification screen, unsent draft or uncertain send pauses that agent.")
                Muted("Separate prompts with a line containing only --- .")
            }
        }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Primary(if (busy) "Saving…" else "Save and start", Modifier.weight(1f), enabled = !busy) { save(true) }
                Outline("Save paused", Modifier.weight(1f), enabled = !busy) { save(false) }
            }
            Outline("Resume selected", enabled = !busy && selected.isNotEmpty()) {
                val names = selected.toList()
                AppState.change("Selected continuation campaigns resumed", after = {
                    progress = Api.get("/api/continue-campaigns").optJSONObject("campaigns")
                }) {
                    Api.post("/api/continue-campaigns", "op" to "start", "agents" to names)
                }
            }
            Outline("Pause selected", enabled = !busy && selected.isNotEmpty()) {
                val names = selected.toList()
                AppState.change("Selected continuation campaigns paused", after = {
                    progress = Api.get("/api/continue-campaigns").optJSONObject("campaigns")
                }) {
                    names.forEach { name ->
                        Api.post("/api/continue-campaigns", "op" to "pause", "agent" to name, "reason" to "paused")
                    }
                }
            }
            Outline("Stop selected", enabled = !busy && selected.isNotEmpty()) {
                val names = selected.toList()
                AppState.change("Selected continuation campaigns stopped", after = {
                    progress = Api.get("/api/continue-campaigns").optJSONObject("campaigns")
                }) {
                    Api.post("/api/continue-campaigns", "op" to "stop", "agents" to names)
                }
            }
            Outline("Stop all", enabled = !busy) {
                AppState.change("All continuation campaigns stopped", after = {
                    progress = Api.get("/api/continue-campaigns").optJSONObject("campaigns")
                }) {
                    Api.post("/api/continue-campaigns", "op" to "stop")
                }
            }
        }
        item {
            error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            progress?.optJSONObject("targets")?.let { targets ->
                Panel {
                    PanelTitle("Campaign progress")
                    val iterator = targets.keys()
                    while (iterator.hasNext()) {
                        val name = iterator.next()
                        val target = targets.optJSONObject(name) ?: continue
                        Muted("$name · ${target.optInt("sent")}/${target.optInt("max_sends")} · ${target.optString("status")}")
                        target.optString("last_error").takeIf { it.isNotBlank() }?.let { Muted(it) }
                        target.optString("uncertain_prompt").takeIf { it.isNotBlank() }?.let { uncertain ->
                            Muted("Uncertain prompt: $uncertain")
                            Muted("Check the agent's chat first, then confirm whether this exact prompt was sent.")
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                Outline("Mark sent") {
                                    AppState.change("Recorded that $name received the prompt", after = {
                                        progress = Api.get("/api/continue-campaigns").optJSONObject("campaigns")
                                    }) {
                                        Api.post("/api/chat", "channel" to "general", "message" to "/campaign review-sent @$name")
                                    }
                                }
                                Outline("Mark not sent") {
                                    AppState.change("Recorded that $name did not receive the prompt", after = {
                                        progress = Api.get("/api/continue-campaigns").optJSONObject("campaigns")
                                    }) {
                                        Api.post("/api/chat", "channel" to "general", "message" to "/campaign review-not-sent @$name")
                                    }
                                }
                            }
                        }
                        if (target.optString("status") in listOf("needs_review", "blocked")
                            && target.optString("uncertain_prompt").isBlank()) {
                            Muted("Resolve the permission, login or page blocker before resuming this agent.")
                            Outline("Blocker resolved") {
                                AppState.change("Recorded that the blocker for $name was resolved", after = {
                                    progress = Api.get("/api/continue-campaigns").optJSONObject("campaigns")
                                }) {
                                    Api.post("/api/chat", "channel" to "general", "message" to "/campaign review-resolved @$name")
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun DraftFields(draft: CampaignDraft) {
    OutlinedTextField(
        value = draft.sequence,
        onValueChange = { draft.sequence = it },
        label = { Text("Prompt sequence") },
        placeholder = { Text("First prompt\n---\nSecond prompt\n---\nThird prompt") },
        modifier = Modifier.fillMaxWidth(),
        minLines = 3,
        colors = fieldColors(),
    )
    OutlinedTextField(
        value = draft.repeat,
        onValueChange = { draft.repeat = it },
        label = { Text("Repeating prompt (optional)") },
        modifier = Modifier.fillMaxWidth(),
        minLines = 2,
        colors = fieldColors(),
    )
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedTextField(
            value = draft.maximum,
            onValueChange = { draft.maximum = it.filter(Char::isDigit).take(4) },
            label = { Text("Maximum sends per agent") },
            modifier = Modifier.weight(1f),
            singleLine = true,
            colors = fieldColors(),
        )
        OutlinedTextField(
            value = draft.delay,
            onValueChange = { draft.delay = it.filter(Char::isDigit).take(4) },
            label = { Text("Quiet period (6–3600 s)") },
            modifier = Modifier.weight(1f),
            singleLine = true,
            colors = fieldColors(),
        )
    }
}
