package com.museband.app.notification

import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationCompat
import com.museband.app.MainActivity
import com.museband.app.R
import com.museband.app.service.SyncForegroundService
import com.museband.app.util.WearAppLauncher
import java.util.Collections

/**
 * 批准通知：本地 NotificationManager 强震兜底 + 可选 xms NotifyApi 反射尝试。
 * 普通消息不震动；批准请求只通知一次（幂等去重）；处理完成即撤销通知。
 * 真机震动强度、锁屏/息屏行为、拉起手环页未验收。
 */
class ApprovalNotifier(private val context: Context) {
    private val notifiedIds: MutableSet<String> = Collections.synchronizedSet(mutableSetOf<String>())

    private val manager: NotificationManager
        get() = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager

    fun notifyApproval(approvalId: String, title: String, detail: String) {
        if (approvalId.isBlank()) return
        if (!notifiedIds.add(approvalId)) return

        // 优先尝试 xms NotifyApi（反射，不可用时静默降级到本地通知）
        val xmsOk = try {
            WearAppLauncher.tryNotifyViaXms(context, "需要批准：$title", detail.take(80))
        } catch (_: Throwable) {
            false
        }
        if (xmsOk) return

        val launchIntent = WearAppLauncher.buildLaunchIntent(context)
            ?: Intent(context, MainActivity::class.java)
        val contentPending = PendingIntent.getActivity(
            context,
            approvalId.hashCode(),
            launchIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        val notification = NotificationCompat.Builder(context, NotificationHelper.CHANNEL_APPROVAL)
            .setSmallIcon(R.drawable.ic_stat_muse)
            .setContentTitle("需要批准：${title.take(40)}")
            .setContentText(detail.take(120))
            .setContentIntent(contentPending)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setCategory(NotificationCompat.CATEGORY_CALL)
            .setAutoCancel(true)
            .setVibrate(longArrayOf(0L, 600L, 200L, 600L, 200L, 600L))
            .setDefaults(NotificationCompat.DEFAULT_VIBRATE)
            .addAction(R.drawable.ic_stat_muse, "允许", decisionPending(approvalId, "allow", 1))
            .addAction(R.drawable.ic_stat_muse, "拒绝", decisionPending(approvalId, "deny", 2))
            .build()

        try {
            manager.notify(NotificationHelper.approvalTag(approvalId), notificationId(approvalId), notification)
        } catch (_: Throwable) {
            notifiedIds.remove(approvalId)
        }
    }

    fun cancelApproval(approvalId: String) {
        notifiedIds.remove(approvalId)
        try {
            manager.cancel(NotificationHelper.approvalTag(approvalId), notificationId(approvalId))
        } catch (_: Throwable) {
        }
    }

    private fun decisionPending(approvalId: String, decision: String, offset: Int): PendingIntent {
        val intent = Intent(context, ApprovalActionReceiver::class.java)
            .setAction(ApprovalActionReceiver.ACTION_APPROVAL_DECISION)
            .putExtra(SyncForegroundService.EXTRA_APPROVAL_ID, approvalId)
            .putExtra(SyncForegroundService.EXTRA_DECISION, decision)
        return PendingIntent.getBroadcast(
            context,
            (approvalId.hashCode() * 31) + offset,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
    }

    private fun notificationId(approvalId: String): Int =
        NOTIFICATION_ID_BASE + (approvalId.hashCode() and 0x0FFF)

    companion object {
        private const val NOTIFICATION_ID_BASE = 2000
    }
}
