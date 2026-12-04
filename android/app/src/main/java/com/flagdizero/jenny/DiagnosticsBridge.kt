package com.flagdizero.jenny

import android.Manifest
import android.app.ActivityManager
import android.app.ApplicationExitInfo
import android.app.NotificationManager
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.PowerManager
import android.os.StatFs
import android.provider.Settings
import android.util.Log
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.util.concurrent.TimeUnit

/**
 * Quel che Jenny può sapere di sé solo da Kotlin, per il tool `debug` (Python,
 * via Chaquopy: `jclass("com.flagdizero.jenny.DiagnosticsBridge")`), mai
 * istanziato da Kotlin — stesso pattern di `PowerBridge`.
 *
 * - [exitReasons]: perché il processo è finito le volte scorse
 *   (`ApplicationExitInfo`, Android 11 e oltre): crash Java o nativo, ANR, ucciso
 *   per memoria, chiuso dall'utente, aggiornato. Con la traccia per ANR e crash
 *   nativi. È l'unica fonte vera di «come è finito l'avvio di prima»: su Android
 *   il processo non si spegne quasi mai da sé, lo chiude il sistema.
 * - [dumpLogcat]: il logcat di quest'app (un'app vede solo il proprio uid, senza
 *   permessi), dove scrive Kotlin e dove resta la coda del processo di prima se il
 *   telefono non si è riavviato.
 * - [health]: lo stato del telefono che conta per Jenny (accessibilità,
 *   notifiche, sovrapposizione, batteria, sveglie esatte, posizione, spazio).
 *
 * Tutto torna come testo JSON, e nessun metodo lancia verso Python: un guasto è
 * `{"error": …}` o un default.
 */
class DiagnosticsBridge(context: Context) {

    companion object {
        private const val TAG = "DiagnosticsBridge"

        /** Una traccia di ANR può essere di megabyte: se ne tiene la testa. */
        private const val MAX_TRACE_BYTES = 64 * 1024
        private const val LOGCAT_TIMEOUT_S = 10L

        fun reasonName(reason: Int): String = when (reason) {
            ApplicationExitInfo.REASON_ANR -> "anr"
            ApplicationExitInfo.REASON_CRASH -> "crash"
            ApplicationExitInfo.REASON_CRASH_NATIVE -> "crash_native"
            ApplicationExitInfo.REASON_DEPENDENCY_DIED -> "dependency_died"
            ApplicationExitInfo.REASON_EXCESSIVE_RESOURCE_USAGE -> "excessive_resource_usage"
            ApplicationExitInfo.REASON_EXIT_SELF -> "exit_self"
            ApplicationExitInfo.REASON_INITIALIZATION_FAILURE -> "initialization_failure"
            ApplicationExitInfo.REASON_LOW_MEMORY -> "low_memory"
            ApplicationExitInfo.REASON_OTHER -> "other"
            ApplicationExitInfo.REASON_PERMISSION_CHANGE -> "permission_change"
            ApplicationExitInfo.REASON_SIGNALED -> "signaled"
            ApplicationExitInfo.REASON_USER_REQUESTED -> "user_requested"
            ApplicationExitInfo.REASON_USER_STOPPED -> "user_stopped"
            ApplicationExitInfo.REASON_FREEZER -> "freezer"
            ApplicationExitInfo.REASON_PACKAGE_STATE_CHANGE -> "package_state_change"
            ApplicationExitInfo.REASON_PACKAGE_UPDATED -> "package_updated"
            else -> "unknown"
        }
    }

    private val appContext = context.applicationContext

    /** Le ultime [max] uscite, dalla più recente; `{"available": false}` sotto Android 11. */
    fun exitReasons(max: Int): String {
        val out = JSONObject()
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) {
            return out.put("available", false).put("exits", JSONArray()).toString()
        }
        return try {
            val am = appContext.getSystemService(ActivityManager::class.java)
            val list = am?.getHistoricalProcessExitReasons(appContext.packageName, 0, max.coerceIn(1, 32))
                ?: emptyList()
            val known = CrashLog.knownSecrets(appContext)
            val exits = JSONArray()
            val pkg = appContext.packageName
            for (info in list) {
                // Android elenca anche i processi isolati del WebView
                // (`com.google.android.webview:sandboxed_process…`), che chiude
                // quando non servono più: non sono Jenny, e su jenny_s22 erano
                // metà delle righe.
                val process = info.processName ?: ""
                if (process != pkg && !process.startsWith("$pkg:")) continue
                val row = JSONObject()
                    .put("timestamp", info.timestamp)
                    .put("pid", info.pid)
                    .put("process", info.processName)
                    .put("reason", reasonName(info.reason))
                    .put("status", info.status)
                    .put("importance", info.importance)
                    .put("description", LogRedact.redact(info.description ?: "", known))
                    .put("pss_kb", info.pss)
                    .put("rss_kb", info.rss)
                if (info.reason == ApplicationExitInfo.REASON_ANR ||
                    info.reason == ApplicationExitInfo.REASON_CRASH_NATIVE
                ) {
                    val trace = try {
                        info.traceInputStream?.use { readHead(it, MAX_TRACE_BYTES) }
                    } catch (e: Exception) {
                        null
                    }
                    if (trace != null) row.put("trace", LogRedact.redact(trace, known))
                }
                exits.put(row)
            }
            out.put("available", true).put("exits", exits).toString()
        } catch (e: Exception) {
            Log.w(TAG, "exitReasons failed", e)
            out.put("available", true).put("exits", JSONArray())
                .put("error", e.javaClass.simpleName).toString()
        }
    }

    /**
     * Il logcat dell'app da [sinceMs] (epoch ms; 0 = tutto il buffer), al più
     * [maxBytes] (la coda, se è di più). Ripulito dai segreti.
     */
    fun dumpLogcat(sinceMs: Long, maxBytes: Int): String {
        return try {
            val cmd = mutableListOf("logcat", "-d", "-v", "threadtime", "-v", "year")
            if (sinceMs > 0) {
                cmd += listOf("-T", "%d.%03d".format(sinceMs / 1000, sinceMs % 1000))
            }
            val process = ProcessBuilder(cmd).redirectErrorStream(true).start()
            val bytes = readTail(process.inputStream, maxBytes.coerceIn(1024, 4 * 1024 * 1024))
            if (!process.waitFor(LOGCAT_TIMEOUT_S, TimeUnit.SECONDS)) process.destroy()
            LogRedact.redact(bytes, CrashLog.knownSecrets(appContext))
        } catch (e: Exception) {
            Log.w(TAG, "dumpLogcat failed", e)
            ""
        }
    }

    /** Lo stato del telefono che conta per Jenny, in JSON. */
    fun health(): String {
        val out = JSONObject()
        fun safe(key: String, block: () -> Any?) {
            try {
                out.put(key, block() ?: JSONObject.NULL)
            } catch (e: Exception) {
                out.put(key, "error:" + e.javaClass.simpleName)
            }
        }
        safe("sdk") { Build.VERSION.SDK_INT }
        safe("release") { Build.VERSION.RELEASE }
        safe("device") { "${Build.MANUFACTURER} ${Build.MODEL}" }
        safe("app_version") {
            val info = appContext.packageManager.getPackageInfo(appContext.packageName, 0)
            "${info.versionName} (${if (Build.VERSION.SDK_INT >= 28) info.longVersionCode else 0})"
        }
        safe("accessibility") {
            val enabled = Settings.Secure.getString(
                appContext.contentResolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES
            ) ?: ""
            val pkg = appContext.packageName
            JSONObject()
                .put("screen", enabled.contains("$pkg/") && enabled.contains("ScreenService"))
                .put("hands", enabled.contains("$pkg/") && enabled.contains("HandsService"))
        }
        safe("notifications") {
            appContext.getSystemService(NotificationManager::class.java)?.areNotificationsEnabled()
        }
        safe("overlay") { Settings.canDrawOverlays(appContext) }
        safe("battery_exempt") {
            appContext.getSystemService(PowerManager::class.java)
                ?.isIgnoringBatteryOptimizations(appContext.packageName)
        }
        safe("exact_alarms") { PowerBridge.canScheduleExactAlarms(appContext) }
        safe("location") {
            appContext.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) ==
                PackageManager.PERMISSION_GRANTED ||
                appContext.checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) ==
                PackageManager.PERMISSION_GRANTED
        }
        safe("free_bytes") { StatFs(appContext.filesDir.absolutePath).availableBytes }
        return out.toString()
    }

    private fun readHead(stream: InputStream, max: Int): String {
        val buf = ByteArrayOutputStream()
        val chunk = ByteArray(8192)
        while (buf.size() < max) {
            val n = stream.read(chunk, 0, minOf(chunk.size, max - buf.size()))
            if (n <= 0) break
            buf.write(chunk, 0, n)
        }
        return buf.toString(Charsets.UTF_8.name())
    }

    /** Legge tutto, tenendo gli ultimi [max] byte. */
    private fun readTail(stream: InputStream, max: Int): String {
        val ring = ArrayDeque<ByteArray>()
        var size = 0
        val chunk = ByteArray(16 * 1024)
        while (true) {
            val n = stream.read(chunk)
            if (n <= 0) break
            ring.addLast(chunk.copyOf(n))
            size += n
            while (size - ring.first().size >= max) {
                size -= ring.removeFirst().size
            }
        }
        val buf = ByteArrayOutputStream(size)
        ring.forEach { buf.write(it) }
        val all = buf.toByteArray()
        val start = if (all.size > max) all.size - max else 0
        return String(all, start, all.size - start, Charsets.UTF_8)
    }
}
