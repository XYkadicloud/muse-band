package com.museband.app.bluetooth

/**
 * Pure mapping from upstream setup status/error codes (musegadget `ble_setup`)
 * to short user-facing Chinese messages. No Android imports so it runs in JVM tests.
 */
object PairingMessages {
    const val UNKNOWN = "配对状态更新"

    private val MESSAGES: Map<String, String> = mapOf(
        "pairing_confirmed" to "手机已确认配对，正在写入凭证",
        "auth_ok" to "配对完成，已通过认证",
        "wifi_connecting" to "手环正在连接 Wi-Fi",
        "wifi_connected" to "手环已连接 Wi-Fi",
        "wifi_failed" to "手环连接 Wi-Fi 失败",
        "error_encryption_required" to "配对尚未加密，请重新确认配对",
        "error_pairing_invalid_hello" to "配对握手无效，请重试",
        "error_pairing_unavailable" to "配对服务暂不可用",
        "error_pairing_decrypt" to "配对数据解密失败，请重试",
        "error_pairing_confirm_required" to "请在手机上确认配对",
        "error_invalid_command" to "配对指令无效",
        "error_invalid_host" to "配对主机信息无效",
        "error_missing_credentials" to "缺少 Wi-Fi 凭证",
        "error_unknown_action" to "未知的配对操作",
    )

    /** Map a raw status/error code to a user-facing message; unknown codes fall back safely. */
    fun describe(code: String?): String {
        val key = code?.trim()?.lowercase().orEmpty()
        if (key.isEmpty()) return UNKNOWN
        return MESSAGES[key] ?: "配对状态：$key"
    }

    /** True for terminal errors that should end the pairing UI with a failure. */
    fun isError(code: String?): Boolean {
        val key = code?.trim()?.lowercase().orEmpty()
        return key.startsWith("error_") || key == "wifi_failed"
    }

    /** True when pairing reached a successful end state. */
    fun isSuccess(code: String?): Boolean {
        val key = code?.trim()?.lowercase().orEmpty()
        return key == "auth_ok" || key == "pairing_confirmed"
    }

    /** Extract status from a Python event JSON string (very small, dependency-free). */
    fun statusFromEventJson(json: String?): String? {
        if (json.isNullOrBlank()) return null
        val match = Regex("\"(?:status|type|code|event)\"\\s*:\\s*\"([^\"]+)\"").find(json) ?: return null
        return match.groupValues[1]
    }
}
