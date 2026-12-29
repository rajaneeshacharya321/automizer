@file:OptIn(ExperimentalLayoutApi::class)

package com.rajaneesh.automizer

import androidx.compose.ui.draw.rotate
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

/** A small tinted label: flat, readable in light and dark. */
@Composable
fun Pill(text: String, color: Color) {
    Row(Modifier.background(color.copy(alpha = 0.16f), RoundedCornerShape(6.dp)).padding(horizontal = 8.dp, vertical = 3.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        Dot(color, 6.dp)
        Text(text, style = MaterialTheme.typography.labelMedium)
    }
}

/** A card with a coloured edge, so priority or state reads while scrolling. Holding it is handled by DragList. */
@Composable
fun StripeCard(color: Color, onClick: () -> Unit, selected: Boolean = false, content: @Composable ColumnScope.() -> Unit) {
    // The edge is drawn, not laid out: intrinsic heights can clip cards whose chips wrap onto two lines.
    Card(onClick = onClick, modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(10.dp),
        colors = if (selected) CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.primaryContainer)
            else CardDefaults.cardColors(),
        border = if (selected) BorderStroke(2.dp, MaterialTheme.colorScheme.primary) else null) {
        Column(Modifier.fillMaxWidth().drawBehind { drawRect(color, size = Size(4.dp.toPx(), size.height)) }
            .padding(start = 16.dp, end = 12.dp, top = 12.dp, bottom = 12.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp), content = content)
    }
}

/** A card's title with the arrow that shows it opens. */
@Composable
fun ExpandTitle(title: String, expanded: Boolean) = Row(verticalAlignment = Alignment.CenterVertically) {
    Text(title, Modifier.weight(1f), fontWeight = FontWeight.Medium,
        maxLines = if (expanded) Int.MAX_VALUE else 2, overflow = TextOverflow.Ellipsis)
    Icon(Glyphs.Chevron, if (expanded) "Close" else "Open", Modifier.rotate(if (expanded) 90f else 0f))
}

/** The choice between a circle and a bar for project progress; remembered on the phone. */
@Composable
fun ProgressStylePicker() {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Muted("Show progress as")
        listOf(false to "Circle", true to "Bar").forEach { (bar, word) ->
            FilterChip(AppState.barProgress == bar, {
                AppState.barProgress = bar
                Store.barProgress = bar
            }, label = { Text(word) })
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
fun ProjectCard(p: Project) {
    val done = p.counts["Done"] ?: 0
    val left = p.tasks - done - (p.counts["At launch"] ?: 0)
    Card(onClick = { AppState.push(Page.ProjectPage(p.name)) }, modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(14.dp)) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                if (!AppState.barProgress) ProgressRing(p.counts, 58)
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(p.name, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold,
                        maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Muted(if (left > 0) "$left left, $done of ${p.tasks} finished" else "$done of ${p.tasks} finished")
                }
                if (AppState.barProgress) Text("${if (p.tasks > 0) 100 * done / p.tasks else 0}%",
                    style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            }
            if (AppState.barProgress) StackBar(p.counts)
            CountLegend(p.counts)
        }
    }
}
