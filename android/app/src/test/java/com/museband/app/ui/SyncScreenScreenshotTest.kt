package com.museband.app.ui

import android.graphics.Bitmap
import android.os.Looper
import androidx.compose.runtime.remember
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.test.captureToImage
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performScrollToIndex
import com.museband.app.SyncStateStore
import com.museband.app.core.ActivityLogEntry
import com.museband.app.core.ApprovalRequest
import com.museband.app.core.ConnectionState
import com.museband.app.core.ConnectionStatus
import com.museband.app.core.PairingStatus
import com.museband.app.core.SanitizedEvent
import com.museband.app.core.SyncUiState
import com.museband.app.data.SyncPrefs
import org.junit.After
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import org.robolectric.annotation.LooperMode
import top.yukonga.miuix.kmp.theme.ColorSchemeMode
import top.yukonga.miuix.kmp.theme.MiuixTheme
import top.yukonga.miuix.kmp.theme.ThemeController
import java.io.File
import java.io.FileOutputStream

/**
 * 无头截图测试：Robolectric NATIVE 图形 + Compose UI Test 渲染真实同步器界面并输出 PNG。
 *
 * 输出目录：-Dmuse.screenshot.dir 指定的目录；未指定时为模块目录下的 build/outputs/screenshots。
 * 依赖 build.gradle.kts 中：
 *   testOptions.unitTests.isIncludeAndroidResources = true
 *   testImplementation("org.robolectric:robolectric:4.18.1")
 *   testImplementation("org.jetbrains.compose.ui:ui-test-junit4-android:1.13.0")
 *   debugImplementation("androidx.compose.ui:ui-test-manifest:1.13.0")
 *
 * 说明：直接渲染 [SyncApp]（由 [SyncStateStore] 提供状态），不依赖 SyncScreen/SyncActions 的具体签名；
 * 若后续 UI 重写改变了 SyncApp 的入口签名或使其产生副作用，需要同步调整本文件。
 */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@LooperMode(LooperMode.Mode.PAUSED)
@Config(sdk = [35], qualifiers = "w393dp-h873dp-notnight-440dpi")
class SyncScreenScreenshotTest {

    @get:Rule
    val composeRule = createComposeRule()

    @After
    fun resetStore() {
        SyncStateStore.setState { SyncUiState() }
    }

    @Test
    fun disconnectedUnpaired() {
        capture(
            fileName = "01-disconnected-unpaired.png",
            state = SyncUiState(
                serviceRunning = false,
                connection = ConnectionStatus(
                    state = ConnectionState.DISCONNECTED,
                    transport = "未检测",
                    detail = "同步服务未启动",
                ),
                pairing = PairingStatus(
                    paired = false,
                    label = "未配对",
                    bleName = "",
                    hasSdkToken = false,
                    busy = false,
                    detail = "尚未扫描到手环",
                ),
                bridgeReady = false,
                bridgeError = null,
                localLoopback = false,
            ),
        )
    }

    @Test
    fun connectedPairedWithApprovalAndLogs() {
        val now = FIXED_TIMESTAMP
        capture(
            fileName = "02-connected-paired-approval.png",
            state = SyncUiState(
                serviceRunning = true,
                connection = ConnectionStatus(
                    state = ConnectionState.CONNECTED,
                    transport = "XMS Wearable",
                    detail = "会话已建立，心跳正常",
                    sdkMode = "SDK",
                    stats = "TX 18 · RX 16 · 平均 42ms",
                    lastActivityAt = now,
                ),
                pairing = PairingStatus(
                    paired = true,
                    label = "已配对",
                    bleName = "Muse Band 9",
                    hasSdkToken = true,
                    busy = false,
                    detail = "BLE 已连接",
                ),
                themeColor = "#3482ff",
                assistantName = "小星",
                avatarRev = "rev-7",
                themeRevision = "r12",
                pendingApprovals = listOf(
                    ApprovalRequest(
                        id = "approval-1",
                        title = "发送消息到手环",
                        detail = "确认将「今晚 8 点提醒我喝水」同步到手环？",
                        options = listOf("allow", "deny"),
                        receivedAt = now,
                    ),
                    ApprovalRequest(
                        id = "approval-2",
                        title = "更新主题外观",
                        detail = "同步主题色 #3482ff 与助手头像",
                        options = listOf("once", "deny"),
                        receivedAt = now - 60_000L,
                    ),
                ),
                logs = listOf(
                    ActivityLogEntry(now - 300_000L, "out", "message.send", 128, 42L, "上行文本"),
                    ActivityLogEntry(now - 240_000L, "in", "message.ack", 8, 18L, "手环确认"),
                    ActivityLogEntry(now - 180_000L, "out", "theme.push", 64, 55L, "主题色同步"),
                    ActivityLogEntry(now - 120_000L, "in", "approval.request", 256, 33L, "等待批准"),
                ),
                logFilter = "all",
                diagnostics = listOf(
                    SanitizedEvent("out", "message.send", 128, 42L),
                    SanitizedEvent("in", "message.ack", 8, 18L),
                    SanitizedEvent("out", "theme.push", 64, 55L),
                ),
                bridgeReady = true,
                bridgeError = null,
                localLoopback = false,
            ),
        )
    }

    @Test
    fun pairingBusy() {
        val now = FIXED_TIMESTAMP
        capture(
            fileName = "03-pairing-busy.png",
            state = SyncUiState(
                serviceRunning = true,
                connection = ConnectionStatus(
                    state = ConnectionState.CONNECTING,
                    transport = "BLE GATT",
                    detail = "正在与手环建立加密会话",
                    sdkMode = "BLE",
                    stats = "TX 3 · RX 2",
                    lastActivityAt = now,
                ),
                pairing = PairingStatus(
                    paired = false,
                    label = "配对中",
                    bleName = "Muse Band 9",
                    hasSdkToken = false,
                    busy = true,
                    detail = "等待手环端确认配对",
                ),
                themeColor = "#36d167",
                logs = listOf(
                    ActivityLogEntry(now - 30_000L, "out", "pair.request", 48, 70L, "发起配对"),
                    ActivityLogEntry(now - 10_000L, "in", "pair.challenge", 32, 25L, "等待确认"),
                ),
                diagnostics = listOf(
                    SanitizedEvent("out", "pair.request", 48, 70L),
                    SanitizedEvent("in", "pair.challenge", 32, 25L),
                ),
                bridgeReady = true,
                bridgeError = null,
                localLoopback = false,
            ),
        )
    }

    @Test
    @Config(sdk = [35], qualifiers = "w393dp-h873dp-night-440dpi")
    fun darkConnected() {
        val now = FIXED_TIMESTAMP
        capture(
            fileName = "04-dark-connected.png",
            state = SyncUiState(
                serviceRunning = true,
                connection = ConnectionStatus(
                    state = ConnectionState.CONNECTED,
                    transport = "XMS Wearable",
                    detail = "会话已建立，心跳正常",
                    sdkMode = "SDK",
                    stats = "TX 12 · RX 10",
                    lastActivityAt = now,
                ),
                pairing = PairingStatus(
                    paired = true,
                    label = "已配对",
                    bleName = "Muse Band 9",
                    hasSdkToken = true,
                    busy = false,
                    detail = "BLE 已连接",
                ),
                themeColor = "#7c4dff",
                assistantName = "小星",
                avatarRev = "rev-7",
                themeRevision = "r12",
                pendingApprovals = listOf(
                    ApprovalRequest(
                        id = "approval-dark-1",
                        title = "发送消息到手环",
                        detail = "确认将「明早 7 点叫醒我」同步到手环？",
                        options = listOf("allow", "deny"),
                        receivedAt = now,
                    ),
                ),
                logs = listOf(
                    ActivityLogEntry(now - 90_000L, "out", "message.send", 96, 38L, "上行文本"),
                    ActivityLogEntry(now - 60_000L, "in", "message.ack", 8, 16L, "手环确认"),
                ),
                logFilter = "all",
                diagnostics = listOf(
                    SanitizedEvent("out", "message.send", 96, 38L),
                    SanitizedEvent("in", "message.ack", 8, 16L),
                ),
                bridgeReady = true,
                bridgeError = null,
                localLoopback = false,
            ),
        )
    }

    @Test
    fun connectedScrolledSections() {
        val state = connectedPairedState()
        val app = RuntimeEnvironment.getApplication()
        SyncPrefs(app).themeColor = state.themeColor
        SyncStateStore.setState { state }

        composeRule.setContent {
            val controller = remember { ThemeController(ColorSchemeMode.System) }
            MiuixTheme(controller = controller) {
                SyncApp()
            }
        }
        composeRule.waitForIdle()
        shadowOf(Looper.getMainLooper()).idle()
        composeRule.waitForIdle()

        for ((index, name) in listOf(
            1 to "05-pairing-section.png",
            2 to "06-appearance-section.png",
            4 to "07-approvals-section.png",
            5 to "08-logs-section.png",
        )) {
            composeRule.onNodeWithTag("sync_list").performScrollToIndex(index)
            composeRule.waitForIdle()
            val bitmap = composeRule.onRoot().captureToImage(timeoutMillis = 5_000L).asAndroidBitmap()
            assertTrue("$name 截图尺寸为空", bitmap.width > 0 && bitmap.height > 0)
            assertTrue("$name 截图为纯色空白图", !isUniform(bitmap))
            val file = saveScreenshot(name, bitmap)
            assertTrue("$name 未写出有效 PNG", file.isFile && file.length() > 0L)
            println("[muse-screenshot] $name ${bitmap.width}x${bitmap.height} -> ${file.absolutePath}")
        }
    }

    private fun connectedPairedState(): SyncUiState {
        val now = FIXED_TIMESTAMP
        return SyncUiState(
            serviceRunning = true,
            connection = ConnectionStatus(
                state = ConnectionState.CONNECTED,
                transport = "XMS Wearable",
                detail = "会话已建立，心跳正常",
                sdkMode = "SDK",
                stats = "TX 18 · RX 16 · 平均 42ms",
                lastActivityAt = now,
            ),
            pairing = PairingStatus(
                paired = true,
                label = "已配对",
                bleName = "Muse Band 9",
                hasSdkToken = true,
                busy = false,
                detail = "BLE 已连接",
            ),
            themeColor = "#3482ff",
            assistantName = "小星",
            avatarRev = "rev-7",
            themeRevision = "r12",
            pendingApprovals = listOf(
                ApprovalRequest(
                    id = "approval-1",
                    title = "发送消息到手环",
                    detail = "确认将「今晚 8 点提醒我喝水」同步到手环？",
                    options = listOf("allow", "deny"),
                    receivedAt = now,
                ),
            ),
            logs = listOf(
                ActivityLogEntry(now - 300_000L, "out", "message.send", 128, 42L, "上行文本"),
                ActivityLogEntry(now - 240_000L, "in", "message.ack", 8, 18L, "手环确认"),
            ),
            logFilter = "all",
            diagnostics = listOf(
                SanitizedEvent("out", "message.send", 128, 42L),
                SanitizedEvent("in", "message.ack", 8, 18L),
            ),
            bridgeReady = true,
            bridgeError = null,
            localLoopback = false,
        )
    }

    private fun capture(fileName: String, state: SyncUiState) {
        val app = RuntimeEnvironment.getApplication()
        // SyncApp 启动时会从 SharedPreferences 读取主题色并派发 ThemeColorChanged，这里先对齐，避免覆盖测试状态。
        SyncPrefs(app).themeColor = state.themeColor
        SyncStateStore.setState { state }

        composeRule.setContent {
            val controller = remember { ThemeController(ColorSchemeMode.System) }
            MiuixTheme(controller = controller) {
                SyncApp()
            }
        }
        composeRule.waitForIdle()
        shadowOf(Looper.getMainLooper()).idle()
        composeRule.waitForIdle()

        val bitmap = composeRule.onRoot().captureToImage(timeoutMillis = 5_000L).asAndroidBitmap()
        assertTrue("$fileName 截图尺寸为空: ${bitmap.width}x${bitmap.height}", bitmap.width > 0 && bitmap.height > 0)
        assertTrue("$fileName 截图为纯色空白图（渲染可能未完成）", !isUniform(bitmap))
        val file = saveScreenshot(fileName, bitmap)
        assertTrue("$fileName 未写出有效 PNG: ${file.absolutePath}", file.isFile && file.length() > 0L)
        println("[muse-screenshot] $fileName ${bitmap.width}x${bitmap.height} -> ${file.absolutePath}")
    }

    private fun saveScreenshot(fileName: String, bitmap: Bitmap): File {
        val configured = System.getProperty("muse.screenshot.dir")
        val dir = if (configured.isNullOrBlank()) {
            File("build/outputs/screenshots")
        } else {
            File(configured)
        }
        if (!dir.exists() && !dir.mkdirs() && !dir.isDirectory) {
            error("无法创建截图输出目录: ${dir.absolutePath}")
        }
        val outFile = File(dir, fileName)
        FileOutputStream(outFile).use { out ->
            val ok = bitmap.compress(Bitmap.CompressFormat.PNG, 100, out)
            if (!ok) error("PNG 编码失败: ${outFile.absolutePath}")
        }
        return outFile
    }

    private fun isUniform(bitmap: Bitmap): Boolean {
        val first = bitmap.getPixel(0, 0)
        val cols = 48
        val rows = 48
        for (r in 0 until rows) {
            val y = (bitmap.height - 1) * r / (rows - 1)
            for (c in 0 until cols) {
                val x = (bitmap.width - 1) * c / (cols - 1)
                if (bitmap.getPixel(x, y) != first) return false
            }
        }
        return true
    }

    private companion object {
        /** 固定时间戳（2026-01-01T00:00:00Z），保证日志/时间格式化稳定可复现。 */
        const val FIXED_TIMESTAMP = 1767225600000L
    }
}
