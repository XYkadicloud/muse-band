package com.museband.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SyncReducerTest {
    private fun reduce(vararg events: SyncEvent): SyncUiState {
        var state = SyncUiState()
        for (event in events) {
            state = SyncReducer.reduce(state, event)
        }
        return state
    }

    @Test
    fun serviceAndConnectionStateMachine() {
        var state = SyncReducer.reduce(
            SyncUiState(),
            SyncEvent.ServiceChanged(true),
        )
        assertTrue(state.serviceRunning)

        state = SyncReducer.reduce(
            state,
            SyncEvent.ConnectionChanged(
                ConnectionStatus(state = ConnectionState.CONNECTING, transport = "xms"),
            ),
        )
        assertEquals(ConnectionState.CONNECTING, state.connection.state)

        state = SyncReducer.reduce(
            state,
            SyncEvent.ConnectionChanged(
                ConnectionStatus(state = ConnectionState.CONNECTED, transport = "xms"),
            ),
        )
        assertEquals(ConnectionState.CONNECTED, state.connection.state)

        state = SyncReducer.reduce(
            state,
            SyncEvent.BridgeState(true, null),
        )
        assertTrue(state.bridgeReady)

        state = SyncReducer.reduce(
            state,
            SyncEvent.ServiceChanged(false),
        )
        assertFalse(state.serviceRunning)
        assertEquals(ConnectionState.DISCONNECTED, state.connection.state)
        assertFalse(state.bridgeReady)
    }

    @Test
    fun pairingAndThemeAndAssistantMeta() {
        val state = reduce(
            SyncEvent.PairingChanged(true, "已配对/已连接"),
            SyncEvent.ThemeColorChanged("#123456"),
            SyncEvent.AssistantMeta(name = "Muse", avatarRev = "rev7", themeRevision = "rev3"),
        )
        assertTrue(state.pairing.paired)
        assertEquals("已配对/已连接", state.pairing.label)
        assertEquals("#123456", state.themeColor)
        assertEquals("Muse", state.assistantName)
        assertEquals("rev7", state.avatarRev)
        assertEquals("rev3", state.themeRevision)
    }

    @Test
    fun pairingUpdatedCarriesBleAndTokenState() {
        val state = reduce(
            SyncEvent.PairingUpdated(
                PairingStatus(
                    paired = false,
                    label = "未配对",
                    bleName = "MuseGadget1A2B3C",
                    hasSdkToken = true,
                    busy = true,
                    detail = "广播中",
                ),
            ),
        )
        assertEquals("MuseGadget1A2B3C", state.pairing.bleName)
        assertTrue(state.pairing.hasSdkToken)
        assertTrue(state.pairing.busy)
        assertEquals("广播中", state.pairing.detail)
    }

    @Test
    fun approvalsAreIdempotentAndResolvable() {
        val req = ApprovalRequest(id = "ap-1", title = "运行命令", options = listOf("allow", "deny"))
        var state = reduce(
            SyncEvent.ApprovalRequested(req),
            SyncEvent.ApprovalRequested(req.copy(title = "运行命令 v2")),
        )
        assertEquals(1, state.pendingApprovals.size)
        assertEquals("运行命令 v2", state.pendingApprovals[0].title)

        state = SyncReducer.reduce(state, SyncEvent.ApprovalResolved("ap-1"))
        assertTrue(state.pendingApprovals.isEmpty())
    }

    @Test
    fun activityLogCapsAtMaxAndTracksLastActivity() {
        var state = SyncUiState()
        for (i in 1..(SyncReducer.MAX_LOGS + 25)) {
            state = SyncReducer.reduce(
                state,
                SyncEvent.Activity(
                    ActivityLogEntry(
                        timestamp = i.toLong(),
                        direction = if (i % 2 == 0) "out" else "in",
                        type = "t$i",
                        bytes = i,
                        latencyMs = 1L,
                    ),
                ),
            )
        }
        assertEquals(SyncReducer.MAX_LOGS, state.logs.size)
        assertEquals("t26", state.logs.first().type)
        assertEquals((SyncReducer.MAX_LOGS + 25).toLong(), state.connection.lastActivityAt ?: -1L)

        state = SyncReducer.reduce(state, SyncEvent.LogsCleared)
        assertTrue(state.logs.isEmpty())
    }

    @Test
    fun activityLogFilterAndClear() {
        var state = reduce(
            SyncEvent.Activity(ActivityLogEntry(1, "in", "hello", 10)),
            SyncEvent.Activity(ActivityLogEntry(2, "out", "chat", 20)),
            SyncEvent.Activity(ActivityLogEntry(3, "in", "ack", 5)),
            SyncEvent.Activity(ActivityLogEntry(4, "sys", "service", 0)),
        )
        state = SyncReducer.reduce(state, SyncEvent.LogFilterChanged("in"))
        assertEquals(listOf("hello", "ack"), state.filteredLogs.map { it.type })
        state = SyncReducer.reduce(state, SyncEvent.LogFilterChanged("out"))
        assertEquals(listOf("chat"), state.filteredLogs.map { it.type })
        state = SyncReducer.reduce(state, SyncEvent.LogFilterChanged("all"))
        assertEquals(4, state.filteredLogs.size)
    }

    @Test
    fun diagnosticsUpdateAndLocalLoopback() {
        val events = listOf(SanitizedEvent("out", "hello", 12, 3L))
        val state = reduce(
            SyncEvent.DiagnosticsUpdated(events),
            SyncEvent.LocalLoopbackChanged(true),
        )
        assertEquals(events, state.diagnostics)
        assertTrue(state.localLoopback)
    }
}
