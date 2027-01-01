package com.museband.app.core

sealed interface SyncEvent {
    data class ServiceChanged(val running: Boolean) : SyncEvent
    data class ConnectionChanged(val status: ConnectionStatus) : SyncEvent
    data class PairingChanged(val paired: Boolean, val label: String) : SyncEvent
    data class PairingUpdated(val pairing: PairingStatus) : SyncEvent
    data class BridgeState(val ready: Boolean, val error: String? = null) : SyncEvent
    data class Activity(val entry: ActivityLogEntry) : SyncEvent
    data class ApprovalRequested(val approval: ApprovalRequest) : SyncEvent
    data class ApprovalResolved(val approvalId: String) : SyncEvent
    data class ThemeColorChanged(val color: String) : SyncEvent
    data class AssistantMeta(
        val name: String = "",
        val avatarRev: String = "",
        val themeRevision: String = "",
    ) : SyncEvent
    data class LogFilterChanged(val filter: String) : SyncEvent
    data class DiagnosticsUpdated(val events: List<SanitizedEvent>) : SyncEvent
    data class LocalLoopbackChanged(val enabled: Boolean) : SyncEvent
    data class BatteryHintShown(val shown: Boolean = true) : SyncEvent
    data object LogsCleared : SyncEvent
}

object SyncReducer {
    const val MAX_LOGS = 200

    fun reduce(state: SyncUiState, event: SyncEvent): SyncUiState = when (event) {
        is SyncEvent.ServiceChanged -> state.copy(
            serviceRunning = event.running,
            connection = if (!event.running) {
                state.connection.copy(state = ConnectionState.DISCONNECTED, detail = "服务已停止")
            } else {
                state.connection
            },
            bridgeReady = if (!event.running) false else state.bridgeReady,
        )

        is SyncEvent.ConnectionChanged -> state.copy(connection = event.status)

        is SyncEvent.PairingChanged -> state.copy(
            pairing = state.pairing.copy(paired = event.paired, label = event.label),
        )

        is SyncEvent.PairingUpdated -> state.copy(pairing = event.pairing)

        is SyncEvent.BridgeState -> state.copy(
            bridgeReady = event.ready,
            bridgeError = event.error,
        )

        is SyncEvent.Activity -> {
            val next = (state.logs + event.entry).takeLast(MAX_LOGS)
            state.copy(
                logs = next,
                connection = state.connection.copy(lastActivityAt = event.entry.timestamp),
            )
        }

        is SyncEvent.ApprovalRequested -> {
            val others = state.pendingApprovals.filterNot { it.id == event.approval.id }
            state.copy(pendingApprovals = others + event.approval)
        }

        is SyncEvent.ApprovalResolved -> state.copy(
            pendingApprovals = state.pendingApprovals.filterNot { it.id == event.approvalId },
        )

        is SyncEvent.ThemeColorChanged -> state.copy(themeColor = event.color)

        is SyncEvent.AssistantMeta -> state.copy(
            assistantName = event.name.ifEmpty { state.assistantName },
            avatarRev = event.avatarRev.ifEmpty { state.avatarRev },
            themeRevision = event.themeRevision.ifEmpty { state.themeRevision },
        )

        is SyncEvent.LogFilterChanged -> state.copy(logFilter = event.filter)

        is SyncEvent.DiagnosticsUpdated -> state.copy(diagnostics = event.events)

        is SyncEvent.LocalLoopbackChanged -> state.copy(localLoopback = event.enabled)

        is SyncEvent.BatteryHintShown -> state.copy(batteryHintShown = event.shown)

        SyncEvent.LogsCleared -> state.copy(logs = emptyList())
    }
}
