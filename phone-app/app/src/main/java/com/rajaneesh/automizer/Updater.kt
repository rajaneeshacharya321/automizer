package com.rajaneesh.automizer

import android.app.Activity
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageInstaller
import android.os.Build
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.URL

/** Releases on GitHub are tagged phone-<versionCode> with the APK attached; a newer one is downloaded and installed. */
object Updater {
    private const val LATEST = "https://api.github.com/repos/rajaneeshacharya321/automizer/releases/latest"
    var status by mutableStateOf<String?>(null)
    private var tried = 0L      // one try per run, so a cancelled install is not asked again and again

    fun version(context: Context): Long {
        val info = context.packageManager.getPackageInfo(context.packageName, 0)
        @Suppress("DEPRECATION")
        return if (Build.VERSION.SDK_INT >= 28) info.longVersionCode else info.versionCode.toLong()
    }

    suspend fun check(context: Context, manual: Boolean) {
        try {
            withContext(Dispatchers.IO) {
                val release = JSONObject(URL(LATEST).readText())
                val newest = release.getString("tag_name").removePrefix("phone-").toLong()
                if (newest <= version(context)) {
                    if (manual) status = "You have the latest version."
                } else if (manual || newest > tried) {
                    tried = newest
                    status = "Downloading version $newest…"
                    val keepDebuggable = context.applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0
                    val desiredAssetName = if (keepDebuggable) "automizer-debuggable.apk" else "automizer.apk"
                    val assets = release.getJSONArray("assets")
                    val desiredAsset = (0 until assets.length())
                        .map { assets.getJSONObject(it) }
                        .firstOrNull { it.optString("name") == desiredAssetName }
                        ?: error("Release is missing the required $desiredAssetName asset")
                    install(context, desiredAsset.getString("browser_download_url"))
                    status = "Installing version $newest…"
                }
            }
        } catch (e: Exception) {
            if (manual) status = "Could not update: ${e.message}"
        }
    }

    private fun install(context: Context, url: String) {
        val installer = context.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
        params.setAppPackageName(context.packageName)
        if (Build.VERSION.SDK_INT >= 31) params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
        installer.openSession(installer.createSession(params)).use { session ->
            URL(url).openStream().use { input ->
                session.openWrite("app", 0, -1).use { out ->
                    input.copyTo(out)
                    session.fsync(out)
                }
            }
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or
                if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
            session.commit(PendingIntent.getActivity(context, 0, Intent(context, Main::class.java), flags).intentSender)
        }
    }

    fun onInstallResult(activity: Activity, intent: Intent) {
        when (intent.getIntExtra(PackageInstaller.EXTRA_STATUS, Int.MIN_VALUE)) {
            Int.MIN_VALUE, PackageInstaller.STATUS_SUCCESS -> Unit
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                @Suppress("DEPRECATION")
                intent.getParcelableExtra<Intent>(Intent.EXTRA_INTENT)?.let { activity.startActivity(it) }
            }
            else -> status = "Update not installed: ${intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)}"
        }
    }
}
