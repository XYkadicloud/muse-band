package com.museband.app.ui

import android.content.Context
import android.widget.Toast
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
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
import top.yukonga.miuix.kmp.basic.Button
import top.yukonga.miuix.kmp.basic.ButtonDefaults
import top.yukonga.miuix.kmp.basic.Card
import top.yukonga.miuix.kmp.basic.Scaffold
import top.yukonga.miuix.kmp.basic.SmallTitle
import top.yukonga.miuix.kmp.basic.Switch
import top.yukonga.miuix.kmp.basic.Text
import top.yukonga.miuix.kmp.basic.TextField
import top.yukonga.miuix.kmp.basic.TopAppBar
import top.yukonga.miuix.kmp.theme.MiuixTheme
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

@Composable
fun SyncApp() {
    val context = LocalContext.current
    val state by SyncStateStore.state.collectAsState()
    val prefs = remember { SyncPrefs(context) }

    LaunchedEffect(Unit) {
        val saved = prefs.themeColor
        SyncStateStore.dispatch(SyncEvent.ThemeColorChanged(saved))
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = "Muse 同步器",
                expandable = false,
            )
        },
    ) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .verticalScroll(rememberScrollState())
                .padding(bottom = 24.dp),
        ) {
            StatusCard(state, context)
            ThemeCard(state, prefs, context)
            BatteryCard(context)
            ApprovalCard(state, context)
            LogsCard(state)
            DiagnosticsCard(state)
            FooterNote()
        }
    }
}

@Composable
private fun StatusCard(state: SyncUiState, context: Context) {
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 6.dp),
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text("同步服务", style = MiuixTheme.textStyles.title2)
                    Text(
                        if (state.serviceRunning) "前台服务运行中" else "前台服务已停止",
                        style = MiuixTheme.textStyles.body2,
                        color = MiuixTheme.colorScheme.onBackgroundVariant,
                    )
                }
                Switch(
                    checked = state.serviceRunning,
                    onCheckedChange = { on ->
                        if (on) SyncForegroundService.start(context) else SyncForegroundService.stop(context)
                    },
                )
            }

            Spacer(Modifier.height(8.dp))

            val connColor = when (state.connection.state) {
                ConnectionState.CONNECTED -> Color(0xFF2E9E5B)
                ConnectionState.CONNECTING -> Color(0xFFD28B00)
                ConnectionState.DISCONNECTED, ConnectionState.ERROR -> MiuixTheme.colorScheme.error
            }
            Text(
                "连接状态：${state.connection.state.label}",
                style = MiuixTheme.textStyles.body1,
                color = connColor,
            )
            Text("传输通道：${state.connection.transport}", style = MiuixTheme.textStyles.body2)
            if (state.connection.detail.isNotBlank()) {
                Text(
                    state.connection.detail,
                    style = MiuixTheme.textStyles.footnote1,
                    color = MiuixTheme.colorScheme.onBackgroundVariant,
                )
            }
            Text("配对状态：${state.pairing.label}", style = MiuixTheme.textStyles.body2)
            Text(
                "Python 桥接：${if (state.bridgeReady) "就绪" else "未就绪"}",
                style = MiuixTheme.textStyles.body2,
            )
            state.bridgeError?.let { err ->
                Text(
                    "桥接提示：$err",
                    style = MiuixTheme.textStyles.footnote1,
                    color = MiuixTheme.colorScheme.error,
                )
            }
            if (state.connection.sdkMode.isNotBlank()) {
                Text("SDK 模式：${state.connection.sdkMode}", style = MiuixTheme.textStyles.footnote1)
            }
            if (state.connection.stats.isNotBlank()) {
                Text(
                    "统计：${state.connection.stats.take(120)}",
                    style = MiuixTheme.textStyles.footnote1,
                    color = MiuixTheme.colorScheme.onBackgroundVariant,
                )
            }
            state.connection.lastActivityAt?.let { ts ->
                Text("最后活动：${formatTime(ts)}", style = MiuixTheme.textStyles.footnote1)
            }

            Spacer(Modifier.height(10.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text("本地回环调试", style = MiuixTheme.textStyles.body2)
                    Text(
                        "无穿戴组件时用于本地演示；下次启动服务生效",
                        style = MiuixTheme.textStyles.footnote2,
                        color = MiuixTheme.colorScheme.onBackgroundVariant,
                    )
                }
                Switch(
                    checked = state.localLoopback,
                    onCheckedChange = { enabled ->
                        SyncStateStore.dispatch(SyncEvent.LocalLoopbackChanged(enabled))
                    },
                    enabled = !state.serviceRunning,
                )
            }
        }
    }
}

@Composable
private fun ThemeCard(state: SyncUiState, prefs: SyncPrefs, context: Context) {
    var input by remember { mutableStateOf(state.themeColor) }
    var error by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(state.themeColor) {
        if (input.isBlank()) input = state.themeColor
    }

    Card(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 6.dp),
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Text("外观同步", style = MiuixTheme.textStyles.title2)
            Spacer(Modifier.height(6.dp))
            Text("主题色（#rrggbb）", style = MiuixTheme.textStyles.body2)

            Spacer(Modifier.height(8.dp))
            Row(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                ThemeColorValidator.PRESETS.forEach { hex ->
                    val color = parseColorOrNull(hex) ?: Color.Gray
                    Box(
                        modifier = Modifier
                            .size(28.dp)
                            .clip(CircleShape)
                            .background(color)
                            .border(1.dp, MiuixTheme.colorScheme.outline, CircleShape)
                            .clickable {
                                input = hex
                                error = null
                            },
                    )
                }
            }

            Spacer(Modifier.height(8.dp))
            TextField(
                value = input,
                onValueChange = {
                    input = it
                    error = null
                },
                label = "主题色 #rrggbb",
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
            error?.let { msg ->
                Text(
                    msg,
                    style = MiuixTheme.textStyles.footnote1,
                    color = MiuixTheme.colorScheme.error,
                )
            }

            Spacer(Modifier.height(8.dp))
            Button(
                onClick = {
                    val normalized = ThemeColorValidator.normalize(input)
                    if (normalized == null) {
                        error = "格式无效，请输入 #rrggbb（如 #3482ff）"
                    } else {
                        prefs.themeColor = normalized
                        input = normalized
                        error = null
                        SyncStateStore.dispatch(SyncEvent.ThemeColorChanged(normalized))
                        SyncForegroundService.applyTheme(context, normalized)
                        Toast.makeText(context, "主题色已保存", Toast.LENGTH_SHORT).show()
                    }
                },
                modifier = Modifier.fillMaxWidth(),
                colors = ButtonDefaults.buttonColorsPrimary(),
            ) {
                Text("保存主题色")
            }

            Spacer(Modifier.height(8.dp))
            Text("当前主题色：${state.themeColor}", style = MiuixTheme.textStyles.body2)
            Text(
                "助手名：${state.assistantName.ifBlank { "未同步" }}",
                style = MiuixTheme.textStyles.body2,
            )
            Text(
                "头像版本：${state.avatarRev.ifBlank { "未同步" }}",
                style = MiuixTheme.textStyles.body2,
            )
            Text(
                "主题版本：${state.themeRevision.ifBlank { "未同步" }}",
                style = MiuixTheme.textStyles.body2,
            )
            Text(
                "仅同步主题色 / 助手名 / 头像版本；不做模型选择、人设编辑、激活核验。",
                style = MiuixTheme.textStyles.footnote1,
                color = MiuixTheme.colorScheme.onBackgroundVariant,
            )
        }
    }
}

@Composable
private fun BatteryCard(context: Context) {
    var ignoring by remember {
        mutableStateOf(BatteryOptimizationHelper.isIgnoringBatteryOptimizations(context))
    }
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 6.dp),
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Text("电池白名单", style = MiuixTheme.textStyles.title2)
            Spacer(Modifier.height(6.dp))
            Text(
                "为保证手环连接与批准通知不被系统清理，建议将 Muse 同步器加入电池优化白名单。点击下方按钮在系统设置中选择「不限制」或「允许后台运行」。",
                style = MiuixTheme.textStyles.body2,
            )
            Spacer(Modifier.height(8.dp))
            Text(
                if (ignoring) "当前状态：已忽略电池优化" else "当前状态：未加入白名单（以系统页面为准）",
                style = MiuixTheme.textStyles.footnote1,
                color = MiuixTheme.colorScheme.onBackgroundVariant,
            )
            Spacer(Modifier.height(8.dp))
            Button(
                onClick = {
                    val ok = BatteryOptimizationHelper.openSettings(context)
                    ignoring = BatteryOptimizationHelper.isIgnoringBatteryOptimizations(context)
                    if (!ok) {
                        Toast.makeText(context, "无法打开系统设置", Toast.LENGTH_SHORT).show()
                    }
                },
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("打开电池优化设置")
            }
        }
    }
}

@Composable
private fun ApprovalCard(state: SyncUiState, context: Context) {
    if (state.pendingApprovals.isEmpty()) return
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 6.dp),
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Text(
                "待处理批准（${state.pendingApprovals.size}）",
                style = MiuixTheme.textStyles.title2,
            )
            state.pendingApprovals.forEach { approval ->
                Spacer(Modifier.height(8.dp))
                Text(
                    approval.title.ifBlank { "批准请求" },
                    style = MiuixTheme.textStyles.body1,
                )
                if (approval.detail.isNotBlank()) {
                    Text(
                        approval.detail.take(160),
                        style = MiuixTheme.textStyles.footnote1,
                        color = MiuixTheme.colorScheme.onBackgroundVariant,
                    )
                }
                Spacer(Modifier.height(6.dp))
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    val decisions = (if (approval.options.isNotEmpty()) approval.options else listOf("allow", "deny"))
                        .take(4)
                    decisions.forEach { decision ->
                        Button(
                            onClick = {
                                SyncStateStore.dispatch(SyncEvent.ApprovalResolved(approval.id))
                                SyncForegroundService.submitApproval(context, approval.id, decision)
                            },
                            modifier = Modifier.weight(1f),
                            colors = if (decision == "deny") {
                                ButtonDefaults.buttonColors()
                            } else {
                                ButtonDefaults.buttonColorsPrimary()
                            },
                        ) {
                            Text(decisionLabel(decision))
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun LogsCard(state: SyncUiState) {
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 6.dp),
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    "活动日志（脱敏）",
                    style = MiuixTheme.textStyles.title2,
                    modifier = Modifier.weight(1f),
                )
                Text(
                    "清空",
                    style = MiuixTheme.textStyles.button,
                    color = MiuixTheme.colorScheme.primary,
                    modifier = Modifier
                        .clip(CircleShape)
                        .clickable { SyncStateStore.dispatch(SyncEvent.LogsCleared) }
                        .padding(horizontal = 8.dp, vertical = 4.dp),
                )
            }
            Spacer(Modifier.height(4.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("all" to "全部", "in" to "接收", "out" to "发送").forEach { (key, label) ->
                    val selected = state.logFilter == key
                    Text(
                        label,
                        style = MiuixTheme.textStyles.footnote1,
                        color = if (selected) {
                            MiuixTheme.colorScheme.primary
                        } else {
                            MiuixTheme.colorScheme.onBackgroundVariant
                        },
                        modifier = Modifier
                            .clip(CircleShape)
                            .clickable { SyncStateStore.dispatch(SyncEvent.LogFilterChanged(key)) }
                            .padding(horizontal = 8.dp, vertical = 4.dp),
                    )
                }
            }
            Spacer(Modifier.height(4.dp))
            val logs = state.filteredLogs.takeLast(40).reversed()
            if (logs.isEmpty()) {
                Text(
                    "暂无活动。仅记录方向 / 类型 / 字节 / 时延，不记录聊天正文、批准详情或头像内容。",
                    style = MiuixTheme.textStyles.footnote1,
                    color = MiuixTheme.colorScheme.onBackgroundVariant,
                )
            } else {
                logs.forEach { entry ->
                    Text(
                        formatLogEntry(entry),
                        style = MiuixTheme.textStyles.footnote1,
                    )
                }
            }
        }
    }
}

@Composable
private fun DiagnosticsCard(state: SyncUiState) {
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 6.dp),
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Text("连接诊断（脱敏）", style = MiuixTheme.textStyles.title2)
            Spacer(Modifier.height(4.dp))
            if (state.diagnostics.isEmpty()) {
                Text(
                    "暂无诊断事件。",
                    style = MiuixTheme.textStyles.footnote1,
                    color = MiuixTheme.colorScheme.onBackgroundVariant,
                )
            } else {
                state.diagnostics.takeLast(20).reversed().forEach { event ->
                    Text(
                        DiagnosticSanitizer.formatLine(event),
                        style = MiuixTheme.textStyles.footnote1,
                    )
                }
            }
            Text(
                "数据来自 Python bridge diagnostics()，只展示方向 / 类型 / 字节 / 时延白名单字段。",
                style = MiuixTheme.textStyles.footnote2,
                color = MiuixTheme.colorScheme.onBackgroundVariant,
            )
        }
    }
}

@Composable
private fun FooterNote() {
    Column(modifier = Modifier.padding(horizontal = 20.dp, vertical = 12.dp)) {
        SmallTitle(text = "未验收项", insideMargin = androidx.compose.foundation.layout.PaddingValues(0.dp))
        Text(
            "真实 interconnect 链路、两端签名一致性、xms-wearable-lib 真机行为、NotifyApi 震动、launchWearApp 拉起手环页、锁屏/息屏行为均未在真机验收。",
            style = MiuixTheme.textStyles.footnote2,
            color = MiuixTheme.colorScheme.onBackgroundVariant,
        )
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
