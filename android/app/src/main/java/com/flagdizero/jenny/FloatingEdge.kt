package com.flagdizero.jenny

import kotlin.math.abs

/**
 * I conti della mascotte flottante parcheggiata, senza Android: dove sta la
 * striscia che prende i tocchi, quando un trascinamento è uno swipe che la tira
 * fuori, e quando quello swipe apre la chat.
 *
 * Stanno qui, e non in [FloatingOverlayController], per poterli provare in un
 * test JVM: sono le tre regole che decidono se un tocco va a lei o all'app
 * sotto, e un errore di segno qui è un telefono che non risponde più.
 */
internal object FloatingEdge {

    /**
     * Quanto più in orizzontale che in verticale deve andare il dito perché il
     * gesto sia uno swipe verso l'interno e non una presa per il volo.
     */
    const val PULL_SLOPE = 1.2f

    /**
     * La striscia toccabile a riposo: `[x, y, w, h]` nelle coordinate della
     * finestra di lei.
     *
     * È larga [stripW] e appoggiata al bordo destro, e alta quanto la parte
     * **visibile** di lei (dalla testa ai piedi, [headRatio] e [feetRatio] del
     * lato): il resto del suo quadrato è aria trasparente, e i tocchi lì
     * appartengono all'app sotto.
     */
    fun strip(
        screenW: Int,
        herTop: Int,
        side: Int,
        stripW: Int,
        headRatio: Float,
        feetRatio: Float,
    ): IntArray {
        val top = herTop + (side * headRatio).toInt()
        val bottom = herTop + (side * feetRatio).toInt()
        return intArrayOf(screenW - stripW, top, stripW, (bottom - top).coerceAtLeast(1))
    }

    /** Il dito, uscito dalla soglia, va verso l'interno più che in su o in giù? */
    fun isPull(dx: Float, dy: Float): Boolean = dx < 0f && abs(dx) > abs(dy) * PULL_SLOPE

    /** Di quanto si è tirata fuori: mai verso il bordo, mai oltre [max]. */
    fun pullOffset(dx: Float, max: Int): Int = (-dx).toInt().coerceIn(0, max.coerceAtLeast(0))

    /**
     * Lo swipe apre la chat se lei è uscita di almeno [threshold] px, o se il
     * dito andava verso l'interno più veloce di [flingVelocity] px/s.
     */
    fun opens(pulled: Int, velocityX: Float, threshold: Int, flingVelocity: Float): Boolean =
        pulled >= threshold || velocityX <= -flingVelocity

    /**
     * Il bordo alto della tastiera fra le finestre che l'accessibilità vede:
     * `null` se non ce n'è una alta almeno [minHeight]. [keyboardBounds] sono
     * i riquadri (`top`, `bottom`) delle finestre di tipo tastiera.
     *
     * Il minimo scarta il primo fotogramma di una tastiera che entra (su
     * `jenny_s22`: 37 px, da 1883 a 1920) e le barrette che alcune tastiere
     * lasciano in fondo con una tastiera fisica: lì non c'è niente da cui lei
     * debba spostarsi.
     */
    fun keyboardTop(keyboardBounds: List<Pair<Int, Int>>, minHeight: Int): Int? =
        keyboardBounds.filter { (top, bottom) -> bottom - top >= minHeight }.minOfOrNull { it.first }
}
