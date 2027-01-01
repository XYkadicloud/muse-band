package com.museband.app.core

enum class ConnectionState(val label: String) {
    DISCONNECTED("未连接"),
    CONNECTING("连接中"),
    CONNECTED("已连接"),
    ERROR("异常"),
}

data class ConnectionStatus(
    val state: ConnectionState = ConnectionState.DISCONNECTED,
    val transport: String = "未检测",
    val detail: String = "",
    val sdkMode: String = "",
    val stats: String = "",
    val lastActivityAt: Long? = null,
)

data class PairingStatus(
    val paired: Boolean = false,
    val label: String = "未配对",
    val bleName: String = "",
    val hasSdkToken: Boolean = false,
    val busy: Boolean = false,
    val detail: String = "",
)

data class ApprovalRequest(
    val id: String,
    val title: String,
    val detail: String = "",
    val options: List<String> = listOf("allow", "deny"),
    val receivedAt: Long = 0L,
)

data class ActivityLogEntry(
    val timestamp: Long,
    val direction: String,
    val type: String,
    val bytes: Int,
    val latencyMs: Long? = null,
    val note: String = "",
)

data class SyncUiState(
    val serviceRunning: Boolean = false,
    val connection: ConnectionStatus = ConnectionStatus(),
    val pairing: PairingStatus = PairingStatus(),
    val themeColor: String = "#3482ff",
    val assistantName: String = "",
    val avatarRev: String = "",
    val themeRevision: String = "",
    val pendingApprovals: List<ApprovalRequest> = emptyList(),
    val logs: List<ActivityLogEntry> = emptyList(),
    val logFilter: String = "all",
    val diagnostics: List<SanitizedEvent> = emptyList(),
    val bridgeReady: Boolean = false,
    val bridgeError: String? = null,
    val localLoopback: Boolean = false,
    val batteryHintShown: Boolean = false,
) {
    val filteredLogs: List<ActivityLogEntry>
        get() = when (logFilter) {
            "in" -> logs.filter { it.direction == "in" }
            "out" -> logs.filter { it.direction == "out" }
            else -> logs
        }
}
