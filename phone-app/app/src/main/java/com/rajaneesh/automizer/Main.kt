package com.rajaneesh.automizer

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import kotlinx.coroutines.launch

/** The only activity. */
class Main : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (BuildConfig.APP_EDITION == "node") {
            NodeMaintenance.schedule(applicationContext)
        } else {
            Store.open(applicationContext)
            AppState.start(applicationContext)
        }
        enableEdgeToEdge()
        setContent {
            if (BuildConfig.APP_EDITION == "node") NodeApp() else App()
        }
        if (savedInstanceState == null) Updater.onInstallResult(this, intent)
    }

    override fun onResume() {
        super.onResume()
        if (BuildConfig.APP_EDITION == "node") {
            NodeMaintenance.schedule(applicationContext)
        } else {
            AppState.scope.launch { Updater.check(applicationContext, manual = false) }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        Updater.onInstallResult(this, intent)
    }
}
