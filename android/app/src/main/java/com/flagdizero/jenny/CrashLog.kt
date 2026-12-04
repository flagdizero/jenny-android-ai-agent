package com.flagdizero.jenny

import android.content.Context
import android.util.Log
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Un'eccezione Kotlin che nessuno prende finisce in `files/logs/crash-kotlin-<ora>.txt`.
 *
 * Fino a dicembre 2026 andava solo nel logcat, che muore col riavvio del telefono
 * e che Jenny non leggeva: un crash della parte Kotlin (un ricevitore, il servizio,
 * l'attività) restava invisibile proprio a chi doveva spiegarlo. Il tool `debug`
 * (Python) legge questi file con le altre sorgenti.
 *
 * Il gestore di prima si chiama sempre dopo: Android deve poter chiudere il
 * processo come farebbe senza di noi. Niente qui può lanciare: un crash del
 * gestore dei crash nasconderebbe il primo.
 */
object CrashLog {

    /** Quanti file di crash si tengono: i più vecchi vanno via. */
    private const val KEEP = 10

    @Volatile
    private var installed = false

    fun logsDir(context: Context): File = File(context.filesDir, "logs")

    fun install(context: Context) {
        if (installed) return
        installed = true
        val app = context.applicationContext
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, error ->
            try {
                write(app, thread, error)
            } catch (_: Throwable) {
                // v. sopra: mai un secondo crash.
            }
            previous?.uncaughtException(thread, error)
        }
    }

    private fun write(context: Context, thread: Thread, error: Throwable) {
        val dir = logsDir(context)
        dir.mkdirs()
        val now = Date()
        val stamp = SimpleDateFormat("yyyyMMdd-HHmmss-SSS", Locale.US).format(now)
        val human = SimpleDateFormat("yyyy-MM-dd HH:mm:ss.SSS", Locale.US).format(now)
        val text = buildString {
            append(human).append(" | CRITICAL | kotlin:").append(thread.name)
                .append(" - Uncaught exception: ").append(error.javaClass.name).append('\n')
            append(Log.getStackTraceString(error))
        }
        File(dir, "crash-kotlin-$stamp.txt").writeText(LogRedact.redact(text, knownSecrets(context)))
        prune(dir)
    }

    private fun prune(dir: File) {
        val files = dir.listFiles { f -> f.name.startsWith("crash-kotlin-") } ?: return
        files.sortedByDescending { it.name }.drop(KEEP).forEach { it.delete() }
    }

    /**
     * I valori della config sotto chiavi segrete, come li cerca Python
     * (`redact.secrets_in`). Letti al momento del crash: è raro, e così non
     * tengono in memoria per tutta la vita del processo una copia delle chiavi.
     */
    fun knownSecrets(context: Context): List<String> {
        return try {
            val file = File(File(context.filesDir, "workspace"), "config.json")
            if (!file.exists()) return emptyList()
            val found = mutableListOf<String>()
            walk(JSONObject(file.readText()), false, found)
            found
        } catch (_: Throwable) {
            emptyList()
        }
    }

    private fun walk(node: Any?, secret: Boolean, out: MutableList<String>) {
        when (node) {
            is JSONObject -> node.keys().forEach { key ->
                walk(node.opt(key), secret || LogRedact.isSecretKey(key), out)
            }
            is JSONArray -> for (i in 0 until node.length()) walk(node.opt(i), secret, out)
            is String -> if (secret && node.trim().length >= LogRedact.MIN_SECRET_LEN) out.add(node.trim())
        }
    }
}
