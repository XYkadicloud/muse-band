package com.museband.app.service

import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.Manifest
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.util.Log
import com.museband.app.SyncStateStore
import com.museband.app.bluetooth.BleTransport
import com.museband.app.bridge.PythonBridge
import com.museband.app.core.ActivityLogEntry
import com.museband.app.core.ApprovalRequest
import com.museband.app.core.ConnectionState
import com.museband.app.core.ConnectionStatus
import com.museband.app.core.DiagnosticSanitizer
import com.museband.app.core.SyncEvent
import com.museband.app.core.SyncUiState
import com.museband.app.data.SyncPrefs
import com.museband.app.notification.ApprovalNotifier
import com.museband.app.notification.NotificationHelper
import com.museband.app.transport.InterconnectTransport
import com.museband.app.transport.LocalLoopbackTransport
import com.museband.app.transport.TransportFactory
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.util.Collections
import java.util.concurrent.atomic.AtomicBoolean

/**
 * 前台服务：保活 Python SDK 核心 + interconnect 传输桥 + 通知。
 *
 * 所有 Python 调用都经 PythonBridge 动态调用并容错，桥接/传输未就绪时服务保持运行、
 * UI 显示未连接，不会崩溃。
 */
class SyncForegroundService : Service() {
    private lateinit var prefs: SyncPrefs
    private lateinit var bridge: PythonBridge
    private lateinit var notificationHelper: NotificationHelper
    private lateinit var approvalNotifier: ApprovalNotifier

    private var transport: InterconnectTransport? = null
    private var bleTransport: BleTransport? = null
    private var pairingJob: Job? = null
    @Volatile private var pairingStopRequested = false
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val started = AtomicBoolean(false)
    private var currentStatusLine: String = "启动中"
    private var lastAppliedTheme: String? = null
    private val locallyResolvedApprovals: MutableSet<String> =
        Collections.synchronizedSet(mutableSetOf<String>())

    override fun onCreate() {
        super.onCreate()
        prefs = SyncPrefs(this)
        bridge = PythonBridge(this)
        notificationHelper = NotificationHelper(this)
        approvalNotifier = ApprovalNotifier(this)
        notificationHelper.createChannels()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val safeIntent = intent
        val action = safeIntent?.action
        if (action == ACTION_STOP) {
            stopSelfSafely()
            return START_NOT_STICKY
        }

        if (action == ACTION_STOP_PAIRING) {
            promoteToForeground("同步服务运行中")
            handleStopPairing()
            return START_STICKY
        }

        // 任何 startForegroundService() 请求都必须在 5 秒内进入前台
        promoteToForeground(
            when (action) {
                ACTION_APPROVAL -> "处理批准结果"
                ACTION_START_PAIRING -> "BLE 配对中"
                else -> "同步服务运行中"
            },
        )

        if (started.compareAndSet(false, true)) {
            startSync()
        }

        when (action) {
            ACTION_START_PAIRING -> handleStartPairing(safeIntent)
            ACTION_APPROVAL -> handleApprovalIntent(safeIntent)
            ACTION_APPLY_THEME -> {
                val color = safeIntent?.getStringExtra(EXTRA_THEME_COLOR)
                if (!color.isNullOrBlank()) {
                    scope.launch {
                        if (bridge.setThemeColor(color)) {
                            lastAppliedTheme = color
                            SyncStateStore.dispatch(SyncEvent.ThemeColorChanged(color))
                        }
                    }
                }
            }
            else -> Unit
        }
        return START_STICKY
    }

    private fun handleApprovalIntent(intent: Intent?) {
        val safeIntent = intent ?: return
        val id = safeIntent.getStringExtra(EXTRA_APPROVAL_ID) ?: return
        if (id.isBlank()) return
        val decision = safeIntent.getStringExtra(EXTRA_DECISION) ?: "deny"
        scope.launch {
            var waited = 0
            while (waited < 40 && !bridge.isReady()) {
                delay(250)
                waited++
            }
            locallyResolvedApprovals.add(id)
            val ok = bridge.submitApproval(id, decision)
            approvalNotifier.cancelApproval(id)
            SyncStateStore.dispatch(SyncEvent.ApprovalResolved(id))
            appendLog(
                direction = "sys",
                type = "approval",
                bytes = 0,
                latencyMs = null,
                note = if (ok) "已提交批准结果" else "批准结果提交失败（桥接未就绪）",
            )
        }
    }

    private fun hasBlePermissions(): Boolean {
        val required = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            listOf(Manifest.permission.BLUETOOTH_ADVERTISE, Manifest.permission.BLUETOOTH_CONNECT)
        } else {
            listOf(Manifest.permission.BLUETOOTH, Manifest.permission.BLUETOOTH_ADMIN)
        }
        return required.all {
            ContextCompat.checkSelfPermission(this, it) == PackageManager.PERMISSION_GRANTED
        }
    }

    private fun updatePairing(
        busy: Boolean? = null,
        paired: Boolean? = null,
        label: String? = null,
        bleName: String? = null,
        hasSdkToken: Boolean? = null,
        detail: String? = null,
    ) {
        SyncStateStore.setState { cur ->
            val p = cur.pairing
            cur.copy(
                pairing = p.copy(
                    busy = busy ?: p.busy,
                    paired = paired ?: p.paired,
                    label = label ?: p.label,
                    bleName = bleName ?: p.bleName,
                    hasSdkToken = hasSdkToken ?: p.hasSdkToken,
                    detail = detail ?: p.detail,
                ),
            )
        }
    }

    private fun handleStartPairing(intent: Intent?) {
        val token = intent?.getStringExtra(EXTRA_SDK_TOKEN).orEmpty().trim()
        if (pairingJob?.isActive == true) return
        pairingStopRequested = false
        pairingJob = scope.launch {
            updatePairing(busy = true, detail = "正在准备 BLE 配对…")
            appendLog("sys", "pairing", 0, null, "开始 BLE 配对广播")
            try {
                var waited = 0
                while (!bridge.isReady() && waited < 80) {
                    delay(250)
                    waited++
                }
                if (!bridge.isReady()) {
                    updatePairing(busy = false, detail = "Python 桥接未就绪，无法配对")
                    return@launch
                }
                if (!hasBlePermissions()) {
                    updatePairing(busy = false, detail = "缺少蓝牙权限，请返回应用授权后重试")
                    return@launch
                }
                if (token.isNotEmpty() && !bridge.saveSdkToken(token)) {
                    updatePairing(busy = false, detail = "SDK Token 格式无效或保存失败")
                    return@launch
                }
                val bleName = bridge.bleName() ?: SyncStateStore.current().pairing.bleName
                if (bleName.isBlank()) {
                    updatePairing(busy = false, detail = "无法生成 BLE 名称")
                    return@launch
                }
                updatePairing(
                    busy = true,
                    bleName = bleName,
                    detail = "广播中：$bleName（在 Muse app → 设置 → 设备 → 添加设备中选择）",
                )
                val t = BleTransport()
                bleTransport = t
                var paired = false
                try {
                    t.open(this@SyncForegroundService, bleName)
                    paired = bridge.runPairing(t, token, PAIRING_WINDOW_SECONDS)
                } catch (e: Throwable) {
                    Log.w(TAG, "BLE pairing failed", e)
                    updatePairing(
                        busy = false,
                        detail = "BLE 配对失败：${e.message?.take(80) ?: e.javaClass.simpleName}",
                    )
                    return@launch
                } finally {
                    try {
                        t.shutdown()
                    } catch (_: Throwable) {
                    }
                    if (bleTransport === t) bleTransport = null
                }
                if (paired) {
                    appendLog("sys", "pairing", 0, null, "BLE 配对成功")
                    updatePairing(busy = false, paired = true, label = "已配对", detail = "配对成功，正在连接 Muse…")
                    bridge.refreshSdk()
                } else if (pairingStopRequested) {
                    appendLog("sys", "pairing", 0, null, "已停止 BLE 配对")
                    updatePairing(busy = false, detail = "已停止配对")
                } else {
                    appendLog("sys", "pairing", 0, null, "BLE 配对窗口结束（未完成）")
                    updatePairing(busy = false, detail = "配对窗口已结束（未完成）")
                }
                bridge.statusJson()?.let { applyStatusJson(it) }
            } catch (e: Throwable) {
                Log.w(TAG, "pairing flow failed", e)
                updatePairing(busy = false, detail = "配对异常：${e.javaClass.simpleName}")
            } finally {
                pairingStopRequested = false
            }
        }
    }

    private fun handleStopPairing() {
        pairingStopRequested = true
        val t = bleTransport
        bleTransport = null
        try {
            t?.shutdown()
        } catch (_: Throwable) {
        }
        updatePairing(busy = false, detail = "正在停止配对…")
        appendLog("sys", "pairing", 0, null, "请求停止 BLE 配对")
    }

    private fun promoteToForeground(status: String) {
        currentStatusLine = status
        try {
            val notification = notificationHelper.buildServiceNotification(status)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                startForeground(
                    NOTIFICATION_ID,
                    notification,
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE,
                )
            } else {
                startForeground(NOTIFICATION_ID, notification)
            }
        } catch (t: Throwable) {
            Log.w(TAG, "startForeground failed", t)
        }
        SyncStateStore.dispatch(SyncEvent.ServiceChanged(true))
    }

    private fun startSync() {
        val preferLoopback = SyncStateStore.current().localLoopback
        val chosen = TransportFactory.create(this, preferLoopback)
        transport = chosen

        SyncStateStore.dispatch(
            SyncEvent.ConnectionChanged(
                ConnectionStatus(
                    state = ConnectionState.CONNECTING,
                    transport = chosen.name,
                    detail = if (chosen.isAvailable()) "正在启动同步服务" else "未安装穿戴组件（真机未验收）",
                ),
            ),
        )
        appendLog("sys", "service", 0, null, "服务启动")

        scope.launch {
            val transportStarted = try {
                chosen.start(
                    onFrame = { frame -> handleIncomingFrame(frame) },
                    onState = { detail -> handleTransportState(detail) },
                )
            } catch (t: Throwable) {
                Log.w(TAG, "transport start failed", t)
                handleTransportState("传输启动异常：${t.javaClass.simpleName}")
                false
            }

            val bridgeOk = try {
                bridge.start(
                    onOutgoing = { frame -> handleOutgoingFrame(frame) },
                    onEvent = { eventJson -> handleBridgeEvent(eventJson) },
                )
            } catch (t: Throwable) {
                Log.w(TAG, "bridge start failed", t)
                false
            }

            if (!bridgeOk) {
                val err = bridge.lastError ?: "Python 桥接未就绪"
                SyncStateStore.dispatch(SyncEvent.BridgeState(false, err))
                appendLog("sys", "bridge", 0, null, "桥接不可用：${err.take(60)}")
            } else {
                val note = if (bridge.usingFakeFallback) bridge.lastError else null
                SyncStateStore.dispatch(SyncEvent.BridgeState(true, note))
                if (bridge.usingFakeFallback) {
                    appendLog("sys", "bridge", 0, null, "已降级 FakeSdk（真机 SDK 未安装）")
                }
                val color = prefs.themeColor
                if (bridge.setThemeColor(color)) {
                    lastAppliedTheme = color
                }
                SyncStateStore.dispatch(SyncEvent.ThemeColorChanged(color))
                if (transportStarted) {
                    bridge.onBandConnected()
                }
            }

            val connectionState = if (bridgeOk && transportStarted) {
                ConnectionState.CONNECTING
            } else {
                ConnectionState.DISCONNECTED
            }
            val detail = when {
                !bridgeOk -> "Python 桥接未就绪"
                !transportStarted -> "未连接：未安装穿戴组件（xms-wearable-lib 真机未验收）"
                chosen is LocalLoopbackTransport -> "本地回环调试中（无真实手环握手）"
                bridge.usingFakeFallback -> "FakeSdk 模式（真机 SDK 未验收）"
                else -> "同步服务已就绪"
            }
            SyncStateStore.setState { state ->
                state.copy(
                    connection = state.connection.copy(
                        state = connectionState,
                        transport = chosen.name,
                        detail = detail,
                    ),
                )
            }
            updateNotification()
            pollLoop()
        }
    }

    private suspend fun pollLoop() {
        while (currentCoroutineContext().isActive) {
            try {
                delay(1500)
                pollOnce()
            } catch (t: Throwable) {
                if (!currentCoroutineContext().isActive) break
                Log.w(TAG, "poll failed", t)
            }
        }
    }

    private fun pollOnce() {
        if (bridge.isReady()) {
            val status = bridge.statusJson()
            if (status != null) applyStatusJson(status)
            val diagnostics = bridge.diagnosticsJson()
            if (diagnostics != null) applyDiagnosticsJson(diagnostics)
            val events = bridge.drainEventsJson()
            if (events != null) handleEventsArray(events)

            val desired = prefs.themeColor
            if (desired != lastAppliedTheme && bridge.setThemeColor(desired)) {
                lastAppliedTheme = desired
                SyncStateStore.dispatch(SyncEvent.ThemeColorChanged(desired))
            }
        }
        updateNotification()
    }

    private fun applyStatusJson(json: String) {
        try {
            val obj = JSONObject(json)
            val connected = obj.optBoolean("connected", false) ||
                obj.optBoolean("bandConnected", false)
            val rawState = obj.optString("state", "")
            val sdkMode = obj.optString("sdkMode", "")
            val themeRevision = obj.optString("themeRevision", obj.optString("themeRev", ""))
            val avatarRev = obj.optString("avatarRev", "")
            val assistantName = obj.optString("assistantName", "")
            val stats = obj.optJSONObject("stats")?.toString()?.take(160) ?: ""

            SyncStateStore.dispatch(
                SyncEvent.AssistantMeta(
                    name = assistantName,
                    avatarRev = avatarRev,
                    themeRevision = themeRevision,
                ),
            )

            val transportAvailable = transport?.isAvailable() == true
            val state = when {
                connected && transportAvailable -> ConnectionState.CONNECTED
                rawState.contains("connect", ignoreCase = true) ||
                    rawState.contains("handshake", ignoreCase = true) -> ConnectionState.CONNECTING
                else -> ConnectionState.DISCONNECTED
            }
            SyncStateStore.setState { current ->
                current.copy(
                    connection = current.connection.copy(
                        state = if (transportAvailable) state else ConnectionState.DISCONNECTED,
                        sdkMode = sdkMode,
                        stats = stats,
                        detail = when {
                            !transportAvailable -> "未连接：未安装穿戴组件（xms-wearable-lib 真机未验收）"
                            transport is LocalLoopbackTransport && !connected -> "本地回环调试中（无真实手环握手）"
                            bridge.usingFakeFallback && connected -> "FakeSdk 模式（真机 SDK 未验收）"
                            else -> current.connection.detail
                        },
                    ),
                )
            }

            val pairingObj = obj.optJSONObject("pairing")
            if (pairingObj != null) {
                val paired = pairingObj.optBoolean("paired", false)
                val label = pairingObj.optString("label", if (paired) "已配对" else "未配对")
                val bleName = pairingObj.optString("bleName", "")
                val hasToken = pairingObj.optBoolean("hasSdkToken", false)
                val tokenProblem = pairingObj.optString("sdkTokenProblem", "")
                SyncStateStore.setState { cur ->
                    val busy = cur.pairing.busy
                    val detail = when {
                        busy -> cur.pairing.detail
                        tokenProblem.isNotBlank() -> tokenProblem
                        else -> cur.pairing.detail
                    }
                    cur.copy(
                        pairing = cur.pairing.copy(
                            paired = paired,
                            label = label,
                            bleName = bleName.ifBlank { cur.pairing.bleName },
                            hasSdkToken = hasToken,
                            detail = detail,
                        ),
                    )
                }
            }

            val pending = obj.optJSONArray("pendingApprovals")
            if (pending != null) {
                for (i in 0 until pending.length()) {
                    val item = pending.optJSONObject(i)
                    if (item != null) {
                        handleApprovalRequestObject(item)
                    } else {
                        // bridge.status() 的 pendingApprovals 是 approvalId 字符串列表
                        val id = pending.optString(i, "")
                        if (id.isNotBlank()) ensureApprovalRequest(id)
                    }
                }
            }
        } catch (t: Throwable) {
            Log.w(TAG, "status parse failed", t)
        }
    }

    private fun applyDiagnosticsJson(json: String) {
        val events = DiagnosticSanitizer.sanitizeDiagnosticsJson(json, 40)
        if (events != SyncStateStore.current().diagnostics) {
            SyncStateStore.dispatch(SyncEvent.DiagnosticsUpdated(events))
        }
    }

    private fun handleBridgeEvent(eventJson: String) {
        try {
            val obj = JSONObject(eventJson)
            handleEventObject(obj)
        } catch (_: Throwable) {
            // event 可能是字符串包装或其他非对象格式，忽略
        }
    }

    private fun handleEventsArray(json: String) {
        try {
            val array = JSONArray(json)
            for (i in 0 until array.length()) {
                val item = array.optJSONObject(i) ?: continue
                handleEventObject(item)
            }
        } catch (_: Throwable) {
            try {
                handleEventObject(JSONObject(json))
            } catch (_: Throwable) {
            }
        }
    }

    private fun handleEventObject(obj: JSONObject) {
        when (obj.optString("type", "")) {
            "approval_req" -> handleApprovalRequestObject(obj)
            "approval_done" -> {
                val id = obj.optString("approvalId", obj.optString("id", ""))
                if (id.isNotBlank()) {
                    locallyResolvedApprovals.remove(id)
                    approvalNotifier.cancelApproval(id)
                    SyncStateStore.dispatch(SyncEvent.ApprovalResolved(id))
                }
            }
            "theme" -> {
                val color = obj.optString("themeColor", obj.optString("color", ""))
                if (color.isNotBlank()) {
                    SyncStateStore.dispatch(SyncEvent.ThemeColorChanged(color))
                }
            }
            else -> Unit
        }
    }

    private fun handleApprovalRequestObject(obj: JSONObject) {
        val id = obj.optString("approvalId", obj.optString("id", ""))
        if (id.isBlank()) return
        if (locallyResolvedApprovals.contains(id)) return
        val title = obj.optString("title", "批准请求")
        val detail = obj.optString("detail", "")
        val options = mutableListOf<String>()
        val rawOptions = obj.optJSONArray("options")
        if (rawOptions != null) {
            for (i in 0 until rawOptions.length()) {
                val optionObj = rawOptions.optJSONObject(i)
                val value = if (optionObj != null) {
                    optionObj.optString("id", optionObj.optString("label", ""))
                } else {
                    rawOptions.optString(i, "")
                }
                if (value.isNotBlank()) options.add(value)
            }
        }
        val request = ApprovalRequest(
            id = id,
            title = title,
            detail = detail,
            options = options.ifEmpty { listOf("allow", "deny") },
            receivedAt = System.currentTimeMillis(),
        )
        SyncStateStore.dispatch(SyncEvent.ApprovalRequested(request))
        approvalNotifier.notifyApproval(id, title, detail)
    }

    private fun ensureApprovalRequest(id: String) {
        if (locallyResolvedApprovals.contains(id)) return
        val existing = SyncStateStore.current().pendingApprovals.any { it.id == id }
        if (!existing) {
            SyncStateStore.dispatch(
                SyncEvent.ApprovalRequested(
                    ApprovalRequest(
                        id = id,
                        title = "待批准请求",
                        detail = "",
                        options = listOf("allow", "deny"),
                        receivedAt = System.currentTimeMillis(),
                    ),
                ),
            )
        }
        approvalNotifier.notifyApproval(id, "待批准请求", "")
    }

    private fun handleIncomingFrame(frame: String) {
        val startNs = System.nanoTime()
        val ok = bridge.onIncoming(frame)
        val latencyMs = (System.nanoTime() - startNs) / 1_000_000L
        val type = extractFrameType(frame)
        val bytes = frame.toByteArray(Charsets.UTF_8).size
        appendLog("in", type, bytes, latencyMs, if (ok) "" else "桥接未就绪")
    }

    private fun handleOutgoingFrame(frame: String) {
        val ok = transport?.send(frame) ?: false
        val type = extractFrameType(frame)
        val bytes = frame.toByteArray(Charsets.UTF_8).size
        appendLog("out", type, bytes, null, if (ok) "" else "传输不可用")
    }

    /** 只提取协议帧 type 字段用于日志脱敏，不记录任何正文内容。 */
    private fun extractFrameType(frame: String): String {
        return try {
            val obj = JSONObject(frame)
            val raw = obj.optString("type", obj.optString("t", "frame"))
            raw.filter { it.isLetterOrDigit() || it == '_' || it == '-' || it == '.' }.take(32).ifEmpty { "frame" }
        } catch (_: Throwable) {
            "frame"
        }
    }

    private fun handleTransportState(detail: String) {
        SyncStateStore.setState { state ->
            state.copy(connection = state.connection.copy(detail = detail.take(120)))
        }
        appendLog("sys", "transport", 0, null, detail.take(60))
    }

    private fun appendLog(
        direction: String,
        type: String,
        bytes: Int,
        latencyMs: Long?,
        note: String,
    ) {
        SyncStateStore.dispatch(
            SyncEvent.Activity(
                ActivityLogEntry(
                    timestamp = System.currentTimeMillis(),
                    direction = direction,
                    type = type.take(40),
                    bytes = bytes,
                    latencyMs = latencyMs,
                    note = note.take(80),
                ),
            ),
        )
    }

    private fun updateNotification() {
        val state = SyncStateStore.current()
        val connText = state.connection.state.label +
            if (state.connection.detail.isNotBlank()) " · ${state.connection.detail.take(36)}" else ""
        val line = if (state.bridgeReady) connText else "Python 桥接未就绪"
        if (line == currentStatusLine) return
        currentStatusLine = line
        try {
            val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            manager.notify(NOTIFICATION_ID, notificationHelper.buildServiceNotification(line))
        } catch (_: Throwable) {
        }
    }

    private fun stopSelfSafely() {
        handleStopPairing()
        pairingJob?.cancel()
        if (started.compareAndSet(true, false)) {
            appendLog("sys", "service", 0, null, "服务停止")
        }
        try {
            bridge.stop()
        } catch (_: Throwable) {
        }
        try {
            transport?.stop()
        } catch (_: Throwable) {
        }
        transport = null
        scope.cancel()
        SyncStateStore.dispatch(SyncEvent.ServiceChanged(false))
        SyncStateStore.dispatch(SyncEvent.BridgeState(false, null))
        try {
            stopForeground(STOP_FOREGROUND_REMOVE)
        } catch (_: Throwable) {
        }
        stopSelf()
    }

    override fun onDestroy() {
        try {
            handleStopPairing()
            pairingJob?.cancel()
        } catch (_: Throwable) {
        }
        try {
            bridge.stop()
        } catch (_: Throwable) {
        }
        try {
            transport?.stop()
        } catch (_: Throwable) {
        }
        scope.cancel()
        SyncStateStore.dispatch(SyncEvent.ServiceChanged(false))
        SyncStateStore.dispatch(SyncEvent.BridgeState(false, null))
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    companion object {
        private const val TAG = "MuseSyncService"

        const val ACTION_START = "com.museband.app.action.START"
        const val ACTION_STOP = "com.museband.app.action.STOP"
        const val ACTION_APPROVAL = "com.museband.app.action.APPROVAL"
        const val ACTION_APPLY_THEME = "com.museband.app.action.APPLY_THEME"
        const val ACTION_START_PAIRING = "com.museband.app.action.START_PAIRING"
        const val ACTION_STOP_PAIRING = "com.museband.app.action.STOP_PAIRING"

        const val EXTRA_APPROVAL_ID = "approval_id"
        const val EXTRA_DECISION = "decision"
        const val EXTRA_THEME_COLOR = "theme_color"
        const val EXTRA_SDK_TOKEN = "sdk_token"
        const val PAIRING_WINDOW_SECONDS = 600

        const val NOTIFICATION_ID = 1001

        fun start(context: Context) {
            val intent = Intent(context, SyncForegroundService::class.java).setAction(ACTION_START)
            try {
                context.startForegroundService(intent)
            } catch (_: Throwable) {
                try {
                    context.startService(intent)
                } catch (_: Throwable) {
                }
            }
        }

        fun stop(context: Context) {
            val intent = Intent(context, SyncForegroundService::class.java).setAction(ACTION_STOP)
            try {
                context.startService(intent)
            } catch (_: Throwable) {
            }
        }

        fun applyTheme(context: Context, color: String) {
            val intent = Intent(context, SyncForegroundService::class.java)
                .setAction(ACTION_APPLY_THEME)
                .putExtra(EXTRA_THEME_COLOR, color)
            try {
                context.startService(intent)
            } catch (_: Throwable) {
            }
        }

        fun startPairing(context: Context, sdkToken: String = "") {
            val intent = Intent(context, SyncForegroundService::class.java)
                .setAction(ACTION_START_PAIRING)
                .putExtra(EXTRA_SDK_TOKEN, sdkToken)
            try {
                context.startForegroundService(intent)
            } catch (_: Throwable) {
                try {
                    context.startService(intent)
                } catch (_: Throwable) {
                }
            }
        }

        fun stopPairing(context: Context) {
            val intent = Intent(context, SyncForegroundService::class.java)
                .setAction(ACTION_STOP_PAIRING)
            try {
                context.startService(intent)
            } catch (_: Throwable) {
            }
        }

        fun submitApproval(context: Context, approvalId: String, decision: String) {
            val intent = Intent(context, SyncForegroundService::class.java)
                .setAction(ACTION_APPROVAL)
                .putExtra(EXTRA_APPROVAL_ID, approvalId)
                .putExtra(EXTRA_DECISION, decision)
            try {
                context.startForegroundService(intent)
            } catch (_: Throwable) {
                try {
                    context.startService(intent)
                } catch (_: Throwable) {
                }
            }
        }
    }
}
