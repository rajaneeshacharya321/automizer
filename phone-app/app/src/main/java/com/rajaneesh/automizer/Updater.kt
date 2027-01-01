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
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest

internal fun isDesiredUpdateAsset(assetName: String, assetLabel: String, expectedName: String): Boolean =
    assetName == expectedName || assetLabel == expectedName

/** GitHub releases use phone-<versionCode>; the Node and Controller select separate APK assets. */
object Updater {
    private const val LATEST = "https://api.github.com/repos/rajaneeshacharya321/automizer/releases/latest"
    private const val RETRY_AFTER_MS = 6L * 60L * 60L * 1000L
    var status by mutableStateOf<String?>(null)
    private var triedAt = 0L

    fun version(context: Context): Long {
        val info = context.packageManager.getPackageInfo(context.packageName, 0)
        @Suppress("DEPRECATION")
        return if (Build.VERSION.SDK_INT >= 28) info.longVersionCode else info.versionCode.toLong()
    }

    suspend fun check(context: Context, manual: Boolean) {
        try {
            withContext(Dispatchers.IO) {
                val metadata = (URL(LATEST).openConnection() as HttpURLConnection).apply {
                    connectTimeout = 15_000
                    readTimeout = 30_000
                    setRequestProperty("Accept", "application/vnd.github+json")
                    setRequestProperty("User-Agent", "Automizer-Android-Updater")
                }
                val release = try {
                    metadata.inputStream.bufferedReader().use { JSONObject(it.readText()) }
                } finally {
                    metadata.disconnect()
                }
                val newest = release.getString("tag_name").removePrefix("phone-").toLong()
                if (newest <= version(context)) {
                    if (manual) status = "You have the latest version."
                } else if (manual || System.currentTimeMillis() - triedAt >= RETRY_AFTER_MS) {
                    triedAt = System.currentTimeMillis()
                    status = "Downloading version $newest…"
                    val keepDebuggable = context.applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0
                    val desiredAssetName = when {
                        BuildConfig.APP_EDITION == "node" -> "automizer-node.apk"
                        keepDebuggable -> "automizer-debuggable.apk"
                        else -> "automizer.apk"
                    }
                    val assets = release.getJSONArray("assets")
                    val desiredAsset = (0 until assets.length())
                        .map { assets.getJSONObject(it) }
                        .firstOrNull { isDesiredUpdateAsset(it.optString("name"), it.optString("label"), desiredAssetName) }
                        ?: error("Release is missing the required $desiredAssetName asset")
                    val downloadUrl = desiredAsset.getString("browser_download_url")
                    require(URL(downloadUrl).protocol == "https" && URL(downloadUrl).host == "github.com") {
                        "Update asset URL is not an approved HTTPS GitHub URL"
                    }
                    val digest = desiredAsset.optString("digest").takeIf { it.startsWith("sha256:") }
                        ?.removePrefix("sha256:")
                    install(context, downloadUrl, digest)
                    status = "Installing version $newest…"
                }
            }
        } catch (e: Exception) {
            if (manual) status = "Could not update: ${e.message}"
        }
    }

    private fun install(context: Context, url: String, expectedSha256: String?) {
        val installer = context.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
        params.setAppPackageName(context.packageName)
        if (Build.VERSION.SDK_INT >= 31) {
            params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
        }
        val connection = (URL(url).openConnection() as HttpURLConnection).apply {
            connectTimeout = 15_000
            readTimeout = 60_000
            instanceFollowRedirects = true
            setRequestProperty("User-Agent", "Automizer-Android-Updater")
        }
        val sessionId = installer.createSession(params)
        try {
            installer.openSession(sessionId).use { session ->
                val digest = MessageDigest.getInstance("SHA-256")
                connection.inputStream.use { input ->
                    session.openWrite("automizer.apk", 0, connection.contentLengthLong).use { output ->
                        val buffer = ByteArray(64 * 1024)
                        while (true) {
                            val count = input.read(buffer)
                            if (count < 0) break
                            output.write(buffer, 0, count)
                            digest.update(buffer, 0, count)
                        }
                        session.fsync(output)
                    }
                }
                if (expectedSha256 != null) {
                    val actual = digest.digest().joinToString("") { "%02x".format(it) }
                    require(actual.equals(expectedSha256, ignoreCase = true)) {
                        "Update SHA-256 digest did not match GitHub release metadata"
                    }
                }
                val flags = PendingIntent.FLAG_UPDATE_CURRENT or
                    if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
                session.commit(PendingIntent.getActivity(context, 0, Intent(context, Main::class.java), flags).intentSender)
            }
        } catch (e: Exception) {
            runCatching { installer.abandonSession(sessionId) }
            throw e
        } finally {
            connection.disconnect()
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
