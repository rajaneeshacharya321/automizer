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

/** The PC window's words for each group. */
fun groupWord(group: String) = when (group) {
    "Blocked" -> "Stuck"
    "In progress" -> "Being worked on"
    "In review" -> "Being checked"
    "Not started" -> "Not started yet"
    "At launch" -> "Saved for launch"
    "Done" -> "Finished"
    else -> group
}

/** One coloured dot and count per group that has tasks. */
@Composable
fun CountLegend(counts: Map<String, Int>) {
    FlowRow(horizontalArrangement = Arrangement.spacedBy(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        groupColors.keys.forEach { group ->
            val n = counts[group] ?: 0
            if (n > 0) Row(verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Dot(groupColors.getValue(group), 8.dp)
                Muted("$n ${groupWord(group).lowercase()}")
            }
        }
    }
}

@Composable
fun ProjectsScreen() {
    val data = AppState.overview
    PageList {
        item { Header("Projects") }
        if (data == null) item { Loading() }
        else if (data.projects.isEmpty()) item { Muted("No projects found on the PC.") }
        else items(data.projects.sortedByDescending { it.tasks - (it.counts["Done"] ?: 0) }) { ProjectCard(it) }
    }
}

@Composable
fun ProjectScreen(name: String) {
    var tasks by remember(name) { mutableStateOf<List<ProjectTask>?>(null) }
    var failed by remember(name) { mutableStateOf<String?>(null) }
    var version by remember(name) { mutableStateOf(0) }
    var open by remember(name) { mutableStateOf<String?>(null) }
    var shown by remember(name) { mutableStateOf(groupColors.keys - "Done") }
    var adding by remember(name) { mutableStateOf(false) }
    var search by remember(name) { mutableStateOf("") }

    LiveEffect(name to version) {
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
                val counts = all.groupingBy { it.group }.eachCount()
                Panel {
                    val done = counts["Done"] ?: 0
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                        Text("${if (all.isEmpty()) 0 else done * 100 / all.size}%", style = MaterialTheme.typography.displaySmall,
                            fontWeight = FontWeight.Bold, color = Green)
                        Muted("$done of ${all.size} tasks finished")
                    }
                    StackBar(counts)
                    CountLegend(counts)
                }
            }
            item {
                OutlinedTextField(search, { search = it }, label = { Text("Search tasks") }, singleLine = true,
                    modifier = Modifier.fillMaxWidth())
            }
            groupColors.keys.forEach { group ->
                val rows = all.filter { it.group == group && (search.isBlank() || "${it.id} ${it.title}".contains(search.trim(), ignoreCase = true)) }
                if (rows.isNotEmpty()) {
                    item {
                        TextButton(onClick = { shown = if (group in shown) shown - group else shown + group },
                            modifier = Modifier.fillMaxWidth()) {
                            Dot(groupColors.getValue(group))
                            Spacer(Modifier.width(10.dp))
                            Text("${groupWord(group)} (${rows.size})", Modifier.weight(1f),
                                style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold,
                                color = MaterialTheme.colorScheme.onBackground)
                            Text(if (group in shown) "Hide" else "Show")
                        }
                    }
                    if (group in shown || search.isNotBlank()) items(rows) { task ->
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
) = StripeCard(groupColors[t.group] ?: Grey, onClick = toggle) {
    Text(t.title, fontWeight = FontWeight.Medium,
        maxLines = if (expanded) Int.MAX_VALUE else 2, overflow = TextOverflow.Ellipsis)
    val stepsDone = t.steps.count { it.done }
    val facts = listOf(t.id, if (t.steps.isEmpty()) "" else "$stepsDone of ${t.steps.size} steps")
        .filter { it.isNotEmpty() }.joinToString(" · ")
    if (facts.isNotEmpty()) Muted(facts)
    if (t.steps.isNotEmpty()) LinearProgressIndicator(progress = { stepsDone.toFloat() / t.steps.size },
        modifier = Modifier.fillMaxWidth(), color = Green, trackColor = MaterialTheme.colorScheme.outlineVariant)
    if (!expanded) return@StripeCard
    HorizontalDivider()
    if (t.about.isNotEmpty()) Text(t.about, style = MaterialTheme.typography.bodyMedium)
    if (t.why.isNotEmpty() && t.why != "-") Muted("Finished when: ${t.why}")
    Muted("From ${t.file}")
    t.steps.forEachIndexed { index, step ->
        Row(verticalAlignment = Alignment.CenterVertically) {
            Checkbox(step.done, { done ->
                edit("/api/project/step", arrayOf("file" to t.file, "index" to index, "label" to step.label, "done" to done))
            })
            Text(step.label, style = MaterialTheme.typography.bodyMedium)
        }
    }
    Muted("Move to")
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        STATUSES.forEach { status ->
            FilterChip(t.group == status, {
                edit("/api/project/status", arrayOf("file" to t.file, "id" to t.id, "group" to status))
            }, label = { Text(groupWord(status)) })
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
