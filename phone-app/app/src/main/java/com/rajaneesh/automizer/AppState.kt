package com.rajaneesh.automizer

import android.annotation.SuppressLint
import android.content.Context
import android.content.SharedPreferences
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import org.json.JSONTokener

/** The same preferences file the first app used, so its PC address and certificate pin stay. */
object Store {
    private lateinit var prefs: SharedPreferences

    fun open(context: Context) {
        prefs = context.getSharedPreferences("Main", Context.MODE_PRIVATE)
    }

    var host: String
        get() = prefs.getString("host", "").orEmpty()
        set(value) = prefs.edit().putString("host", value).apply()
    var code: String
        get() = prefs.getString("code", "").orEmpty()
        set(value) = prefs.edit().putString("code", value).apply()
    var pin: String?
        get() = prefs.getString("pin", null)
        set(value) = prefs.edit().putString("pin", value).apply()
    var oldCodeChecked: Boolean
        get() = prefs.getBoolean("oldCodeChecked", false)
        set(value) = prefs.edit().putBoolean("oldCodeChecked", value).apply()
    var barProgress: Boolean
        get() = prefs.getBoolean("barProgress", false)
        set(value) = prefs.edit().putBoolean("barProgress", value).apply()
}

enum class Section(val label: String) { Home("Home"), Projects("Projects"), Agents("Agents"), Screen("Screen"), Settings("Settings") }

/** Screens opened on top of a section; Back closes them one at a time. */
sealed interface Page {
    data class ProjectPage(val name: String) : Page
    data class WakePage(val message: String, val only: Set<String> = emptySet(), val pickNone: Boolean = false) : Page
    data object ContinueCampaignPage : Page
    data object FindPhonePage : Page
    data object PowerPage : Page
    data object RemotePhonePage : Page
    data object DebugSetupPage : Page
}

object AppState {
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    var paired by mutableStateOf(false)
    var checkingOldPairing by mutableStateOf(false)
    var overview by mutableStateOf<Overview?>(null)
    var problem by mutableStateOf<String?>(null)
    var notice by mutableStateOf<String?>(null)
    var section by mutableStateOf(Section.Home)
    var agentTab by mutableStateOf(0)
    var channel by mutableStateOf("general")
    var draft by mutableStateOf("")
    var barProgress by mutableStateOf(false)
    var changingAddress by mutableStateOf(false)
    val pages = mutableStateListOf<Page>()
    private var started = false

    fun start(context: Context) {
        if (started) return
        started = true
        barProgress = Store.barProgress
        paired = Store.code.isNotEmpty() && Store.host.isNotEmpty()
        if (!paired && Store.host.isNotEmpty() && !Store.oldCodeChecked) {
            checkingOldPairing = true
            readOldCode(context, Store.host) { code ->
                Store.oldCodeChecked = true
                if (code.isNotEmpty()) {
                    Store.code = code
                    paired = true
                }
                checkingOldPairing = false
            }
        }
    }

    fun go(target: Section) {
        pages.clear()
        section = target
    }

    fun push(page: Page) {
        pages.add(page)
    }

    fun back() {
        // removeAt, not removeLast(): that one only exists from Android 15
        if (pages.isNotEmpty()) pages.removeAt(pages.lastIndex) else section = Section.Home
    }

    suspend fun refresh() {
        try {
            overview = parseOverview(Api.get("/api/overview"))
            problem = null
        } catch (e: ApiError) {
            problem = e.message
            if (e.status == 403) unpair()
        }
    }

    /** One change on the PC, then reload. Errors show at the bottom of the screen. */
    fun change(done: String? = null, after: suspend () -> Unit = {}, block: suspend () -> Unit) {
        scope.launch {
            try {
                block()
                done?.let { notice = it }
                after()
                refresh()
            } catch (e: ApiError) {
                notice = e.message
            }
        }
    }

    fun unpair() {
        Store.code = ""
        paired = false
        overview = null
        problem = null
        go(Section.Home)
    }
}

/** The first app (a web page) kept the pairing code in the page's storage for the PC's address. Read it once. */
@SuppressLint("SetJavaScriptEnabled")
private fun readOldCode(context: Context, host: String, done: (String) -> Unit) {
    try {
        val web = WebView(context)
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        var answered = false
        web.webViewClient = object : WebViewClient() {
            override fun onPageFinished(view: WebView, url: String) {
                if (answered) return
                answered = true
                view.evaluateJavascript("localStorage.getItem('code')") { result ->
                    done((JSONTokener(result ?: "null").nextValue() as? String).orEmpty())
                    view.destroy()
                }
            }
        }
        web.loadDataWithBaseURL("https://$host/", "<html></html>", "text/html", "utf-8", null)
    } catch (e: Exception) {
        done("")
    }
}
