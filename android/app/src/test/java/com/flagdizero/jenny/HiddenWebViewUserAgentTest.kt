package com.flagdizero.jenny

import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * Lo User-Agent della WebView nascosta: quello di Chrome per Android ridotto,
 * con la versione vera della WebView, senza i segni da WebView.
 */
class HiddenWebViewUserAgentTest {

    @Test
    fun takesTheVersionFromTheWebView() {
        val webView = "Mozilla/5.0 (Linux; Android 16; sdk_gphone64_arm64 Build/BP31.250610.004; wv) " +
            "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/158.0.7390.12 Mobile Safari/537.36"
        assertEquals(
            "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 " +
                "(KHTML, like Gecko) Chrome/158.0.0.0 Mobile Safari/537.36",
            HiddenWebView.mobileUserAgent(webView),
        )
    }

    @Test
    fun fallsBackWhenTheVersionIsNotThere() {
        val expected = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 " +
            "(KHTML, like Gecko) Chrome/140.0.0.0 Mobile Safari/537.36"
        assertEquals(expected, HiddenWebView.mobileUserAgent(null))
        assertEquals(expected, HiddenWebView.mobileUserAgent("Mozilla/5.0 (Linux; Android 16; wv)"))
    }
}
