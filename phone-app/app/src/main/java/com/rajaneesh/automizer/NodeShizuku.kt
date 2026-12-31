package com.rajaneesh.automizer

import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import rikka.shizuku.Shizuku

enum class NodeShizukuReadiness {
    UNSUPPORTED,
    SETUP_REQUIRED,
    TEMPORARILY_UNAVAILABLE,
    SHIZUKU_STOPPED_AFTER_REBOOT,
    SHIZUKU_NOT_AUTHORIZED,
    READY,
}

data class NodeShizukuStatus(
    val readiness: NodeShizukuReadiness,
    val uid: Int? = null,
) {
    val label: String get() = when (readiness) {
        NodeShizukuReadiness.UNSUPPORTED -> "Unsupported"
        NodeShizukuReadiness.SETUP_REQUIRED -> "Setup required"
        NodeShizukuReadiness.TEMPORARILY_UNAVAILABLE -> "Not running"
        NodeShizukuReadiness.SHIZUKU_STOPPED_AFTER_REBOOT -> "Stopped after reboot"
        NodeShizukuReadiness.SHIZUKU_NOT_AUTHORIZED -> "Permission required"
        NodeShizukuReadiness.READY -> "Ready"
    }

    val detail: String get() = when (readiness) {
        NodeShizukuReadiness.UNSUPPORTED ->
            "Wireless Debugging startup requires Android 11 or newer. The storage Node still works without this optional bridge."
        NodeShizukuReadiness.SETUP_REQUIRED ->
            "Install Shizuku, open it and follow its on-device Wireless Debugging pairing and start instructions."
        NodeShizukuReadiness.TEMPORARILY_UNAVAILABLE ->
            "Shizuku is installed but its service is not currently reachable. Open Shizuku and check its service status; this app cannot infer whether Wireless debugging is enabled."
        NodeShizukuReadiness.SHIZUKU_STOPPED_AFTER_REBOOT ->
            "Shizuku was previously verified, but the phone has rebooted. Start Shizuku again from its app; Android does not allow Automizer to silently restart its service."
        NodeShizukuReadiness.SHIZUKU_NOT_AUTHORIZED ->
            "Shizuku is running. Explicitly grant Automizer Node permission in the Shizuku prompt before using the optional bridge."
        NodeShizukuReadiness.READY ->
            if (uid == 0) "Shizuku is authorized with root identity (UID 0)."
            else "Shizuku is authorized with ADB shell identity (UID 2000)."
    }
}

object NodeShizukuPolicy {
    fun classify(
        sdk: Int,
        managerInstalled: Boolean,
        binderAlive: Boolean,
        permissionGranted: Boolean,
        lastReadyBootCount: Int,
        currentBootCount: Int,
    ): NodeShizukuReadiness {
        if (binderAlive) {
            return if (permissionGranted) NodeShizukuReadiness.READY
            else NodeShizukuReadiness.SHIZUKU_NOT_AUTHORIZED
        }
        if (sdk < Build.VERSION_CODES.R) return NodeShizukuReadiness.UNSUPPORTED
        if (!managerInstalled) return NodeShizukuReadiness.SETUP_REQUIRED
        if (lastReadyBootCount >= 0 && currentBootCount >= 0 &&
            lastReadyBootCount != currentBootCount) {
            return NodeShizukuReadiness.SHIZUKU_STOPPED_AFTER_REBOOT
        }
        return NodeShizukuReadiness.TEMPORARILY_UNAVAILABLE
    }
}

object NodeShizuku {
    private const val MANAGER_PACKAGE = "moe.shizuku.privileged.api"
    private const val PREFS = "automizer_node_shizuku"
    private const val KEY_LAST_READY_BOOT = "last_ready_boot_count"
    private const val SHIZUKU_DOWNLOAD = "https://shizuku.rikka.app/download/"
    private const val REQUEST_CODE = 7231
    @Volatile private var permissionListenerRegistered = false
    @Volatile private var lastPermissionResult: Int? = null
    private val permissionResultListener = Shizuku.OnRequestPermissionResultListener { requestCode, grantResult ->
        if (requestCode == REQUEST_CODE) lastPermissionResult = grantResult
    }

    fun inspect(context: Context): NodeShizukuStatus {
        val managerInstalled = runCatching {
            context.packageManager.getPackageInfo(MANAGER_PACKAGE, 0)
        }.isSuccess
        val binderAlive = runCatching { Shizuku.pingBinder() }.getOrDefault(false)
        val permissionGranted = binderAlive && runCatching {
            Shizuku.checkSelfPermission() == PackageManager.PERMISSION_GRANTED
        }.getOrDefault(false)
        val bootCount = runCatching {
            Settings.Global.getInt(context.contentResolver, "boot_count", -1)
        }.getOrDefault(-1)
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val lastReadyBoot = prefs.getInt(KEY_LAST_READY_BOOT, -1)
        val readiness = NodeShizukuPolicy.classify(
            Build.VERSION.SDK_INT, managerInstalled, binderAlive, permissionGranted,
            lastReadyBoot, bootCount,
        )
        val uid = if (readiness == NodeShizukuReadiness.READY) {
            runCatching { Shizuku.getUid() }.getOrNull()
        } else null
        if (readiness == NodeShizukuReadiness.READY && uid != null && uid in setOf(0, 2000) && bootCount >= 0) {
            prefs.edit().putInt(KEY_LAST_READY_BOOT, bootCount).apply()
        }
        return if (readiness == NodeShizukuReadiness.READY && (uid == null || uid !in setOf(0, 2000))) {
            NodeShizukuStatus(NodeShizukuReadiness.TEMPORARILY_UNAVAILABLE)
        } else {
            NodeShizukuStatus(readiness, uid)
        }
    }

    fun requestPermission(): Boolean {
        if (!runCatching { Shizuku.pingBinder() }.getOrDefault(false)) return false
        if (runCatching { Shizuku.checkSelfPermission() == PackageManager.PERMISSION_GRANTED }.getOrDefault(false)) {
            return true
        }
        if (!permissionListenerRegistered) {
            synchronized(this) {
                if (!permissionListenerRegistered) {
                    Shizuku.addRequestPermissionResultListener(permissionResultListener)
                    permissionListenerRegistered = true
                }
            }
        }
        lastPermissionResult = null
        Shizuku.requestPermission(REQUEST_CODE)
        return false
    }

    fun consumePermissionRequestResult(): Boolean? {
        val result = lastPermissionResult
        lastPermissionResult = null
        return result?.let { it == PackageManager.PERMISSION_GRANTED }
    }

    fun openSetup(context: Context) {
        val launch = runCatching {
            context.packageManager.getLaunchIntentForPackage(MANAGER_PACKAGE)
        }.getOrNull()
        val intent = launch ?: Intent(Intent.ACTION_VIEW, Uri.parse(SHIZUKU_DOWNLOAD))
        if (context !is android.app.Activity) intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        context.startActivity(intent)
    }

    fun verifyShellIdentity(context: Context): String {
        val status = inspect(context)
        require(status.readiness == NodeShizukuReadiness.READY) {
            "Shizuku binder and Automizer permission must both be ready first."
        }
        val uid = status.uid
        require(uid == 0 || uid == 2000) {
            "Unexpected Shizuku identity; expected root UID 0 or ADB shell UID 2000."
        }
        return if (uid == 0) "Verified root identity (UID 0) through Shizuku API."
        else "Verified ADB shell identity (UID 2000) through Shizuku API."
    }
}
