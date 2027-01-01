package com.museband.app.transport

/**
 * 只负责收发字符串帧的 interconnect 传输桥。
 * 协议逻辑全部在 Python bridge，Kotlin 侧不做协议编解码。
 */
interface InterconnectTransport {
    val name: String
    fun isAvailable(): Boolean
    fun start(onFrame: (String) -> Unit, onState: (String) -> Unit): Boolean
    fun send(frame: String): Boolean
    fun stop()
}

class NoopTransport(private val reason: String) : InterconnectTransport {
    override val name: String = "未连接（$reason）"

    override fun isAvailable(): Boolean = false

    override fun start(onFrame: (String) -> Unit, onState: (String) -> Unit): Boolean {
        onState("未连接：$reason")
        return false
    }

    override fun send(frame: String): Boolean = false

    override fun stop() = Unit
}

/**
 * 本地回环调试传输：不连接真实手环，仅用于无穿戴组件时的 UI 演示/本地验证。
 * send() 不会自动回环，避免与协议层形成无限回声；测试可调用 simulateIncoming() 注入帧。
 */
class LocalLoopbackTransport : InterconnectTransport {
    override val name: String = "本地回环（调试）"

    private var callback: ((String) -> Unit)? = null
    private var running: Boolean = false

    override fun isAvailable(): Boolean = true

    override fun start(onFrame: (String) -> Unit, onState: (String) -> Unit): Boolean {
        callback = onFrame
        running = true
        onState("本地回环已就绪（未连接真实手环）")
        return true
    }

    override fun send(frame: String): Boolean = running

    fun simulateIncoming(frame: String): Boolean {
        if (!running) return false
        callback?.invoke(frame)
        return true
    }

    override fun stop() {
        running = false
        callback = null
    }
}

object TransportFactory {
    fun create(context: android.content.Context, preferLoopback: Boolean): InterconnectTransport {
        if (preferLoopback) return LocalLoopbackTransport()
        val xms = XmsWearableTransport(context)
        return if (xms.isAvailable()) {
            xms
        } else {
            NoopTransport("未安装穿戴组件 xms-wearable-lib（真机未验收）")
        }
    }
}
