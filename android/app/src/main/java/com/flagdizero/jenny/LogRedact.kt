package com.flagdizero.jenny

/**
 * Toglie i segreti da un testo prima che finisca in `files/logs/`: è la copia
 * Kotlin di `jenny/security/redact.py`, per i file che scrive Kotlin (un crash
 * Kotlin, una traccia di ANR) e per il logcat che passa a Python.
 *
 * Le stesse due mani di là: i **valori esatti** (passati da chi li conosce, letti
 * da `config.json` in [CrashLog]) e le **forme note**. Una funzione pura, senza
 * Android, perché un test JVM la possa provare.
 */
object LogRedact {

    const val MASK = "REDACTED"

    /** Sotto questa lunghezza un «segreto» è più probabilmente un valore vuoto. */
    const val MIN_SECRET_LEN = 8

    private val patterns: List<Pair<Regex, String>> = listOf(
        Regex("""\bsk-[A-Za-z0-9_\-]{16,}""") to "sk-$MASK",
        Regex("""\bAIza[0-9A-Za-z_\-]{30,}""") to MASK,
        Regex("""\bgh[pousr]_[A-Za-z0-9]{30,}""") to MASK,
        Regex("""(?:(?<=bot)|(?<![\w]))\d{6,12}:[A-Za-z0-9_\-]{30,}""") to MASK,
        Regex("""(?i)\b(bearer\s+)[A-Za-z0-9._~+/=\-]{8,}""") to "$1$MASK",
        Regex(
            """(?i)([?&#;](?:[\w\-]*?(?:token|api[_\-]?key|apikey|secret|password|""" +
                """passphrase|auth|sig|signature)|key|bs)=)[^&#\s"'<>]+"""
        ) to "$1$MASK",
        Regex(
            """(?i)\b([\w\-]*?(?:api[_\-]?key|apikey|token|secret|password|passphrase|""" +
                """credential))(["']?\s*[:=]\s*["']?)([^\s"',;&}\]]{6,})"""
        ) to "$1$2$MASK",
    )

    /** [text] senza i valori di [known] (i più lunghi prima) né le forme note. */
    fun redact(text: String, known: Collection<String> = emptyList()): String {
        var out = text
        known.filter { it.length >= MIN_SECRET_LEN }
            .sortedByDescending { it.length }
            .forEach { out = out.replace(it, MASK) }
        for ((regex, repl) in patterns) {
            out = regex.replace(out, repl)
        }
        return out
    }

    private val sensitiveParts = setOf(
        "secret", "password", "passphrase", "token", "credential", "auth", "key", "apikey",
    )
    private val notSecret = setOf(
        "max_tokens", "maxtokens", "context_window_tokens", "contextwindowtokens",
        "key_path", "keypath", "keyfile", "key_file", "authmode", "auth_mode",
    )

    /** La chiave [key] della config porta un segreto? Stesso criterio di Python. */
    fun isSecretKey(key: String): Boolean {
        val lowered = key.lowercase()
        if (lowered in notSecret) return false
        val spaced = key.replace(Regex("(?<=[a-z0-9])(?=[A-Z])"), "_")
        val parts = spaced.lowercase().split(Regex("[_\\-.\\s]+")).filter { it.isNotEmpty() }
        if ("tokens" in parts) return false
        return lowered in sensitiveParts || parts.any { it in sensitiveParts }
    }
}
