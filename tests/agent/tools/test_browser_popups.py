"""Una finestra che la pagina non ha potuto aprire si dice al modello.

La WebView della sessione non apre finestre dagli script, e lo fa in silenzio.
Su Trainline (01/12/2026) la casella «offerte alloggi» faceva aprire al bottone
Cerca un ``form.submit()`` verso una finestra nuova: bloccato, la ricerca non
partiva, e l'aiutante vedeva una pagina rimasta uguale. Ora ``res/raw/browser_popup_watch.js``, iniettato a inizio
documento, ne annota l'indirizzo; lo snapshot di ``browser_agent.js`` lo ritira
e ``_render_snapshot`` lo scrive in testa, con cosa farne.

Lo script e ``takePopups`` girano davvero, sotto node; l'aggancio in Kotlin si
legge dal sorgente.
"""

from __future__ import annotations

import pytest
from support.js_harness import member, requires_node, run_js
from support.kotlin_source import ANDROID_MAIN, function_body, read_code, read_source

from jenny.agent.tools import browser

_RAW = ANDROID_MAIN / "res" / "raw"
_WATCH = (_RAW / "browser_popup_watch.js").read_text(encoding="utf-8")
_AGENT = (_RAW / "browser_agent.js").read_text(encoding="utf-8")


_FAKE_PAGE = """
const calls = [];
const listeners = {};
const submitted = [];
class HTMLFormElement {
  constructor(attrs) { this.attrs = attrs || {}; }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  submit() { submitted.push(this.getAttribute('action')); }
}
function el(attrs, extra) {
  return Object.assign({ attrs, getAttribute(k) { return k in attrs ? attrs[k] : null; } }, extra);
}
function link(href, target) {
  const a = el({ href, target });
  a.href = new URL(href, 'https://www.esempio.test/it/').href;
  a.closest = () => a;
  return a;
}
const iframes = [];
const document = { getElementsByTagName: () => iframes };
function fire(type, ev) {
  ev = Object.assign({ defaultPrevented: false }, ev);
  for (const fn of listeners[type] || []) fn(ev);
}
"""


def _run_watch(script: str, *, top: bool = True, opens: str = "null") -> str:
    """Lo script su una pagina finta, il cui ``window.open`` nativo torna *opens*."""
    return run_js(
        "import assert from 'node:assert/strict';\n"
        + _FAKE_PAGE
        + "const window = { open(...a) { calls.push(a); return " + opens + "; },\n"
        "  HTMLFormElement,\n"
        "  addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); } };\n"
        f"window.top = {'window' if top else '{}'};\n"
        "const location = { href: 'https://www.esempio.test/it/' };\n"
        + _WATCH + "\n"
        + member(_AGENT, "takePopups", prefixes=("function ",)) + "\n"
        + script
    )


@requires_node
class TestTheWatchNotesABlockedWindow:
    def test_a_blocked_window_is_noted_with_its_full_address(self):
        out = _run_watch("""
assert.equal(window.open('/offerte?da=Milano', '_blank', 'noopener'), null);
assert.deepEqual(calls, [['/offerte?da=Milano', '_blank', 'noopener']], 'the native open still runs');
assert.deepEqual(takePopups(), ['https://www.esempio.test/offerte?da=Milano']);
assert.deepEqual(takePopups(), [], 'taken once');
console.log('ok');
""")
        assert "ok" in out

    def test_a_window_with_no_address_is_noted_as_empty(self):
        out = _run_watch("""
window.open();
assert.deepEqual(takePopups(), ['']);
console.log('ok');
""")
        assert "ok" in out

    def test_a_window_that_opened_is_not_noted(self):
        out = _run_watch("""
assert.ok(window.open('https://altro.test/'));
assert.deepEqual(takePopups(), []);
console.log('ok');
""", opens="{}")
        assert "ok" in out

    def test_a_form_submitted_to_a_new_window_is_noted(self):
        """Trainline: ``form.submit()`` su un modulo con ``target=_blank``, nessun evento."""
        out = _run_watch("""
const f = new HTMLFormElement({ action: '/dpi?partnershipType=accommodation', target: '_blank' });
f.submit();
assert.deepEqual(submitted, ['/dpi?partnershipType=accommodation'], 'the real submit still runs');
assert.deepEqual(takePopups(), ['https://www.esempio.test/dpi?partnershipType=accommodation']);
new HTMLFormElement({ action: '/cerca' }).submit();
new HTMLFormElement({ action: '/cerca', target: '_self' }).submit();
assert.deepEqual(takePopups(), [], 'a form for this window is not a popup');
console.log('ok');
""")
        assert "ok" in out

    def test_a_named_target_is_a_new_window_unless_a_frame_has_that_name(self):
        out = _run_watch("""
iframes.push(el({ name: 'Risultati' }));
new HTMLFormElement({ action: '/a', target: 'risultati' }).submit();
new HTMLFormElement({ action: '/b', target: 'altrove' }).submit();
assert.deepEqual(takePopups(), ['https://www.esempio.test/b']);
console.log('ok');
""")
        assert "ok" in out

    def test_a_submit_event_counts_unless_the_page_stopped_it(self):
        out = _run_watch("""
const f = new HTMLFormElement({ action: '/a', target: '_blank' });
fire('submit', { target: f, defaultPrevented: true });
fire('submit', { target: new HTMLFormElement({ action: '/b' }),
                 submitter: el({ formtarget: '_blank', formaction: '/c' }) });
fire('submit', { target: new HTMLFormElement({}) });
assert.deepEqual(takePopups(), ['https://www.esempio.test/c']);
console.log('ok');
""")
        assert "ok" in out

    def test_a_link_to_a_new_window_counts_unless_the_page_stopped_it(self):
        out = _run_watch("""
fire('click', { target: link('/x', '_blank'), defaultPrevented: true });
fire('click', { target: link('/y', '_blank') });
fire('click', { target: link('/z', null) });
fire('click', { target: { closest: () => null } });
assert.deepEqual(takePopups(), ['https://www.esempio.test/y']);
console.log('ok');
""")
        assert "ok" in out

    def test_a_frame_is_left_alone(self):
        """Le finestre tentate da un iframe sono quasi sempre pubblicità."""
        out = _run_watch("""
assert.equal(window.__jennyPopups, undefined);
window.open('https://pubblicita.test/');
assert.deepEqual(takePopups(), []);
console.log('ok');
""", top=False)
        assert "ok" in out

    def test_repeats_are_noted_once_and_a_loop_is_capped(self):
        out = _run_watch("""
window.open('https://x.test/0'); window.open('https://x.test/0');
for (let i = 1; i < 40; i++) window.open('https://x.test/' + i);
const got = takePopups();
assert.equal(got.length, 5);
assert.deepEqual(got.slice(0, 2), ['https://x.test/0', 'https://x.test/1']);
console.log('ok');
""")
        assert "ok" in out

    def test_running_twice_wraps_once(self):
        out = _run_watch(_WATCH + """
window.open('https://x.test/');
new HTMLFormElement({ action: '/f', target: '_blank' }).submit();
assert.equal(calls.length, 1);
assert.equal(submitted.length, 1);
assert.equal(listeners.submit.length, 1);
assert.deepEqual(takePopups(), ['https://x.test/', 'https://www.esempio.test/f']);
console.log('ok');
""")
        assert "ok" in out

    def test_without_the_watch_the_snapshot_has_nothing_to_take(self):
        out = run_js(
            "import assert from 'node:assert/strict';\n"
            "const window = {};\n"
            + member(_AGENT, "takePopups", prefixes=("function ",))
            + "\nassert.deepEqual(takePopups(), []);\nconsole.log('ok');\n"
        )
        assert "ok" in out


def test_the_snapshot_carries_the_popups():
    snapshot = member(_AGENT, "snapshot", prefixes=("function ",))
    assert "popups: takePopups()" in snapshot


class TestTheModelIsTold:
    def test_the_snapshot_says_it_in_the_head(self):
        from jenny.agent.tools.browser import _render_snapshot, _Session

        out = _render_snapshot(_Session("t"), {
            "url": "https://www.esempio.test/", "text": '- button "Cerca"',
            "popups": ["https://www.esempio.test/offerte?da=Milano"],
        })
        head, body = out.split("\n\n", 1)
        assert "tried to open a new window" in head
        assert "https://www.esempio.test/offerte?da=Milano" in head
        assert "turn it off" in head and "browser_open" in head
        assert out.index(browser._UNTRUSTED_BANNER) < out.index("new window")
        assert "Cerca" in body

    def test_an_empty_address_is_named_and_long_lists_are_cut(self):
        from jenny.agent.tools.browser import _popup_line

        line = _popup_line({"popups": [
            "", "https://a.test/" + "x" * 500, "https://b.test/", "https://d.test/",
        ]})
        assert "(no address)" in line
        assert "x" * 200 not in line
        assert "https://b.test/" in line and "https://d.test/" not in line

    @pytest.mark.parametrize("popups", [None, [], "https://a.test/", [1, None]])
    def test_nothing_to_say_says_nothing(self, popups):
        from jenny.agent.tools.browser import _popup_line

        assert _popup_line({"popups": popups}) == ""

    async def test_browser_do_brings_it_back_after_the_click(self, monkeypatch):
        from tests.agent.tools.test_browser import FakeBridge, _install, _tool

        class Popup(FakeBridge):
            def __init__(self, context=None):
                super().__init__(context)
                self.snapshot_payload = dict(
                    self.snapshot_payload, popups=["https://hotel.test/offerta"]
                )

        browser.reset_browser_state()
        try:
            _install(monkeypatch, Popup)
            out = await _tool(browser.BrowserDoTool).execute(
                steps=[{"action": "click", "ref": "1:e1"}]
            )
        finally:
            browser.reset_browser_state()
        assert "0. click: ok" in out
        assert "tried to open a new window, which this browser does not open: " \
            "https://hotel.test/offerta" in out


def test_the_session_webview_gets_the_watch_before_any_page():
    ensure = function_body(read_code("JennyBrowserBridge"), "ensureWebViewOnMain")
    assert "installPopupWatchOnMain(wv, appContext)" in ensure
    assert ensure.index("installPopupWatchOnMain(wv, appContext)") < ensure.index("webView = wv")
    install = function_body(read_code("JennyBrowserBridge"), "installPopupWatchOnMain")
    assert "WebViewFeature.DOCUMENT_START_SCRIPT" in install
    assert "WebViewCompat.addDocumentStartJavaScript(wv, popupWatchJs(context), setOf(" in install
    assert "R.raw.browser_popup_watch" in read_source("JennyBrowserBridge")


def test_the_webview_still_opens_no_window():
    """Il rimedio è dire, non aprire: le impostazioni restano quelle."""
    raw = read_source("HiddenWebView")
    assert "settings.javaScriptCanOpenWindowsAutomatically = false" in raw
    assert "setSupportMultipleWindows(true)" not in raw
    assert "onCreateWindow" not in raw


def test_the_user_agent_is_built_from_the_real_webview():
    raw = read_source("HiddenWebView")
    assert "settings.userAgentString = userAgent(context)" in raw
    assert "Chrome/125" not in raw

