package com.flagdizero.jenny

import android.accessibilityservice.AccessibilityService
import android.graphics.Rect
import android.util.Log
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityWindowInfo

/**
 * Dove sta la tastiera delle altre app, per la mascotte flottante: così ci sale
 * in piedi sopra invece di coprirla ([FloatingOverlayController.onKeyboardTop]).
 *
 * **Solo l'accessibilità lo sa.** La mascotte è un overlay che sta sopra la
 * tastiera, e gli insets di una finestra contano solo ciò che le sta sopra: la
 * tastiera di un'altra app per lei non esiste. La vede invece un servizio di
 * accessibilità, nell'elenco delle finestre, come finestra di tipo tastiera
 * con il suo riquadro (su `jenny_s22` il 12/12/2026: `TYPE_INPUT_METHOD`,
 * `bounds=Rect(0, 1048 - 1080, 1920)`, il bordo della riga dei
 * suggerimenti). Senza un servizio acceso lei resta alla sua riga; i tocchi le
 * passano attraverso lo stesso.
 *
 * Lo chiamano tutti e due i servizi, [ScreenService] e [HandsService], a ogni
 * `TYPE_WINDOWS_CHANGED`: l'evento dice solo che le finestre sono cambiate, e
 * qui se ne legge **un riquadro**, quello della tastiera. Nessun testo, nessun
 * nodo. E solo con la mascotte flottante accesa: spenta, non si legge niente.
 */
object OtherKeyboard {

    private const val TAG = "OtherKeyboard"

    /** Sotto quest'altezza non è una tastiera da cui spostarsi
     *  ([FloatingEdge.keyboardTop]). */
    private const val MIN_KEYBOARD_DP = 40

    /** Da `onAccessibilityEvent` di un servizio. */
    fun onEvent(service: AccessibilityService, event: AccessibilityEvent?) {
        if (event?.eventType != AccessibilityEvent.TYPE_WINDOWS_CHANGED) return
        if (!FloatingOverlayController.wantsKeyboard()) return
        FloatingOverlayController.onKeyboardTop(read(service))
    }

    private fun read(service: AccessibilityService): Int? {
        val windows = try {
            service.windows
        } catch (e: Exception) {
            // Un servizio che si sta staccando può lanciare: nessuna tastiera.
            Log.i(TAG, "Windows not readable: ${e.javaClass.simpleName}")
            return null
        }
        val rect = Rect()
        val bounds = windows
            .filter { it.type == AccessibilityWindowInfo.TYPE_INPUT_METHOD }
            .map { it.getBoundsInScreen(rect); rect.top to rect.bottom }
        val minHeight = (MIN_KEYBOARD_DP * service.resources.displayMetrics.density).toInt()
        return FloatingEdge.keyboardTop(bounds, minHeight)
    }
}
