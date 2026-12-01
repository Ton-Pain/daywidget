package com.dayglass.widget

import android.content.Context
import android.net.Uri

object WidgetPrefs {
    private const val PREFS = "dayglass_prefs"
    private const val KEY_API = "api_url"
    private const val KEY_TOKEN = "widget_token"
    private const val KEY_CACHE = "cached_json"
    private const val KEY_ERROR = "last_error"

    fun saveBinding(ctx: Context, apiUrl: String, token: String) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString(KEY_API, apiUrl.trim().trimEnd('/'))
            .putString(KEY_TOKEN, token.trim())
            .remove(KEY_ERROR)
            .apply()
    }

    fun saveFromInput(ctx: Context, rawInput: String): Boolean {
        val text = rawInput.trim()
        if (text.isBlank()) return false

        if (text.startsWith("dayglass://", ignoreCase = true)) {
            val uri = Uri.parse(text)
            val api = uri.getQueryParameter("api")
            val token = uri.getQueryParameter("token")
            if (!api.isNullOrBlank() && !token.isNullOrBlank()) {
                saveBinding(ctx, api, token)
                return true
            }
            return false
        }

        val match = Regex("^(https?://[^/]+(?::\\d+)?)/w/([^/?#]+)(?:/json)?/?$", RegexOption.IGNORE_CASE)
            .find(text)
        if (match != null) {
            saveBinding(ctx, match.groupValues[1], match.groupValues[2])
            return true
        }
        return false
    }

    fun getEndpoint(ctx: Context): String? {
        val sp = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val api = sp.getString(KEY_API, null) ?: return null
        val token = sp.getString(KEY_TOKEN, null) ?: return null
        return "$api/w/$token/json"
    }

    fun saveCache(ctx: Context, json: String) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString(KEY_CACHE, json)
            .remove(KEY_ERROR)
            .apply()
    }

    fun getCache(ctx: Context): String? =
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY_CACHE, null)

    fun saveError(ctx: Context, err: String?) {
        val ed = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
        if (err.isNullOrBlank()) ed.remove(KEY_ERROR) else ed.putString(KEY_ERROR, err)
        ed.apply()
    }

    fun getError(ctx: Context): String? =
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY_ERROR, null)
}
