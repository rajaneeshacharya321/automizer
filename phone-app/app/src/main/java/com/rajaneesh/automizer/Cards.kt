@file:OptIn(ExperimentalLayoutApi::class)

package com.rajaneesh.automizer

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

/** A row's title and second line, with the arrow that shows it opens. */
@Composable
fun ExpandTitle(title: String, expanded: Boolean, note: String = "", noteColor: Color = Color.Unspecified) =
    Row(verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            RowTitle(title, if (expanded) Int.MAX_VALUE else 2)
            if (note.isNotEmpty()) Muted(note, noteColor)
        }
        Icon(Glyphs.Chevron, if (expanded) "Close" else "Open", Modifier.rotate(if (expanded) 90f else 0f))
    }

/** The choice between a circle and a bar for project progress; remembered on the phone. */
@Composable
fun ProgressStylePicker() {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Muted("Show progress as")
        listOf(false to "Circle", true to "Bar").forEach { (bar, word) ->
            Chip(AppState.barProgress == bar, word) {
                AppState.barProgress = bar
                Store.barProgress = bar
            }
        }
    }
}

/** A ring split into one coloured arc per status, with the finished share in the middle. */
@Composable
fun ProgressRing(counts: Map<String, Int>, size: Int) {
    val total = counts.values.sum()
    val track = MaterialTheme.colorScheme.outlineVariant
    Box(Modifier.size(size.dp), contentAlignment = Alignment.Center) {
        Canvas(Modifier.fillMaxSize()) {
            val width = 8.dp.toPx()
            val at = Offset(width / 2, width / 2)
            val box = Size(this.size.width - width, this.size.height - width)
            drawArc(track, 0f, 360f, false, at, box, style = Stroke(width))
            var start = -90f
            listOf("Done", "In review", "In progress", "At launch", "Blocked", "Not started", "Progress not recorded").forEach {
                val sweep = if (total > 0) 360f * (counts[it] ?: 0) / total else 0f
                if (sweep > 0f) drawArc(groupColors.getValue(it), start, sweep, false, at, box, style = Stroke(width))
                start += sweep
            }
        }
        Text("${if (total > 0) 100 * (counts["Done"] ?: 0) / total else 0}%", style = MaterialTheme.typography.labelLarge,
            fontWeight = FontWeight.Bold)
    }
}

@Composable
fun ProjectRow(p: Project) {
    val done = p.counts["Done"] ?: 0
    val left = p.tasks - done - (p.counts["At launch"] ?: 0)
    ListRow(onClick = { AppState.push(Page.ProjectPage(p.name)) }) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
            if (!AppState.barProgress) ProgressRing(p.counts, 52)
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                RowTitle(p.name, 1)
                Muted(if (left > 0) "$left left, $done of ${p.tasks} finished" else "$done of ${p.tasks} finished")
            }
            if (AppState.barProgress) Text("${if (p.tasks > 0) 100 * done / p.tasks else 0}%",
                style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
        }
        if (AppState.barProgress) StackBar(p.counts)
        CountLegend(p.counts)
    }
}
