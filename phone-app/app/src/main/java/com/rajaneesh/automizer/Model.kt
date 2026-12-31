package com.rajaneesh.automizer

import org.json.JSONArray
import org.json.JSONObject

fun JSONObject.text(key: String): String = if (isNull(key)) "" else optString(key)
fun JSONArray?.objects(): List<JSONObject> = this?.let { a -> (0 until a.length()).map { a.getJSONObject(it) } }.orEmpty()
fun JSONArray?.arrays(): List<JSONArray> = this?.let { a -> (0 until a.length()).map { a.getJSONArray(it) } }.orEmpty()

data class Agent(
    val name: String, val status: String, val activity: String, val provider: String, val profile: String,
    val limited: Boolean, val resetAt: String, val resetPassed: Boolean, val chatState: String,
    val openChat: Boolean, val openChatCount: Int, val model: String, val plan: String,
    val nearLimit: Boolean = false, val nearPercent: Int = 0, val nearReset: String = "",
)
data class QueueTask(val id: String, val title: String, val details: String, val priority: String, val status: String, val assignee: String, val createdBy: String = "", val pinned: Boolean = false)
data class Project(val name: String, val tasks: Int, val counts: Map<String, Int>, val steps: Int, val stepsDone: Int)
data class Step(val done: Boolean, val label: String)
data class ProjectTask(val id: String, val title: String, val about: String, val group: String, val file: String, val why: String, val steps: List<Step>, val wait: String = "")
data class Modes(val autoContinue: Boolean, val popups: Boolean, val nudge: Boolean, val nudgeMinutes: Int, val nudgeMax: Int, val nudgeText: String)
data class WakeRun(val running: Boolean, val total: Int, val results: List<Pair<String, String>>)
data class WakeTarget(val name: String, val profile: String, val checked: Boolean, val note: String)
data class ChatMessage(val from: String, val body: String, val mine: Boolean, val attachment: String)
data class Overview(
    val pc: String, val automizer: Boolean, val agents: List<Agent>, val tasks: List<QueueTask>,
    val projects: List<Project>, val modes: Modes, val log: List<String>, val wake: WakeRun,
)

fun parseAgent(j: JSONObject) = Agent(j.text("username"), j.text("effective_status").ifEmpty { "unknown" },
    j.text("activity"), j.text("provider"), j.text("chrome_profile_name"), j.optBoolean("limited"),
    j.text("reset_at"), j.optBoolean("limit_reset_passed"), j.text("chat_state"), j.optBoolean("open_chat"),
    j.optInt("open_chat_count"), j.text("model"), j.text("plan"),
    j.optBoolean("near_limit"), j.optInt("near_percent"), j.text("near_reset"))

fun agentProvider(agent: Agent): String {
    val suffix = agent.name.substringAfterLast('-', "").lowercase()
    val raw = if (suffix in setOf("chatgpt", "claude", "gemini")) suffix else agent.provider.lowercase()
    return when {
        raw.contains("chatgpt") || raw.contains("openai") -> "chatgpt"
        raw.contains("claude") || raw.contains("anthropic") -> "claude"
        raw.contains("gemini") || raw.contains("google") -> "gemini"
        else -> "other"
    }
}

private fun accountTitle(agent: Agent) = agent.name.substringBeforeLast('-', agent.name).trim()
private fun accountNumberText(agent: Agent) = Regex("(?i)^Rajaneesh\\s*(\\d+)$").matchEntire(accountTitle(agent))?.groupValues?.get(1).orEmpty()
fun agentSortGroup(agent: Agent): Int {
    val title = accountTitle(agent)
    val numberText = accountNumberText(agent)
    val number = numberText.toIntOrNull() ?: 0
    return when {
        numberText.isNotEmpty() && number == 72 && !numberText.startsWith("0") -> 0
        numberText.isNotEmpty() && number == 9926 -> 3
        numberText.length > 1 && numberText.startsWith("0") -> 2
        numberText.isNotEmpty() -> 1
        title.equals("Manjiro", true) -> 4
        title.equals("Zacian", true) -> 5
        else -> 6
    }
}
fun agentSortNumber(agent: Agent) = accountNumberText(agent).toIntOrNull() ?: 0
fun agentSortProvider(agent: Agent) = when (agentProvider(agent)) { "chatgpt" -> 0; "claude" -> 1; else -> 2 }
fun agentSortTitle(agent: Agent) = accountTitle(agent).lowercase()

fun agentState(agent: Agent): String = when {
    agent.limited || agent.status == "limited" || agent.chatState == "limited" -> "Limit reached"
    agent.chatState == "approval" -> "Approval needed"
    agent.chatState == "replying" -> "Working"
    agent.nearLimit -> "Near limit"
    else -> "Free"
}

private fun nearText(agent: Agent) = "Near limit" +
    (if (agent.nearPercent > 0) " (${agent.nearPercent}% used)" else "") +
    (if (agent.nearReset.isNotBlank()) ", resets ${formatReset(agent.nearReset)}" else "")

fun agentDetail(agent: Agent): String = when (agentState(agent)) {
    "Approval needed" -> "Waiting for approval" + if (agent.openChat) " · In chat" else ""
    // The state word is already shown in front of this, so don't say "Near limit" twice.
    "Near limit" -> listOfNotNull(
        if (agent.nearPercent > 0) "${agent.nearPercent}% used" else null,
        if (agent.nearReset.isNotBlank()) "resets ${formatReset(agent.nearReset)}" else null,
        if (agent.openChat) "In chat" else null,
    ).joinToString(" · ")
    "Limit reached" -> when {
        agent.resetPassed -> "Reset time passed · waiting for check-in"
        agent.resetAt.isBlank() -> "Reset time unknown"
        else -> "Resets ${formatReset(agent.resetAt)}"
    } + if (agent.openChat) " · In chat" else ""
    "Working" -> if (agent.nearLimit) nearText(agent) else if (agent.openChat) "Generating a response · In chat" else agent.activity.ifBlank { "Working" }
    else -> when {
        agent.openChat -> "In chat · Ready for a prompt"
        agent.activity.isNotBlank() && agent.status != "offline" -> agent.activity
        else -> "No active chat"
    }
}

private fun formatReset(raw: String): String {
    val instant = runCatching { java.time.Instant.parse(raw) }.getOrNull()
        ?: runCatching { java.time.OffsetDateTime.parse(raw).toInstant() }.getOrNull()
        ?: runCatching { java.time.LocalDateTime.parse(raw).atZone(java.time.ZoneId.systemDefault()).toInstant() }.getOrNull()
    return if (instant == null) raw else java.time.format.DateTimeFormatter.ofPattern("EEE d MMM, h:mm a")
        .withZone(java.time.ZoneId.systemDefault()).format(instant)
}

fun parseQueueTask(j: JSONObject) = QueueTask(j.text("id"), j.text("title"), j.text("details"), j.text("priority"),
    j.text("status"), j.text("assignee"), j.text("created_by"), j.text("ranked_by") == "You")

fun parseProject(j: JSONObject): Project {
    val counts = j.optJSONObject("counts")
    return Project(j.text("name"), j.optInt("tasks"),
        counts?.keys()?.asSequence()?.associateWith { counts.getInt(it) }.orEmpty(), j.optInt("steps"), j.optInt("steps_done"))
}

fun parseProjectTask(j: JSONObject) = ProjectTask(j.text("id"), j.text("title"), j.text("about"), j.text("group"),
    j.text("file"), j.text("why"), j.optJSONArray("steps").arrays().map { Step(it.getBoolean(0), it.getString(1)) }, j.text("wait"))

fun parseModes(j: JSONObject) = Modes(j.optBoolean("continue"), j.optBoolean("popups"), j.optBoolean("nudge"),
    j.optInt("nudge_minutes", 3), j.optInt("nudge_max", 3), j.text("nudge_text"))

fun parseWake(j: JSONObject) = WakeRun(j.optBoolean("running"), j.optInt("total"),
    j.optJSONArray("results").arrays().map { it.getString(0) to it.getString(1) })

fun parseTarget(j: JSONObject) = WakeTarget(j.text("username"), j.text("profile_name"), j.optBoolean("checked"), j.text("note"))

fun parseMessage(j: JSONObject) = ChatMessage(j.text("from"), j.text("body"), j.text("from_id") == "owner", j.text("attachment"))

fun parseOverview(j: JSONObject) = Overview(
    pc = j.text("pc"),
    automizer = j.optBoolean("automizer"),
    agents = j.optJSONArray("agents").objects().map(::parseAgent),
    tasks = j.optJSONArray("tasks").objects().map(::parseQueueTask),
    projects = j.optJSONArray("projects").objects().map(::parseProject),
    modes = parseModes(j.optJSONObject("modes") ?: JSONObject()),
    log = j.optJSONArray("log")?.let { a -> (0 until a.length()).map { a.getString(it) } }.orEmpty(),
    wake = parseWake(j.optJSONObject("wake") ?: JSONObject()),
)
