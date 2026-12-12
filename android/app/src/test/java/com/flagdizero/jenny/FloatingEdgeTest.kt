package com.flagdizero.jenny

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class FloatingEdgeTest {

    // jenny_s22: 1080 px di larghezza, lato 315 (120 dp a 2,625), striscia 11 (4 dp).
    @Test
    fun `the strip hugs the right edge and spans only the visible her`() {
        val r = FloatingEdge.strip(1080, 1368, 315, 11, 0.15f, 0.87f)
        assertArrayEquals(intArrayOf(1069, 1368 + 47, 11, 274 - 47), r)
    }

    @Test
    fun `a pull goes inward and mostly sideways`() {
        assertTrue(FloatingEdge.isPull(-30f, 10f))
        // verso il bordo: è una presa, non uno swipe
        assertFalse(FloatingEdge.isPull(30f, 0f))
        // in diagonale o in verticale: è la presa del volo
        assertFalse(FloatingEdge.isPull(-20f, 20f))
        assertFalse(FloatingEdge.isPull(-5f, 40f))
    }

    @Test
    fun `the pull offset never goes outward nor past her hidden part`() {
        assertEquals(0, FloatingEdge.pullOffset(25f, 147))
        assertEquals(60, FloatingEdge.pullOffset(-60f, 147))
        assertEquals(147, FloatingEdge.pullOffset(-400f, 147))
    }

    @Test
    fun `release opens on distance or on an inward fling`() {
        assertTrue(FloatingEdge.opens(105, 0f, 105, 1575f))
        assertFalse(FloatingEdge.opens(60, -200f, 105, 1575f))
        assertTrue(FloatingEdge.opens(30, -2000f, 105, 1575f))
        // un lancio verso il bordo non apre
        assertFalse(FloatingEdge.opens(30, 2000f, 105, 1575f))
    }

    @Test
    fun `the keyboard top comes from the sensor's insets`() {
        // jenny_s22: il sensore finisce a 1857 (sopra la barra di navigazione),
        // la ricerca Google della home dà ime.bottom=809 → bordo a 1048.
        assertEquals(1048, FloatingEdge.keyboardTop(1857, 809, visible = true, minHeight = 105))
        assertNull(FloatingEdge.keyboardTop(1857, 0, visible = false, minHeight = 105))
        // la barretta di una tastiera con la tastiera fisica collegata
        assertNull(FloatingEdge.keyboardTop(1857, 60, visible = true, minHeight = 105))
        assertNull(FloatingEdge.keyboardTop(1857, 809, visible = false, minHeight = 105))
    }
}
