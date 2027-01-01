package com.museband.app.bridge

import android.content.Context
import android.util.Log
import com.chaquo.python.Kwarg
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.File
import java.util.function.Consumer

/**
 * Chaquopy 桥接封装：Kotlin -> muse_sync.bridge.MuseSyncBridge。
 *
 * 对应后端契约（android/app/src/main/python/muse_sync/bridge.py）：
 * - MuseSyncBridge(state_dir, sdk_token_path, fake_sdk, host_provider=...)
 * - start(on_outgoing, on_event=None)
 * - on_incoming(raw), on_band_connected(), status_json(), diagnostics_json(), drain_events()
 * - set_theme_color(hex), submit_approval(id, decision, by='phone'), stop()
 *
 * 全部为运行期动态调用 + try/catch 容错：Python 模块/方法异常不会让前台服务崩溃。
 * 路径通过环境变量 MUSEGADGET_STATE_DIR 指向应用私有目录 files/muse_sync；
 * token 由 SDK 自行读取该私有目录，Kotlin 不读取、不记录、不写日志。
 */
class PythonBridge(private val context: Context) {
    private var python: Python? = null
    private var bridge: PyObject? = null

    @Volatile
    var lastError: String? = null
        private set

    @Volatile
    var usingFakeFallback: Boolean = false
        private set

    fun isReady(): Boolean = bridge != null

    @Synchronized
    private fun ensurePython(): Boolean {
        python?.let { return true }
        return try {
            if (!Python.isStarted()) {
                Python.start(AndroidPlatform(context.applicationContext))
            }
            python = Python.getInstance()
            true
        } catch (t: Throwable) {
            lastError = "Python 启动失败：${t.javaClass.simpleName}"
            Log.w(TAG, "python start failed", t)
            false
        }
    }

    @Synchronized
    fun start(onOutgoing: (String) -> Unit, onEvent: (String) -> Unit): Boolean {
        if (bridge != null) return true
        if (!ensurePython()) return false
        val py = python ?: return false

        val stateDirFile = File(context.filesDir, "muse_sync").apply { mkdirs() }
        val stateDir = stateDirFile.absolutePath
        val tokenPath = File(stateDirFile, "sdk_token").absolutePath
        setEnv(py, "MUSEGADGET_STATE_DIR", stateDir)

        val module = try {
            py.getModule("muse_sync.bridge")
        } catch (t: Throwable) {
            lastError = "未找到 Python 模块 muse_sync.bridge：${t.javaClass.simpleName}"
            Log.w(TAG, "bridge module missing", t)
            return false
        }

        val hostProvider = makeHealthProvider(py, PhoneHealthHost(context))
        val outgoingConsumer = Consumer<String> { frame ->
            try {
                onOutgoing(frame)
            } catch (t: Throwable) {
                Log.w(TAG, "onOutgoing callback failed", t)
            }
        }
        val eventConsumer = Consumer<PyObject> { event ->
            try {
                onEvent(toJsonString(py, event))
            } catch (t: Throwable) {
                Log.w(TAG, "onEvent callback failed", t)
            }
        }

        // 1) 真机优先 fake_sdk=False（延迟 import musegadget）
        val real = createBridge(module, stateDir, tokenPath, fakeSdk = false, hostProvider = hostProvider)
        if (real != null) {
            if (tryStart(real, outgoingConsumer, eventConsumer)) {
                bridge = real
                usingFakeFallback = false
                lastError = null
                return true
            }
            try {
                real.callAttr("stop")
            } catch (_: Throwable) {
            }
        }

        // 2) 仓库未打包 musegadget SDK 时降级 FakeSdk，保证 UI/协议演示可用；状态显示 sdkMode=fake
        val fake = createBridge(module, stateDir, tokenPath, fakeSdk = true, hostProvider = hostProvider)
        if (fake != null && tryStart(fake, outgoingConsumer, eventConsumer)) {
            bridge = fake
            usingFakeFallback = true
            lastError = "未找到 musegadget SDK，已降级 FakeSdk（真机 SDK 同步未验收）"
            return true
        }

        lastError = lastError ?: "无法启动 MuseSyncBridge"
        return false
    }

    private fun tryStart(
        instance: PyObject,
        outgoing: Consumer<String>,
        event: Consumer<PyObject>,
    ): Boolean {
        return try {
            try {
                instance.callAttr("start", outgoing, event)
            } catch (t: Throwable) {
                Log.w(TAG, "start with callbacks failed, retry with outgoing only", t)
                instance.callAttr("start", outgoing)
            }
            true
        } catch (t: Throwable) {
            lastError = "bridge.start 失败：${t.javaClass.simpleName}: ${t.message?.take(120)}"
            Log.w(TAG, "bridge start failed", t)
            false
        }
    }

    private fun createBridge(
        module: PyObject,
        stateDir: String,
        tokenPath: String,
        fakeSdk: Boolean,
        hostProvider: PyObject?,
    ): PyObject? {
        val kwargs = arrayOf<Any?>(
            Kwarg("state_dir", stateDir),
            Kwarg("sdk_token_path", tokenPath),
            Kwarg("fake_sdk", fakeSdk),
            Kwarg("host_provider", hostProvider),
        )
        val attempts: List<() -> PyObject?> = listOf(
            { module.callAttr("MuseSyncBridge", *kwargs) },
            { module.callAttr("MuseSyncBridge", stateDir) },
            { module.callAttr("MuseSyncBridge") },
            { module.callAttr("create_bridge") },
        )
        for (attempt in attempts) {
            try {
                val obj = attempt()
                if (obj != null) return obj
            } catch (t: Throwable) {
                lastError = "MuseSyncBridge 创建失败：${t.javaClass.simpleName}: ${t.message?.take(120)}"
                Log.w(TAG, "bridge construct attempt failed", t)
            }
        }
        return null
    }

    @Synchronized
    fun stop() {
        val b = bridge
        bridge = null
        if (b != null) {
            try {
                b.callAttr("stop")
            } catch (t: Throwable) {
                Log.w(TAG, "bridge stop failed", t)
            }
        }
    }

    fun onIncoming(frame: String): Boolean {
        val b = bridge ?: return false
        return try {
            b.callAttr("on_incoming", frame)
            true
        } catch (t: Throwable) {
            lastError = "on_incoming 失败：${t.javaClass.simpleName}"
            false
        }
    }

    /** 兼容任务描述中的 on_outgoing 调用入口；后端契约里 on_outgoing 是 Python->Kotlin 回调。 */
    fun onOutgoing(frame: String): Boolean {
        val b = bridge ?: return false
        return try {
            b.callAttr("on_outgoing", frame)
            true
        } catch (_: Throwable) {
            false
        }
    }

    fun onBandConnected(): Boolean {
        val b = bridge ?: return false
        return try {
            b.callAttr("on_band_connected")
            true
        } catch (_: Throwable) {
            false
        }
    }

    fun statusJson(): String? = callJson("status_json", "status")

    fun diagnosticsJson(): String? = callJson("diagnostics_json", "diagnostics")

    fun drainEventsJson(): String? = callJson("drain_events")

    private fun callJson(vararg names: String): String? {
        val b = bridge ?: return null
        val py = python ?: return null
        for (name in names) {
            try {
                val result = b.callAttr(name) ?: continue
                return toJsonString(py, result)
            } catch (_: Throwable) {
                // try next method name
            }
        }
        return null
    }

    fun setThemeColor(hex: String): Boolean {
        val b = bridge ?: return false
        return try {
            b.callAttr("set_theme_color", hex)
            true
        } catch (_: Throwable) {
            false
        }
    }

    fun submitApproval(approvalId: String, decision: String): Boolean {
        val b = bridge ?: return false
        return try {
            b.callAttr("submit_approval", approvalId, decision, "phone")
            true
        } catch (_: Throwable) {
            try {
                b.callAttr("submit_approval", approvalId, decision)
                true
            } catch (_: Throwable) {
                false
            }
        }
    }

    // ---- 配对 / BLE / 真实 SDK 控制 ----

    /** 供前台服务在配对前确认 Python 已启动（不要求 bridge 已 start）。 */
    fun ensurePythonStarted(): Boolean = ensurePython()

    private fun stateDirPath(): String {
        val dir = File(context.filesDir, "muse_sync").apply { mkdirs() }
        return dir.absolutePath
    }

    /** 保存 SDK Token 到应用私有目录（不读取/不打印/不进日志）。 */
    fun saveSdkToken(token: String): Boolean {
        if (!ensurePython()) return false
        val py = python ?: return false
        val stateDir = stateDirPath()
        setEnv(py, "MUSEGADGET_STATE_DIR", stateDir)
        return try {
            val module = py.getModule("muse_sync.pairing")
            module.callAttr("save_sdk_token", stateDir, token)
            true
        } catch (t: Throwable) {
            lastError = "保存 SDK Token 失败：${t.javaClass.simpleName}"
            Log.w(TAG, "save sdk token failed", t)
            false
        }
    }

    fun bleName(): String? {
        if (!ensurePython()) return null
        val py = python ?: return null
        val stateDir = stateDirPath()
        setEnv(py, "MUSEGADGET_STATE_DIR", stateDir)
        return try {
            py.getModule("muse_sync.pairing")
                .callAttr("get_ble_name", stateDir)
                .toString()
        } catch (t: Throwable) {
            Log.w(TAG, "ble name failed", t)
            null
        }
    }

    /**
     * 阻塞运行 BLE 配对广播窗口（由前台服务 IO 协程调用）。
     * transport 为 BleTransport 实例，Python 侧通过回调 on_write/on_disconnect 驱动 SetupController。
     */
    fun runPairing(transport: Any, sdkToken: String, timeoutSec: Int): Boolean {
        if (!ensurePython()) return false
        val py = python ?: return false
        val stateDir = stateDirPath()
        setEnv(py, "MUSEGADGET_STATE_DIR", stateDir)
        return try {
            val module = py.getModule("muse_sync.pairing")
            module.callAttr("run_pairing", transport, stateDir, sdkToken, timeoutSec)
                .toBoolean()
        } catch (t: Throwable) {
            lastError = "BLE 配对失败：${t.javaClass.simpleName}: ${t.message?.take(100)}"
            Log.w(TAG, "run pairing failed", t)
            false
        }
    }

    /** 配对完成后重启真实 SDK 运行时，尽快使用新配对连接。 */
    fun refreshSdk(): Boolean {
        val b = bridge ?: return false
        return try {
            b.callAttr("refresh_sdk")
            true
        } catch (_: Throwable) {
            false
        }
    }

    fun pairingStatusJson(): String? = callJson("pairing_status_json")

    private fun setEnv(py: Python, key: String, value: String) {
        try {
            val os = py.getModule("os")
            val environ = os.get("environ") ?: return
            environ.callAttr("__setitem__", key, value)
        } catch (t: Throwable) {
            Log.w(TAG, "set env failed: $key", t)
        }
    }

    /**
     * 构造 host_provider() -> dict 供 device.health 上报手机电量/网络/手环连接。
     * 在 Python 侧用 exec 包一层，确保返回真正的 Python dict（后端用 isinstance(..., dict) 判断）。
     */
    private fun makeHealthProvider(py: Python, host: PhoneHealthHost): PyObject? {
        return try {
            val builtins = py.getModule("builtins")
            val ns = builtins.callAttr("dict")
            val code = "def _make_provider(host):\n" +
                "    def provider():\n" +
                "        try:\n" +
                "            return {'battery': int(host.battery()), 'network': str(host.network()), 'bandConnected': bool(host.bandConnected())}\n" +
                "        except Exception:\n" +
                "            return {}\n" +
                "    return provider\n"
            builtins.callAttr("exec", code, ns)
            val factory = ns.get("_make_provider") ?: return null
            factory.call(host)
        } catch (t: Throwable) {
            Log.w(TAG, "make health provider failed", t)
            null
        }
    }

    private fun toJsonString(py: Python, obj: PyObject?): String {
        if (obj == null) return "null"
        return try {
            val typeName = try {
                obj.callAttr("__class__").get("__name__").toString()
            } catch (_: Throwable) {
                ""
            }
            if (typeName == "str") {
                obj.toString()
            } else {
                py.getModule("json").callAttr("dumps", obj).toString()
            }
        } catch (_: Throwable) {
            try {
                obj.toString()
            } catch (_: Throwable) {
                "null"
            }
        }
    }

    /** 手机电量/网络/手环连接，供 Python 侧 device.health 命令读取。 */
    class PhoneHealthHost(private val context: Context) {
        fun battery(): Int {
            return try {
                val bm = context.getSystemService(Context.BATTERY_SERVICE) as? android.os.BatteryManager
                bm?.getIntProperty(android.os.BatteryManager.BATTERY_PROPERTY_CAPACITY) ?: -1
            } catch (_: Throwable) {
                -1
            }
        }

        fun network(): String {
            return try {
                val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as? android.net.ConnectivityManager
                val network = cm?.activeNetwork ?: return "none"
                val caps = cm.getNetworkCapabilities(network) ?: return "unknown"
                when {
                    caps.hasTransport(android.net.NetworkCapabilities.TRANSPORT_WIFI) -> "wifi"
                    caps.hasTransport(android.net.NetworkCapabilities.TRANSPORT_CELLULAR) -> "cellular"
                    caps.hasTransport(android.net.NetworkCapabilities.TRANSPORT_ETHERNET) -> "ethernet"
                    else -> "other"
                }
            } catch (_: Throwable) {
                "unknown"
            }
        }

        fun bandConnected(): Boolean = false
    }

    companion object {
        private const val TAG = "PythonBridge"
    }
}
