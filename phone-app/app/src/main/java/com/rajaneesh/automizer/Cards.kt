package com.rajaneesh.automizer

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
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

/** A card with a coloured edge, so priority or state reads while scrolling. */
@Composable
fun StripeCard(color: Color, onClick: () -> Unit, content: @Composable ColumnScope.() -> Unit) {
    // The edge is drawn, not laid out: intrinsic heights can clip cards whose chips wrap onto two lines.
    Card(onClick = onClick, modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(10.dp)) {
        Column(Modifier.fillMaxWidth().drawBehind { drawRect(color, size = Size(4.dp.toPx(), size.height)) }
            .padding(start = 16.dp, end = 12.dp, top = 12.dp, bottom = 12.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp), content = content)
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ProjectCard(p: Project) {
    fun n(group: String) = p.counts[group] ?: 0
    val done = n("Done")
    val left = p.tasks - done - n("At launch")
    val share = if (p.tasks > 0) done.toFloat() / p.tasks else 0f
    Card(onClick = { AppState.push(Page.ProjectPage(p.name)) }, modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(14.dp)) {
        Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(14.dp)) {
            Box(Modifier.size(58.dp), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(progress = { share }, modifier = Modifier.fillMaxSize(), color = Green,
                    strokeWidth = 6.dp, trackColor = MaterialTheme.colorScheme.outlineVariant)
                Text("${(share * 100).toInt()}%", style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.Bold)
            }
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(p.name, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold,
                    maxLines = 1, overflow = TextOverflow.Ellipsis)
                Muted(if (left > 0) "$left left, $done of ${p.tasks} finished" else "$done of ${p.tasks} finished")
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf("Blocked", "In progress", "In review", "At launch").forEach { group ->
                        if (n(group) > 0) Pill("${n(group)} ${groupWord(group).lowercase()}", groupColors.getValue(group))
                    }
                }
            }
        }
    }
}
