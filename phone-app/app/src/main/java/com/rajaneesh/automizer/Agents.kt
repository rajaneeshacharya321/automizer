@file:OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)

package com.rajaneesh.automizer

import android.net.Uri
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.Base64
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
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
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.io.ByteArrayOutputStream

@Composable
fun AgentsScreen() {
    Column(Modifier.fillMaxSize()) {
        Box(Modifier.padding(horizontal = 16.dp)) {
            Header("Agents") {
                Outline("Wake all") { AppState.push(Page.WakePage(WAKE_MESSAGE)) }
            }
        }
        PrimaryTabRow(selectedTabIndex = AppState.agentTab, containerColor = MaterialTheme.colorScheme.surface) {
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
    var providerFilter by remember { mutableStateOf("all") }
    PageList {
        item {
            Primary("Add agent", Modifier.fillMaxWidth().padding(top = 8.dp)) { adding = true }
        }
        if (data == null) item { Loading() }
        else {
            val all = data.agents.sortedWith(compareBy<Agent>({ agentSortGroup(it) }, { agentSortNumber(it) },
                { agentSortProvider(it) }, { agentSortTitle(it) }))
            val chatgpt = all.count { agentProvider(it) == "chatgpt" }
            val claude = all.count { agentProvider(it) == "claude" }
            val gemini = all.count { agentProvider(it) == "gemini" }
            item {
                FlowRow(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Chip(providerFilter == "all", "All ${all.size}") { providerFilter = "all" }
                    Chip(providerFilter == "chatgpt", "ChatGPT $chatgpt") { providerFilter = "chatgpt" }
                    Chip(providerFilter == "claude", "Claude $claude") { providerFilter = "claude" }
                    Chip(providerFilter == "gemini", "Gemini $gemini") { providerFilter = "gemini" }
                }
            }
            val visible = all.filter { providerFilter == "all" || agentProvider(it) == providerFilter }
            if (visible.isEmpty()) item { Muted("No agents in this provider.") }
            else item { Group(visible, { it.name }) { AgentCard(it) } }
        }
    }
    if (adding) AddAgent { adding = false }
}

@Composable
private fun AddAgent(close: () -> Unit) {
    var name by remember { mutableStateOf("") }
    var provider by remember { mutableStateOf("claude") }
    var model by remember { mutableStateOf("") }
    var plan by remember { mutableStateOf("unknown") }
    AlertDialog(onDismissRequest = close, title = { Text("Add agent") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(name, { name = it.trim().take(32) }, label = { Text("Name, like Rajaneesh2-Claude") },
                    singleLine = true, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(model, { model = it.take(80) }, label = { Text("Model (optional)") },
                    singleLine = true, modifier = Modifier.fillMaxWidth())
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("claude" to "Claude", "chatgpt" to "ChatGPT", "gemini" to "Gemini").forEach { (key, word) ->
                        Chip(provider == key, word) { provider = key }
                    }
                }
                Text("Plan", style = MaterialTheme.typography.labelMedium)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf("Free", "Plus", "Pro", "Business", "unknown").forEach { value ->
                        Chip(plan == value, value) { plan = value }
                    }
                }
            }
        },
        confirmButton = {
            Primary("Add", enabled = name.length >= 3) {
                AppState.change("Agent added") {
                    Api.post("/api/agent/add", "username" to name, "provider" to provider, "model" to model, "plan" to plan)
                }
                close()
            }
        },
        dismissButton = { Outline("Cancel", onClick = close) })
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
                profiles?.forEach { (dir, label) ->
                    ListRow(onClick = { bind(dir) }) { Text(label.ifBlank { dir }) }
                    HorizontalDivider()
                }
            }
        },
        confirmButton = { Outline("No profile") { bind("") } },
        dismissButton = { Outline("Cancel", onClick = close) })
}

@Composable
private fun AgentCard(agent: Agent) = ListRow {
    var menu by remember { mutableStateOf(false) }
    var picking by remember { mutableStateOf(false) }
    var deleting by remember { mutableStateOf(false) }
    AgentRow(agent)
    val modelPlan = listOf(agent.model, agent.plan).filter { it.isNotBlank() && !it.equals("unknown", true) }
    val facts = (modelPlan + listOf(agent.provider, agent.profile)).filter { it.isNotBlank() }.joinToString(" · ")
    if (facts.isNotEmpty()) Muted(facts)
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Outline("Wake") { AppState.push(Page.WakePage(WAKE_MESSAGE, only = setOf(agent.name))) }
        Outline("Message") {
            AppState.change("Opened DM with ${agent.name}") {
                val room = Api.post("/api/agent/dm", "username" to agent.name)
                AppState.channel = room.text("channel")
                AppState.agentTab = 2
            }
        }
        Box {
            Outline("Manage") { menu = true }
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
            Danger("Delete") {
                deleting = false
                AppState.change("Account deleted") { Api.post("/api/agent/delete", "username" to agent.name) }
            }
        },
        dismissButton = { Outline("Cancel") { deleting = false } })
}

@Composable
private fun TaskQueue() {
    var adding by remember { mutableStateOf(false) }
    var showDone by remember { mutableStateOf(false) }
    var mineOnly by remember { mutableStateOf(false) }
    var open by remember { mutableStateOf<String?>(null) }
    var editing by remember { mutableStateOf<QueueTask?>(null) }
    var deleting by remember { mutableStateOf(false) }
    val selected = remember { mutableStateListOf<String>() }
    val folded = remember { mutableStateListOf<String>() }
    val tasks = AppState.overview?.tasks
    val todo = tasks.orEmpty().filter { it.status != "done" }
    val done = tasks.orEmpty().filter { it.status == "done" }
    val shown = (if (showDone) done else todo).filter { !mineOnly || it.createdBy == "You" }
    val byId = shown.associateBy { it.id }
    val picked = selected.mapNotNull { byId[it] }
    fun toggle(id: String) {
        if (id in selected) selected.remove(id) else selected.add(id)
    }
    fun change(said: String, op: String, ids: List<String>, vararg fields: Pair<String, Any>) {
        AppState.change(said) { Api.post("/api/task", "op" to op, "ids" to ids, *fields) }
        selected.clear()
    }
    BackHandler(enabled = selected.isNotEmpty()) { selected.clear() }

    val levels = if (showDone) listOf("done" to "Recently finished")
        else listOf("high" to "High priority", "normal" to "Normal", "low" to "Low")
    val groups = levels.map { (level, title) ->
        val rows = shown.filter { showDone || it.priority == level }.map { it.id }
        DragGroup(level, rows, if (level in folded) emptyList() else rows, !showDone) {
            GroupHeading(title, rows.size, level !in folded) {
                if (level in folded) folded.remove(level) else folded.add(level)
            }
        }
    }

    Column(Modifier.fillMaxSize()) {
        if (picked.isNotEmpty()) SelectionBar(picked.size, { selected.clear() }) {
            val ids = picked.map { it.id }
            if (picked.size == 1) Outline("Edit") { editing = picked.first() }
            if (showDone) Outline("Reopen") { change("Reopened", "edit", ids, "status" to "open") }
            else {
                MenuButton("Priority", listOf("high" to "High", "normal" to "Normal", "low" to "Low")) {
                    change("Priority saved", "edit", ids, "priority" to it)
                }
                MenuButton("Status", listOf("open" to "Open", "blocked" to "Stuck", "done" to "Finished")) {
                    change("Status saved", "edit", ids, "status" to it)
                }
            }
            Danger("Delete") { deleting = true }
        }
        DragList(
            groups, label = { byId[it]?.title.orEmpty() }, canDrag = !showDone, onHold = ::toggle,
            onDrop = { drop -> change("Moved", "place", listOf(drop.key), "priority" to drop.group, "before" to drop.before) },
            top = {
                Primary("New task", Modifier.fillMaxWidth().padding(top = 8.dp)) { adding = true }
                if (tasks == null) Loading()
                else {
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Chip(!showDone, "To do ${todo.size}") { showDone = false; selected.clear() }
                        Chip(showDone, "Finished ${done.size}") { showDone = true; selected.clear() }
                        Chip(mineOnly, "Added by me") { mineOnly = !mineOnly; selected.clear() }
                    }
                    Muted(if (showDone) "Hold a task to select it."
                        else "Hold a task to select it. Hold and move to drag it up, down or into another priority.")
                    if (shown.isEmpty()) Muted("No tasks here.")
                }
            },
        ) { id ->
            val t = byId[id] ?: return@DragList
            QueueCard(t, open == id, id in selected,
                toggle = { if (selected.isNotEmpty()) toggle(id) else open = if (open == id) null else id },
                edit = { editing = t }, delete = { selected.clear(); selected.add(id); deleting = true })
        }
    }
    if (adding) NewQueueTask { adding = false }
    editing?.let { t ->
        EditDialog("Title", t.title, "Details", t.details, { editing = null }) { title, details ->
            change("Saved", "edit", listOf(t.id), "title" to title, "details" to details)
        }
    }
    if (deleting && picked.isNotEmpty()) ConfirmDelete(
        (if (picked.size == 1) "“${picked.first().title}” is removed from the queue." else "${picked.size} tasks are removed from the queue.") +
            " A copy is kept on the PC.", { deleting = false }) { change("Deleted", "delete", picked.map { it.id }) }
}

@Composable
private fun QueueCard(
    t: QueueTask, expanded: Boolean, selected: Boolean, toggle: () -> Unit, edit: () -> Unit, delete: () -> Unit,
) = ListRow(onClick = toggle, selected = selected) {
    fun rank(field: String, value: String) = AppState.change("Ranking saved") {
        Api.post("/api/task", "id" to t.id, field to value)
    }
    val note = listOf(t.id, statusWord(t.status), t.assignee, if (t.pinned) "ranked by you" else "",
        if (t.createdBy.isBlank()) "" else "added by ${t.createdBy}")
        .filter { it.isNotBlank() }.joinToString(" \u00b7 ")
    ExpandTitle(t.title, expanded, note, if (t.status == "blocked") Amber else Color.Unspecified)
    if (!expanded) return@ListRow
    if (t.details.isNotBlank()) Text(t.details, style = MaterialTheme.typography.bodySmall)
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Outline("Edit", onClick = edit)
        Danger("Delete", delete)
    }
    if (t.status == "done") return@ListRow
    HorizontalDivider()
    Muted("Priority")
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        listOf("high" to "High", "normal" to "Normal", "low" to "Low").forEach { (level, word) ->
            Chip(t.priority == level, word) { rank("priority", level) }
        }
    }
}

/** Automizer's own chat. "/wake ..." opens the wake page instead of sending. */
@Composable
private fun Chat() {
    var messages by remember(AppState.channel) { mutableStateOf(emptyList<ChatMessage>()) }
    var channels by remember { mutableStateOf(listOf("general" to "general")) }
    var failed by remember { mutableStateOf<String?>(null) }
    var sent by remember { mutableStateOf(0) }
    var creatingChannel by remember { mutableStateOf(false) }
    var pendingAttachment by remember { mutableStateOf("") }
    var uploading by remember { mutableStateOf(false) }
    val context = LocalContext.current
    val imagePicker = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        if (uri != null) AppState.scope.launch {
            uploading = true
            try {
                val source = context.contentResolver.openInputStream(uri)?.use { BitmapFactory.decodeStream(it) }
                    ?: throw IllegalArgumentException("That image could not be opened.")
                val scale = minOf(1f, 1800f / maxOf(source.width, source.height))
                val bitmap = if (scale < 1f) Bitmap.createScaledBitmap(source,
                    (source.width * scale).toInt(), (source.height * scale).toInt(), true) else source
                val output = ByteArrayOutputStream()
                bitmap.compress(Bitmap.CompressFormat.JPEG, 82, output)
                if (output.size() > 8 * 1024 * 1024) {
                    output.reset()
                    bitmap.compress(Bitmap.CompressFormat.JPEG, 62, output)
                }
                if (output.size() > 8 * 1024 * 1024) throw IllegalArgumentException("Image is still larger than 8 MB.")
                val encoded = Base64.encodeToString(output.toByteArray(), Base64.NO_WRAP)
                pendingAttachment = Api.post("/api/chat/upload", "filename" to "shared-image.jpg", "data" to encoded)
                    .text("filename")
                AppState.notice = "Image attached. Send it with your message."
            } catch (e: Exception) {
                AppState.notice = e.message ?: "Image upload failed."
            } finally {
                uploading = false
            }
        }
    }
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
        Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            Row(Modifier.weight(1f).horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                channels.forEach { (id, name) ->
                    Chip(id == AppState.channel, name) { AppState.channel = id }
                }
            }
            Spacer(Modifier.width(8.dp))
            Outline("+ New channel") { creatingChannel = true }
        }
        failed?.let { Text(it, Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.error) }
        LazyColumn(Modifier.weight(1f).fillMaxWidth(), state = list, contentPadding = PaddingValues(12.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(messages) { m ->
                Box(Modifier.fillMaxWidth(), contentAlignment = if (m.mine) Alignment.CenterEnd else Alignment.CenterStart) {
                    Surface(shape = RoundedCornerShape(10.dp),
                        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant), color =
                        if (m.mine) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surface) {
                        Column(Modifier.widthIn(max = 310.dp).padding(10.dp)) {
                            if (!m.mine) Text(m.from, style = MaterialTheme.typography.labelMedium,
                                color = MaterialTheme.colorScheme.primary)
                            Text(m.body, style = MaterialTheme.typography.bodyMedium)
                            if (m.attachment.isNotBlank()) {
                                val bitmap by produceState<Bitmap?>(null, m.attachment) {
                                    value = runCatching { Api.attachment(m.attachment) }.getOrNull()
                                }
                                bitmap?.let { Image(it.asImageBitmap(), "Shared image", Modifier.fillMaxWidth().heightIn(max = 240.dp)) }
                            }
                        }
                    }
                }
            }
        }
        if (pendingAttachment.isNotBlank())
            Text("Image ready to send: $pendingAttachment", Modifier.padding(horizontal = 12.dp),
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.primary)
        Row(Modifier.padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(AppState.draft, { AppState.draft = it }, modifier = Modifier.weight(1f), maxLines = 4,
                placeholder = { Text("Message, @everyone or /wake") }, colors = fieldColors())
            Spacer(Modifier.width(8.dp))
            Outline(if (uploading) "Uploading…" else "Image", enabled = !uploading) {
                imagePicker.launch("image/*")
            }
            FilledIconButton(shape = RoundedCornerShape(8.dp), onClick = {
                val text = AppState.draft.trim()
                if (text.startsWith("/wake") && pendingAttachment.isBlank()) {
                    AppState.draft = ""
                    AppState.push(Page.WakePage(text.removePrefix("/wake").trim().ifEmpty { WAKE_MESSAGE }))
                } else if (text.isNotEmpty() || pendingAttachment.isNotBlank()) AppState.change {
                    Api.post("/api/chat", "channel" to AppState.channel, "message" to text, "attachment" to pendingAttachment)
                    AppState.draft = ""
                    pendingAttachment = ""
                    sent++
                }
            }, enabled = !uploading && (AppState.draft.isNotBlank() || pendingAttachment.isNotBlank())) { Icon(Glyphs.Send, "Send") }
        }
    }
    if (creatingChannel) TextDialog("New channel", "Channel name", "Create", { creatingChannel = false }) { name ->
        AppState.change("Channel created") {
            Api.post("/api/chat/channel", "name" to name)
            sent++
        }
        creatingChannel = false
    }
}
