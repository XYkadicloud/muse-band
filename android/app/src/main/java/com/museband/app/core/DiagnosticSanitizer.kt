package com.museband.app.core

/** 脱敏后的诊断事件：只允许方向 / 类型 / 字节 / 时延四个白名单字段。 */
data class SanitizedEvent(
    val direction: String,
    val type: String,
    val bytes: Int,
    val latencyMs: Long?,
)

/**
 * 诊断 JSON 脱敏与格式化（纯 Kotlin，便于 JVM 单测）。
 *
 * 不解析、不保留聊天正文、批准详情、头像 base64、token 等任何非白名单字段；
 * 即使原始 diagnostics JSON 里混入这些字段，也不会进入 [SanitizedEvent] 或格式化文本。
 */
object DiagnosticSanitizer {
    private const val MAX_EVENTS = 60
    private const val MAX_BYTES = 10_000_000
    private const val MAX_LATENCY_MS = 600_000L

    private val DIRECTION_RE = Regex("\"(?:direction|dir)\"\\s*:\\s*\"([^\"]{0,32})\"")
    private val TYPE_RE = Regex("\"type\"\\s*:\\s*\"([^\"]{0,80})\"")
    private val BYTES_RE = Regex("\"bytes\"\\s*:\\s*(-?\\d{1,12})")
    private val LATENCY_SNAKE_RE = Regex("\"latency_ms\"\\s*:\\s*(-?\\d{1,12})")
    private val LATENCY_CAMEL_RE = Regex("\"latencyMs\"\\s*:\\s*(-?\\d{1,12})")
    private val OBJECT_RE = Regex("\\{[^{}]*\\}")

    fun sanitizeEventJson(objectJson: String): SanitizedEvent? {
        val direction = DIRECTION_RE.find(objectJson)?.groupValues?.getOrNull(1)
        val type = TYPE_RE.find(objectJson)?.groupValues?.getOrNull(1)
        val bytes = BYTES_RE.find(objectJson)?.groupValues?.getOrNull(1)?.toLongOrNull()
        val latency = (LATENCY_SNAKE_RE.find(objectJson)?.groupValues?.getOrNull(1)
            ?: LATENCY_CAMEL_RE.find(objectJson)?.groupValues?.getOrNull(1))?.toLongOrNull()

        if (direction == null && type == null && bytes == null && latency == null) return null

        return SanitizedEvent(
            direction = normalizeDirection(direction ?: "sys"),
            type = sanitizeType(type ?: "event"),
            bytes = (bytes ?: 0L).coerceIn(0L, MAX_BYTES.toLong()).toInt(),
            latencyMs = latency?.coerceIn(0L, MAX_LATENCY_MS),
        )
    }

    /** 从 bridge diagnostics() 返回的 JSON 中提取并脱敏事件列表，最多保留最近 [maxEvents] 条。 */
    fun sanitizeDiagnosticsJson(json: String, maxEvents: Int = MAX_EVENTS): List<SanitizedEvent> {
        if (json.isBlank()) return emptyList()
        val out = ArrayList<SanitizedEvent>()
        for (match in OBJECT_RE.findAll(json)) {
            val event = sanitizeEventJson(match.value) ?: continue
            out.add(event)
        }
        val limit = maxEvents.coerceAtLeast(0)
        if (limit == 0) return emptyList()
        return out.takeLast(limit)
    }

    fun formatLine(event: SanitizedEvent): String {
        val dir = when (event.direction) {
            "out" -> "TX"
            "in" -> "RX"
            else -> "SYS"
        }
        val latency = event.latencyMs?.let { " · ${it}ms" } ?: ""
        return "$dir · ${event.type} · ${event.bytes}B$latency"
    }

    private fun normalizeDirection(raw: String): String {
        val v = raw.trim().lowercase()
        return when (v) {
            "out", "tx", "send", "sent", "up", "上行" -> "out"
            "in", "rx", "recv", "receive", "received", "down", "下行" -> "in"
            else -> "sys"
        }
    }

    private fun sanitizeType(raw: String): String {
        val cleaned = raw.trim().filter { it.isLetterOrDigit() || it == '_' || it == '-' || it == '.' }
            .take(40)
        return cleaned.ifEmpty { "event" }
    }
}
