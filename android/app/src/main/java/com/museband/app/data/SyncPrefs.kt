package com.museband.app.data

import android.content.Context
import com.museband.app.core.ThemeColorValidator

/**
 * 仅保存非敏感 UI 设置（主题色等）。
 * token / 密钥不写入 SharedPreferences，也不进日志。
 */
class SyncPrefs(context: Context) {
    private val prefs = context.applicationContext
        .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    var themeColor: String
        get() = prefs.getString(KEY_THEME_COLOR, DEFAULT_THEME) ?: DEFAULT_THEME
        set(value) {
            prefs.edit().putString(KEY_THEME_COLOR, value).apply()
        }

    fun saveThemeColor(input: String): String? {
        val normalized = ThemeColorValidator.normalize(input) ?: return null
        themeColor = normalized
        return normalized
    }

    companion object {
        const val PREFS_NAME = "muse_sync_prefs"
        const val KEY_THEME_COLOR = "theme_color"
        const val DEFAULT_THEME = "#3482ff"
    }
}
