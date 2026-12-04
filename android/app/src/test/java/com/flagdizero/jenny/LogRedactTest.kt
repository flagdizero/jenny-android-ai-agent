package com.flagdizero.jenny

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** La copia Kotlin della ripulitura dei log: stessi casi di `tests/security/test_redact.py`. */
class LogRedactTest {

    @Test
    fun knownFormsAreRemoved() {
        val cases = mapOf(
            "key sk-ant-api03-abcdefghijklmnopqrstuv used" to "abcdefghijklmnopqrstuv",
            "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload" to "eyJhbGciOiJIUzI1NiJ9",
            "GET /ws?token=abc123def456&x=1" to "abc123def456",
            "http://127.0.0.1:18790/#bs=s3cr3t-house-token" to "s3cr3t-house-token",
            "https://api.telegram.org/bot123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw/getMe"
                to "AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw",
            "{\"apiKey\": \"plain-config-key-value\"}" to "plain-config-key-value",
            "password=hunter2hunter2" to "hunter2hunter2",
        )
        for ((text, gone) in cases) {
            val out = LogRedact.redact(text)
            assertFalse(out, out.contains(gone))
            assertTrue(out, out.contains(LogRedact.MASK))
        }
    }

    @Test
    fun ordinaryLinesStayAsTheyAre() {
        for (text in listOf(
            "max_tokens=4096 context_window_tokens: 131072",
            "prompt_tokens=1234 completion_tokens=99",
            "web_fetch https://example.org/page?id=42 ok",
        )) {
            assertEquals(text, LogRedact.redact(text))
        }
    }

    @Test
    fun exactValuesGoLongestFirstAndShortOnesStay() {
        val out = LogRedact.redact("x abcdefgh-longer-one y abcdefgh z short", listOf("abcdefgh", "abcdefgh-longer-one", "short"))
        assertEquals("x REDACTED y REDACTED z short", out)
    }

    @Test
    fun secretKeys() {
        for (key in listOf("apiKey", "api_key", "token", "tokenIssueSecret", "password", "botToken")) {
            assertTrue(key, LogRedact.isSecretKey(key))
        }
        for (key in listOf("maxTokens", "max_tokens", "contextWindowTokens", "model", "keyboard", "keyPath")) {
            assertFalse(key, LogRedact.isSecretKey(key))
        }
    }
}
