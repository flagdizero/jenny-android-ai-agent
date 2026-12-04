"""Un link nel testo non deve poter portare via la SPA.

Il difetto storico: né la chat né la wiki intercettavano gli ``<a href>`` del
contenuto. ``renderMarkdown`` non registra alcun renderer per ``a``, DOMPurify
conserva gli href relativi, e in wiki ``_wireWikiLinks`` cablava soltanto
``a.wikilink`` — la classe che ``jenny/webui/wiki.py`` emette **solo** per
``[[Target]]``. Quindi un ``[report](note.md)`` o un ``[cerca](www.google.com)``
scritti da Jenny (o a mano in una pagina wiki) erano navigazioni di main frame
vere, risolte sull'origine del gateway:

* la SPA veniva ricaricata **senza** il fragment ``#bs=`` — de-autenticata,
  perché il segreto di bootstrap si legge una volta sola al module-load;
* oppure, sotto ``/api/``, il documento veniva sostituito da un 404 JSON:
  ``window.mobileApp`` spariva e il tasto Indietro — il cui callback nativo è
  abilitato incondizionatamente — ingoiava ogni pressione per sempre. Su un
  telefono in cui questa app *è* il launcher significa telefono inutilizzabile.

Lato nativo il buco era doppio: ``isInternalGatewayUrl`` guardava solo host e
porta, quindi ``/html-mobile/www.google.com`` passava per "SPA"; e l'espressione
valutata a ogni back (``if (window.mobileApp) …``) valeva sempre ``"null"``, così
il guscio non poteva accorgersi di aver perso la SPA.

Asserzioni sul sorgente, nello stile di ``test_back_navigation_contract.py``: la
WebUI non ha un runner JS con DOM.

**La meta' della wiki e' uscita di qui il 21/09/2026.** Tre banchi guardavano
``_wireWikiLinks`` in ``mobile-wiki.js``: quella vista non e' piu' in officina.
La stessa regola vale ora per il lettore della casa, e la' e' **misurata** e non
grepata — ``test_home_reader_client.py`` la fa girare in node su un DOM finto:
relativo, wikilink dello stesso quaderno, wikilink di un altro, web, ancora,
link morto. Quel che resta qui e' la meta' della chat, che non ha un gemello.
"""

from __future__ import annotations

import re

from support.kotlin_source import ANDROID_SRC, read_source

MAIN_ACTIVITY = ANDROID_SRC / "MainActivity.kt"


def _strip_comments(source: str) -> str:
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"^\s*//.*$", "", source, flags=re.M)


def test_the_shell_calls_the_spa_pages_internal_only_by_exact_path() -> None:
    """Il prefisso non basta: ``/html-mobile/www.google.com`` lo soddisferebbe.

    I documenti-guscio sono due — la casa (``index.html``) e il primo avvio
    (``onboarding.html``) — e l'elenco vive in ``isShellDocument``. Quel che non
    deve cambiare e' **come** si confrontano: per uguaglianza, uno per uno. Un
    ``startsWith`` sotto il gateway riaprirebbe il buco per intero.
    """
    kotlin = read_source(MAIN_ACTIVITY)
    body = re.search(
        r"private fun isShellDocument\(path: String\): Boolean \{(.*?)\n    \}", kotlin, re.S
    )
    assert body, "isShellDocument non trovato"
    code = body.group(1)
    assert "path ==" in code, "i path dei gusci vanno confrontati per uguaglianza"
    assert "startsWith" not in code, "un confronto per prefisso riapre il buco"
    assert "contains" not in code, "un confronto per sottostringa riapre il buco"
    assert "endsWith" not in code, "un confronto per suffisso riapre il buco"
    # I due documenti, per nome: se uno sparisce, la sua porta smette di aprirsi.
    assert "index.html" in code and "onboarding.html" in code
    assert "workshop.html" not in code, "l'officina e' stata tolta il 04/12/2026"
    # E il predicato usato dal WebViewClient deve passare di qui, non altrove.
    caller = re.search(
        r"private fun isInternalGatewayUrl\(uri: Uri\): Boolean \{(.*?)\n    \}", kotlin, re.S
    )
    assert caller and "isShellDocument(path)" in caller.group(1)
    assert 'GATEWAY_PATH = "/html-mobile/"' in kotlin


def test_a_gateway_url_that_is_not_the_spa_is_blocked_rather_than_handed_out() -> None:
    """``/api/…`` non è la SPA e non è nemmeno roba da Custom Tab: aprirlo fuori
    esporrebbe il gateway locale a un altro processo. Si blocca e basta."""
    kotlin = read_source(MAIN_ACTIVITY)
    override = re.search(
        r"override fun shouldOverrideUrlLoading\((.*?)\n            \}", kotlin, re.S
    )
    assert override, "shouldOverrideUrlLoading non trovato"
    code = _strip_comments(override.group(1))
    assert "if (isGatewayOrigin(uri)) {" in code
    assert code.index("isGatewayOrigin(uri)") < code.index("openExternalUrl(uri)")


def test_the_back_press_asks_a_question_that_can_be_answered_no() -> None:
    """``if (window.mobileApp) …`` valeva sempre ``"null"``: SPA viva e SPA
    sparita davano al nativo esattamente la stessa risposta."""
    kotlin = read_source(MAIN_ACTIVITY)
    assert "if (window.mobileApp) window.mobileApp.handleHardwareBack()" not in kotlin
    probe = re.search(r"BACK_PRESS_JS = \"\"\"(.*?)\"\"\"", kotlin, re.S)
    assert probe, "BACK_PRESS_JS non trovato"
    js = probe.group(1)
    assert "return false;" in js and "return true;" in js, "il probe deve tornare un booleano vero"
    assert "typeof app.handleHardwareBack !== 'function'" in js
    assert "app.handleHardwareBack();" in js
    assert "setTimeout" in js, (
        "un'eccezione del back deve restare rumorosa (window.onerror), non diventare un reload"
    )
    assert 'result?.trim() != "true"' in kotlin
    assert "recoverLostSpa()" in kotlin


def test_losing_the_spa_is_recoverable_and_keeps_the_bootstrap_fragment() -> None:
    """Ricaricare senza ``#bs=`` darebbe una SPA visibile ma de-autenticata.

    La guardia si restringe al solo boot. La prima stesura escludeva anche
    ``mainFrameError``, cioè proprio lo stato in cui nient'altro recupera:
    ``onReceivedError`` chiama ``scheduleRetry()`` solo ``if (!loaded)`` e
    ``mainFrameError`` torna false solo in ``onPageStarted``, quindi una
    navigazione di main frame fallita dopo il boot lasciava la pagina d'errore
    della WebView al posto della SPA per sempre — tasto Indietro morto, che è
    esattamente il difetto che questo recupero esiste per chiudere.
    """
    kotlin = read_source(MAIN_ACTIVITY)
    body = re.search(r"private fun recoverLostSpa\(\) \{(.*?)\n    \}", kotlin, re.S)
    assert body, "recoverLostSpa non trovato"
    code = _strip_comments(body.group(1))
    assert "loadUrl(resolvedGatewayUrl)" in code, "l'URL risolto è l'unico che porta il fragment"
    assert "GATEWAY_URL" not in code
    assert "mainFrameError" not in code, (
        "escludere mainFrameError disattiva il recupero nell'unico stato in cui serve"
    )
    assert "if (!loaded) return" in code, "il recupero va inibito solo durante il primo caricamento"
    assert "SPA_RECOVERY_MIN_INTERVAL_MS" in code, "senza debounce il recupero può ripartire a raffica"
