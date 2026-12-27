@file:OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)

package com.rajaneesh.automizer

import android.net.Uri
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.delay

@Composable
fun AgentsScreen() {
    Column(Modifier.fillMaxSize()) {
        Box(Modifier.padding(horizontal = 16.dp)) {
            Header("Agents") {
                TextButton(onClick = { AppState.push(Page.WakePage(WAKE_MESSAGE)) }) { Text("Wake") }
            }
        }
        PrimaryTabRow(selectedTabIndex = AppState.agentTab) {
            listOf("Agents", "Queue", "Chat").forEachIndexed { index, label ->
                Tab(AppState.agentTab == index, { AppState.agentTab = index }, text = { Text(label) })
            }
        }
        when (AppState.agentTab) {
            0 -> AgentList()
            1 -> TaskQueue()
            else -> Chat()
        }
    }
}

@Composable
private fun AgentList() {
    val data = AppState.overview
    var adding by remember { mutableStateOf(false) }
    PageList {
        item {
            Button(onClick = { adding = true }, modifier = Modifier.fillMaxWidth().padding(top = 8.dp)) { Text("Add agent") }
        }
        if (data == null) item { Loading() }
        else if (data.agents.isEmpty()) item { Muted("No agents have registered yet.") }
        else items(data.agents.sortedBy(::statusRank), key = { it.name }) { AgentCard(it) }
    }
    if (adding) AddAgent { adding = false }
}

@Composable
private fun AddAgent(close: () -> Unit) {
    var name by remember { mutableStateOf("") }
    var provider by remember { mutableStateOf("claude") }
    AlertDialog(onDismissRequest = close, title = { Text("Add agent") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(name, { name = it.trim().take(32) }, label = { Text("Name, like Rajaneesh2-Claude") },
                    singleLine = true, modifier = Modifier.fillMaxWidth())
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("claude" to "Claude", "chatgpt" to "ChatGPT").forEach { (key, word) ->
                        FilterChip(provider == key, { provider = key }, label = { Text(word) })
                    }
                }
            }
        },
        confirmButton = {
            TextButton(enabled = name.length >= 3, onClick = {
                AppState.change("Agent added") { Api.post("/api/agent/add", "username" to name, "provider" to provider) }
                close()
            }) { Text("Add") }
        },
        dismissButton = { TextButton(onClick = close) { Text("Cancel") } })
}

/** Pick the Chrome profile (on the PC) that this agent's chat runs in. */
@Composable
private fun ProfilePicker(agent: Agent, close: () -> Unit) {
    var profiles by remember { mutableStateOf<List<Pair<String, String>>?>(null) }
    var failed by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(agent.name) {
        try {
            profiles = Api.get("/api/profiles").optJSONArray("profiles").objects()
                .map { it.text("dir") to listOf(it.text("name"), it.text("email")).filter(String::isNotBlank).joinToString(" · ") }
        } catch (e: ApiError) {
            failed = e.message
        }
    }
    fun bind(dir: String) {
        AppState.change("Profile saved") { Api.post("/api/agent/bind", "username" to agent.name, "profile_dir" to dir) }
        close()
    }
    AlertDialog(onDismissRequest = close, title = { Text("Chrome profile") },
        text = {
            Column(Modifier.heightIn(max = 420.dp).verticalScroll(rememberScrollState())) {
                failed?.let { Text(it, color = MaterialTheme.colorScheme.error) }
                if (profiles == null && failed == null) Loading()
                profiles?.forEach { (dir, label) -> TextButton(onClick = { bind(dir) }) { Text(label.ifBlank { dir }) } }
            }
        },
        confirmButton = { TextButton(onClick = { bind("") }) { Text("No profile") } },
        dismissButton = { TextButton(onClick = close) { Text("Cancel") } })
}

@Composable
private fun AgentCard(agent: Agent) = Panel {
    var menu by remember { mutableStateOf(false) }
    var picking by remember { mutableStateOf(false) }
    var deleting by remember { mutableStateOf(false) }
    AgentRow(agent)
    val where = listOf(agent.provider, agent.profile).filter { it.isNotBlank() }.joinToString(" · ")
    if (where.isNotEmpty()) Muted(where)
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        FilledTonalButton(onClick = { AppState.push(Page.WakePage(WAKE_MESSAGE, only = setOf(agent.name))) }) { Text("Wake") }
        OutlinedButton(onClick = {
            AppState.channel = "general"
            AppState.draft = "@${agent.name} "
            AppState.agentTab = 2
        }) { Text("Message") }
        Box {
            TextButton(onClick = { menu = true }) { Text("Manage") }
            DropdownMenu(menu, onDismissRequest = { menu = false }) {
                listOf("available", "limited", "offline", "unknown").forEach { status ->
                    DropdownMenuItem(text = { Text("Mark ${statusWord(status)}") }, onClick = {
                        menu = false
                        AppState.change { Api.post("/api/agent", "username" to agent.name, "status" to status) }
                    })
                }
                HorizontalDivider()
                DropdownMenuItem(text = { Text("Change Chrome profile") }, onClick = { menu = false; picking = true })
                DropdownMenuItem(text = { Text("Delete account", color = MaterialTheme.colorScheme.error) },
                    onClick = { menu = false; deleting = true })
            }
        }
    }
    if (picking) ProfilePicker(agent) { picking = false }
    if (deleting) AlertDialog(onDismissRequest = { deleting = false }, title = { Text("Delete ${agent.name}?") },
        text = { Text("This removes the account for good. Its unfinished tasks go back to the queue.") },
        confirmButton = {
            TextButton(onClick = {
                deleting = false
                AppState.change("Account deleted") { Api.post("/api/agent/delete", "username" to agent.name) }
            }) { Text("Delete", color = MaterialTheme.colorScheme.error) }
        },
        dismissButton = { TextButton(onClick = { deleting = false }) { Text("Cancel") } })
}

@Composable
private fun TaskQueue() {
    var adding by remember { mutableStateOf(false) }
    val tasks = AppState.overview?.tasks
    PageList {
        item {
            Button(onClick = { adding = true }, modifier = Modifier.fillMaxWidth().padding(top = 8.dp)) { Text("New task") }
        }
        if (tasks == null) item { Loading() }
        else if (tasks.isEmpty()) item { Muted("No tasks in the queue.") }
        else items(tasks) { t ->
            Panel {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Dot(when (t.status) { "done" -> Green; "in_progress" -> Blue; "blocked" -> Red; else -> Grey })
                    Text(t.title, Modifier.weight(1f), fontWeight = FontWeight.Medium)
                }
                Muted(listOf(t.id, statusWord(t.status), if (t.priority == "high") "high priority" else "", t.assignee)
                    .filter { it.isNotBlank() }.joinToString(" · "))
                if (t.details.isNotBlank()) Text(t.details, style = MaterialTheme.typography.bodySmall, maxLines = 4,
                    overflow = TextOverflow.Ellipsis)
            }
        }
    }
    if (adding) NewQueueTask { adding = false }
}

/** Automizer's own chat. "/wake ..." opens the wake page instead of sending. */
@Composable
private fun Chat() {
    var messages by remember(AppState.channel) { mutableStateOf(emptyList<ChatMessage>()) }
    var channels by remember { mutableStateOf(listOf("general" to "general")) }
    var failed by remember { mutableStateOf<String?>(null) }
    var sent by remember { mutableStateOf(0) }
    val list = rememberLazyListState()
    val owner = LocalLifecycleOwner.current
    LaunchedEffect(AppState.channel, sent) {
        owner.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                try {
                    val j = Api.get("/api/chat?channel=" + Uri.encode(AppState.channel))
                    channels = j.optJSONArray("channels").objects().map { it.text("id") to it.text("name") }
                    messages = j.optJSONArray("messages").objects().map(::parseMessage)
                    failed = null
                } catch (e: ApiError) {
                    failed = e.message
                }
                delay(4000)
            }
        }
    }
    LaunchedEffect(messages.size) { if (messages.isNotEmpty()) list.scrollToItem(messages.lastIndex) }

    Column(Modifier.fillMaxSize()) {
        Row(Modifier.horizontalScroll(rememberScrollState()).padding(horizontal = 12.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            channels.forEach { (id, name) ->
                FilterChip(id == AppState.channel, { AppState.channel = id }, label = { Text(name) })
            }
        }
        failed?.let { Text(it, Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.error) }
        LazyColumn(Modifier.weight(1f).fillMaxWidth(), state = list, contentPadding = PaddingValues(12.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(messages) { m ->
                Box(Modifier.fillMaxWidth(), contentAlignment = if (m.mine) Alignment.CenterEnd else Alignment.CenterStart) {
                    Surface(shape = RoundedCornerShape(14.dp), color =
                        if (m.mine) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surface) {
                        Column(Modifier.widthIn(max = 310.dp).padding(10.dp)) {
                            if (!m.mine) Text(m.from, style = MaterialTheme.typography.labelMedium,
                                color = MaterialTheme.colorScheme.primary)
                            Text(m.body, style = MaterialTheme.typography.bodyMedium)
                        }
                    }
                }
            }
        }
        Row(Modifier.padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(AppState.draft, { AppState.draft = it }, modifier = Modifier.weight(1f), maxLines = 4,
                placeholder = { Text("Message, @everyone or /wake") })
            IconButton(onClick = {
                val text = AppState.draft.trim()
                if (text.startsWith("/wake")) {
                    AppState.draft = ""
                    AppState.push(Page.WakePage(text.removePrefix("/wake").trim().ifEmpty { WAKE_MESSAGE }))
                } else if (text.isNotEmpty()) AppState.change {
                    Api.post("/api/chat", "channel" to AppState.channel, "message" to text)
                    AppState.draft = ""
                    sent++
                }
            }) { Icon(Glyphs.Send, "Send") }
        }
    }
}
