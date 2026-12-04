"""Una riconnessione non deve lasciare la chat con un messaggio in meno.

Il thread si legge **una volta sola** per caricamento di pagina — il latch
``_initialHistoryLoaded`` in ``loadInitialHistory()`` — e da lì in poi la vista si
regge sui soli frame WebSocket accodati dal vivo. ``invalidateHistory()`` azzera
quel latch, ma il suo unico chiamante era ``mobile-jenny.js`` al cambio di
sessione: nessuno lo chiamava su una riconnessione. Un messaggio pubblicato mentre
il socket era giù non arrivava mai alla vista, e non ci arrivava più.

Misurato sul Titan 2 il 2026-08-17. Due comandi in due tempi di fila: la chat mostrava
l'ack, di nuovo l'ack, l'esito del secondo (``... in 9.6s``) e
**non** la risposta del primo run. L'API la serviva nell'ordine giusto — quindi
niente perdita di dati — e dopo un riavvio dell'app il messaggio compariva. Lo
paga chi risponde in due tempi (``cmd_dream``: ack sincrono, esito
da un task in background), perché fra i due passano secondi o minuti, cioè la
finestra in cui lo schermo si spegne e il socket cade. In chat resta l'ack senza
esito, che è indistinguibile da un comando piantato.

**Perché si scarta e si ricarica invece di riconciliare.** Non c'è un'ancora:
gli id del thread sono relativi alla finestra di fetch, non identità. Lo stesso
messaggio, misurato: ``as-37-225bb88a`` a ``limit=10``, ``as-210-f31d4859`` a 40,
``as-1853-e9dd4174`` a 160 — cambiano indice *e* hash, perché il thread è
riprodotto dal transcript e l'indice è quello della riga nella finestra. Per
accodare solo il nuovo servirebbero id stabili e un cursore ``after``, che l'API
non ha (ha ``before``): una modifica al replay lato server per un caso di bordo
della UI. ``invalidateHistory()`` è già l'idioma per "la copia a schermo può
essere stale".

**Perché solo incollati in fondo.** ``invalidateHistory()`` svuota anche le pagine
già caricate paginando indietro: a chi sta leggendo la storia il resync porterebbe
via ciò che guarda per rimediare a un messaggio in coda che non guarda. Il gate è
``_autoScroll``, lo stesso che decide il riallineamento al ritorno in foreground.

Asserzioni sul sorgente, nello stile di ``test_back_navigation_contract.py``: la
WebUI non ha un runner JS con DOM.
"""

from __future__ import annotations

from support.js_harness import ASSETS

WS_JS = ASSETS / "shared" / "ws-manager.js"


def test_socket_open_still_emits_the_event_the_resync_hangs_off() -> None:
    """Il resync si aggancia a ``chat:open``, che deve continuare a esistere."""
    ws = WS_JS.read_text(encoding="utf-8")
    assert "new CustomEvent('chat:open')" in ws, (
        "il resync della chat dipende da questo evento: se cambia nome, "
        "la riconnessione torna a passare inosservata"
    )
