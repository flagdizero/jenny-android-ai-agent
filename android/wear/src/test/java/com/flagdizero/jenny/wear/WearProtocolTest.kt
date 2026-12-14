package com.flagdizero.jenny.wear

import com.flagdizero.jenny.wearprotocol.WearProtocol
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test

/** Il tipo del messaggio (domanda o nota) e la compatibilità con i lati di prima. */
class WearProtocolTest {

    @Test
    fun aQuestionIsTheMessageOfBefore() {
        // Un telefono di prima legge esattamente questo: niente campo nuovo.
        val json = JSONObject(String(WearProtocol.encodeAsk("q1", "che tempo fa"), Charsets.UTF_8))
        assertFalse(json.has("kind"))
        val ask = WearProtocol.decodeAsk(WearProtocol.encodeAsk("q1", "che tempo fa"))!!
        assertEquals(WearProtocol.KIND_ASK, ask.kind)
        assertEquals("che tempo fa", ask.text)
    }

    @Test
    fun aNoteSaysSo() {
        val bytes = WearProtocol.encodeAsk("n1", "comprare il latte", WearProtocol.KIND_NOTE)
        assertEquals("note", JSONObject(String(bytes, Charsets.UTF_8)).getString("kind"))
        val ask = WearProtocol.decodeAsk(bytes)!!
        assertEquals(WearProtocol.KIND_NOTE, ask.kind)
        assertEquals(WearProtocol.VERSION, ask.version)
        assertEquals("n1", ask.id)
    }

    @Test
    fun aWatchOfBeforeSendsNoKindAndAsks() {
        val old = """{"v":1,"id":"q2","text":"ciao"}""".toByteArray()
        assertEquals(WearProtocol.KIND_ASK, WearProtocol.decodeAsk(old)!!.kind)
    }

    @Test
    fun anUnknownKindIsPassedOnForTheReceiverToRefuse() {
        val newer = """{"v":1,"id":"q3","text":"x","kind":"photo"}""".toByteArray()
        assertEquals("photo", WearProtocol.decodeAsk(newer)!!.kind)
    }

    @Test
    fun noIdNoMessage() {
        assertNull(WearProtocol.decodeAsk("""{"v":1,"text":"x","kind":"note"}""".toByteArray()))
    }
}
