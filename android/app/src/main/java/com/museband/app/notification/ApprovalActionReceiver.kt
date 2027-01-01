package com.museband.app.notification

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import com.museband.app.SyncStateStore
import com.museband.app.core.SyncEvent
import com.museband.app.service.SyncForegroundService

/** 批准通知按钮动作：回传 bridge 并撤销通知。 */
class ApprovalActionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent?) {
        val safeIntent = intent ?: return
        if (safeIntent.action != ACTION_APPROVAL_DECISION) return
        val id = safeIntent.getStringExtra(SyncForegroundService.EXTRA_APPROVAL_ID) ?: return
        val decision = safeIntent.getStringExtra(SyncForegroundService.EXTRA_DECISION) ?: "deny"
        try {
            SyncStateStore.dispatch(SyncEvent.ApprovalResolved(id))
            SyncForegroundService.submitApproval(context, id, decision)
        } catch (_: Throwable) {
        }
    }

    companion object {
        const val ACTION_APPROVAL_DECISION = "com.museband.app.action.APPROVAL_DECISION"
    }
}
