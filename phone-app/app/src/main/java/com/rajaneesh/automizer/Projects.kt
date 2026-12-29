@file:OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)

package com.rajaneesh.automizer

import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import org.json.JSONObject

private val STATUSES = listOf("Not started", "In progress", "In review", "Blocked", "At launch", "Done")
private val WAITS = listOf("you" to "Waiting on me", "live" to "Needs the live site", "polish" to "Polish for later")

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
        item { ProgressStylePicker() }
        if (data == null) item { Loading() }
        else if (data.projects.isEmpty()) item { Muted("No projects found on the PC.") }
        else items(data.projects.sortedByDescending { it.tasks - (it.counts["Done"] ?: 0) }) { ProjectCard(it) }
    }
}

/** Keys that stay apart even if a plan repeats a task. */
private fun keyed(tasks: List<ProjectTask>): Map<String, ProjectTask> {
    val out = LinkedHashMap<String, ProjectTask>()
    tasks.forEach { t ->
        val base = "${t.file}|${t.id}|${t.title}"
        var key = base
        var n = 1
        while (key in out) key = "$base#${n++}"
        out[key] = t
    }
    return out
}

private fun ref(t: ProjectTask) = JSONObject().put("file", t.file).put("id", t.id)

@Composable
fun ProjectScreen(name: String) {
    var tasks by remember(name) { mutableStateOf<List<ProjectTask>?>(null) }
    var failed by remember(name) { mutableStateOf<String?>(null) }
    var version by remember(name) { mutableStateOf(0) }
    var open by remember(name) { mutableStateOf<String?>(null) }
    var shown by remember(name) { mutableStateOf(groupColors.keys - "Done") }
    var adding by remember(name) { mutableStateOf(false) }
    var editing by remember(name) { mutableStateOf<ProjectTask?>(null) }
    var deleting by remember(name) { mutableStateOf(false) }
    var search by remember(name) { mutableStateOf("") }
    val selected = remember(name) { mutableStateListOf<String>() }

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
    val byKey = keyed(all.orEmpty())
    val picked = selected.mapNotNull { byKey[it] }
    fun toggle(key: String) {
        if (key in selected) selected.remove(key) else selected.add(key)
    }
    fun change(op: String, items: List<ProjectTask>, vararg fields: Pair<String, Any>) {
        edit("/api/project/edit", "op" to op, "items" to items.map(::ref), *fields)
        selected.clear()
    }
    BackHandler(enabled = selected.isNotEmpty()) { selected.clear() }

    val query = search.trim()
    val groups = groupColors.keys.map { group ->
        val rows = byKey.filterValues {
            it.group == group && (query.isEmpty() || "${it.id} ${it.title}".contains(query, ignoreCase = true))
        }.keys.toList()
        DragGroup(group, rows, if (group in shown || query.isNotEmpty()) rows else emptyList(), group in STATUSES) {
            TextButton(onClick = { shown = if (group in shown) shown - group else shown + group },
                modifier = Modifier.fillMaxWidth()) {
                Dot(groupColors.getValue(group))
                Spacer(Modifier.width(10.dp))
                Text("${groupWord(group)} (${rows.size})", Modifier.weight(1f), style = MaterialTheme.typography.titleMedium,
                    fontWeight = FontWeight.SemiBold, color = MaterialTheme.colorScheme.onBackground)
                Text(if (group in shown) "Hide" else "Show")
            }
        }
    }

    Column(Modifier.fillMaxSize()) {
        Box(Modifier.padding(horizontal = 16.dp)) {
            Header(name, back = true) {
                IconButton(onClick = { version++ }) { Icon(Glyphs.Refresh, "Refresh") }
                IconButton(onClick = { adding = true }) { Icon(Glyphs.Add, "New task") }
            }
        }
        if (picked.isNotEmpty()) SelectionBar(picked.size, { selected.clear() }) {
            if (picked.size == 1) TextButton(onClick = { editing = picked.first() }) { Text("Edit") }
            MenuButton("Status", STATUSES.map { it to groupWord(it) }) { change("status", picked, "group" to it) }
            TextButton(onClick = { deleting = true }) { Text("Delete", color = MaterialTheme.colorScheme.error) }
        }
        DragList(
            groups, label = { byKey[it]?.title.orEmpty() }, canDrag = query.isEmpty(), onHold = ::toggle,
            onDrop = { drop ->
                val task = byKey[drop.key] ?: return@DragList
                val moved = drop.group != task.group
                // Order only exists in a backlog table, so the neighbour must be in the same file.
                fun neighbour(key: String) = byKey[key]?.takeIf { it.file == task.file }?.id.orEmpty()
                change("move", listOf(task), "group" to if (moved) drop.group else "",
                    "before" to neighbour(drop.before), "after" to neighbour(drop.after))
            },
            top = {
                failed?.let { item { Text(it, color = MaterialTheme.colorScheme.error) } }
                if (all == null) {
                    if (failed == null) item { Loading() }
                } else {
                    item {
                        val counts = all.groupingBy { it.group }.eachCount()
                        Panel {
                            val done = counts["Done"] ?: 0
                            Row(verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                                if (AppState.barProgress) Text("${if (all.isEmpty()) 0 else done * 100 / all.size}%",
                                    style = MaterialTheme.typography.displaySmall, fontWeight = FontWeight.Bold, color = Green)
                                else ProgressRing(counts, 84)
                                Muted("$done of ${all.size} tasks finished")
                            }
                            if (AppState.barProgress) StackBar(counts)
                            CountLegend(counts)
                        }
                    }
                    item { ProgressStylePicker() }
                    item {
                        OutlinedTextField(search, { search = it }, label = { Text("Search tasks") }, singleLine = true,
                            modifier = Modifier.fillMaxWidth())
                    }
                    item { Muted("Hold a task to select it. Hold and move to drag it up, down or into another status.") }
                }
            },
        ) { key ->
            val task = byKey[key] ?: return@DragList
            TaskCard(name, task, open == key, key in selected,
                toggle = { if (selected.isNotEmpty()) toggle(key) else open = if (open == key) null else key },
                edit = ::edit, rename = { editing = task }, delete = { selected.clear(); selected.add(key); deleting = true })
        }
    }
    if (adding) TextDialog("New task in $name", "What needs doing", "Add", { adding = false }) { title ->
        edit("/api/project/task", "title" to title)
        adding = false
    }
    editing?.let { t ->
        // Tasks with a short name keep the full text in `about`.
        val short = t.about.isNotEmpty()
        EditDialog(if (short) "Short name" else "Task", t.title, if (short) "Task" else null, t.about, { editing = null }) { a, b ->
            change("title", listOf(t), "title" to if (short) b else a, "heading" to if (short) a else "")
        }
    }
    if (deleting && picked.isNotEmpty()) {
        val files = picked.any { it.file != "BACKLOG.md" }
        ConfirmDelete(
            (if (picked.size == 1) "“${picked.first().title}” is removed from the project." else "${picked.size} tasks are removed from the project.") +
                (if (files) " A task that is its own plan file takes the whole file with it." else "") +
                " A copy is kept on the PC in .automizer\\trash.",
            { deleting = false }) { change("delete", picked) }
    }
}

@Composable
private fun TaskCard(
    project: String, t: ProjectTask, expanded: Boolean, selected: Boolean, toggle: () -> Unit,
    edit: (String, Array<out Pair<String, Any>>) -> Unit, rename: () -> Unit, delete: () -> Unit,
) = StripeCard(groupColors[t.group] ?: Grey, onClick = toggle, selected = selected) {
    ExpandTitle(t.title, expanded)
    val stepsDone = t.steps.count { it.done }
    val reason = if (t.group == "At launch") WAITS.firstOrNull { it.first == t.wait }?.second.orEmpty() else ""
    val facts = listOf(t.id, if (t.steps.isEmpty()) "" else "$stepsDone of ${t.steps.size} steps", reason)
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
    fun status(group: String, wait: String = "") =
        edit("/api/project/status", arrayOf("file" to t.file, "id" to t.id, "group" to group, "wait" to wait))
    Muted("This task is: ${groupWord(t.group).lowercase()}. Tap another to change it.")
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        STATUSES.forEach { group ->
            FilterChip(t.group == group, { status(group) }, label = { Text(groupWord(group)) })
        }
    }
    if (t.group == "At launch") {
        Muted("Saved for launch because:")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            WAITS.forEach { (wait, word) -> FilterChip(t.wait == wait, { status("At launch", wait) }, label = { Text(word) }) }
        }
    }
    val label = if (t.id.isEmpty()) t.title else "${t.id} ${t.title}"
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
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
        TextButton(onClick = rename) { Text("Edit") }
        TextButton(onClick = delete) { Text("Delete", color = MaterialTheme.colorScheme.error) }
    }
}
