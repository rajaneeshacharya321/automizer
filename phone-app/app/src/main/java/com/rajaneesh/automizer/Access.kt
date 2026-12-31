package com.rajaneesh.automizer

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.accessibilityservice.AccessibilityService.TakeScreenshotCallback
import android.app.AppOpsManager
import android.app.admin.DeviceAdminReceiver
import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Path
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.os.PowerManager
import android.os.Process
import android.provider.Settings
import android.service.notification.NotificationListenerService
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import android.text.InputType
import android.app.KeyguardManager
import android.graphics.Bitmap
import android.hardware.HardwareBuffer
import android.view.Display
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.material3.HorizontalDivider
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import kotlin.coroutines.resume
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.delay

// Declared so Android lets the owner grant them. Remote interaction is used only in a visible,
 // explicitly started Automizer session.
class Control : AccessibilityService() {
    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
    }

    override fun onDestroy() {
        if (instance === this) instance = null
        super.onDestroy()
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {}
    override fun onInterrupt() {}

    companion object {
        @Volatile private var instance: Control? = null

        fun enabled(context: Context): Boolean {
            val services = Settings.Secure.getString(
                context.contentResolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES
            ).orEmpty()
            return services.split(':').any {
                it.equals(
                    ComponentName(context, Control::class.java).flattenToString(),
                    ignoreCase = true
                )
            }
        }

        suspend fun captureRemoteScreenshot(maxWidth: Int): ByteArray {
            val service = instance ?: throw IllegalStateException("Accessibility service is not connected.")
            if (Build.VERSION.SDK_INT < 30) {
                throw UnsupportedOperationException("Remote screenshots require Android 11 or newer on this build.")
            }
            if (service.getSystemService(KeyguardManager::class.java)?.isKeyguardLocked == true) {
                throw IllegalStateException("Phone is locked; remote screenshots are blocked.")
            }
            return service.captureScreenshot(maxWidth.coerceIn(320, 1600))
        }

        suspend fun performRemote(action: String, args: org.json.JSONObject): RemoteActionResult {
            val service = instance ?: return RemoteActionResult(false, "Accessibility service is not connected.")
            if (action == "STATUS") return RemoteActionResult(true, "Phone is connected.")
            if (service.getSystemService(KeyguardManager::class.java)?.isKeyguardLocked == true) {
                return RemoteActionResult(false, "Phone is locked; remote interaction is paused.")
            }
            return when (action) {
                "BACK" -> RemoteActionResult(
                    service.performGlobalAction(GLOBAL_ACTION_BACK),
                    "Back action dispatched."
                )
                "HOME" -> RemoteActionResult(
                    service.performGlobalAction(GLOBAL_ACTION_HOME),
                    "Home action dispatched."
                )
                "RECENTS" -> RemoteActionResult(
                    service.performGlobalAction(GLOBAL_ACTION_RECENTS),
                    "Recent apps action dispatched."
                )
                "TYPE_TEXT" -> service.typeIntoFocusedField(args.optString("text"))
                "TAP" -> service.gesture(
                    args.optDouble("x").toFloat(), args.optDouble("y").toFloat(),
                    args.optDouble("x").toFloat(), args.optDouble("y").toFloat(), 60L
                )
                "SWIPE" -> service.gesture(
                    args.optDouble("x1").toFloat(), args.optDouble("y1").toFloat(),
                    args.optDouble("x2").toFloat(), args.optDouble("y2").toFloat(),
                    args.optLong("duration_ms", 300L)
                )
                "SCREENSHOT" -> RemoteActionResult(
                    false, "Screen capture is not enabled yet on this build."
                )
                else -> RemoteActionResult(false, "Action is not supported.")
            }
        }

        /** Owner-invoked fallback for enabling Wireless debugging in Android Settings.
         * It uses visible accessibility nodes, never fixed screen coordinates. */
        suspend fun enableWirelessDebuggingFromSettings(): RemoteActionResult {
            val service = instance ?: return RemoteActionResult(false, "Enable Automizer Accessibility first, then retry.")
            val first = service.clickVisibleLabel("Wireless debugging", 8_000L)
            if (!first.ok) return first
            delay(900)
            val state = service.findWirelessDebuggingSwitch()
            if (state == null) return RemoteActionResult(false, "Wireless debugging page opened, but its switch was not found. Turn it on manually.")
            val checked = state.isChecked
            state.recycle()
            if (checked) return RemoteActionResult(true, "Wireless debugging is already on.")
            val switched = service.clickWirelessDebuggingSwitch()
            if (!switched.ok) return switched
            delay(700)
            return RemoteActionResult(true, "Wireless debugging switch was tapped. Verify the status shown by Android before pairing.")
        }
    }

    private suspend fun clickVisibleLabel(label: String, timeoutMs: Long): RemoteActionResult {
        val deadline = android.os.SystemClock.elapsedRealtime() + timeoutMs
        while (android.os.SystemClock.elapsedRealtime() < deadline) {
            val node = findVisibleLabel(label)
            if (node != null) {
                try {
                    var target: AccessibilityNodeInfo? = node
                    while (target != null && !target.isClickable) target = target.parent
                    val clicked = target?.performAction(AccessibilityNodeInfo.ACTION_CLICK) == true
                    target?.recycle()
                    return RemoteActionResult(clicked, if (clicked) "Opened $label." else "The $label control is not clickable.")
                } finally { node.recycle() }
            }
            delay(250)
        }
        return RemoteActionResult(false, "Could not find '$label' on the current Settings screen.")
    }

    private fun findVisibleLabel(label: String): AccessibilityNodeInfo? {
        val root = rootInActiveWindow ?: return null
        return try {
            val matches = root.findAccessibilityNodeInfosByText(label)
            matches.firstOrNull { node ->
                val text = node.text?.toString().orEmpty()
                val description = node.contentDescription?.toString().orEmpty()
                text.equals(label, ignoreCase = true) || description.equals(label, ignoreCase = true)
            }?.let { AccessibilityNodeInfo.obtain(it) }
        } finally { root.recycle() }
    }

    private fun findWirelessDebuggingSwitch(): AccessibilityNodeInfo? {
        val root = rootInActiveWindow ?: return null
        fun visit(node: AccessibilityNodeInfo): AccessibilityNodeInfo? {
            val label = (node.text?.toString().orEmpty() + " " + node.contentDescription?.toString().orEmpty()).lowercase()
            if (node.isCheckable && (label.contains("wireless debugging") || label.contains("wireless debug"))) {
                return AccessibilityNodeInfo.obtain(node)
            }
            for (index in 0 until node.childCount) {
                val child = node.getChild(index) ?: continue
                val found = visit(child)
                child.recycle()
                if (found != null) return found
            }
            return null
        }
        return try { visit(root) } finally { root.recycle() }
    }

    private suspend fun clickWirelessDebuggingSwitch(): RemoteActionResult {
        val node = findWirelessDebuggingSwitch()
            ?: return RemoteActionResult(false, "Could not safely identify the Wireless debugging switch. Turn it on manually.")
        return try {
            var target: AccessibilityNodeInfo? = node
            while (target != null && !target.isClickable) target = target.parent
            val clicked = target?.performAction(AccessibilityNodeInfo.ACTION_CLICK) == true
            target?.recycle()
            RemoteActionResult(clicked, if (clicked) "Wireless debugging switch tapped." else "Wireless debugging switch is not clickable; turn it on manually.")
        } finally { node.recycle() }
    }

    @androidx.annotation.RequiresApi(30)
    private suspend fun captureScreenshot(maxWidth: Int): ByteArray =
        suspendCancellableCoroutine { continuation ->
            takeScreenshot(
                Display.DEFAULT_DISPLAY,
                mainExecutor,
                object : TakeScreenshotCallback {
                    override fun onSuccess(screenshot: ScreenshotResult) {
                        val hardwareBuffer: HardwareBuffer = screenshot.hardwareBuffer
                        try {
                            val source = Bitmap.wrapHardwareBuffer(hardwareBuffer, screenshot.colorSpace)
                            if (source == null) {
                                if (continuation.isActive) continuation.resumeWith(
                                    Result.failure(IllegalStateException("Android did not return a screenshot bitmap."))
                                )
                                return
                            }
                            val scaled = if (source.width > maxWidth) {
                                val height = (source.height * (maxWidth.toFloat() / source.width)).toInt().coerceAtLeast(1)
                                Bitmap.createScaledBitmap(source, maxWidth, height, true)
                            } else source
                            try {
                                var quality = 76
                                var bytes: ByteArray
                                do {
                                    val output = java.io.ByteArrayOutputStream()
                                    scaled.compress(Bitmap.CompressFormat.JPEG, quality, output)
                                    bytes = output.toByteArray()
                                    if (bytes.size <= remote_control_frame_limit()) break
                                    quality -= 10
                                } while (quality >= 46)
                                if (bytes.size > remote_control_frame_limit()) {
                                    if (continuation.isActive) continuation.resumeWith(
                                        Result.failure(IllegalStateException("Screenshot is too large to send safely."))
                                    )
                                } else if (continuation.isActive) {
                                    continuation.resume(bytes)
                                }
                            } finally {
                                if (scaled !== source) scaled.recycle()
                                source.recycle()
                            }
                        } catch (error: Exception) {
                            if (continuation.isActive) continuation.resumeWith(Result.failure(error))
                        } finally {
                            hardwareBuffer.close()
                        }
                    }

                    override fun onFailure(errorCode: Int) {
                        if (continuation.isActive) continuation.resumeWith(
                            Result.failure(IllegalStateException("Android screenshot failed (code $errorCode)."))
                        )
                    }
                }
            )
        }

    private fun remote_control_frame_limit(): Int = 1_500_000

    private suspend fun typeIntoFocusedField(text: String): RemoteActionResult {
        val root = rootInActiveWindow ?: return RemoteActionResult(false, "No active application window.")
        val target = root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
            ?: return RemoteActionResult(false, "No focused input field.")
        try {
            if (!target.isEditable) return RemoteActionResult(false, "Focused element is not an editable field.")
            if (target.isPassword ||
                (target.inputType and InputType.TYPE_TEXT_VARIATION_PASSWORD) != 0 ||
                (target.inputType and InputType.TYPE_NUMBER_VARIATION_PASSWORD) != 0 ||
                (target.inputType and InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD) != 0
            ) return RemoteActionResult(false, "Remote text entry is blocked in password fields.")
            val bundle = Bundle().apply {
                putCharSequence(
                    AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE,
                    text
                )
            }
            val changed = target.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, bundle)
            return RemoteActionResult(changed, if (changed) "Text entered." else "The field refused remote text.")
        } finally {
            target.recycle()
            root.recycle()
        }
    }

    private suspend fun gesture(
        x1: Float, y1: Float, x2: Float, y2: Float, durationMs: Long
    ): RemoteActionResult = suspendCancellableCoroutine { continuation ->
        val metrics = resources.displayMetrics
        val width = metrics.widthPixels.toFloat()
        val height = metrics.heightPixels.toFloat()
        val path = Path().apply {
            moveTo(x1.coerceIn(0f, 1f) * width, y1.coerceIn(0f, 1f) * height)
            lineTo(x2.coerceIn(0f, 1f) * width, y2.coerceIn(0f, 1f) * height)
        }
        val gesture = GestureDescription.Builder()
            .addStroke(GestureDescription.StrokeDescription(path, 0, durationMs.coerceIn(50L, 2000L)))
            .build()
        val accepted = dispatchGesture(
            gesture,
            object : GestureResultCallback() {
                override fun onCompleted(gestureDescription: GestureDescription?) {
                    if (continuation.isActive) continuation.resume(RemoteActionResult(true, "Gesture completed."))
                }

                override fun onCancelled(gestureDescription: GestureDescription?) {
                    if (continuation.isActive) continuation.resume(RemoteActionResult(false, "Gesture was cancelled."))
                }
            },
            null
        )
        if (!accepted && continuation.isActive) {
            continuation.resume(RemoteActionResult(false, "Android rejected the accessibility gesture."))
        }
    }
}

data class RemoteActionResult(val ok: Boolean, val message: String)

class Notes : NotificationListenerService()

class Admin : DeviceAdminReceiver()

private val basics = buildList {
    addAll(listOf("android.permission.ACCESS_FINE_LOCATION",
    "android.permission.ACCESS_COARSE_LOCATION",
    "android.permission.CAMERA",
    "android.permission.RECORD_AUDIO",
    "android.permission.READ_CONTACTS",
    "android.permission.CALL_PHONE",
    "android.permission.READ_PHONE_STATE",
    "android.permission.READ_CALENDAR"))
    if (Build.VERSION.SDK_INT >= 33) addAll(listOf("android.permission.POST_NOTIFICATIONS", "android.permission.READ_MEDIA_IMAGES", "android.permission.READ_MEDIA_VIDEO", "android.permission.READ_MEDIA_AUDIO", "android.permission.NEARBY_WIFI_DEVICES"))
    if (Build.VERSION.SDK_INT >= 31) addAll(listOf("android.permission.BLUETOOTH_CONNECT"))
}

private class Special(val label: String, val granted: Boolean?, val open: Intent)   // null: nothing to grant

private fun specials(c: Context): List<Special> {
    val me = Uri.parse("package:" + c.packageName)
    val admin = ComponentName(c, Admin::class.java)
    fun listed(key: String) = Settings.Secure.getString(c.contentResolver, key).orEmpty().contains(c.packageName + "/")
    @Suppress("DEPRECATION")
    val usage = (c.getSystemService(Context.APP_OPS_SERVICE) as AppOpsManager).checkOpNoThrow(
        AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), c.packageName) == AppOpsManager.MODE_ALLOWED
    return buildList {
        add(Special("Accessibility (tap and read the screen)", Control.enabled(c),
            Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)))
        add(Special("Read notifications", listed("enabled_notification_listeners"),
            Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)))
        add(Special("Display over other apps", Settings.canDrawOverlays(c),
            Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, me)))
        add(Special("Change system settings", Settings.System.canWrite(c), Intent(Settings.ACTION_MANAGE_WRITE_SETTINGS, me)))
        if (Build.VERSION.SDK_INT >= 30) add(Special("All files", Environment.isExternalStorageManager(),
            Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, me)))
        add(Special("Usage access", usage, Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS)))
        add(Special("Run without battery limits",
            (c.getSystemService(Context.POWER_SERVICE) as PowerManager).isIgnoringBatteryOptimizations(c.packageName),
            Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, me)))
        add(Special("Install updates", c.packageManager.canRequestPackageInstalls(),
            Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, me)))
        add(Special("Device administrator (lock the phone)",
            (c.getSystemService(Context.DEVICE_POLICY_SERVICE) as DevicePolicyManager).isAdminActive(admin),
            Intent(DevicePolicyManager.ACTION_ADD_DEVICE_ADMIN).putExtra(DevicePolicyManager.EXTRA_DEVICE_ADMIN, admin)))
        add(Special("App info (restricted settings, background location)", null,
            Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, me)))
    }
}

@Composable
fun AccessPanel() {
    val context = LocalContext.current
    var tick by remember { mutableStateOf(0) }
    LiveEffect(Unit) { tick++ }
    val ask = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { tick++ }
    val missing = remember(tick) { basics.filter { context.checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED } }
    Sheet {
        ListRow {
            PanelTitle("Phone access")
            Outline(if (missing.isEmpty()) "App permissions granted" else "Grant app permissions (${missing.size} left)",
                enabled = missing.isNotEmpty()) { ask.launch(missing.toTypedArray()) }
        }
        remember(tick) { specials(context) }.forEach { item ->
            HorizontalDivider()
            ListRow(onClick = {
                try { context.startActivity(item.open) } catch (e: Exception) { AppState.notice = "This phone has no screen for that." }
            }) {
                RowTitle(item.label)
                Muted(when (item.granted) { true -> "On"; false -> "Off · tap to open"; null -> "Tap to open" })
            }
        }
    }
}
