package com.museband.app.bluetooth

import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothManager
import android.content.Context
import android.os.SystemClock
import java.util.concurrent.ConcurrentHashMap

/**
 * Android advertises only the adapter's own name, so while setup is open the
 * adapter is lent a "MuseGadgetXXXXXX" name the Muse app lists, then given back.
 * Adapted from muse-gadget-everywhere (Apache-2.0).
 *
 * Context-free API: callers pass a Context to [lend] / [restoreIfNeeded]; only
 * the application context is kept (and cleared after restore), never an Activity.
 */
object BluetoothName {
    private const val CONFIRM_MS = 5000L
    private const val POLL_MS = 50L
    private const val OWN = "own"
    private const val LENT = "lent"
    private const val PREFS = "bluetooth_name"
    private val PREFIXES = listOf("MuseGadget", "Muse Gadget", "MG-")

    private val lock = Any()
    private val borrowers = ConcurrentHashMap.newKeySet<Any>()
    @Volatile private var appContext: Context? = null

    private fun appOf(context: Context): Context = context.applicationContext

    private fun prefs(context: Context) =
        appOf(context).getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    private fun adapter(context: Context): BluetoothAdapter? =
        try {
            (appOf(context).getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager)?.adapter
        } catch (_: Exception) {
            null
        }

    fun listed(name: String?): Boolean = PREFIXES.any {
        name != null && name.startsWith(it, ignoreCase = true) &&
            name.drop(it.length).trimStart('-', ' ').isNotEmpty()
    }

    fun fits(name: String): Boolean = name.toByteArray().size <= 24

    private fun works(name: String?): Boolean = name != null && listed(name) && fits(name)

    @SuppressLint("MissingPermission") // Caller guarantees BLUETOOTH_CONNECT (API 31+) before open().
    fun lend(context: Context, name: String, to: Any = this): Boolean {
        val app = appOf(context)
        appContext = app
        borrowers += to
        return synchronized(lock) {
            try {
                if (to !in borrowers) return@synchronized false
                val radio = adapter(app) ?: return@synchronized false
                if (!radio.isEnabled) return@synchronized false
                val now = radio.name ?: return@synchronized false
                if (works(now)) return@synchronized true
                val record = prefs(app)
                val lent = record.getString(LENT, null)
                val own = record.getString(OWN, null)?.takeIf { now == it || (lent != null && lent.startsWith(now, ignoreCase = true)) }
                record.edit().putString(OWN, own ?: now).putString(LENT, name).commit()
                if (!radio.setName(name)) return@synchronized works(radio.name)
                val deadline = SystemClock.elapsedRealtime() + CONFIRM_MS
                while (radio.name != name && SystemClock.elapsedRealtime() < deadline) {
                    Thread.sleep(POLL_MS)
                }
                works(radio.name)
            } catch (_: Exception) {
                false
            }
        }
    }

    fun giveBack(from: Any = this) {
        borrowers.remove(from)
        if (borrowers.isEmpty()) {
            val context = appContext ?: return
            Thread({ restore(context) }, "bluetooth-name").start()
        }
    }

    /** Explicit restore for callers that hold a Context (e.g. on cancel / app start). */
    fun restoreIfNeeded(context: Context): Boolean {
        appContext = appOf(context)
        return restore(appOf(context))
    }

    @SuppressLint("MissingPermission") // Caller guarantees BLUETOOTH_CONNECT (API 31+).
    private fun restore(context: Context): Boolean = synchronized(lock) {
        if (borrowers.isNotEmpty()) return@synchronized false
        try {
            val record = prefs(context)
            val own = record.getString(OWN, null) ?: run {
                if (borrowers.isEmpty()) appContext = null
                return@synchronized true
            }
            val radio = adapter(context) ?: return@synchronized false
            if (!radio.isEnabled) return@synchronized false
            val now = radio.name
            val lent = record.getString(LENT, null)
            val userChanged = now != null && now != own && !(lent != null && lent.startsWith(now, ignoreCase = true))
            if (userChanged) {
                record.edit().remove(OWN).remove(LENT).commit()
                if (borrowers.isEmpty()) appContext = null
                return@synchronized true
            }
            val ok = radio.setName(own)
            if (ok) {
                record.edit().remove(OWN).remove(LENT).commit()
                if (borrowers.isEmpty()) appContext = null
            }
            ok
        } catch (_: Exception) {
            // Adapter gone, Bluetooth off, or BLUETOOTH_CONNECT revoked: never crash teardown.
            false
        }
    }
}
