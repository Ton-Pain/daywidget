package com.dayglass.widget

import android.appwidget.AppWidgetManager
import android.content.ComponentName
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity

class MainActivity : AppCompatActivity() {

    private lateinit var statusText: TextView
    private lateinit var linkInput: EditText

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        statusText = findViewById(R.id.statusText)
        linkInput = findViewById(R.id.manualLinkInput)

        findViewById<Button>(R.id.pinWidgetBtn).setOnClickListener {
            requestPinWidget()
        }

        findViewById<Button>(R.id.manualBindBtn).setOnClickListener {
            val raw = linkInput.text?.toString().orEmpty()
            if (WidgetPrefs.saveFromInput(this, raw)) {
                WidgetSyncWorker.enqueuePeriodic(this)
                WidgetSyncWorker.enqueueImmediate(this)
                statusText.text = "Ссылка сохранена! Загружаю расписание..."
                requestPinWidget()
            } else {
                Toast.makeText(this, "Вставь JSON-ссылку из вкладки «Телефон» в боте", Toast.LENGTH_LONG).show()
            }
        }

        handleIntent(intent)
    }

    override fun onNewIntent(intent: Intent?) {
        super.onNewIntent(intent)
        if (intent != null) handleIntent(intent)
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
        val endpoint = WidgetPrefs.getEndpoint(this)
        val lastErr = WidgetPrefs.getError(this)
        if (endpoint != null) {
            statusText.text = if (!lastErr.isNullOrBlank()) {
                "Подключено, но последняя синхронизация не удалась: $lastErr"
            } else {
                "Виджет подключён и обновляется автоматически."
            }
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
