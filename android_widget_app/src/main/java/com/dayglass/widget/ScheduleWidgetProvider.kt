package com.dayglass.widget

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.view.View
import android.widget.RemoteViews
import org.json.JSONObject

class ScheduleWidgetProvider : AppWidgetProvider() {

    override fun onUpdate(context: Context, appWidgetManager: AppWidgetManager, appWidgetIds: IntArray) {
        WidgetSyncWorker.enqueuePeriodic(context)
        WidgetSyncWorker.enqueueImmediate(context)
        for (id in appWidgetIds) {
            updateWidgetView(context, appWidgetManager, id)
        }
    }

    override fun onReceive(context: Context, intent: Intent) {
        super.onReceive(context, intent)
        if (intent.action == ACTION_REFRESH) {
            WidgetSyncWorker.enqueueImmediate(context)
        }
    }

    companion object {
        const val ACTION_REFRESH = "com.dayglass.widget.ACTION_REFRESH"

        fun refreshAllWidgets(context: Context) {
            val mgr = AppWidgetManager.getInstance(context)
            val ids = mgr.getAppWidgetIds(ComponentName(context, ScheduleWidgetProvider::class.java))
            for (id in ids) {
                updateWidgetView(context, mgr, id)
            }
        }

        fun updateWidgetView(context: Context, mgr: AppWidgetManager, widgetId: Int) {
            val views = RemoteViews(context.packageName, R.layout.widget_schedule)

            // Tap header to force refresh immediately
            val refreshIntent = Intent(context, ScheduleWidgetProvider::class.java).apply {
                action = ACTION_REFRESH
            }
            val pi = PendingIntent.getBroadcast(
                context, 0, refreshIntent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )
            views.setOnClickPendingIntent(R.id.widgetHeader, pi)

            val raw = WidgetPrefs.getCache(context)
            if (raw.isNullOrBlank()) {
                views.setTextViewText(R.id.tvDayLabel, "DayGlass")
                views.setTextViewText(R.id.tvLessonsBody, "Привяжи виджет в Telegram-боте")
                mgr.updateAppWidget(widgetId, views)
                return
            }

            try {
                val root = JSONObject(raw)
                val meta = root.getJSONObject("meta")
                val status = root.getJSONObject("status")
                val theme = root.getJSONObject("theme")
                val palette = theme.getJSONObject("palette")
                val lessons = root.getJSONArray("lessons")

                val accent = safeColor(theme.optString("accent", "#4DA3FF"), Color.parseColor("#4DA3FF"))
                val textColor = safeColor(palette.optString("text", "#F5F7FA"), Color.WHITE)
                val showRooms = theme.optBoolean("show_rooms", true)
                val showTimes = theme.optBoolean("show_times", true)

                views.setTextViewText(R.id.tvDayLabel, meta.optString("day_label", "Расписание"))
                views.setTextColor(R.id.tvDayLabel, textColor)

                val cd = root.optJSONObject("countdown")
                val badge = if (cd != null && cd.optString("text").isNotBlank()) {
                    cd.optString("text")
                } else {
                    status.optString("headline", "")
                }
                views.setTextViewText(R.id.tvBadge, badge)
                views.setTextColor(R.id.tvBadge, accent)

                val note = meta.optString("note", "")
                if (note.isNotBlank()) {
                    views.setViewVisibility(R.id.tvNote, View.VISIBLE)
                    views.setTextViewText(R.id.tvNote, "Замена: $note")
                } else {
                    views.setViewVisibility(R.id.tvNote, View.GONE)
                }

                val sb = StringBuilder()
                val limit = minOf(lessons.length(), 7)
                for (i in 0 until limit) {
                    val l = lessons.getJSONObject(i)
                    val curMark = if (l.optBoolean("is_current", false)) "● " else ""
                    val num = l.optInt("num", i + 1)
                    val name = l.optString("name", "")
                    val room = if (showRooms && l.optString("room").isNotBlank()) " · ${l.optString("room")}" else ""
                    val start = if (showTimes && l.optString("start").isNotBlank()) "  ${l.optString("start")}" else ""
                    sb.append("$curMark$num. $name$room$start")
                    if (i < limit - 1) sb.append("\n")
                }
                views.setTextViewText(
                    R.id.tvLessonsBody,
                    if (sb.isEmpty()) "Уроков нет — можно отдыхать" else sb.toString()
                )
                views.setTextColor(R.id.tvLessonsBody, textColor)
            } catch (_: Exception) {
                views.setTextViewText(R.id.tvLessonsBody, "Ошибка чтения расписания")
            }

            mgr.updateAppWidget(widgetId, views)
        }

        private fun safeColor(hex: String, fallback: Int): Int =
            try { Color.parseColor(hex) } catch (_: Exception) { fallback }
    }
}
