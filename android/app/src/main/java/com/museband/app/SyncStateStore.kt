package com.museband.app

import com.museband.app.core.SyncEvent
import com.museband.app.core.SyncReducer
import com.museband.app.core.SyncUiState
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update

/** 进程内状态仓库：前台服务写入，Miuix UI 订阅。 */
object SyncStateStore {
    private val _state = MutableStateFlow(SyncUiState())
    val state: StateFlow<SyncUiState> = _state.asStateFlow()

    fun dispatch(event: SyncEvent) {
        _state.update { SyncReducer.reduce(it, event) }
    }

    fun setState(transform: (SyncUiState) -> SyncUiState) {
        _state.update(transform)
    }

    fun current(): SyncUiState = _state.value
}
