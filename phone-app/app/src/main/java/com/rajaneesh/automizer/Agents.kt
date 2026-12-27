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
    PageList {
        item { Spacer(Modifier.height(2.dp)) }
        if (data == null) item { Loading() }
        else if (data.agents.isEmpty()) item { Muted("No agents have registered yet.") }
        else items(data.agents.sortedBy(::statusRank)) { AgentCard(it) }
    }
}

@Composable
private fun AgentCard(agent: Agent) = Panel {
    var menu by remember { mutableStateOf(false) }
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
            TextButton(onClick = { menu = true }) { Text("Status") }
            DropdownMenu(menu, onDismissRequest = { menu = false }) {
                listOf("available", "offline", "unknown").forEach { status ->
                    DropdownMenuItem(text = { Text("Mark ${statusWord(status)}") }, onClick = {
                        menu = false
                        AppState.change { Api.post("/api/agent", "username" to agent.name, "status" to status) }
                    })
                }
            }
        }
    }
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
