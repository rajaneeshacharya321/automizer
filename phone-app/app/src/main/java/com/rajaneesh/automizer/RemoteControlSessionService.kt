package com.rajaneesh.automizer

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.IBinder
import android.util.Base64
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlin.coroutines.coroutineContext
import kotlin.math.min

/** Owner-started, visible remote-control connection. It never accepts commands from intents. */
class RemoteControlSessionService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private var sessionJob: Job? = null
    private var credentials: RemoteControlCredentials.Credentials? = null
    private var sessionId: String = ""
    private var expiresAtMs: Long = 0L

    override fun onCreate() {
        super.onCreate()
        createChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopSessionFromNotification()
            return START_NOT_STICKY
        }
        val requestedSession = intent?.getStringExtra(EXTRA_SESSION_ID).orEmpty()
        val requestedExpiry = intent?.getLongExtra(EXTRA_EXPIRES_AT_MS, 0L) ?: 0L
        if (!requestedSession.matches(Regex("[a-f0-9]{32}")) ||
            requestedExpiry <= System.currentTimeMillis()
        ) {
            stopSelf(startId)
            return START_NOT_STICKY
        }

        if (sessionJob?.isActive == true) return START_NOT_STICKY
        sessionId = requestedSession
        expiresAtMs = requestedExpiry
        credentials = RemoteControlCredentials.load(this)
        if (credentials == null) {
            RemoteControlCredentials.clearSessionId(this)
            stopSelf(startId)
            return START_NOT_STICKY
        }

        startForeground(NOTIFICATION_ID, notification())
        sessionJob = scope.launch { pollCommands() }
        return START_NOT_STICKY
    }

    private suspend fun pollCommands() {
        val auth = credentials ?: return finish("Remote-control credentials are unavailable.")
        var retryMs = 2_000L
        try {
            while (coroutineContext.isActive && System.currentTimeMillis() < expiresAtMs) {
                try {
                    val response = Api.remotePost(
                        "/api/remote-control/poll", auth,
                        "session_id" to sessionId
                    )
                    retryMs = 2_000L
                    val session = response.optJSONObject("session")
                    if (session == null || session.optString("state") != "active") {
                        finish("Remote-control session ended.")
                        return
                    }
                    val command = response.optJSONObject("command")
                    if (command == null) {
                        delay(1_500L)
                        continue
                    }

                    val commandId = command.optString("command_id")
                    val action = command.optString("action")
                    val args = command.optJSONObject("args") ?: org.json.JSONObject()
                    val commandExpiry = (command.optDouble("expires_at", 0.0) * 1000.0).toLong()
                    val result = if (commandId.isBlank() || commandExpiry <= System.currentTimeMillis()) {
                        RemoteActionResult(false, "Command expired before execution.")
                    } else if (action == "SCREENSHOT") {
                        try {
                            val jpeg = Control.captureRemoteScreenshot(args.optInt("width", 1280))
                            val frame = Api.remotePost(
                                "/api/remote-control/frame", auth,
                                "session_id" to sessionId,
                                "command_id" to commandId,
                                "image_base64" to Base64.encodeToString(jpeg, Base64.NO_WRAP)
                            )
                            RemoteActionResult(
                                frame.optBoolean("received"),
                                if (frame.optBoolean("received")) "Screen frame returned to the PC."
                                else "The PC did not accept the screen frame."
                            )
                        } catch (error: Exception) {
                            RemoteActionResult(false, error.message ?: "Screenshot capture failed.")
                        }
                    } else {
                        Control.performRemote(action, args)
                    }

                    Api.remotePost(
                        "/api/remote-control/result", auth,
                        "session_id" to sessionId,
                        "command_id" to commandId,
                        "ok" to result.ok,
                        "message" to result.message.take(180)
                    )
                } catch (error: ApiError) {
                    if (error.status == 401 || error.status == 403) {
                        finish("Remote-control authentication failed. Session stopped.")
                        return
                    }
                    delay(retryMs)
                    retryMs = min(retryMs * 2, 20_000L)
                } catch (error: CancellationException) {
                    throw error
                } catch (_: Exception) {
                    delay(retryMs)
                    retryMs = min(retryMs * 2, 20_000L)
                }
            }
            finish("Remote-control session expired.")
        } catch (_: CancellationException) {
            // Explicit Stop or service destruction cancels the polling loop.
        }
    }

    private fun stopSessionFromNotification() {
        val auth = credentials
        val sid = sessionId
        sessionJob?.cancel()
        scope.launch {
            try {
                if (auth != null && sid.isNotBlank()) {
                    Api.remotePost("/api/remote-control/stop", auth, "session_id" to sid)
                }
            } catch (_: Exception) {
                // Local Stop always wins. The server-side session has a hard expiry.
            } finally {
                finish("Remote control stopped from this phone.")
            }
        }
    }

    private fun finish(message: String) {
        AppState.notice = message
        RemoteControlCredentials.clearSessionId(this)
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun createChannel() {
        if (Build.VERSION.SDK_INT >= 26) {
            val manager = getSystemService(NotificationManager::class.java)
            manager.createNotificationChannel(
                NotificationChannel(CHANNEL_ID, "Remote phone control", NotificationManager.IMPORTANCE_LOW)
                    .apply { description = "Visible status while this phone is controlled remotely." }
            )
        }
    }

    private fun notification(): Notification {
        val stopIntent = Intent(this, RemoteControlSessionService::class.java).setAction(ACTION_STOP)
        val stop = PendingIntent.getService(
            this, 1, stopIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val open = PendingIntent.getActivity(
            this, 2, Intent(this, Main::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        return Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_menu_view)
            .setContentTitle("Automizer remote control is active")
            .setContentText("This phone is available to its paired PC. Tap Stop to end the session.")
            .setCategory(Notification.CATEGORY_SERVICE)
            .setOngoing(true)
            .setContentIntent(open)
            .addAction(Notification.Action.Builder(null, "Stop", stop).build())
            .build()
    }

    override fun onDestroy() {
        sessionJob?.cancel()
        credentials?.secret?.fill(0)
        credentials = null
        RemoteControlCredentials.clearSessionId(this)
        scope.cancel()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    companion object {
        const val ACTION_STOP = "com.rajaneesh.automizer.REMOTE_CONTROL_STOP"
        const val EXTRA_SESSION_ID = "session_id"
        const val EXTRA_EXPIRES_AT_MS = "expires_at_ms"
        private const val CHANNEL_ID = "automizer_remote_control"
        private const val NOTIFICATION_ID = 42017

        fun start(context: Context, sessionId: String, expiresAtMs: Long) {
            val intent = Intent(context, RemoteControlSessionService::class.java)
                .putExtra(EXTRA_SESSION_ID, sessionId)
                .putExtra(EXTRA_EXPIRES_AT_MS, expiresAtMs)
            context.startForegroundService(intent)
        }

        fun requestStop(context: Context) {
            context.startService(
                Intent(context, RemoteControlSessionService::class.java).setAction(ACTION_STOP)
            )
        }
    }
}
