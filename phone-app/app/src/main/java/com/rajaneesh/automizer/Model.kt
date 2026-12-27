package com.rajaneesh.automizer

import org.json.JSONArray
import org.json.JSONObject

fun JSONObject.text(key: String): String = if (isNull(key)) "" else optString(key)
fun JSONArray?.objects(): List<JSONObject> = this?.let { a -> (0 until a.length()).map { a.getJSONObject(it) } }.orEmpty()
fun JSONArray?.arrays(): List<JSONArray> = this?.let { a -> (0 until a.length()).map { a.getJSONArray(it) } }.orEmpty()

data class Agent(val name: String, val status: String, val activity: String, val provider: String, val profile: String)
data class QueueTask(val id: String, val title: String, val details: String, val priority: String, val status: String, val assignee: String)
data class Project(val name: String, val tasks: Int, val counts: Map<String, Int>, val steps: Int, val stepsDone: Int)
data class Step(val done: Boolean, val label: String)
data class ProjectTask(val id: String, val title: String, val about: String, val group: String, val file: String, val why: String, val steps: List<Step>)
data class Modes(val autoContinue: Boolean, val popups: Boolean, val nudge: Boolean, val nudgeMinutes: Int, val nudgeMax: Int, val nudgeText: String)
data class WakeRun(val running: Boolean, val total: Int, val results: List<Pair<String, String>>)
data class WakeTarget(val name: String, val profile: String, val checked: Boolean, val note: String)
data class ChatMessage(val from: String, val body: String, val mine: Boolean)
data class Overview(
    val pc: String, val automizer: Boolean, val agents: List<Agent>, val tasks: List<QueueTask>,
    val projects: List<Project>, val modes: Modes, val log: List<String>, val wake: WakeRun,
)

fun parseAgent(j: JSONObject) = Agent(j.text("username"), j.text("effective_status").ifEmpty { "unknown" },
    j.text("activity"), j.text("provider"), j.text("chrome_profile_name"))

fun parseQueueTask(j: JSONObject) = QueueTask(j.text("id"), j.text("title"), j.text("details"), j.text("priority"),
    j.text("status"), j.text("assignee"))

fun parseProject(j: JSONObject): Project {
    val counts = j.optJSONObject("counts")
    return Project(j.text("name"), j.optInt("tasks"),
        counts?.keys()?.asSequence()?.associateWith { counts.getInt(it) }.orEmpty(), j.optInt("steps"), j.optInt("steps_done"))
}

fun parseProjectTask(j: JSONObject) = ProjectTask(j.text("id"), j.text("title"), j.text("about"), j.text("group"),
    j.text("file"), j.text("why"), j.optJSONArray("steps").arrays().map { Step(it.getBoolean(0), it.getString(1)) })

fun parseModes(j: JSONObject) = Modes(j.optBoolean("continue"), j.optBoolean("popups"), j.optBoolean("nudge"),
    j.optInt("nudge_minutes", 3), j.optInt("nudge_max", 3), j.text("nudge_text"))

fun parseWake(j: JSONObject) = WakeRun(j.optBoolean("running"), j.optInt("total"),
    j.optJSONArray("results").arrays().map { it.getString(0) to it.getString(1) })

fun parseTarget(j: JSONObject) = WakeTarget(j.text("username"), j.text("profile_name"), j.optBoolean("checked"), j.text("note"))

fun parseMessage(j: JSONObject) = ChatMessage(j.text("from"), j.text("body"), j.text("from_id") == "owner")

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
