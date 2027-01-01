package com.museband.app.util

import android.content.Context
import android.content.Intent
import android.util.Log

/**
 * 拉起小米运动健康（手环页）与 xms NotifyApi 的反射封装。
 * 仓库未随附 xms-wearable-lib AAR，失败时降级为本地通知/主界面；真机行为未验收。
 */
object WearAppLauncher {
    private const val TAG = "WearAppLauncher"
    private val WEAR_PACKAGES = listOf("com.miui.health", "com.xiaomi.wearable")
    private val NOTIFY_CLASSES = listOf(
        "com.xiaomi.xms.wearable.notify.NotifyApi",
        "com.xiaomi.xms.wearable.Wearable",
    )

    fun buildLaunchIntent(context: Context): Intent? {
        val pm = context.packageManager
        for (pkg in WEAR_PACKAGES) {
            try {
                val intent = pm.getLaunchIntentForPackage(pkg)
                if (intent != null) return intent
            } catch (_: Throwable) {
                // continue
            }
        }
        return null
    }

    fun launchWearApp(context: Context): Boolean {
        val intent = buildLaunchIntent(context)
        if (intent != null) {
            return try {
                context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                true
            } catch (t: Throwable) {
                Log.w(TAG, "launch wear app failed", t)
                false
            }
        }
        return false
    }

    fun isXmsNotifyAvailable(): Boolean = NOTIFY_CLASSES.any { name ->
        try {
            Class.forName(name)
            true
        } catch (_: Throwable) {
            false
        }
    }

    /** 反射尝试 xms NotifyApi 通知；不可用或失败返回 false，由本地 NotificationManager 兜底。 */
    fun tryNotifyViaXms(context: Context, title: String, body: String): Boolean {
        if (!isXmsNotifyAvailable()) return false
        return try {
            for (name in NOTIFY_CLASSES) {
                val cls = try {
                    Class.forName(name)
                } catch (_: Throwable) {
                    continue
                }
                val method = cls.methods.firstOrNull { m ->
                    m.name in setOf("notify", "sendNotification", "showNotification") &&
                        m.parameterCount >= 2
                } ?: continue
                val args = method.parameterTypes.mapIndexed { index, type ->
                    when {
                        type == String::class.java -> if (index == 0) title else body
                        Context::class.java.isAssignableFrom(type) -> context
                        else -> null
                    }
                }.toTypedArray()
                val target = try {
                    val getInstance = cls.methods.firstOrNull { it.name == "getInstance" && it.parameterCount == 0 }
                    getInstance?.invoke(null)
                } catch (_: Throwable) {
                    null
                }
                if (target != null) {
                    method.invoke(target, *args)
                    return true
                }
            }
            false
        } catch (t: Throwable) {
            Log.w(TAG, "xms notify reflection failed", t)
            false
        }
    }
}
