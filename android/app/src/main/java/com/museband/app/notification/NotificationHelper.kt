package com.museband.app.notification

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationCompat
import com.museband.app.MainActivity
import com.museband.app.R
import com.museband.app.service.SyncForegroundService

class NotificationHelper(private val context: Context) {
    private val manager: NotificationManager
        get() = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager

    fun createChannels() {
        val serviceChannel = NotificationChannel(
            CHANNEL_SERVICE,
            "同步服务",
            NotificationManager.IMPORTANCE_LOW,
        ).apply {
            description = "Muse 同步器前台服务常驻通知"
            setShowBadge(false)
        }
        val approvalChannel = NotificationChannel(
            CHANNEL_APPROVAL,
            "批准提醒",
            NotificationManager.IMPORTANCE_HIGH,
        ).apply {
            description = "收到手环/助手批准请求时的强震提醒"
            enableVibration(true)
            vibrationPattern = longArrayOf(0L, 600L, 200L, 600L, 200L, 600L)
            setShowBadge(true)
        }
        val messageChannel = NotificationChannel(
            CHANNEL_MESSAGE,
            "普通消息",
            NotificationManager.IMPORTANCE_LOW,
        ).apply {
            description = "普通消息通知（不震动）"
            enableVibration(false)
            setSound(null, null)
            setShowBadge(false)
        }
        try {
            manager.createNotificationChannel(serviceChannel)
            manager.createNotificationChannel(approvalChannel)
            manager.createNotificationChannel(messageChannel)
        } catch (_: Throwable) {
            // ignore channel creation failure
        }
    }

    fun buildServiceNotification(statusText: String): Notification {
        val stopIntent = Intent(context, SyncForegroundService::class.java)
            .setAction(SyncForegroundService.ACTION_STOP)
        val stopPending = PendingIntent.getService(
            context,
            1,
            stopIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val openIntent = Intent(context, MainActivity::class.java).apply {
            addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        }
        val openPending = PendingIntent.getActivity(
            context,
            2,
            openIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        return NotificationCompat.Builder(context, CHANNEL_SERVICE)
            .setSmallIcon(R.drawable.ic_stat_muse)
            .setContentTitle("Muse 同步器")
            .setContentText(statusText.take(80))
            .setContentIntent(openPending)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setSilent(true)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .addAction(R.drawable.ic_stat_muse, "停止", stopPending)
            .build()
    }

    fun buildNormalNotification(title: String, body: String): Notification {
        val openIntent = Intent(context, MainActivity::class.java)
        val openPending = PendingIntent.getActivity(
            context,
            3,
            openIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        return NotificationCompat.Builder(context, CHANNEL_MESSAGE)
            .setSmallIcon(R.drawable.ic_stat_muse)
            .setContentTitle(title.take(40))
            .setContentText(body.take(120))
            .setContentIntent(openPending)
            .setAutoCancel(true)
            .setSilent(true)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .build()
    }

    fun notifyNormal(id: Int, title: String, body: String) {
        try {
            manager.notify(id, buildNormalNotification(title, body))
        } catch (_: Throwable) {
        }
    }

    companion object {
        const val CHANNEL_SERVICE = "muse_sync_service"
        const val CHANNEL_APPROVAL = "muse_approval"
        const val CHANNEL_MESSAGE = "muse_message"

        fun approvalTag(id: String): String = "muse_approval_$id"
    }
}
