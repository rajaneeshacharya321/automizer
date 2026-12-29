package com.rajaneesh.automizer

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

// ---- colours (the PC window's) --------------------------------------------------------------------
val Navy = Color(0xFF17212F)
val Blue = Color(0xFF2457D6)
val Green = Color(0xFF1E8E5A)
val Amber = Color(0xFFC77700)
val Red = Color(0xFFC62F2F)
val Grey = Color(0xFF667085)

private val light = lightColorScheme(
    primary = Blue, onPrimary = Color.White, primaryContainer = Color(0xFFDFE9FD), onPrimaryContainer = Navy,
    secondaryContainer = Color(0xFFDFE9FD), onSecondaryContainer = Navy, background = Color(0xFFF4F6FA),
    onBackground = Navy, surface = Color.White, onSurface = Navy, onSurfaceVariant = Color(0xFF667085),
    surfaceContainerLow = Color.White, surfaceContainer = Color.White, surfaceContainerHigh = Color(0xFFF4F6FA),
    surfaceContainerHighest = Color.White, outline = Color(0xFFC9D1DE), outlineVariant = Color(0xFFE3E8F0), error = Red)
private val dark = darkColorScheme(
    primary = Color(0xFF8FB0FF), onPrimary = Navy, primaryContainer = Color(0xFF23345C),
    onPrimaryContainer = Color(0xFFDCE6FF), secondaryContainer = Color(0xFF23345C),
    onSecondaryContainer = Color(0xFFDCE6FF), background = Color(0xFF0C111E), onBackground = Color(0xFFE6EAF3),
    surface = Color(0xFF151D31), onSurface = Color(0xFFE6EAF3), onSurfaceVariant = Color(0xFFA9B4CA),
    surfaceContainerLow = Color(0xFF151D31), surfaceContainer = Color(0xFF151D31),
    surfaceContainerHigh = Color(0xFF1C2640), surfaceContainerHighest = Color(0xFF1C2640),
    outline = Color(0xFF5C6882), outlineVariant = Color(0xFF2A3552), error = Color(0xFFFF8A80))

// ---- icons (Material paths, so no icon library is needed) -----------------------------------------
private fun glyph(d: String): ImageVector =
    ImageVector.Builder(defaultWidth = 24.dp, defaultHeight = 24.dp, viewportWidth = 24f, viewportHeight = 24f)
        .addPath(pathData = PathParser().parsePathString(d).toNodes(), fill = SolidColor(Color.Black)).build()

object Glyphs {
    val Home = glyph("M10,20v-6h4v6h5v-8h3L12,3 2,12h3v8z")
    val Folder = glyph("M10,4H4c-1.1,0 -2,0.9 -2,2v12c0,1.1 0.9,2 2,2h16c1.1,0 2,-0.9 2,-2V8c0,-1.1 -0.9,-2 -2,-2h-8l-2,-2z")
    val People = glyph("M16,11c1.66,0 3,-1.34 3,-3s-1.34,-3 -3,-3 -3,1.34 -3,3 1.34,3 3,3zM8,11c1.66,0 3,-1.34 3,-3S9.66,5 8,5 5,6.34 5,8s1.34,3 3,3zM8,13c-2.33,0 -7,1.17 -7,3.5V19h14v-2.5c0,-2.33 -4.67,-3.5 -7,-3.5zM16,13c-0.29,0 -0.62,0.02 -0.97,0.05 1.16,0.84 1.97,1.97 1.97,3.45V19h6v-2.5c0,-2.33 -4.67,-3.5 -7,-3.5z")
    val Monitor = glyph("M21,2H3c-1.1,0 -2,0.9 -2,2v12c0,1.1 0.9,2 2,2h7v2H8v2h8v-2h-2v-2h7c1.1,0 2,-0.9 2,-2V4c0,-1.1 -0.9,-2 -2,-2zM21,16H3V4h18z")
    val Settings = glyph("M3,17v2h6v-2H3zM3,5v2h10V5H3zM13,21v-2h8v-2h-8v-2h-2v6h2zM7,9v2H3v2h4v2h2V9H7zM21,13v-2H11v2h10zM15,9h2V7h4V5h-4V3h-2v6z")
    val Chevron = glyph("M10,6L8.59,7.41 13.17,12l-4.58,4.59L10,18l6,-6z")
    val Back = glyph("M20,11H7.83l5.59,-5.59L12,4l-8,8 8,8 1.41,-1.41L7.83,13H20z")
    val Refresh = glyph("M17.65,6.35C16.2,4.9 14.21,4 12,4c-4.42,0 -7.99,3.58 -7.99,8s3.57,8 7.99,8c3.73,0 6.84,-2.55 7.73,-6h-2.08c-0.82,2.33 -3.04,4 -5.65,4 -3.31,0 -6,-2.69 -6,-6s2.69,-6 6,-6c1.66,0 3.14,0.69 4.22,1.78L13,11h7V4z")
    val Send = glyph("M2,21l21,-9L2,3v7l15,2 -15,2z")
    val Add = glyph("M19,13h-6v6h-2v-6H5v-2h6V5h2v6h6z")
    val Bolt = glyph("M11,21h-1l1,-7H7.5c-0.58,0 -0.57,-0.32 -0.38,-0.66C8.48,10.94 10.42,7.54 13,3h1l-1,7h3.5c0.49,0 0.56,0.33 0.47,0.51C12.96,17.55 11,21 11,21z")
    val Keyboard = glyph("M20,5H4c-1.1,0 -2,0.9 -2,2v10c0,1.1 0.9,2 2,2h16c1.1,0 2,-0.9 2,-2V7c0,-1.1 -0.9,-2 -2,-2zM11,8h2v2h-2zM11,11h2v2h-2zM8,8h2v2H8zM8,11h2v2H8zM7,13H5v-2h2zM7,10H5V8h2zM16,17H8v-2h8zM16,13h-2v-2h2zM16,10h-2V8h2zM19,13h-2v-2h2zM19,10h-2V8h2z")
}

// ---- shared pieces ----------------------------------------------------------------------------------
val groupColors = linkedMapOf(
    "Blocked" to Red, "In progress" to Blue, "In review" to Color(0xFF6B4FD8), "Not started" to Grey,
    "At launch" to Color(0xFF00838F), "Done" to Green, "Progress not recorded" to Color(0xFFB8C1D1))

fun statusColor(status: String) = when (status) {
    "busy" -> Blue
    "available" -> Green
    "limited" -> Amber
    else -> Grey
}

fun statusWord(status: String) = when (status) {
    "busy" -> "working"
    "available" -> "ready"
    "in_progress" -> "in progress"
    else -> status
}

fun statusRank(agent: Agent) = listOf("busy", "available", "limited", "unknown", "offline").indexOf(agent.status)

@Composable
fun Dot(color: Color, size: Dp = 10.dp) = Box(Modifier.size(size).clip(CircleShape).background(color))

@Composable
fun StackBar(counts: Map<String, Int>) {
    Row(Modifier.fillMaxWidth().height(8.dp).clip(RoundedCornerShape(4.dp))
        .background(MaterialTheme.colorScheme.outlineVariant)) {
        listOf("Done", "In review", "In progress", "At launch", "Blocked", "Not started", "Progress not recorded").forEach {
            val n = counts[it] ?: 0
            if (n > 0) Box(Modifier.weight(n.toFloat()).fillMaxHeight().background(groupColors.getValue(it)))
        }
    }
}

@Composable
fun Header(title: String, back: Boolean = false, actions: @Composable RowScope.() -> Unit = {}) {
    Row(Modifier.fillMaxWidth().heightIn(min = 52.dp), verticalAlignment = Alignment.CenterVertically) {
        if (back) IconButton(onClick = { AppState.back() }) { Icon(Glyphs.Back, "Back") }
        Text(title, Modifier.weight(1f), style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.SemiBold,
            maxLines = 1, overflow = TextOverflow.Ellipsis)
        actions()
    }
}

@Composable
fun SectionTitle(text: String, action: String? = null, onAction: () -> Unit = {}) {
    Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(text, Modifier.weight(1f), style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
        if (action != null) TextButton(onClick = onAction) { Text(action) }
    }
}

@Composable
fun Loading() = Box(Modifier.fillMaxWidth().padding(48.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator() }

@Composable
fun Muted(text: String) =
    Text(text, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)

@Composable
fun TextDialog(title: String, label: String, confirm: String, onDismiss: () -> Unit, onConfirm: (String) -> Unit) {
    var value by remember { mutableStateOf("") }
    AlertDialog(onDismissRequest = onDismiss, title = { Text(title) },
        text = { OutlinedTextField(value, { value = it.take(160) }, label = { Text(label) }, modifier = Modifier.fillMaxWidth()) },
        confirmButton = { TextButton(enabled = value.trim().length >= 3, onClick = { onConfirm(value.trim()) }) { Text(confirm) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } })
}

// ---- the app ------------------------------------------------------------------------------------------
@Composable
fun App() {
    MaterialTheme(colorScheme = if (isSystemInDarkTheme()) dark else light) {
        Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
            when {
                AppState.checkingOldPairing -> Loading()
                !AppState.paired -> ConnectScreen()
                else -> Shell()
            }
        }
    }
}

/** Runs `load` now and every 5 s while the app is on screen, so changes made on the PC appear by themselves. */
@Composable
fun LiveEffect(key: Any?, load: suspend () -> Unit) {
    val owner = LocalLifecycleOwner.current
    LaunchedEffect(owner, key) {
        owner.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                load()
                delay(5000L)
            }
        }
    }
}

@Composable
private fun Shell() {
    val snackbar = remember { SnackbarHostState() }
    val owner = LocalLifecycleOwner.current
    LaunchedEffect(owner) {
        owner.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                if (AppState.section != Section.Screen) AppState.refresh()
                delay(if (AppState.overview?.wake?.running == true) 1500L else 5000L)
            }
        }
    }
    LaunchedEffect(AppState.notice) {
        AppState.notice?.let {
            snackbar.showSnackbar(it)
            AppState.notice = null
        }
    }
    // Back and the side swipe close the open page, then return to Home; only from Home do they leave the app.
    BackHandler(enabled = AppState.pages.isNotEmpty() || AppState.section != Section.Home) { AppState.back() }
    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        snackbarHost = { SnackbarHost(snackbar) },
        bottomBar = {
            NavigationBar {
                Section.entries.forEach { section ->
                    val icon = when (section) {
                        Section.Home -> Glyphs.Home
                        Section.Projects -> Glyphs.Folder
                        Section.Agents -> Glyphs.People
                        Section.Screen -> Glyphs.Monitor
                        Section.Settings -> Glyphs.Settings
                    }
                    NavigationBarItem(selected = AppState.section == section, onClick = { AppState.go(section) },
                        icon = { Icon(icon, section.label) }, label = { Text(section.label) })
                }
            }
        },
    ) { padding ->
        Column(Modifier.padding(padding).consumeWindowInsets(padding).imePadding().fillMaxSize()) {
            AppState.problem?.let {
                Surface(color = MaterialTheme.colorScheme.errorContainer, modifier = Modifier.fillMaxWidth()) {
                    Text(it, Modifier.padding(12.dp), style = MaterialTheme.typography.bodySmall)
                }
            }
            when (val page = AppState.pages.lastOrNull()) {
                is Page.ProjectPage -> ProjectScreen(page.name)
                is Page.WakePage -> WakeScreen(page)
                is Page.FindPhonePage -> FindPhoneScreen()
                null -> when (AppState.section) {
                    Section.Home -> HomeScreen()
                    Section.Projects -> ProjectsScreen()
                    Section.Agents -> AgentsScreen()
                    Section.Screen -> PcScreen()
                    Section.Settings -> SettingsScreen()
                }
            }
        }
    }
}

@Composable
private fun ConnectScreen() {
    var host by remember { mutableStateOf(Store.host) }
    var code by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()
    Column(Modifier.fillMaxSize().safeDrawingPadding().verticalScroll(rememberScrollState()).padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)) {
        Spacer(Modifier.height(32.dp))
        Icon(Glyphs.Bolt, null, Modifier.size(56.dp), tint = MaterialTheme.colorScheme.primary)
        Text("Automizer", style = MaterialTheme.typography.displaySmall, fontWeight = FontWeight.Bold)
        Text("Pair with your PC. Both need to be on the same Wi-Fi, with the phone server running on the PC.")
        OutlinedTextField(host, { host = it.trim() }, label = { Text("PC address, like 192.168.1.5") },
            singleLine = true, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(code, { code = it.trim() }, label = { Text("Pairing code") }, singleLine = true,
            modifier = Modifier.fillMaxWidth())
        Muted("The code is in the file .automizer\\pair.txt in your user folder on the PC.")
        error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        Button(enabled = !busy && host.isNotEmpty() && code.isNotEmpty(), modifier = Modifier.fillMaxWidth(), onClick = {
            scope.launch {
                busy = true
                error = null
                var address = host.removePrefix("https://").trimEnd('/')
                if (':' !in address) address = "$address:8790"
                if (address != Store.host) Store.pin = null
                Store.host = address
                Store.code = code
                try {
                    Api.get("/api/settings")
                    AppState.paired = true
                } catch (e: ApiError) {
                    error = e.message
                    Store.code = ""
                }
                busy = false
            }
        }) { Text(if (busy) "Connecting…" else "Connect") }
        if (Store.pin != null) TextButton(onClick = { Store.pin = null; error = null }) {
            Text("Forget the old certificate (only if you reinstalled the PC side)")
        }
    }
}
