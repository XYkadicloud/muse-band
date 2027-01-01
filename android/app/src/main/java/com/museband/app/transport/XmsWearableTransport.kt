package com.museband.app.transport

import android.content.Context
import android.util.Log

/**
 * 小米穿戴开放接口（xms-wearable-lib）传输适配。
 *
 * 注意：仓库未随附 xms-wearable-lib AAR（官方未在 Maven Central 公开分发），
 * 因此这里只做运行期反射探测；类不存在时 isAvailable()=false，由上层降级为 NoopTransport
 * 并在 UI 显示「未连接 / 未安装穿戴组件」。
 *
 * 真机 interconnect 建连、消息收发、NotifyApi 震动、launchWearApp 均未验收。
 */
class XmsWearableTransport(private val context: Context) : InterconnectTransport {
    override val name: String = "小米穿戴开放接口（xms-wearable-lib）"

    private var frameCallback: ((String) -> Unit)? = null
    private var stateCallback: ((String) -> Unit)? = null
    private var running: Boolean = false
    private var apiObject: Any? = null

    override fun isAvailable(): Boolean = findEntryClass() != null

    override fun start(onFrame: (String) -> Unit, onState: (String) -> Unit): Boolean {
        frameCallback = onFrame
        stateCallback = onState
        val className = findEntryClass()
        if (className == null) {
            onState("未安装穿戴组件 xms-wearable-lib（真机未验收）")
            return false
        }
        return try {
            val cls = Class.forName(className)
            val instance = tryGetInstance(cls)
                ?: cls.getDeclaredConstructor().newInstance()
            apiObject = instance
            running = true
            onState("已探测到 $className（真机 interconnect 链路未验收）")
            true
        } catch (t: Throwable) {
            Log.w(TAG, "xms init failed", t)
            onState("穿戴组件初始化失败：${t.javaClass.simpleName}（真机未验收）")
            false
        }
    }

    override fun send(frame: String): Boolean {
        if (!running) return false
        val api = apiObject ?: return false
        return try {
            val method = api.javaClass.methods.firstOrNull { m ->
                m.name in SEND_METHOD_NAMES && m.parameterCount > 0
            } ?: return false
            val args = method.parameterTypes.map { type ->
                when {
                    type == String::class.java -> frame
                    Context::class.java.isAssignableFrom(type) -> context
                    else -> null
                }
            }.toTypedArray()
            method.invoke(api, *args)
            true
        } catch (t: Throwable) {
            Log.w(TAG, "xms send failed", t)
            false
        }
    }

    override fun stop() {
        running = false
        apiObject = null
        frameCallback = null
        stateCallback = null
    }

    private fun findEntryClass(): String? {
        for (candidate in ENTRY_CLASSES) {
            try {
                Class.forName(candidate)
                return candidate
            } catch (_: Throwable) {
                // not present
            }
        }
        return null
    }

    private fun tryGetInstance(cls: Class<*>): Any? {
        return try {
            val getInstance = cls.methods.firstOrNull { it.name == "getInstance" && it.parameterCount == 0 }
            getInstance?.invoke(null)
        } catch (_: Throwable) {
            null
        }
    }

    companion object {
        private const val TAG = "XmsTransport"

        // xms-wearable-lib 可能入口类名（真机接入 AAR 后需核对真实 API）
        private val ENTRY_CLASSES = listOf(
            "com.xiaomi.xms.wearable.Wearable",
            "com.xiaomi.xms.wearable.WearableApi",
            "com.xiaomi.xms.wearable.node.NodeApi",
            "com.xiaomi.xms.wearable.message.MessageApi",
        )

        private val SEND_METHOD_NAMES = setOf(
            "sendMessage",
            "sendData",
            "send",
        )
    }
}
