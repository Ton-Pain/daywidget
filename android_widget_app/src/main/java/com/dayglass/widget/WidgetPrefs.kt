package com.dayglass.widget

import android.content.Context

object WidgetPrefs {
    private const val PREFS = "dayglass_prefs"
    private const val KEY_API = "api_url"
    private const val KEY_TOKEN = "widget_token"
    private const val KEY_CACHE = "cached_json"

    fun saveBinding(ctx: Context, apiUrl: String, token: String) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString(KEY_API, apiUrl.trimEnd('/'))
            .putString(KEY_TOKEN, token)
            .apply()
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
            .apply()
    }

    fun getCache(ctx: Context): String? =
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY_CACHE, null)
}
