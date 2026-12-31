package com.rajaneesh.automizer

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/** Persistent, network-constrained update checks for the Node edition. */
object NodeMaintenance {
    const val UPDATE_JOB_ID = 0x41554D
    const val SYNC_JOB_ID = 0x41554E
    private const val DAILY_INTERVAL_MS = 24L * 60L * 60L * 1000L
    private const val SYNC_INTERVAL_MS = 15L * 60L * 1000L

    fun schedule(context: Context) {
        if (BuildConfig.APP_EDITION != "node") return
        val scheduler = context.getSystemService(JobScheduler::class.java) ?: return
        if (scheduler.getPendingJob(UPDATE_JOB_ID) == null) {
            scheduler.schedule(JobInfo.Builder(
                UPDATE_JOB_ID, ComponentName(context, NodeUpdateJob::class.java),
            ).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPersisted(true).setPeriodic(DAILY_INTERVAL_MS).build())
        }
        if (scheduler.getPendingJob(SYNC_JOB_ID) == null) {
            scheduler.schedule(JobInfo.Builder(
                SYNC_JOB_ID, ComponentName(context, NodeSyncJob::class.java),
            ).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPersisted(true).setPeriodic(SYNC_INTERVAL_MS).build())
        }
    }
}

class NodeBootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        when (intent.action) {
            Intent.ACTION_BOOT_COMPLETED,
            Intent.ACTION_MY_PACKAGE_REPLACED -> NodeMaintenance.schedule(context)
        }
    }
}

class NodeUpdateJob : JobService() {
    private var task: kotlinx.coroutines.Job? = null
    private val main = Handler(Looper.getMainLooper())

    override fun onStartJob(params: JobParameters): Boolean {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
        task = scope.launch {
            try {
                Updater.check(applicationContext, manual = false)
            } finally {
                if (currentCoroutineContext().isActive) {
                    main.post { jobFinished(params, false) }
                }
                scope.cancel()
            }
        }
        return true
    }

    override fun onStopJob(params: JobParameters): Boolean {
        task?.cancel()
        task = null
        return true
    }
}

class NodeSyncJob : JobService() {
    private var task: kotlinx.coroutines.Job? = null
    private val main = Handler(Looper.getMainLooper())

    override fun onStartJob(params: JobParameters): Boolean {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
        task = scope.launch {
            try {
                NodeNetwork.sync(applicationContext)
            } catch (_: Exception) {
                // NodeNetwork persists the failure state; JobScheduler will retry at a later window.
            } finally {
                if (currentCoroutineContext().isActive) main.post { jobFinished(params, false) }
                scope.cancel()
            }
        }
        return true
    }

    override fun onStopJob(params: JobParameters): Boolean {
        task?.cancel()
        task = null
        return true
    }
}
