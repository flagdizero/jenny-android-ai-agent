"""Il tasto Indietro di Android: una pressione, un cambiamento visibile.

Il guscio nativo inoltra *sempre* il back alla SPA (``OnBackPressedCallback(true)``
in ``MainActivity``), quindi qui non c'è niente che arrivi gratis: né la chiusura
dei ``<dialog>``, né la risalita dentro una sezione. Prima la SPA conosceva solo i
tab, e tutto il resto (dialog, drawer, cartelle del workspace, step
dell'onboarding) non esisteva per la history: il back scavalcava il livello in cui
l'utente si trovava. In più due sorgenti impilavano entry gemelle — il boot
(``replaceState`` + ``switchMode`` che pusha) e ``api.reload()`` (assegnare
``location.hash`` *è* una navigazione) — e su quelle la pressione veniva ingoiata
in silenzio: da lì la sensazione che il tasto "saltasse" le pagine.

Il contratto è: catena di consumatori dall'alto verso il basso, un unico punto di
scrittura della history, nessuna entry gemella.

Asserzioni sul sorgente, nello stile di ``test_thinking_scroll_contract.py``: la
WebUI non ha un runner JS con DOM.
"""

from __future__ import annotations

import re
from pathlib import Path

from support.js_harness import ASSETS
from support.kotlin_source import ANDROID_SRC, read_source

APP_JS = ASSETS / "mobile-app.js"
MAIN_ACTIVITY = ANDROID_SRC / "MainActivity.kt"


def _method(source: str, name: str) -> str:
    body = re.search(rf"\n  (?:async )?{name}\([^)]*\)\s*\{{(.*?)\n  \}}", source, re.S)
    assert body, f"{name} non trovato"
    return body.group(1)


def test_the_shell_hands_every_back_press_to_the_spa() -> None:
    """Il presupposto della catena: il nativo non ne gestisce nessun caso da sé.

    **Questo test asseriva ``OnBackPressedCallback(true)``**, cioè "il guscio
    intercetta sempre". Era il comportamento sbagliato: intercettare *sempre*
    include i momenti in cui la SPA non esiste — tutta la ripartenza del gateway
    (fino a ``BOOT_POLL_TIMEOUT_MS``) e, per sempre, la schermata d'errore, dove
    l'unico comando è il pulsante Riprova. Lì il callback prendeva la pressione e
    non ne faceva niente, senza lasciarla a nessun altro.

    Il contratto vero non è "intercetta sempre", è "quando c'è una SPA, la
    pressione va a lei e a nessun altro": il callback nasce disabilitato e vive
    esattamente quanto la pagina a schermo.
    """
    kotlin = read_source(MAIN_ACTIVITY)
    assert "OnBackPressedCallback(false)" in kotlin
    assert "OnBackPressedCallback(true)" not in kotlin
    assert "handleHardwareBack()" in kotlin


"""Esenzioni dell'imbuto della history, per *path* e non per basename.

``jenny-sdk.js`` gira dentro l'iframe della mini-app (history sua, v.
``test_mini_app_navigation_contract``) e ``shared/api-client.js`` riscrive la
entry corrente nel reload (v. il test dedicato qui sotto). Prima erano elencati
per nome del file: un futuro ``assets/qualcosa/api-client.js`` sarebbe stato
esentato in silenzio, cioè avrebbe potuto scrivere la history senza che nessuno
se ne accorgesse. Anche ``vendor/`` va escluso per path: la libreria di terzi
non è codice nostro, ma "vendor" come nome di file non deve esentare niente.
"""
FUNNEL_EXEMPT = {
    # Unico esente rimasto: riscrive il *fragment* dell'URL corrente (segreto di
    # bootstrap), non impila né sostituisce schermate. L'SDK delle mini-app era
    # esente anche lui finché scriveva la history dall'iframe; ora non la tocca
    # più (v. test_mini_app_navigation_contract), quindi l'esenzione è caduta:
    # lasciarla in piedi avrebbe tenuto aperta la strada per rimettercela.
    Path("shared") / "api-client.js",
}


def test_every_history_write_goes_through_the_single_funnel() -> None:
    """Un solo punto di scrittura, altrimenti le entry tornano ad accumularsi."""
    seen_exempt: set[Path] = set()
    for js in sorted(ASSETS.rglob("*.js")):
        rel = js.relative_to(ASSETS)
        if "vendor" in rel.parts or js == APP_JS:
            continue
        if rel in FUNNEL_EXEMPT:
            seen_exempt.add(rel)
            continue
        source = js.read_text(encoding="utf-8")
        assert "history.pushState" not in source, f"{rel} scrive la history fuori da pushNav"
        assert "history.replaceState" not in source, f"{rel} scrive la history fuori da replaceNav"
    assert seen_exempt == FUNNEL_EXEMPT, (
        "un'esenzione dell'imbuto punta a un file che non esiste più: "
        f"{sorted(str(p) for p in FUNNEL_EXEMPT - seen_exempt)}"
    )


def test_the_reload_leaves_no_ghost_entry() -> None:
    """``location.hash = ...`` è una navigazione: un fantasma per ogni reload."""
    source = (ASSETS / "shared" / "api-client.js").read_text(encoding="utf-8")
    reload_body = re.search(r"\n  reload\(\)\s*\{(.*?)\n  \}", source, re.S)
    assert reload_body, "reload() non trovato"
    code = re.sub(r"//.*", "", reload_body.group(1))  # il commento cita ciò che non si fa
    assert "location.hash =" not in code
    assert "history.replaceState" in code


def test_the_house_closes_the_chat_over_the_page_before_the_app_under_it() -> None:
    """La chat sopra la pagina (dal 05/10/2026, al posto della minichat) si
    apre anche sopra una mini-app aperta dal cassetto: lei a 112, l'app a 110.
    Indietro deve chiudere prima lei: nell'ordine opposto chiuderebbe l'app
    sotto e lascerebbe la chat a schermo, cioe' una pressione che non cambia
    quel che guardi. E l'immagine ingrandita, che si apre *dalla* chat e le sta
    davanti (115), si chiude prima ancora."""
    home = (ASSETS / "home-app.js").read_text(encoding="utf-8")
    overlays = _method(home, "_closeOverlays")
    lightbox = overlays.find("document.querySelector('.image-lightbox')")
    over = overlays.find("if (this.chatOver) return this.closeChatOver();")
    app = overlays.find("this._appActions?.handleBack()")
    assert over != -1, "Indietro in casa non chiude piu' la chat sopra la pagina"
    assert app != -1 and lightbox != -1
    assert lightbox < over < app, "l'ordine di Indietro non e' quello in cui stanno a schermo"
