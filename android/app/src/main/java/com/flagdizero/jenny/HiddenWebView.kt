package com.flagdizero.jenny

import android.content.Context
import android.util.Log
import android.view.View
import android.webkit.ConsoleMessage
import android.webkit.WebChromeClient
import android.webkit.WebSettings
import android.webkit.WebView

/**
 * La WebView nascosta con cui l'agente naviga: la ricerca e il fetch
 * (`AgenticSearchBridge`) e la sessione di browser (`JennyBrowserBridge`).
 *
 * Le due la creavano con le stesse undici impostazioni e lo stesso User-Agent
 * copiato due volte: qui una volta. Resta a ciascuna quel che è suo — il
 * `WebViewClient` (la ricerca lo cambia a ogni chiamata, il browser ha il suo
 * filtro SSRF), il profilo separato del browser, e l'abilitazione del
 * debugging, che è di processo e sta in `AgenticSearchBridge`.
 */
object HiddenWebView {

    /** La versione di Chrome da dire quando quella della WebView non si legge. */
    private const val FALLBACK_CHROME_MAJOR = "140"

    @Volatile private var userAgent: String? = null

    /**
     * Lo User-Agent di Chrome per Android, ridotto come lo manda Chrome stesso
     * (`Android 10; K`, versione `N.0.0.0`), con il numero di versione vero della
     * WebView. Certi siti servono una pagina diversa, o un muro, a uno User-Agent
     * da WebView (`; wv`, `Version/4.0`).
     *
     * Fino al 01/12/2026 era una stringa fissa che diceva Chrome/125 su una
     * WebView 158: bahn.de rispondeva «browser non testato», e un numero di
     * versione che non torna con quel che il motore sa fare è un segnale in più
     * per chi cerca i robot.
     */
    fun mobileUserAgent(defaultUserAgent: String?): String {
        val major = defaultUserAgent
            ?.let { Regex("""Chrome/(\d+)\.""").find(it)?.groupValues?.get(1) }
            ?: FALLBACK_CHROME_MAJOR
        return "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 " +
            "(KHTML, like Gecko) Chrome/$major.0.0.0 Mobile Safari/537.36"
    }

    private fun userAgent(context: Context): String =
        userAgent ?: mobileUserAgent(
            try {
                WebSettings.getDefaultUserAgent(context)
            } catch (e: Exception) {
                Log.w("HiddenWebView", "Default user agent not readable", e)
                null
            },
        ).also { userAgent = it }

    /**
     * JS acceso, niente immagini né zoom, niente finestre aperte dagli script,
     * mai contenuto misto; `GONE`. La console della pagina finisce in logcat
     * sotto *tag*, con la sorgente se *logSource* (alla ricerca serve sapere da
     * quale script viene un errore, al browser basta la riga).
     */
    fun create(context: Context, tag: String, logSource: Boolean = false): WebView =
        WebView(context).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.databaseEnabled = true
            settings.setSupportZoom(false)
            settings.builtInZoomControls = false
            settings.displayZoomControls = false
            settings.loadsImagesAutomatically = false
            settings.mediaPlaybackRequiresUserGesture = true
            settings.javaScriptCanOpenWindowsAutomatically = false
            settings.mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            settings.userAgentString = userAgent(context)
            visibility = View.GONE
            // Mai agganciata a una finestra, nessuno la misura: senza queste righe
            // la pagina vede un viewport di 0×0 (`innerWidth` 0), tutto ciò che ha
            // una larghezza in percentuale nasce largo zero e lo snapshot lo scarta
            // come invisibile. Misurato il 01/12/2026 su Trainline: i giorni del
            // calendario c'erano, larghi 0, e la data non si poteva scegliere.
            // Le misure sono quelle dello schermo, come la pagina vista dall'utente.
            val screen = context.resources.displayMetrics
            measure(
                View.MeasureSpec.makeMeasureSpec(screen.widthPixels, View.MeasureSpec.EXACTLY),
                View.MeasureSpec.makeMeasureSpec(screen.heightPixels, View.MeasureSpec.EXACTLY),
            )
            layout(0, 0, screen.widthPixels, screen.heightPixels)
            webChromeClient = object : WebChromeClient() {
                override fun onConsoleMessage(msg: ConsoleMessage?): Boolean {
                    val where = if (logSource) {
                        "${msg?.sourceId()}:${msg?.lineNumber()}"
                    } else {
                        "${msg?.lineNumber()}"
                    }
                    Log.d(tag, "JS console [$where] ${msg?.message()}")
                    return super.onConsoleMessage(msg)
                }
            }
        }
}
