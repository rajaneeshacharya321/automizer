@file:OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)

package com.rajaneesh.automizer

import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

private val STATUSES = listOf("Not started", "In progress", "In review", "Blocked", "Done")

@Composable
fun ProjectsScreen() {
    val data = AppState.overview
    PageList {
        item { Header("Projects") }
        if (data == null) item { Loading() }
        else if (data.projects.isEmpty()) item { Muted("No projects found on the PC.") }
        else items(data.projects) { ProjectCard(it) }
    }
}

@Composable
fun ProjectScreen(name: String) {
    var tasks by remember(name) { mutableStateOf<List<ProjectTask>?>(null) }
    var failed by remember(name) { mutableStateOf<String?>(null) }
    var version by remember(name) { mutableStateOf(0) }
    var open by remember(name) { mutableStateOf<String?>(null) }
    var showDone by remember(name) { mutableStateOf(false) }
    var adding by remember(name) { mutableStateOf(false) }

    LaunchedEffect(name, version) {
        try {
            tasks = Api.get("/api/project?name=" + Uri.encode(name)).optJSONArray("tasks").objects().map(::parseProjectTask)
            failed = null
        } catch (e: ApiError) {
            failed = e.message
        }
    }

    // Reload whether it worked or not: a refused edit usually means the file changed on the PC.
    fun edit(path: String, vararg fields: Pair<String, Any>) = AppState.change {
        try {
            Api.post(path, "project" to name, *fields)
        } finally {
            version++
        }
    }

    val all = tasks
    PageList {
        item {
            Header(name, back = true) {
                IconButton(onClick = { version++ }) { Icon(Glyphs.Refresh, "Refresh") }
                IconButton(onClick = { adding = true }) { Icon(Glyphs.Add, "New task") }
            }
        }
        failed?.let { item { Text(it, color = MaterialTheme.colorScheme.error) } }
        if (all == null) {
            if (failed == null) item { Loading() }
        } else {
            item {
                FilterChip(showDone, { showDone = !showDone },
                    label = { Text("Show done (${all.count { it.group == "Done" }})") })
            }
            groupColors.keys.forEach { group ->
                val rows = if (group == "Done" && !showDone) emptyList() else all.filter { it.group == group }
                if (rows.isNotEmpty()) {
                    item {
                        Row(verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Dot(groupColors.getValue(group))
                            Text("$group · ${rows.size}", fontWeight = FontWeight.SemiBold)
                        }
                    }
                    items(rows) { task ->
                        val key = task.file + task.id + task.title
                        TaskCard(name, task, open == key, toggle = { open = if (open == key) null else key }, edit = ::edit)
                    }
                }
            }
        }
    }
    if (adding) TextDialog("New task in $name", "What needs doing", "Add", { adding = false }) { title ->
        edit("/api/project/task", "title" to title)
        adding = false
    }
}

@Composable
private fun TaskCard(
    project: String, t: ProjectTask, expanded: Boolean, toggle: () -> Unit,
    edit: (String, Array<out Pair<String, Any>>) -> Unit,
) = Panel(onClick = toggle) {
    Text(if (t.id.isEmpty()) t.title else "${t.id}  ${t.title}", fontWeight = FontWeight.Medium,
        maxLines = if (expanded) Int.MAX_VALUE else 2, overflow = TextOverflow.Ellipsis)
    if (t.steps.isNotEmpty()) Muted("${t.steps.count { it.done }} of ${t.steps.size} steps done")
    if (!expanded) return@Panel
    if (t.about.isNotEmpty()) Text(t.about, style = MaterialTheme.typography.bodyMedium)
    if (t.why.isNotEmpty() && t.why != "-") Muted("Done when: ${t.why}")
    Muted("From ${t.file}")
    t.steps.forEachIndexed { index, step ->
        Row(verticalAlignment = Alignment.CenterVertically) {
            Checkbox(step.done, { done ->
                edit("/api/project/step", arrayOf("file" to t.file, "index" to index, "label" to step.label, "done" to done))
            })
            Text(step.label, style = MaterialTheme.typography.bodyMedium)
        }
    }
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        STATUSES.forEach { status ->
            FilterChip(t.group == status, {
                edit("/api/project/status", arrayOf("file" to t.file, "id" to t.id, "group" to status))
            }, label = { Text(status) })
        }
    }
    val label = if (t.id.isEmpty()) t.title else "${t.id} ${t.title}"
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Button(onClick = {
            AppState.push(Page.WakePage(
                "{agent}, in the project “$project” please take this task: $label (file ${t.file}). " +
                    "Log in to Automizer as {agent} and update the project files as you go.",
                pickNone = true,
            ))
        }) { Text("Give to agent") }
        OutlinedButton(onClick = {
            AppState.change("Added to the queue") {
                Api.post("/api/task", "title" to "$project: $label".take(160), "details" to "File: ${t.file}")
            }
        }) { Text("Add to queue") }
    }
}
