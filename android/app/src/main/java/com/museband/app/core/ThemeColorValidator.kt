package com.museband.app.core

/**
 * 主题色校验（纯 Kotlin，便于 JVM 单测）。
 * 只接受 #rrggbb，统一规范为小写。
 */
object ThemeColorValidator {
    private val HEX = Regex("^#[0-9a-fA-F]{6}$")

    val PRESETS: List<String> = listOf(
        "#3482ff",
        "#36d167",
        "#7c4dff",
        "#ffb21d",
        "#ff5722",
        "#e91e63",
        "#00bcd4",
    )

    fun normalize(input: String): String? {
        val trimmed = input.trim()
        if (!HEX.matches(trimmed)) return null
        return trimmed.lowercase()
    }

    fun isValid(input: String): Boolean = normalize(input) != null
}
