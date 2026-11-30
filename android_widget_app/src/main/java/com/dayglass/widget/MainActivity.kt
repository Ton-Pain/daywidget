package com.dayglass.widget

import android.appwidget.AppWidgetManager
import android.content.ComponentName
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.widget.Button
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity

class MainActivity : AppCompatActivity() {

    private lateinit var statusText: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        statusText = findViewById(R.id.statusText)

        findViewById<Button>(R.id.pinWidgetBtn).setOnClickListener {
            requestPinWidget()
        }

        handleIntent(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleIntent(intent)
    }

    private fun handleIntent(intent: Intent) {
        val uri = intent.data
        if (uri != null && uri.scheme == "dayglass" && uri.host == "bind") {
            val api = uri.getQueryParameter("api")
            val token = uri.getQueryParameter("token")
            if (!api.isNullOrBlank() && !token.isNullOrBlank()) {
                WidgetPrefs.saveBinding(this, api, token)
                WidgetSyncWorker.enqueuePeriodic(this)
                WidgetSyncWorker.enqueueImmediate(this)
                statusText.text = "Аккаунт привязан! Добавь виджет на экран — дальше бот всё делает сам."
                requestPinWidget()
                return
            }
        }
        if (WidgetPrefs.getEndpoint(this) != null) {
            statusText.text = "Виджет подключён и обновляется автоматически."
            WidgetSyncWorker.enqueueImmediate(this)
        }
    }

    private fun requestPinWidget() {
        val mgr = AppWidgetManager.getInstance(this)
        val provider = ComponentName(this, ScheduleWidgetProvider::class.java)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && mgr.isRequestPinAppWidgetSupported) {
            mgr.requestPinAppWidget(provider, null, null)
        } else {
            Toast.makeText(this, "Добавь виджет DayGlass через долгий тап на рабочем столе", Toast.LENGTH_LONG).show()
        }
    }
}
