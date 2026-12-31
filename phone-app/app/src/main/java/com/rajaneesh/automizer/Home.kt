@file:OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)

package com.rajaneesh.automizer

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.clickable
import kotlinx.coroutines.launch


@Composable
private fun HomeDestination(title: String, about: String, icon: ImageVector, onClick: () -> Unit) {
    Panel(onClick = onClick) {
        Row(
            Modifier.fillMaxWidth().heightIn(min = 58.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            Box(
                Modifier.size(42.dp).background(
                    MaterialTheme.colorScheme.primaryContainer,
                    RoundedCornerShape(12.dp)
                ),
                contentAlignment = Alignment.Center
            ) {
                Icon(icon, null, tint = MaterialTheme.colorScheme.onPrimaryContainer)
            }
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                RowTitle(title, 1)
                Muted(about)
            }
            Icon(Glyphs.Chevron, "Open", tint = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
private fun HomeInlineDestination(title: String, about: String, onClick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().clickable(onClick = onClick).padding(vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.primary)
            Muted(about)
        }
        Icon(Glyphs.Chevron, "Open", tint = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}
const val WAKE_MESSAGE = "{agent}, log in to Automizer as {agent}, check your inbox and tasks, and carry on with your work."

/** A card like the ones in the PC window. */
@Composable
fun Panel(onClick: (() -> Unit)? = null, content: @Composable ColumnScope.() -> Unit) {
    Sheet(onClick) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp), content = content)
    }
}

/** A scrolling screen with the usual spacing. */
@Composable
fun PageList(content: LazyListScope.() -> Unit) = LazyColumn(
    Modifier.fillMaxSize(), contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 16.dp),
    verticalArrangement = Arrangement.spacedBy(10.dp), content = content,
)

@Composable
fun PanelTitle(text: String) = Text(text, style = MaterialTheme.typography.titleMedium)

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
                    val approval = data.agents.count { agentState(it) == "Approval needed" }
                    Muted("$working working · $approval waiting for approval · $free free · $near near limit · $limited limit reached · " +
                        "${data.tasks.count { it.status != "done" }} queue tasks open")
                }
            }
            if (data.wake.running || data.wake.results.isNotEmpty()) item { WakeProgress(data.wake) }
            item { SectionTitle("Agent actions") }
            item {
                HomeDestination("Wake agents", "Open a new chat for selected agents.", Glyphs.Bolt) {
                    AppState.push(Page.WakePage(WAKE_MESSAGE))
                }
            }
            item {
                HomeDestination("Message all", "Send the same message to the agents.", Glyphs.Send) {
                    AppState.push(Page.WakePage(""))
                }
            }
            item {
                HomeDestination("Continue campaigns", "Manage automatic continuation for long replies.", Glyphs.Refresh) {
                    AppState.push(Page.ContinueCampaignPage)
                }
            }
            item { SectionTitle("Device controls") }
            item {
                HomeDestination("PC screen", "Touchpad, keyboard and desktop controls.", Glyphs.Monitor) {
                    AppState.go(Section.Screen)
                }
            }
            item {
                HomeDestination("Find phone", "Locate the protected phone, ring it and release recovery blackout.", Glyphs.Phone) {
                    AppState.push(Page.FindPhonePage)
                }
            }
            item {
                HomeDestination("Power & Recovery", "Restart, unlock, hibernate and control the PC display.", Glyphs.Power) {
                    AppState.push(Page.PowerPage)
                }
            }
            item {
                HomeDestination("Remote phone control", "Start a visible, time-limited session so the paired PC can control this phone.", Glyphs.Phone) {
                    AppState.push(Page.RemotePhonePage)
                }
            }
            item {
                HomeDestination("Debugging & ADB setup", "Enable Android Wireless debugging and pair this phone with the PC.", Glyphs.Bug) {
                    AppState.push(Page.DebugSetupPage)
                }
            }
            item {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Primary("New task") { newTask = true }
                    Outline("Check status") {
                        AppState.change { Api.post("/api/chat", "channel" to AppState.channel, "message" to "/check") }
                        AppState.go(Section.Agents)
                    }
                }
            }
            item { ModesPanel(data.modes) }
            item { SectionTitle("Agents", "See all") { AppState.agentTab = 0; AppState.go(Section.Agents) } }
            item {
                if (data.agents.isEmpty()) Panel { Muted("No agents yet.") }
                else Group(data.agents.sortedWith(compareBy<Agent>({ agentSortGroup(it) }, { agentSortNumber(it) },
                    { agentSortProvider(it) }, { agentSortTitle(it) })).take(4), { it.name }) {
                    ListRow(onClick = { AppState.agentTab = 0; AppState.go(Section.Agents) }) { AgentRow(it) }
                }
            }
            item { SectionTitle("Projects", "See all") { AppState.go(Section.Projects) } }
            if (data.projects.isNotEmpty()) item { Group(data.projects.take(3), { it.name }) { ProjectRow(it) } }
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
    ModeSwitch("Auto-press Continue", "Presses Continue when a reply is cut off", modes.autoContinue, "continue")
    HomeInlineDestination("Configure Continue campaigns", "Choose the chats that should continue automatically.") { AppState.push(Page.ContinueCampaignPage) }
    ModeSwitch("Close popups", "Matches the screen, no AI. Never clicks permission or payment buttons", modes.popups, "popups")
    ModeSwitch("Nudge stopped chats", "Sends “${modes.nudgeText}” after ${modes.nudgeMinutes} idle min", modes.nudge, "nudge")
    Muted("claude.ai’s terms restrict automation, so these can get an account restricted. They stay off until you turn them on.")
}

@Composable
private fun ModeSwitch(title: String, about: String, on: Boolean, key: String) {
    HorizontalDivider()
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        Column(Modifier.weight(1f)) {
            PanelTitle(title)
            Muted(about)
        }
        Switch(on, { value -> AppState.change { Api.post("/api/modes", key to value) } })
    }
}

@Composable
fun WakeProgress(wake: WakeRun) = Panel {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(if (wake.running) "Waking: ${wake.results.size} of ${wake.total} done" else "Last wake run",
            Modifier.weight(1f), style = MaterialTheme.typography.titleMedium)
        if (wake.running) Outline("Stop") {
            AppState.change("Stopping after this agent") { Api.post("/api/wake/stop") }
        }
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
        Dot(when (state) { "Working" -> Blue; "Approval needed" -> ApprovalViolet; "Limit reached" -> Red; "Near limit" -> Amber; else -> Green })
        Column(Modifier.weight(1f)) {
            RowTitle(agent.name, 1)
            Text(listOf(state, agentDetail(agent)).filter { it.isNotBlank() }.joinToString(" · "),
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 2, overflow = TextOverflow.Ellipsis)
        }
    }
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
                modifier = Modifier.fillMaxWidth(), colors = fieldColors())
        }
        if (wake != null && (wake.running || wake.results.isNotEmpty())) item { WakeProgress(wake) }
        val list = targets
        if (list == null) {
            item { if (failed == null) Loading() else Text(failed.orEmpty(), color = MaterialTheme.colorScheme.error) }
        } else {
            item {
                if (list.isEmpty()) Panel { Muted("No agent has a Chrome profile set yet.") }
                else Group(list, { it.name }) { t ->
                    Row(Modifier.fillMaxWidth()
                        .background(if (t.name in picked) MaterialTheme.colorScheme.primaryContainer else Color.Transparent)
                        .toggleable(t.name in picked) { on -> if (on) picked.add(t.name) else picked.remove(t.name) }
                        .padding(horizontal = 14.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(t.name in picked, null)
                        Column(Modifier.padding(start = 12.dp)) {
                            RowTitle(t.name, 1)
                            Muted(listOf(t.profile, t.note).filter { it.isNotBlank() }.joinToString(" · "))
                        }
                    }
                }
            }
            if (skipped.isNotEmpty()) item { Muted("Cannot be woken: " + skipped.joinToString(", ")) }
            item {
                Primary(
                    if (picked.size == 1) "Send to 1 agent" else "Send to ${picked.size} agents",
                    Modifier.fillMaxWidth(),
                    enabled = picked.isNotEmpty() && message.isNotBlank() && wake?.running != true,
                ) {
                    AppState.change("Waking started") {
                        Api.post("/api/wake", "agents" to picked.toList(), "message" to message.trim())
                    }
                }
            }
        }
    }
}
