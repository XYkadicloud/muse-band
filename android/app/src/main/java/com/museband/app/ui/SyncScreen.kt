@file:Suppress("DEPRECATION")

package com.museband.app.ui

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import com.museband.app.SyncStateStore
import com.museband.app.core.ActivityLogEntry
import com.museband.app.core.ConnectionState
import com.museband.app.core.DiagnosticSanitizer
import com.museband.app.core.SyncEvent
import com.museband.app.core.SyncUiState
import com.museband.app.core.ThemeColorValidator
import com.museband.app.data.SyncPrefs
import com.museband.app.service.SyncForegroundService
import com.museband.app.util.BatteryOptimizationHelper
import top.yukonga.miuix.kmp.basic.BasicComponent
import top.yukonga.miuix.kmp.basic.BasicComponentDefaults
import top.yukonga.miuix.kmp.basic.Button
import top.yukonga.miuix.kmp.basic.ButtonDefaults
import top.yukonga.miuix.kmp.basic.Card
import top.yukonga.miuix.kmp.basic.HorizontalDivider
import top.yukonga.miuix.kmp.basic.MiuixScrollBehavior
import top.yukonga.miuix.kmp.basic.Scaffold
import top.yukonga.miuix.kmp.basic.SmallTitle
import top.yukonga.miuix.kmp.basic.TabRowDefaults
import top.yukonga.miuix.kmp.basic.TabRowWithContour
import top.yukonga.miuix.kmp.basic.Text
import top.yukonga.miuix.kmp.basic.TextButton
import top.yukonga.miuix.kmp.basic.TextField
import top.yukonga.miuix.kmp.basic.TopAppBar
import top.yukonga.miuix.kmp.preference.SwitchPreference
import top.yukonga.miuix.kmp.theme.MiuixTheme
import top.yukonga.miuix.kmp.utils.overScrollVertical
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

private val StatusConnected = Color(0xFF2E9E5B)
private val StatusConnecting = Color(0xFFD28B00)

/**
 * 页面动作回调。SyncScreen 只依赖该接口，不直接访问 Service / Prefs / Toast，
 * 便于无头截图测试传入 fake 实现。
 */
data class SyncActions(
    val setServiceRunning: (Boolean) -> Unit = {},
    val setLocalLoopback: (Boolean) -> Unit = {},
    val setLogFilter: (String) -> Unit = {},
    val clearLogs: () -> Unit = {},
    val saveThemeColor: (String) -> Unit = {},
    val startPairing: (String) -> Unit = {},
    val stopPairing: () -> Unit = {},
    val submitApproval: (String, String) -> Unit = { _, _ -> },
    val openBatterySettings: () -> Unit = {},
    val isIgnoringBatteryOptimizations: () -> Boolean = { false },
    val notify: (String) -> Unit = {},
)

/** 真实副作用实现：Service / Prefs / Toast。 */
fun createSyncActions(context: Context, prefs: SyncPrefs = SyncPrefs(context)): SyncActions = SyncActions(
    setServiceRunning = { on ->
        if (on) SyncForegroundService.start(context) else SyncForegroundService.stop(context)
    },
    setLocalLoopback = { enabled ->
        SyncStateStore.dispatch(SyncEvent.LocalLoopbackChanged(enabled))
    },
    setLogFilter = { filter ->
        SyncStateStore.dispatch(SyncEvent.LogFilterChanged(filter))
    },
    clearLogs = {
        SyncStateStore.dispatch(SyncEvent.LogsCleared)
    },
    saveThemeColor = { color ->
        prefs.themeColor = color
        SyncStateStore.dispatch(SyncEvent.ThemeColorChanged(color))
        SyncForegroundService.applyTheme(context, color)
        Toast.makeText(context, "主题色已保存", Toast.LENGTH_SHORT).show()
    },
    startPairing = { token ->
        SyncForegroundService.startPairing(context, token)
    },
    stopPairing = {
        SyncForegroundService.stopPairing(context)
    },
    submitApproval = { approvalId, decision ->
        SyncStateStore.dispatch(SyncEvent.ApprovalResolved(approvalId))
        SyncForegroundService.submitApproval(context, approvalId, decision)
    },
    openBatterySettings = {
        val ok = BatteryOptimizationHelper.openSettings(context)
        if (!ok) {
            Toast.makeText(context, "无法打开系统设置", Toast.LENGTH_SHORT).show()
        }
    },
    isIgnoringBatteryOptimizations = {
        BatteryOptimizationHelper.isIgnoringBatteryOptimizations(context)
    },
    notify = { message ->
        Toast.makeText(context, message, Toast.LENGTH_SHORT).show()
    },
)

@Composable
fun SyncApp() {
    val context = LocalContext.current
    val state by SyncStateStore.state.collectAsState()
    val prefs = remember(context) { SyncPrefs(context) }
    val actions = remember(context, prefs) { createSyncActions(context, prefs) }

    LaunchedEffect(prefs) {
        SyncStateStore.dispatch(SyncEvent.ThemeColorChanged(prefs.themeColor))
    }

    SyncScreen(state = state, actions = actions)
}

@Composable
fun SyncScreen(
    state: SyncUiState,
    actions: SyncActions,
    modifier: Modifier = Modifier,
) {
    val listState = rememberLazyListState()
    val scroll = MiuixScrollBehavior()
    val bar = scroll.state
    val onOverscroll: (Float) -> Unit = remember(bar) { { bar.overscrollOffset = it } }

    val context = LocalContext.current
    var themeInput by remember { mutableStateOf(state.themeColor) }
    var themeError by remember { mutableStateOf<String?>(null) }
    var tokenInput by remember { mutableStateOf("") }
    var pendingToken by remember { mutableStateOf("") }
    var batteryIgnored by remember(actions) {
        mutableStateOf(actions.isIgnoringBatteryOptimizations())
    }

    LaunchedEffect(state.themeColor) {
        themeInput = state.themeColor
        themeError = null
    }

    val permissionLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestMultiplePermissions(),
    ) { result ->
        val granted = result.isNotEmpty() && result.values.all { it }
        if (granted) {
            actions.startPairing(pendingToken)
        } else {
            actions.notify("需要蓝牙权限才能开始配对")
        }
        pendingToken = ""
    }

    val onStartPairing: () -> Unit = {
        val token = tokenInput.trim()
        tokenInput = ""
        val missing = missingBlePermissions(context)
        if (missing.isEmpty()) {
            actions.startPairing(token)
        } else {
            pendingToken = token
            permissionLauncher.launch(missing.toTypedArray())
        }
    }

    Scaffold(
        modifier = modifier.fillMaxSize(),
        topBar = {
            TopAppBar(
                title = "Muse 同步器",
                scrollBehavior = scroll,
            )
        },
    ) { padding ->
        Box(
            modifier = Modifier.fillMaxSize(),
            contentAlignment = Alignment.TopCenter,
        ) {
            LazyColumn(
                state = listState,
                modifier = Modifier
                    .widthIn(max = 840.dp)
                    .fillMaxSize()
                    .testTag("sync_list")
                    .overScrollVertical(onOffsetChanged = onOverscroll)
                    .nestedScroll(scroll.nestedScrollConnection)
                    .consumeWindowInsets(padding),
                overscrollEffect = null,
                contentPadding = padding,
            ) {
                item(key = "service") {
                    ServiceGroup(state = state, actions = actions)
                }
                item(key = "pairing") {
                    PairingGroup(
                        state = state,
                        tokenInput = tokenInput,
                        onTokenInputChange = { tokenInput = it },
                        onStartPairing = onStartPairing,
                        onStopPairing = { actions.stopPairing() },
                    )
                }
                item(key = "appearance") {
                    AppearanceGroup(
                        state = state,
                        themeInput = themeInput,
                        themeError = themeError,
                        onThemeInputChange = {
                            themeInput = it
                            themeError = null
                        },
                        onPresetSelected = { hex ->
                            themeInput = hex
                            themeError = null
                        },
                        onSaveThemeColor = {
                            val normalized = ThemeColorValidator.normalize(themeInput)
                            if (normalized == null) {
                                themeError = "格式无效，请输入 #rrggbb（如 #3482ff）"
                            } else {
                                themeError = null
                                themeInput = normalized
                                actions.saveThemeColor(normalized)
                            }
                        },
                    )
                }
                item(key = "battery") {
                    BatteryGroup(
                        ignored = batteryIgnored,
                        onOpenSettings = {
                            actions.openBatterySettings()
                            batteryIgnored = actions.isIgnoringBatteryOptimizations()
                        },
                    )
                }
                if (state.pendingApprovals.isNotEmpty()) {
                    item(key = "approvals") {
                        ApprovalsGroup(state = state, actions = actions)
                    }
                }
                item(key = "logs") {
                    LogsGroup(state = state, actions = actions)
                }
                item(key = "diagnostics") {
                    DiagnosticsGroup(state = state)
                }
                item(key = "unaccepted") {
                    UnacceptedGroup()
                }
                item(key = "bottom_space") {
                    Spacer(Modifier.height(12.dp))
                }
            }
        }
    }
}

@Composable
private fun ServiceGroup(state: SyncUiState, actions: SyncActions) {
    Column(modifier = Modifier.fillMaxWidth()) {
        SmallTitle(text = "同步服务")
        Card(
            modifier = Modifier
                .padding(horizontal = 12.dp)
                .padding(bottom = 12.dp),
        ) {
            SwitchPreference(
                checked = state.serviceRunning,
                onCheckedChange = { actions.setServiceRunning(it) },
                title = "同步服务",
                summary = if (state.serviceRunning) "前台服务运行中" else "前台服务已停止",
            )
            BasicComponent(
                title = "连接状态",
                summary = state.connection.detail.takeIf { it.isNotBlank() },
                endActions = {
                    Text(
                        text = state.connection.state.label,
                        style = MiuixTheme.textStyles.body1,
                        fontWeight = FontWeight.Medium,
                        color = connectionColor(state.connection.state),
                    )
                },
            )
            BasicComponent(
                title = "传输通道",
                endActions = {
                    Text(
                        text = state.connection.transport,
                        style = MiuixTheme.textStyles.body2,
                        color = MiuixTheme.colorScheme.onSurfaceVariantSummary,
                    )
                },
            )
            BasicComponent(
                title = "配对状态",
                endActions = {
                    Text(
                        text = state.pairing.label,
                        style = MiuixTheme.textStyles.body2,
                        color = if (state.pairing.paired) {
                            StatusConnected
                        } else {
                            MiuixTheme.colorScheme.onSurfaceVariantSummary
                        },
                    )
                },
            )
            BasicComponent(
                title = "Python 桥接",
                summary = state.bridgeError.takeIf { !it.isNullOrBlank() },
                summaryColor = if (state.bridgeError.isNullOrBlank()) {
                    BasicComponentDefaults.summaryColor()
                } else {
                    BasicComponentDefaults.summaryColor(color = MiuixTheme.colorScheme.error)
                },
                endActions = {
                    Text(
                        text = if (state.bridgeReady) "就绪" else "未就绪",
                        style = MiuixTheme.textStyles.body2,
                        color = if (state.bridgeReady) StatusConnected else MiuixTheme.colorScheme.error,
                    )
                },
            )
            BasicComponent(
                title = "SDK 模式",
                endActions = {
                    Text(
                        text = state.connection.sdkMode.ifBlank { "未上报" },
                        style = MiuixTheme.textStyles.body2,
                        color = MiuixTheme.colorScheme.onSurfaceVariantSummary,
                    )
                },
            )
            if (state.connection.stats.isNotBlank()) {
                BasicComponent(
                    title = "统计",
                    summary = state.connection.stats.take(120),
                )
            }
            state.connection.lastActivityAt?.let { timestamp ->
                BasicComponent(
                    title = "最后活动",
                    endActions = {
                        Text(
                            text = formatTime(timestamp),
                            style = MiuixTheme.textStyles.body2,
                            color = MiuixTheme.colorScheme.onSurfaceVariantSummary,
                        )
                    },
                )
            }
            SwitchPreference(
                checked = state.localLoopback,
                onCheckedChange = { actions.setLocalLoopback(it) },
                title = "本地回环调试",
                summary = if (state.serviceRunning) {
                    "服务运行中不可切换，停止后生效"
                } else {
                    "无穿戴组件时用于本地演示，下次启动生效"
                },
                enabled = !state.serviceRunning,
            )
        }
    }
}

@Composable
private fun PairingGroup(
    state: SyncUiState,
    tokenInput: String,
    onTokenInputChange: (String) -> Unit,
    onStartPairing: () -> Unit,
    onStopPairing: () -> Unit,
) {
    Column(modifier = Modifier.fillMaxWidth()) {
        SmallTitle(text = "设备配对")
        Card(
            modifier = Modifier
                .padding(horizontal = 12.dp)
                .padding(bottom = 12.dp),
        ) {
            BasicComponent(
                title = "BLE 名称",
                summary = state.pairing.bleName.ifBlank { "尚未生成" },
            )
            BasicComponent(
                title = "配对状态",
                endActions = {
                    Text(
                        text = state.pairing.label,
                        style = MiuixTheme.textStyles.body2,
                        color = if (state.pairing.paired) {
                            StatusConnected
                        } else {
                            MiuixTheme.colorScheme.onSurfaceVariantSummary
                        },
                    )
                },
            )
            BasicComponent(
                title = "SDK Token",
                summary = "仅显示是否已保存，不显示明文",
                endActions = {
                    Text(
                        text = if (state.pairing.hasSdkToken) "已保存" else "未保存",
                        style = MiuixTheme.textStyles.body2,
                        color = if (state.pairing.hasSdkToken) {
                            StatusConnected
                        } else {
                            MiuixTheme.colorScheme.onSurfaceVariantSummary
                        },
                    )
                },
            )
            Column(modifier = Modifier.padding(16.dp)) {
                TextField(
                    value = tokenInput,
                    onValueChange = onTokenInputChange,
                    modifier = Modifier.fillMaxWidth(),
                    label = "SDK Token（留空沿用已保存）",
                    singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(
                        keyboardType = KeyboardType.Password,
                        imeAction = ImeAction.Done,
                    ),
                )
                Spacer(Modifier.height(6.dp))
                Text(
                    text = "Token 仅写入应用私有目录，不写入日志。",
                    style = MiuixTheme.textStyles.footnote2,
                    color = MiuixTheme.colorScheme.onSurfaceVariantSummary,
                )
                if (state.pairing.detail.isNotBlank()) {
                    Spacer(Modifier.height(8.dp))
                    Text(
                        text = state.pairing.detail,
                        style = MiuixTheme.textStyles.footnote1,
                        color = MiuixTheme.colorScheme.onSurfaceContainer,
                    )
                }
                Spacer(Modifier.height(12.dp))
                if (state.pairing.busy) {
                    Button(
                        onClick = onStopPairing,
                        modifier = Modifier.fillMaxWidth(),
                        minHeight = 48.dp,
                        colors = ButtonDefaults.buttonColors(),
                    ) {
                        Text("停止配对")
                    }
                } else {
                    Button(
                        onClick = onStartPairing,
                        modifier = Modifier.fillMaxWidth(),
                        minHeight = 48.dp,
                        colors = ButtonDefaults.buttonColorsPrimary(),
                    ) {
                        Text("开始配对广播")
                    }
                }
                Spacer(Modifier.height(8.dp))
                Text(
                    text = "BLE 配对需在同一台手机的 Muse app → 设置 → 设备 → 添加设备 中选择广播设备。",
                    style = MiuixTheme.textStyles.footnote2,
                    color = MiuixTheme.colorScheme.onSurfaceVariantSummary,
                )
            }
        }
    }
}

@Composable
private fun AppearanceGroup(
    state: SyncUiState,
    themeInput: String,
    themeError: String?,
    onThemeInputChange: (String) -> Unit,
    onPresetSelected: (String) -> Unit,
    onSaveThemeColor: () -> Unit,
) {
    Column(modifier = Modifier.fillMaxWidth()) {
        SmallTitle(text = "外观同步")
        Card(
            modifier = Modifier
                .padding(horizontal = 12.dp)
                .padding(bottom = 12.dp),
        ) {
            BasicComponent(
                title = "当前主题色",
                endActions = {
                    Text(
                        text = state.themeColor,
                        style = MiuixTheme.textStyles.body2,
                        color = MiuixTheme.colorScheme.onSurfaceVariantSummary,
                    )
                },
            )
            BasicComponent(
                title = "助手名",
                endActions = {
                    Text(
                        text = state.assistantName.ifBlank { "未同步" },
                        style = MiuixTheme.textStyles.body2,
                        color = MiuixTheme.colorScheme.onSurfaceVariantSummary,
                    )
                },
            )
            BasicComponent(
                title = "头像版本",
                endActions = {
                    Text(
                        text = state.avatarRev.ifBlank { "未同步" },
                        style = MiuixTheme.textStyles.body2,
                        color = MiuixTheme.colorScheme.onSurfaceVariantSummary,
                    )
                },
            )
            BasicComponent(
                title = "主题版本",
                endActions = {
                    Text(
                        text = state.themeRevision.ifBlank { "未同步" },
                        style = MiuixTheme.textStyles.body2,
                        color = MiuixTheme.colorScheme.onSurfaceVariantSummary,
                    )
                },
            )
            Column(modifier = Modifier.padding(horizontal = 16.dp, vertical = 12.dp)) {
                Text(
                    text = "预设主题色",
                    style = MiuixTheme.textStyles.body2,
                    color = MiuixTheme.colorScheme.onSurfaceVariantSummary,
                )
                Spacer(Modifier.height(4.dp))
                ThemeColorValidator.PRESETS.chunked(4).forEach { rowPresets ->
                    Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                        rowPresets.forEach { hex ->
                            PresetColorDot(
                                hex = hex,
                                isSelected = state.themeColor.equals(hex, ignoreCase = true),
                                onClick = { onPresetSelected(hex) },
                            )
                        }
                    }
                }
                Spacer(Modifier.height(8.dp))
                TextField(
                    value = themeInput,
                    onValueChange = onThemeInputChange,
                    modifier = Modifier.fillMaxWidth(),
                    label = "主题色 #rrggbb",
                    singleLine = true,
                )
                if (themeError != null) {
                    Spacer(Modifier.height(4.dp))
                    Text(
                        text = themeError,
                        style = MiuixTheme.textStyles.footnote1,
                        color = MiuixTheme.colorScheme.error,
                    )
                }
                Spacer(Modifier.height(12.dp))
                Button(
                    onClick = onSaveThemeColor,
                    modifier = Modifier.fillMaxWidth(),
                    minHeight = 48.dp,
                    colors = ButtonDefaults.buttonColorsPrimary(),
                ) {
                    Text("保存主题色")
                }
                Spacer(Modifier.height(8.dp))
                Text(
                    text = "仅同步主题色 / 助手名 / 头像版本；不做模型选择、人设编辑或激活核验。",
                    style = MiuixTheme.textStyles.footnote2,
                    color = MiuixTheme.colorScheme.onSurfaceVariantSummary,
                )
            }
        }
    }
}

@Composable
private fun PresetColorDot(
    hex: String,
    isSelected: Boolean,
    onClick: () -> Unit,
) {
    val color = parseColorOrNull(hex) ?: MiuixTheme.colorScheme.outline
    Box(
        modifier = Modifier
            .size(48.dp)
            .clip(CircleShape)
            .clickable(role = Role.RadioButton, onClick = onClick)
            .semantics { selected = isSelected },
        contentAlignment = Alignment.Center,
    ) {
        Box(
            modifier = Modifier
                .size(32.dp)
                .border(
                    width = if (isSelected) 2.dp else 1.dp,
                    color = if (isSelected) MiuixTheme.colorScheme.primary else MiuixTheme.colorScheme.outline,
                    shape = CircleShape,
                )
                .padding(if (isSelected) 4.dp else 2.dp)
                .clip(CircleShape)
                .background(color),
        )
    }
}

@Composable
private fun BatteryGroup(
    ignored: Boolean,
    onOpenSettings: () -> Unit,
) {
    Column(modifier = Modifier.fillMaxWidth()) {
        SmallTitle(text = "电池白名单")
        Card(
            modifier = Modifier
                .padding(horizontal = 12.dp)
                .padding(bottom = 12.dp),
        ) {
            BasicComponent(
                title = "电池优化",
                summary = "建议设为「不限制」，避免后台同步与批准通知被系统清理。",
                endActions = {
                    Text(
                        text = if (ignored) "已忽略" else "未加入白名单",
                        style = MiuixTheme.textStyles.body2,
                        color = if (ignored) StatusConnected else MiuixTheme.colorScheme.onSurfaceVariantSummary,
                    )
                },
            )
            Column(
                modifier = Modifier
                    .padding(horizontal = 16.dp)
                    .padding(bottom = 16.dp),
            ) {
                Button(
                    onClick = onOpenSettings,
                    modifier = Modifier.fillMaxWidth(),
                    minHeight = 48.dp,
                    colors = ButtonDefaults.buttonColors(),
                ) {
                    Text("打开电池优化设置")
                }
                Spacer(Modifier.height(6.dp))
                Text(
                    text = "当前状态以系统设置页面为准。",
                    style = MiuixTheme.textStyles.footnote2,
                    color = MiuixTheme.colorScheme.onSurfaceVariantSummary,
                )
            }
        }
    }
}

@Composable
private fun ApprovalsGroup(state: SyncUiState, actions: SyncActions) {
    Column(modifier = Modifier.fillMaxWidth()) {
        SmallTitle(text = "待处理批准（${state.pendingApprovals.size}）")
        Card(
            modifier = Modifier
                .padding(horizontal = 12.dp)
                .padding(bottom = 12.dp),
        ) {
            state.pendingApprovals.forEachIndexed { index, approval ->
                if (index > 0) {
                    HorizontalDivider(modifier = Modifier.padding(horizontal = 16.dp))
                }
                Column(modifier = Modifier.padding(16.dp)) {
                    Text(
                        text = approval.title.ifBlank { "批准请求" },
                        style = MiuixTheme.textStyles.body1,
                        fontWeight = FontWeight.Medium,
                        color = MiuixTheme.colorScheme.onSurfaceContainer,
                    )
                    if (approval.detail.isNotBlank()) {
                        Spacer(Modifier.height(4.dp))
                        Text(
                            text = approval.detail.take(160),
                            style = MiuixTheme.textStyles.footnote1,
                            color = MiuixTheme.colorScheme.onBackgroundVariant,
                        )
                    }
                    Spacer(Modifier.height(10.dp))
                    val decisions = (if (approval.options.isNotEmpty()) {
                        approval.options
                    } else {
                        listOf("allow", "deny")
                    }).take(4)
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        decisions.chunked(2).forEach { pair ->
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                pair.forEach { decision ->
                                    val colors = when (decision) {
                                        "allow", "always" -> ButtonDefaults.buttonColorsPrimary()
                                        else -> ButtonDefaults.buttonColors()
                                    }
                                    Button(
                                        onClick = { actions.submitApproval(approval.id, decision) },
                                        modifier = Modifier.weight(1f),
                                        minHeight = 48.dp,
                                        insideMargin = PaddingValues(horizontal = 8.dp, vertical = 12.dp),
                                        colors = colors,
                                    ) {
                                        Text(
                                            text = decisionLabel(decision),
                                            maxLines = 1,
                                            overflow = TextOverflow.Ellipsis,
                                        )
                                    }
                                }
                                if (pair.size == 1) {
                                    Spacer(Modifier.weight(1f))
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun LogsGroup(state: SyncUiState, actions: SyncActions) {
    Column(modifier = Modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(start = 28.dp, end = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            SmallTitle(
                text = "活动日志（脱敏）",
                modifier = Modifier.weight(1f),
                insideMargin = PaddingValues(vertical = 8.dp),
            )
            TextButton(
                text = "清空",
                onClick = { actions.clearLogs() },
                enabled = state.logs.isNotEmpty(),
                minHeight = 48.dp,
                insideMargin = PaddingValues(horizontal = 12.dp, vertical = 8.dp),
                colors = ButtonDefaults.textButtonColors(),
            )
        }
        Card(
            modifier = Modifier
                .padding(horizontal = 12.dp)
                .padding(bottom = 12.dp),
        ) {
            Column(modifier = Modifier.padding(16.dp)) {
                val filterKeys = listOf("all", "in", "out")
                val selectedIndex = filterKeys.indexOf(state.logFilter).coerceAtLeast(0)
                TabRowWithContour(
                    tabs = listOf("全部", "接收", "发送"),
                    selectedTabIndex = selectedIndex,
                    onTabSelected = { index -> actions.setLogFilter(filterKeys[index]) },
                    modifier = Modifier.fillMaxWidth(),
                    height = 48.dp,
                    colors = TabRowDefaults.tabRowColors(
                        backgroundColor = MiuixTheme.colorScheme.surface,
                        contentColor = MiuixTheme.colorScheme.onBackgroundVariant,
                        selectedBackgroundColor = MiuixTheme.colorScheme.primary,
                        selectedContentColor = MiuixTheme.colorScheme.onPrimary,
                    ),
                )
                Spacer(Modifier.height(10.dp))
                val logs = state.filteredLogs.takeLast(40).reversed()
                if (logs.isEmpty()) {
                    Text(
                        text = "暂无活动。仅记录方向 / 类型 / 字节 / 时延，不记录聊天正文、批准详情或 Token。",
                        style = MiuixTheme.textStyles.footnote1,
                        color = MiuixTheme.colorScheme.onBackgroundVariant,
                    )
                } else {
                    logs.forEachIndexed { index, entry ->
                        if (index > 0) Spacer(Modifier.height(6.dp))
                        Text(
                            text = formatLogEntry(entry),
                            style = MiuixTheme.textStyles.footnote1,
                            fontFamily = FontFamily.Monospace,
                            color = MiuixTheme.colorScheme.onSurfaceContainer,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun DiagnosticsGroup(state: SyncUiState) {
    Column(modifier = Modifier.fillMaxWidth()) {
        SmallTitle(text = "连接诊断（脱敏）")
        Card(
            modifier = Modifier
                .padding(horizontal = 12.dp)
                .padding(bottom = 12.dp),
        ) {
            Column(modifier = Modifier.padding(16.dp)) {
                val events = state.diagnostics.takeLast(20).reversed()
                if (events.isEmpty()) {
                    Text(
                        text = "暂无诊断事件。",
                        style = MiuixTheme.textStyles.footnote1,
                        color = MiuixTheme.colorScheme.onBackgroundVariant,
                    )
                } else {
                    events.forEachIndexed { index, event ->
                        if (index > 0) Spacer(Modifier.height(6.dp))
                        Text(
                            text = DiagnosticSanitizer.formatLine(event),
                            style = MiuixTheme.textStyles.footnote1,
                            fontFamily = FontFamily.Monospace,
                            color = MiuixTheme.colorScheme.onSurfaceContainer,
                        )
                    }
                }
                Spacer(Modifier.height(10.dp))
                Text(
                    text = "来自 Python bridge diagnostics()，仅展示方向 / 类型 / 字节 / 时延白名单字段。",
                    style = MiuixTheme.textStyles.footnote2,
                    color = MiuixTheme.colorScheme.onBackgroundVariant,
                )
            }
        }
    }
}

@Composable
private fun UnacceptedGroup() {
    Column(modifier = Modifier.fillMaxWidth()) {
        SmallTitle(text = "未验收项")
        Card(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 12.dp)
                .padding(bottom = 12.dp),
        ) {
            Column(modifier = Modifier.padding(16.dp)) {
                Text(
                    text = "以下项目尚未在真机验收：",
                    style = MiuixTheme.textStyles.footnote1,
                    color = MiuixTheme.colorScheme.onSurfaceContainer,
                )
                Spacer(Modifier.height(6.dp))
                val items = listOf(
                    "真实 interconnect 链路",
                    "两端签名一致性（已构建对齐，仍待真机）",
                    "xms-wearable-lib 真机行为",
                    "NotifyApi 震动",
                    "launchWearApp 拉起手环页",
                    "锁屏 / 息屏行为",
                    "真实 musegadget SDK 联网往返与配对",
                    "BLE 配对真机",
                )
                items.forEach { item ->
                    Text(
                        text = "· $item",
                        style = MiuixTheme.textStyles.footnote2,
                        color = MiuixTheme.colorScheme.onBackgroundVariant,
                        modifier = Modifier.padding(vertical = 1.dp),
                    )
                }
            }
        }
    }
}

@Composable
private fun connectionColor(state: ConnectionState): Color = when (state) {
    ConnectionState.CONNECTED -> StatusConnected
    ConnectionState.CONNECTING -> StatusConnecting
    ConnectionState.DISCONNECTED, ConnectionState.ERROR -> MiuixTheme.colorScheme.error
}

private fun missingBlePermissions(context: Context): List<String> {
    val required = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
        listOf(Manifest.permission.BLUETOOTH_ADVERTISE, Manifest.permission.BLUETOOTH_CONNECT)
    } else {
        listOf(Manifest.permission.BLUETOOTH, Manifest.permission.BLUETOOTH_ADMIN)
    }
    return required.filter {
        ContextCompat.checkSelfPermission(context, it) != PackageManager.PERMISSION_GRANTED
    }
}

private fun formatTime(timestamp: Long): String {
    return try {
        SimpleDateFormat("HH:mm:ss", Locale.getDefault()).format(Date(timestamp))
    } catch (_: Throwable) {
        "--:--:--"
    }
}

private fun formatLogEntry(entry: ActivityLogEntry): String {
    val dir = when (entry.direction) {
        "in" -> "RX"
        "out" -> "TX"
        else -> "SYS"
    }
    val latency = entry.latencyMs?.let { " · ${it}ms" } ?: ""
    val note = if (entry.note.isNotBlank()) " · ${entry.note}" else ""
    return "${formatTime(entry.timestamp)} $dir · ${entry.type} · ${entry.bytes}B$latency$note"
}

private fun decisionLabel(decision: String): String = when (decision) {
    "allow" -> "允许"
    "always" -> "始终允许"
    "once" -> "仅这次"
    "deny" -> "拒绝"
    else -> decision.take(6)
}

private fun parseColorOrNull(hex: String): Color? {
    return try {
        Color(android.graphics.Color.parseColor(hex))
    } catch (_: Throwable) {
        null
    }
}
