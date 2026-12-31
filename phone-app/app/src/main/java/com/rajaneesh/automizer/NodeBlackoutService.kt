package com.rajaneesh.automizer

import android.accessibilityservice.AccessibilityService
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.PixelFormat
import android.graphics.Typeface
import android.provider.Settings
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.TextView
import android.os.Handler
import android.os.Looper
import org.json.JSONObject

object NodeBlackoutPolicy {
    const val MIN_SECONDS = 30
    const val MAX_SECONDS = 300

    fun isValidDuration(seconds: Int): Boolean = seconds in MIN_SECONDS..MAX_SECONDS
}

class NodeBlackoutService : AccessibilityService() {
    private val handler = Handler(Looper.getMainLooper())
    private var overlay: View? = null
    private var stopAt: Long = 0L
    private val timeout = Runnable { removeBlackout("The five-minute safety timer restored the display.") }

    override fun onServiceConnected() {
        super.onServiceConnected()
        current = this
    }

    override fun onAccessibilityEvent(event: android.view.accessibility.AccessibilityEvent?) = Unit

    override fun onInterrupt() {
        removeBlackout("Android interrupted the blackout service.")
    }

    override fun onDestroy() {
        removeBlackout("The blackout service stopped.")
        if (current === this) current = null
        super.onDestroy()
    }

    fun showBlackout(seconds: Int): JSONObject {
        if (!NodeBlackoutPolicy.isValidDuration(seconds)) {
            return JSONObject().put("ok", false).put("status", "invalid_duration")
                .put("message", "Blackout duration must be between 30 and 300 seconds.")
        }
        return try {
            removeBlackout(null)
            val root = FrameLayout(this).apply {
                setBackgroundColor(Color.BLACK)
                isClickable = true
                isFocusable = true
            }
            val message = TextView(this).apply {
                text = "AUTOMIZER NODE\n\nScreen blackout active\nTap anywhere to restore the display"
                setTextColor(Color.WHITE)
                textSize = 18f
                typeface = Typeface.DEFAULT_BOLD
                gravity = Gravity.CENTER
                setPadding(36, 36, 36, 36)
            }
            root.addView(message, FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT,
            ))
            root.setOnClickListener { removeBlackout("Display restored by local touch.") }
            val params = WindowManager.LayoutParams(
                WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or
                    WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS or
                    WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON,
                PixelFormat.OPAQUE,
            ).apply { gravity = Gravity.TOP or Gravity.START }
            (getSystemService(WINDOW_SERVICE) as WindowManager).addView(root, params)
            overlay = root
            stopAt = System.currentTimeMillis() + seconds * 1000L
            handler.postDelayed(timeout, seconds * 1000L)
            JSONObject().put("ok", true).put("status", "blackout_active")
                .put("expires_at", stopAt).put("local_escape", "tap_anywhere")
        } catch (error: SecurityException) {
            JSONObject().put("ok", false).put("status", "permission_revoked")
                .put("message", "Android refused the accessibility overlay.")
        } catch (error: RuntimeException) {
            JSONObject().put("ok", false).put("status", "temporarily_unavailable")
                .put("message", "Android could not display the blackout overlay.")
        }
    }

    fun stopBlackout(): JSONObject {
        val wasActive = overlay != null
        removeBlackout(null)
        return JSONObject().put("ok", true)
            .put("status", if (wasActive) "blackout_stopped" else "not_running")
    }

    private fun removeBlackout(reason: String?) {
        handler.removeCallbacks(timeout)
        val old = overlay
        overlay = null
        stopAt = 0L
        if (old != null) {
            runCatching { (getSystemService(WINDOW_SERVICE) as WindowManager).removeView(old) }
        }
        if (reason != null) {
            getSharedPreferences("automizer_node_blackout", Context.MODE_PRIVATE)
                .edit().putString("last_exit_reason", reason).apply()
        }
    }

    companion object {
        @Volatile private var current: NodeBlackoutService? = null

        fun isEnabled(context: Context): Boolean {
            val component = ComponentName(context, NodeBlackoutService::class.java).flattenToString()
            return Settings.Secure.getString(context.contentResolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES)
                .orEmpty().split(':').any { it.equals(component, ignoreCase = true) }
        }

        fun openSettings(context: Context) {
            val intent = Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)
            if (context !is android.app.Activity) intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            context.startActivity(intent)
        }

        fun start(seconds: Int): JSONObject {
            val service = current ?: return JSONObject().put("ok", false)
                .put("status", "needs_owner_setup")
                .put("message", "The owner must enable Automizer Node's optional Accessibility service.")
            return service.showBlackout(seconds)
        }

        fun stop(): JSONObject {
            val service = current ?: return JSONObject().put("ok", true).put("status", "not_running")
            return service.stopBlackout()
        }
    }
}
