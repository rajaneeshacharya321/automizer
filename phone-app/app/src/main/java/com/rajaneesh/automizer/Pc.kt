@file:OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)

package com.rajaneesh.automizer

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

private enum class Tool { None, Keyboard, Touchpad }

private typealias Send = (Array<out Pair<String, Any>>) -> Unit

private val KEYS = listOf(
    "Enter" to "enter", "⌫" to "back", "Esc" to "esc", "Tab" to "tab", "←" to "left", "↑" to "up", "↓" to "down",
    "→" to "right", "Copy" to "ctrl+c", "Paste" to "ctrl+v", "Select all" to "ctrl+a", "Undo" to "ctrl+z",
    "Alt+Tab" to "alt+tab", "Win" to "win", "Close tab" to "ctrl+w", "Reload" to "f5",
)

@Composable
fun PcScreen() {
    var frame by remember { mutableStateOf<Frame?>(null) }
    var failed by remember { mutableStateOf<String?>(null) }
    var zoom by remember { mutableFloatStateOf(1f) }
    var pan by remember { mutableStateOf(Offset.Zero) }
    var area by remember { mutableStateOf(IntSize.Zero) }
    var tool by remember { mutableStateOf(Tool.None) }
    var teaching by remember { mutableStateOf(false) }
    var box by remember { mutableStateOf<Pair<Offset, Offset>?>(null) }
    val scope = rememberCoroutineScope()
    val owner = LocalLifecycleOwner.current

    // Fetch the picture only while this screen is visible; an unchanged screen costs almost nothing (304).
    LaunchedEffect(owner) {
        owner.repeatOnLifecycle(Lifecycle.State.STARTED) {
            var tag: String? = null
            while (true) {
                try {
                    Api.shot(if (zoom > 1.5f) 2200 else 1280, tag)?.let {
                        frame = it
                        tag = it.tag
                    }
                    failed = null
                    delay(300)
                } catch (e: ApiError) {
                    failed = e.message
                    delay(3000)
                }
            }
        }
    }

    fun send(vararg fields: Pair<String, Any>) {
        scope.launch {
            try {
                Api.post("/api/act", *fields)
            } catch (e: ApiError) {
                AppState.notice = e.message
            }
        }
    }

    /** A point on the phone's picture as fractions of the PC screen. */
    fun fraction(p: Offset) = Offset(
        ((p.x - pan.x) / zoom / area.width).coerceIn(0f, 1f),
        ((p.y - pan.y) / zoom / area.height).coerceIn(0f, 1f),
    )

    fun click(kind: String, p: Offset) {
        val f = fraction(p)
        send("k" to kind, "x" to f.x, "y" to f.y)
    }

    fun teach(a: Offset, b: Offset) {
        AppState.change("Saved. It gets clicked while Close popups is on.") {
            Api.post("/api/teach", "x0" to min(a.x, b.x), "y0" to min(a.y, b.y), "x1" to max(a.x, b.x), "y1" to max(a.y, b.y))
        }
    }

    Column(Modifier.fillMaxSize()) {
        Box(Modifier.padding(horizontal = 16.dp)) {
            Header("PC screen") {
                if (zoom > 1f) TextButton(onClick = { zoom = 1f; pan = Offset.Zero }) { Text("Reset zoom") }
            }
        }
        failed?.let { Text(it, Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.error) }
        Box(Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.Center) {
            val current = frame
            if (current == null) {
                if (failed == null) Loading()
            } else Box(
                Modifier.aspectRatio(current.bitmap.width.toFloat() / current.bitmap.height).clipToBounds()
                    .onSizeChanged { area = it }
                    .pointerInput(teaching) {
                        if (teaching) detectDragGestures(
                            onDragStart = { box = it to it },
                            onDragEnd = {
                                box?.let { (a, b) -> teach(fraction(a), fraction(b)) }
                                box = null
                                teaching = false
                            },
                            onDragCancel = { box = null },
                        ) { change, _ ->
                            change.consume()
                            box = box?.let { it.first to change.position }
                        } else detectTransformGestures { centroid, moved, factor, _ ->
                            val next = (zoom * factor).coerceIn(1f, 6f)
                            val target = centroid - (centroid - pan) * (next / zoom) + moved
                            pan = Offset(target.x.coerceIn(area.width * (1 - next), 0f),
                                target.y.coerceIn(area.height * (1 - next), 0f))
                            zoom = next
                        }
                    }
                    .pointerInput(teaching) {
                        if (!teaching) detectTapGestures(
                            onTap = { click("left", it) },
                            onDoubleTap = { click("double", it) },
                            onLongPress = { click("right", it) },
                        )
                    },
            ) {
                Image(
                    current.bitmap.asImageBitmap(), "PC screen",
                    Modifier.fillMaxSize().graphicsLayer {
                        scaleX = zoom
                        scaleY = zoom
                        translationX = pan.x
                        translationY = pan.y
                        transformOrigin = TransformOrigin(0f, 0f)
                    }.drawWithContent {
                        drawContent()
                        drawCircle(Red, 4.dp.toPx() / zoom,
                            Offset(current.cursorX * area.width, current.cursorY * area.height))
                    },
                    contentScale = ContentScale.FillBounds,
                )
                box?.let { (a, b) ->
                    Canvas(Modifier.fillMaxSize()) {
                        drawRect(Red, Offset(min(a.x, b.x), min(a.y, b.y)), Size(abs(b.x - a.x), abs(b.y - a.y)),
                            style = Stroke(2.dp.toPx()))
                    }
                }
            }
        }
        FlowRow(Modifier.padding(horizontal = 12.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(tool == Tool.Keyboard, { tool = if (tool == Tool.Keyboard) Tool.None else Tool.Keyboard },
                label = { Text("Keyboard") })
            FilterChip(tool == Tool.Touchpad, { tool = if (tool == Tool.Touchpad) Tool.None else Tool.Touchpad },
                label = { Text("Touchpad") })
            FilterChip(teaching, { teaching = !teaching; box = null }, label = { Text("Teach popup") })
        }
        Box(Modifier.padding(horizontal = 16.dp)) {
            Muted(if (teaching) "Drag a box around the popup’s close button."
                else "Tap to click, double tap, hold for right click, pinch to zoom.")
        }
        when (tool) {
            Tool.Keyboard -> Keys(::send)
            Tool.Touchpad -> Touchpad(::send)
            Tool.None -> Spacer(Modifier.height(8.dp))
        }
    }
}

@Composable
private fun Keys(send: Send) {
    var text by remember { mutableStateOf("") }
    Column(Modifier.padding(horizontal = 12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(text, { text = it }, Modifier.weight(1f), maxLines = 3,
                placeholder = { Text("Type on the PC") })
            IconButton(onClick = {
                if (text.isNotEmpty()) {
                    send(arrayOf("k" to "text", "t" to text))
                    text = ""
                }
            }) { Icon(Glyphs.Send, "Type") }
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            KEYS.forEach { (label, combo) ->
                AssistChip(onClick = { send(arrayOf("k" to "key", "t" to combo)) }, label = { Text(label) })
            }
        }
    }
}

@Composable
private fun Touchpad(send: Send) {
    val moves = remember { Channel<Offset>(Channel.UNLIMITED) }
    LaunchedEffect(moves) {
        for (first in moves) {
            var total = first
            while (true) total += moves.tryReceive().getOrNull() ?: break     // one request for all waiting moves
            try {
                Api.post("/api/act", "k" to "move", "x" to total.x.roundToInt(), "y" to total.y.roundToInt())
            } catch (e: ApiError) {
                AppState.notice = e.message
            }
        }
    }
    Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Box(
            Modifier.fillMaxWidth().height(170.dp).clip(RoundedCornerShape(16.dp))
                .background(MaterialTheme.colorScheme.surface)
                .pointerInput(Unit) {
                    detectDragGestures { change, delta ->
                        change.consume()
                        moves.trySend(delta * 1.2f)
                    }
                }
                .pointerInput(Unit) {
                    detectTapGestures(onTap = { send(arrayOf("k" to "left")) }, onLongPress = { send(arrayOf("k" to "right")) })
                },
            contentAlignment = Alignment.Center,
        ) { Muted("Drag to move · tap to click · hold for right click") }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilledTonalButton(onClick = { send(arrayOf("k" to "left")) }) { Text("Left") }
            FilledTonalButton(onClick = { send(arrayOf("k" to "right")) }) { Text("Right") }
            OutlinedButton(onClick = { send(arrayOf("k" to "scroll", "y" to 360)) }) { Text("Scroll ↑") }
            OutlinedButton(onClick = { send(arrayOf("k" to "scroll", "y" to -360)) }) { Text("Scroll ↓") }
        }
    }
}
