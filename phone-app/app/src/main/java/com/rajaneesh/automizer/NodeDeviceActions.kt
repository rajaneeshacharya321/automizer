package com.rajaneesh.automizer

import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import org.json.JSONObject

object NodeDeviceActions {
    fun isDeviceOwner(context: Context): Boolean {
        val manager = context.getSystemService(Context.DEVICE_POLICY_SERVICE) as DevicePolicyManager
        return manager.isDeviceOwnerApp(context.packageName)
    }

    fun isLockPermissionActive(context: Context): Boolean {
        val manager = context.getSystemService(Context.DEVICE_POLICY_SERVICE) as DevicePolicyManager
        return manager.isAdminActive(ComponentName(context, Admin::class.java))
    }

    fun lockSetupIntent(context: Context): Intent =
        Intent(DevicePolicyManager.ACTION_ADD_DEVICE_ADMIN)
            .putExtra(DevicePolicyManager.EXTRA_DEVICE_ADMIN, ComponentName(context, Admin::class.java))
            .putExtra(
                DevicePolicyManager.EXTRA_ADD_EXPLANATION,
                "Automizer Node can lock this phone only when a Controller has been separately granted device.screen.lock. Unlocking still requires the phone's normal PIN, pattern or password.",
            )

    fun lockNow(context: Context): JSONObject {
        if (!isLockPermissionActive(context)) {
            return JSONObject()
                .put("ok", false)
                .put("status", "needs_owner_setup")
                .put("message", "The owner must explicitly activate Automizer's Device Administrator permission on this phone.")
        }
        return try {
            val manager = context.getSystemService(Context.DEVICE_POLICY_SERVICE) as DevicePolicyManager
            manager.lockNow()
            JSONObject()
                .put("ok", true)
                .put("status", "lock_requested")
                .put("message", "Android accepted the device lock request. Unlock with the phone's normal strong authentication.")
                .put("completed_at", System.currentTimeMillis())
        } catch (error: SecurityException) {
            JSONObject()
                .put("ok", false)
                .put("status", "permission_revoked")
                .put("message", "Android refused the lock request because Device Administrator permission is not active.")
        } catch (error: RuntimeException) {
            JSONObject()
                .put("ok", false)
                .put("status", "temporarily_unavailable")
                .put("message", "Android could not complete the lock request.")
        }
    }

    fun rebootNow(context: Context): JSONObject {
        if (!isDeviceOwner(context)) {
            return JSONObject()
                .put("ok", false)
                .put("status", "needs_device_owner")
                .put("message", "Android allows app-initiated device reboot only for a Device Owner or a privileged system app. Ordinary Device Administrator activation is insufficient.")
        }
        return try {
            val manager = context.getSystemService(Context.DEVICE_POLICY_SERVICE) as DevicePolicyManager
            manager.reboot(ComponentName(context, Admin::class.java))
            JSONObject().put("ok", true).put("status", "reboot_requested")
                .put("message", "Android accepted the owner-authorized reboot request.")
        } catch (error: IllegalStateException) {
            JSONObject().put("ok", false).put("status", "device_busy")
                .put("message", "Android refused to reboot while a phone call is active.")
        } catch (error: SecurityException) {
            JSONObject().put("ok", false).put("status", "needs_device_owner")
                .put("message", "Android did not recognize Automizer Node as the Device Owner.")
        } catch (error: RuntimeException) {
            JSONObject().put("ok", false).put("status", "temporarily_unavailable")
                .put("message", "Android could not complete the reboot request.")
        }
    }
}
