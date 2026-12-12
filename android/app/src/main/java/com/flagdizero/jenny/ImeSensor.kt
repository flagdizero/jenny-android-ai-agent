package com.flagdizero.jenny

import android.content.Context
import android.graphics.PixelFormat
import android.os.Build
import android.util.Log
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.view.WindowManager

/**
 * Dove sta la tastiera, per la mascotte flottante: una finestra overlay
 * **larga 1 px, trasparente del tutto, che non prende tocchi**, appoggiata al
 * bordo destro per tutta l'altezza, il cui unico lavoro è ricevere gli insets
 * della tastiera.
 *
 * Le finestre di lei non li ricevono: un overlay che non vuole la tastiera
 * (`FLAG_NOT_FOCUSABLE` da solo) le sta sopra, e una finestra vede solo gli
 * insets di ciò che le sta sopra. Questa ha anche `FLAG_ALT_FOCUSABLE_IM`, e
 * con i due flag insieme Android la conta fra le finestre che usano la
 * tastiera senza darle il fuoco: la tastiera si dispone **sopra** di lei, e lei
 * riceve `ime()` come un'app qualsiasi. Provato su `jenny_s22` il 12/12/2026:
 * il valore arriva una volta, finale, appena la tastiera comincia a entrare
 * (nessuna callback fotogramma per fotogramma), anche nella ricerca Google
 * della home, che la mostra senza animazione.
 *
 * Effetto di questo: la tastiera degli altri si disegna sopra le finestre di
 * Jenny. Mentre lei sale non copre i tasti, ci passa dietro.
 *
 * **Alpha 0, non 0,8.** Android non conta come «coperta» una finestra sotto un
 * overlay che non prende tocchi ed è trasparente del tutto. A 0,8 questa
 * colonna di 1 px, sommata a lei, avrebbe superato la soglia che lascia
 * passare i tocchi.
 *
 * Il fuoco non lo prende mai, e non legge niente dello schermo: solo un'altezza.
 */
internal class ImeSensor(private val onKeyboardTop: (Int?) -> Unit) {

    private var view: View? = null

    fun attach(ctx: Context, wm: WindowManager) {
        if (view != null || Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return
        val v = View(ctx)
        val lp = WindowManager.LayoutParams(
            1,
            WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE or
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_ALT_FOCUSABLE_IM or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            PixelFormat.TRANSPARENT,
        ).apply {
            gravity = Gravity.TOP or Gravity.END
            alpha = 0f
            softInputMode = WindowManager.LayoutParams.SOFT_INPUT_ADJUST_NOTHING
            title = "JennyImeSensor"
        }
        val minHeight = (MIN_KEYBOARD_DP * ctx.resources.displayMetrics.density).toInt()
        val loc = IntArray(2)
        v.setOnApplyWindowInsetsListener { view, insets ->
            view.getLocationOnScreen(loc)
            onKeyboardTop(
                FloatingEdge.keyboardTop(
                    windowBottom = loc[1] + view.height,
                    imeBottom = insets.getInsets(WindowInsets.Type.ime()).bottom,
                    visible = insets.isVisible(WindowInsets.Type.ime()),
                    minHeight = minHeight,
                ),
            )
            insets
        }
        wm.addView(v, lp)
        view = v
    }

    fun detach(wm: WindowManager) {
        val v = view ?: return
        view = null
        try {
            wm.removeView(v)
        } catch (e: Exception) {
            Log.i(TAG, "Keyboard sensor already detached: ${e.javaClass.simpleName}")
        }
    }

    private companion object {
        const val TAG = "ImeSensor"

        /** Sotto quest'altezza non è una tastiera da cui spostarsi: la
         *  barretta che alcune tastiere lasciano con una tastiera fisica. */
        const val MIN_KEYBOARD_DP = 40
    }
}
