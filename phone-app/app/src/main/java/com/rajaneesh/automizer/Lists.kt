@file:OptIn(ExperimentalLayoutApi::class)

package com.rajaneesh.automizer

import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.scrollBy
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay

/** A heading and its cards. `all` is every card in the group, `shown` those on screen (none when folded). */
class DragGroup(
    val id: String, val all: List<String>, val shown: List<String>, val droppable: Boolean = true,
    val header: @Composable () -> Unit,
)

/** Where a dragged card was let go: before `before`, or after `after` when it went to the end of the group. */
data class Drop(val key: String, val group: String, val before: String, val after: String)

private class Spot(val drop: Drop, val line: Int)

/**
 * A list whose cards can be held: letting go without moving selects the card, moving drags it to another place or
 * group. The gesture is read on the whole list, so a card that scrolls off screen keeps being dragged.
 */
@Composable
fun DragList(
    groups: List<DragGroup>, label: (String) -> String, canDrag: Boolean, onHold: (String) -> Unit,
    onDrop: (Drop) -> Unit, modifier: Modifier = Modifier, top: LazyListScope.() -> Unit,
    card: @Composable (String) -> Unit,
) {
    val state = rememberLazyListState()
    var held by remember { mutableStateOf<String?>(null) }
    var moved by remember { mutableStateOf(false) }
    var finger by remember { mutableStateOf(0f) }
    val haptic = LocalHapticFeedback.current
    val currentGroups by rememberUpdatedState(groups)
    val draggable by rememberUpdatedState(canDrag)
    val hold by rememberUpdatedState(onHold)
    val drop by rememberUpdatedState(onDrop)

    // Empty groups only show while dragging, as somewhere to drop. They go last, so nothing under the finger shifts.
    fun visible() = currentGroups.filter { it.all.isNotEmpty() } +
        currentGroups.filter { moved && it.droppable && it.all.isEmpty() }

    fun spot(): Spot? {
        val key = held ?: return null
        val list = visible()
        val flat = list.flatMap { g -> listOf("g:${g.id}") + g.shown.filter { it != key }.map { "c:$it" } }
        val onScreen = state.layoutInfo.visibleItemsInfo.filter { it.key in flat }
        if (onScreen.isEmpty()) return null
        val target = onScreen.firstOrNull { it.offset + it.size / 2 > finger }
        var at = if (target != null) flat.indexOf(target.key) else flat.indexOf(onScreen.last().key) + 1
        if (at == 0) at = 1                                  // above the first heading: the top of that group
        val group = flat.take(at).lastOrNull { it.startsWith("g:") }?.drop(2) ?: return null
        val before = flat.getOrNull(at)?.takeIf { it.startsWith("c:") }?.drop(2).orEmpty()
        val after = if (before.isNotEmpty()) "" else list.first { it.id == group }.all.lastOrNull { it != key }.orEmpty()
        return Spot(Drop(key, group, before, after), target?.offset ?: onScreen.last().let { it.offset + it.size })
    }

    val edge = with(LocalDensity.current) { 80.dp.toPx() }
    LaunchedEffect(moved) {
        while (moved) {                                       // scroll while the card is held near an end
            val height = state.layoutInfo.viewportSize.height
            val speed = if (finger < edge) (finger - edge) / 5 else if (finger > height - edge) (finger - height + edge) / 5 else 0f
            if (speed != 0f) state.scrollBy(speed)
            delay(16)
        }
    }

    Box(modifier.fillMaxSize().pointerInput(Unit) {
        awaitEachGesture {
            val down = awaitFirstDown(requireUnconsumed = false, pass = PointerEventPass.Initial)
            val key = (state.layoutInfo.visibleItemsInfo
                .firstOrNull { down.position.y >= it.offset && down.position.y < it.offset + it.size }?.key as? String)
                ?.takeIf { it.startsWith("c:") }?.drop(2) ?: return@awaitEachGesture
            val letGoEarly = withTimeoutOrNull(viewConfiguration.longPressTimeoutMillis) {
                while (true) {
                    val change = awaitPointerEvent(PointerEventPass.Initial).changes.firstOrNull { it.id == down.id } ?: break
                    if (!change.pressed || (change.position - down.position).getDistance() > viewConfiguration.touchSlop) break
                }
                true
            }
            if (letGoEarly != null) return@awaitEachGesture   // a tap or a scroll: not ours
            haptic.performHapticFeedback(HapticFeedbackType.LongPress)
            held = key
            finger = down.position.y
            try {
                while (true) {
                    // Consumed before the card and the list see it, so neither taps nor scrolls.
                    val event = awaitPointerEvent(PointerEventPass.Initial)
                    event.changes.forEach { it.consume() }
                    val change = event.changes.firstOrNull { it.id == down.id } ?: return@awaitEachGesture
                    if (!change.pressed) break
                    finger = change.position.y
                    if (draggable && (change.position - down.position).getDistance() > viewConfiguration.touchSlop) moved = true
                }
                if (moved) spot()?.let { drop(it.drop) } else hold(key)
            } finally {
                held = null
                moved = false
            }
        }
    }) {
        LazyColumn(Modifier.fillMaxSize(), state = state,
            contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)) {
            top()
            visible().forEach { g ->
                item(key = "g:${g.id}") { g.header() }
                items(g.shown, key = { "c:$it" }) { card(it) }
            }
        }
        val key = held
        if (moved && key != null) {
            spot()?.let { s ->
                Box(Modifier.offset { IntOffset(0, s.line - 6.dp.roundToPx()) }.padding(horizontal = 16.dp)
                    .fillMaxWidth().height(4.dp).background(MaterialTheme.colorScheme.primary))
            }
            Surface(Modifier.offset { IntOffset(0, finger.toInt() - 24.dp.roundToPx()) }.padding(horizontal = 32.dp)
                .fillMaxWidth(), color = MaterialTheme.colorScheme.primaryContainer, shadowElevation = 8.dp,
                shape = MaterialTheme.shapes.medium) {
                Text(label(key), Modifier.padding(12.dp), maxLines = 2, overflow = TextOverflow.Ellipsis)
            }
        }
    }
}

/** What can be done with the selected cards. */
@Composable
fun SelectionBar(count: Int, clear: () -> Unit, actions: @Composable () -> Unit) {
    Surface(Modifier.fillMaxWidth(), color = MaterialTheme.colorScheme.primaryContainer) {
        Column(Modifier.padding(horizontal = 12.dp, vertical = 4.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("$count selected · tap to add more", Modifier.weight(1f))
                TextButton(onClick = clear) { Text("Cancel") }
            }
            FlowRow(horizontalArrangement = Arrangement.spacedBy(4.dp)) { actions() }
        }
    }
}

@Composable
fun MenuButton(text: String, options: List<Pair<String, String>>, pick: (String) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box {
        TextButton(onClick = { open = true }) { Text("$text ▾") }
        DropdownMenu(open, onDismissRequest = { open = false }) {
            options.forEach { (value, word) ->
                DropdownMenuItem(text = { Text(word) }, onClick = { open = false; pick(value) })
            }
        }
    }
}

@Composable
fun ConfirmDelete(text: String, close: () -> Unit, delete: () -> Unit) = AlertDialog(
    onDismissRequest = close, title = { Text("Delete?") }, text = { Text(text) },
    confirmButton = { TextButton(onClick = { close(); delete() }) { Text("Delete", color = MaterialTheme.colorScheme.error) } },
    dismissButton = { TextButton(onClick = close) { Text("Cancel") } })

/** Edit one or two lines of text. A null second label hides the second field. */
@Composable
fun EditDialog(
    firstLabel: String, first: String, secondLabel: String?, second: String, close: () -> Unit,
    save: (String, String) -> Unit,
) {
    var a by remember { mutableStateOf(first) }
    var b by remember { mutableStateOf(second) }
    AlertDialog(onDismissRequest = close, title = { Text("Edit task") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(a, { a = it.take(500) }, label = { Text(firstLabel) }, maxLines = 4, modifier = Modifier.fillMaxWidth())
                if (secondLabel != null) OutlinedTextField(b, { b = it.take(2000) }, label = { Text(secondLabel) }, maxLines = 8,
                    modifier = Modifier.fillMaxWidth())
            }
        },
        confirmButton = { TextButton(enabled = a.trim().length >= 3, onClick = { close(); save(a.trim(), b.trim()) }) { Text("Save") } },
        dismissButton = { TextButton(onClick = close) { Text("Cancel") } })
}
