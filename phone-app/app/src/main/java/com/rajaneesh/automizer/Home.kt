@file:OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)

package com.rajaneesh.automizer

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch

const val WAKE_MESSAGE = "{agent}, log in to Automizer as {agent}, check your inbox and tasks, and carry on with your work."

/** A card like the ones in the PC window. */
@Composable
fun Panel(onClick: (() -> Unit)? = null, content: @Composable ColumnScope.() -> Unit) {
    val colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
    val inner: @Composable ColumnScope.() -> Unit = {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp), content = content)
    }
    if (onClick == null) Card(Modifier.fillMaxWidth(), colors = colors, content = inner)
    else Card(onClick = onClick, modifier = Modifier.fillMaxWidth(), colors = colors, content = inner)
}

/** A scrolling screen with the usual spacing. */
@Composable
fun PageList(content: LazyListScope.() -> Unit) = LazyColumn(
    Modifier.fillMaxSize(), contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 16.dp),
    verticalArrangement = Arrangement.spacedBy(10.dp), content = content,
)

@Composable
fun PanelTitle(text: String) = Text(text, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)

@Composable
fun HomeScreen() {
    var newTask by remember { mutableStateOf(false) }
    val data = AppState.overview
    PageList {
        item {
            Header("Automizer") {
                IconButton(onClick = { AppState.scope.launch { AppState.refresh() } }) { Icon(Glyphs.Refresh, "Refresh") }
            }
        }
        if (data == null) {
            item { Loading() }
        } else {
            item {
                Panel {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Dot(if (data.automizer) Green else Red)
                        PanelTitle(data.pc)
                    }
                    Muted(if (data.automizer) "Automizer is running on the PC."
                        else "Automizer is not running: chat and new tasks will not work.")
                    val working = data.agents.count { agentState(it) == "Working" }
                    val free = data.agents.count { agentState(it) == "Free" }
                    val limited = data.agents.count { agentState(it) == "Limit reached" }
                    val near = data.agents.count { agentState(it) == "Near limit" }
                    Muted("$working working · $free free · $near near limit · $limited limit reached · " +
                        "${data.tasks.count { it.status != "done" }} queue tasks open")
                }
            }
            if (data.wake.running || data.wake.results.isNotEmpty()) item { WakeProgress(data.wake) }
            item {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { AppState.push(Page.WakePage(WAKE_MESSAGE)) }) { Text("Wake agents") }
                    FilledTonalButton(onClick = { AppState.push(Page.WakePage("")) }) { Text("Message all") }
                    FilledTonalButton(onClick = { newTask = true }) { Text("New task") }
                    FilledTonalButton(onClick = { AppState.go(Section.Screen) }) { Text("PC screen") }
                    FilledTonalButton(onClick = { AppState.push(Page.FindPhonePage) }) { Text("Find phone") }
                    FilledTonalButton(onClick = {
                        AppState.change { Api.post("/api/chat", "channel" to AppState.channel, "message" to "/check") }
                        AppState.go(Section.Agents)
                    }) { Text("Check status") }
                }
            }
            item { ModesPanel(data.modes) }
            item { SectionTitle("Agents", "See all") { AppState.agentTab = 0; AppState.go(Section.Agents) } }
            item {
                Panel(onClick = { AppState.agentTab = 0; AppState.go(Section.Agents) }) {
                    if (data.agents.isEmpty()) Muted("No agents yet.")
                    data.agents.sortedWith(compareBy<Agent>({ agentSortGroup(it) }, { agentSortNumber(it) },
                        { agentSortProvider(it) }, { agentSortTitle(it) })).take(4).forEach { AgentRow(it) }
                }
            }
            item { SectionTitle("Projects", "See all") { AppState.go(Section.Projects) } }
            items(data.projects.take(3)) { ProjectCard(it) }
            if (data.log.isNotEmpty()) {
                item { SectionTitle("Activity") }
                item { Panel { data.log.take(5).forEach { Muted(it) } } }
            }
        }
    }
    if (newTask) NewQueueTask { newTask = false }
}

@Composable
fun NewQueueTask(close: () -> Unit) = TextDialog("New task for the agents", "What needs doing", "Add", close) { title ->
    AppState.change("Added to the queue") { Api.post("/api/task", "title" to title) }
    close()
}

@Composable
fun ModesPanel(modes: Modes) = Panel {
    PanelTitle("Automation on the PC")
    ModeSwitch("Press Continue", "Presses Continue when an AI chat stops", modes.autoContinue, "continue")
    ModeSwitch("Close popups", "Matches the screen, no AI. Never clicks permission or payment buttons", modes.popups, "popups")
    ModeSwitch("Nudge stopped chats", "Sends “${modes.nudgeText}” after ${modes.nudgeMinutes} idle min", modes.nudge, "nudge")
    Muted("claude.ai’s terms restrict automation, so these can get an account restricted. They stay off until you turn them on.")
}

@Composable
private fun ModeSwitch(title: String, about: String, on: Boolean, key: String) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        Column(Modifier.weight(1f)) {
            Text(title)
            Muted(about)
        }
        Switch(on, { value -> AppState.change { Api.post("/api/modes", key to value) } })
    }
}

@Composable
fun WakeProgress(wake: WakeRun) = Panel {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(if (wake.running) "Waking: ${wake.results.size} of ${wake.total} done" else "Last wake run",
            Modifier.weight(1f), fontWeight = FontWeight.SemiBold)
        if (wake.running) TextButton(onClick = {
            AppState.change("Stopping after this agent") { Api.post("/api/wake/stop") }
        }) { Text("Stop") }
    }
    if (wake.running && wake.total > 0)
        LinearProgressIndicator(progress = { wake.results.size.toFloat() / wake.total }, modifier = Modifier.fillMaxWidth())
    wake.results.takeLast(8).forEach { (name, result) -> Muted("$name: $result") }
}

@Composable
fun AgentRow(agent: Agent) {
    val state = agentState(agent)
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        Dot(when (state) { "Working" -> Blue; "Limit reached" -> Red; "Near limit" -> Amber; else -> Green })
        Column(Modifier.weight(1f)) {
            Text(agent.name, fontWeight = FontWeight.Medium)
            Text(listOf(state, agentDetail(agent)).filter { it.isNotBlank() }.joinToString(" · "),
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 2, overflow = TextOverflow.Ellipsis)
        }
    }
}

@Composable
fun ProjectCard(p: Project) = Panel(onClick = { AppState.push(Page.ProjectPage(p.name)) }) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.weight(1f)) { PanelTitle(p.name) }
        PanelTitle(if (p.tasks > 0) "${100 * (p.counts["Done"] ?: 0) / p.tasks}%" else "")
    }
    StackBar(p.counts)
    CountLegend(p.counts)
    Muted("${p.tasks} tasks" + (if (p.steps > 0) " · ${p.stepsDone} of ${p.steps} steps done" else ""))
}

/** Pick agents and a message; the PC opens a new chat for each in its own Chrome profile. */
@Composable
fun WakeScreen(page: Page.WakePage) {
    var message by remember(page) { mutableStateOf(page.message) }
    var targets by remember(page) { mutableStateOf<List<WakeTarget>?>(null) }
    var skipped by remember(page) { mutableStateOf(emptyList<String>()) }
    var failed by remember(page) { mutableStateOf<String?>(null) }
    val picked = remember(page) { mutableStateListOf<String>() }
    LaunchedEffect(page) {
        try {
            val j = Api.get("/api/wake")
            val list = j.optJSONArray("targets").objects().map(::parseTarget)
            skipped = j.optJSONArray("skipped").arrays().map { "${it.getString(0)} (${it.getString(1)})" }
            picked.clear()
            if (!page.pickNone) picked.addAll(
                list.filter { if (page.only.isEmpty()) it.checked else it.name in page.only }.map { it.name })
            targets = list
        } catch (e: ApiError) {
            failed = e.message
        }
    }
    val wake = AppState.overview?.wake
    PageList {
        item { Header("Wake agents", back = true) }
        item {
            Muted("Each ticked agent gets a new chat in its own Chrome profile on the PC with this message. " +
                "{agent} becomes that agent’s name. The PC’s keyboard and mouse are busy while it runs.")
        }
        item {
            OutlinedTextField(message, { message = it }, label = { Text("Message") }, minLines = 3,
                modifier = Modifier.fillMaxWidth())
        }
        if (wake != null && (wake.running || wake.results.isNotEmpty())) item { WakeProgress(wake) }
        val list = targets
        if (list == null) {
            item { if (failed == null) Loading() else Text(failed.orEmpty(), color = MaterialTheme.colorScheme.error) }
        } else {
            item {
                Panel {
                    if (list.isEmpty()) Muted("No agent has a Chrome profile set yet.")
                    list.forEach { t ->
                        Row(Modifier.fillMaxWidth().toggleable(t.name in picked) { on ->
                            if (on) picked.add(t.name) else picked.remove(t.name)
                        }, verticalAlignment = Alignment.CenterVertically) {
                            Checkbox(t.name in picked, null)
                            Column(Modifier.padding(start = 12.dp, top = 6.dp, bottom = 6.dp)) {
                                Text(t.name)
                                Muted(listOf(t.profile, t.note).filter { it.isNotBlank() }.joinToString(" · "))
                            }
                        }
                    }
                }
            }
            if (skipped.isNotEmpty()) item { Muted("Cannot be woken: " + skipped.joinToString(", ")) }
            item {
                Button(
                    enabled = picked.isNotEmpty() && message.isNotBlank() && wake?.running != true,
                    modifier = Modifier.fillMaxWidth(),
                    onClick = {
                        AppState.change("Waking started") {
                            Api.post("/api/wake", "agents" to picked.toList(), "message" to message.trim())
                        }
                    },
                ) { Text(if (picked.size == 1) "Send to 1 agent" else "Send to ${picked.size} agents") }
            }
        }
    }
}
