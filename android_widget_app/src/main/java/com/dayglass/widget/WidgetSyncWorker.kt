package com.dayglass.widget

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import okhttp3.OkHttpClient
import okhttp3.Request
import java.util.concurrent.TimeUnit

class WidgetSyncWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result {
        val url = WidgetPrefs.getEndpoint(applicationContext) ?: return Result.success()
        return try {
            val client = OkHttpClient.Builder()
                .connectTimeout(15, TimeUnit.SECONDS)
                .readTimeout(15, TimeUnit.SECONDS)
                .followRedirects(true)
                .build()
            val req = Request.Builder()
                .url(url)
                .header("User-Agent", "DayGlass-Android/1.0")
                .header("Cache-Control", "no-cache")
                .build()
            client.newCall(req).execute().use { resp ->
                if (resp.isSuccessful) {
                    val body = resp.body?.string()
                    if (!body.isNullOrBlank()) {
                        WidgetPrefs.saveCache(applicationContext, body)
                        ScheduleWidgetProvider.refreshAllWidgets(applicationContext)
                        return Result.success()
                    }
                    WidgetPrefs.saveError(applicationContext, "Пустой ответ сервера")
                } else {
                    WidgetPrefs.saveError(applicationContext, "Ошибка сервера: HTTP ${resp.code}")
                }
            }
            Result.retry()
        } catch (exc: Exception) {
            WidgetPrefs.saveError(applicationContext, "Нет связи: ${exc.localizedMessage ?: exc.javaClass.simpleName}")
            Result.retry()
        }
    }

    companion object {
        fun enqueuePeriodic(ctx: Context) {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()
            val req = PeriodicWorkRequestBuilder<WidgetSyncWorker>(30, TimeUnit.MINUTES)
                .setConstraints(constraints)
                .build()
            WorkManager.getInstance(ctx).enqueueUniquePeriodicWork(
                "dayglass_sync",
                ExistingPeriodicWorkPolicy.KEEP,
                req
            )
        }

        fun enqueueImmediate(ctx: Context) {
            val req = OneTimeWorkRequestBuilder<WidgetSyncWorker>().build()
            WorkManager.getInstance(ctx).enqueue(req)
        }
    }
}
