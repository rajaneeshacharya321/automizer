package com.rajaneesh.automizer

import android.accessibilityservice.AccessibilityService
import android.app.AppOpsManager
import android.app.admin.DeviceAdminReceiver
import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.PowerManager
import android.os.Process
import android.provider.Settings
import android.service.notification.NotificationListenerService
import android.view.accessibility.AccessibilityEvent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.material3.HorizontalDivider
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext

// Declared so Android lets the owner grant them. They do nothing until a control feature uses them.
class Control : AccessibilityService() {
    override fun onAccessibilityEvent(event: AccessibilityEvent?) {}
    override fun onInterrupt() {}
}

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
        add(Special("Accessibility (tap and read the screen)", listed("enabled_accessibility_services"),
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
