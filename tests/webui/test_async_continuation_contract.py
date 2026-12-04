"""Chi si sospende su un ``await`` deve poter scoprire di essere stato superato.

I token che c'erano (``_loadToken``, ``_navToken``) rispondono a una domanda
sola: *è partito un altro caricamento della stessa sezione?* Sono ciechi
all'altra, che sul telefono capita di continuo: *l'utente ha lasciato la
sezione mentre aspettavo?* Fra un tap sul dock e la risposta del gateway ci
stanno comodamente secondi, e nel frattempo la continuazione riprende e scrive
stato globale — il titolo dell'header (che è uno solo, e a quel punto appartiene
a un'altra vista), i drawer, la history, e nel caso peggiore apre una modale che
scrive in ``known_hosts``.

Il contratto di questa ondata: ogni controller espone un contatore di
generazione ``_gen``, incrementato in ``deactivate()``; ogni continuazione lo
cattura **prima** del primo await ed esce se è cambiato. In più le sorgenti di
caricamento sono una sola per sezione: due chiamanti che caricano la stessa
vista non sono un raddoppio di traffico, sono due render concorrenti.

**Sette banchi sono usciti di qui il 21/09/2026**, tutti insieme e per un solo
motivo: guardavano ``mobile-wiki.js`` e ``mobile-graph.js``, e la wiki e' uscita
dall'officina — elenco, mappa e lettore vivono in casa. Con loro se n'e' andato
anche il banco di mermaid, che era il solo lettore di quel vendor. La regola
generale resta e vale per i controller rimasti.

Asserzioni sul sorgente, nello stile di ``test_back_navigation_contract.py``: la
WebUI non ha un runner JS con DOM.
"""

from __future__ import annotations

import re
from pathlib import Path

from support.js_harness import ASSETS

TELEGRAM_JS = ASSETS / "shared" / "telegram-pairing.js"


def _src(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _method(source: str, name: str) -> str:
    """Corpo di un metodo di classe (indentazione a 2 spazi, ``async`` opzionale)."""
    body = re.search(rf"\n  (?:async )?{name}\([^)]*\)\s*\{{(.*?)\n  \}}", source, re.S)
    assert body, f"{name} non trovato"
    return body.group(1)


# ── N4 · il poller di pairing Telegram ─────────────────────────────────


def test_the_telegram_poller_cannot_outlive_its_widget() -> None:
    """Il polling nasceva nella continuazione di ``refresh()``, cioè **dopo**
    che ``deactivate()`` aveva già azzerato il riferimento al widget.

    ``destroy()`` fermava solo il timer già acceso: qui non ce n'era ancora uno.
    Da lì in poi l'oggetto viveva unicamente per la closure dell'intervallo —
    irraggiungibile, quindi non più fermabile — e interrogava il gateway ogni
    2,5 s per sempre, uno in più per ogni giro nelle impostazioni.
    """
    tg = _src(TELEGRAM_JS)
    assert "this._destroyed = false;" in tg
    assert "this._destroyed = true;" in _method(tg, "destroy")

    refresh = _method(tg, "refresh")
    assert refresh.index("await api.getTelegramStatus()") < refresh.index("if (this._destroyed) return;"), (
        "il flag va controllato dopo l'await: prima dell'await non è ancora cambiato niente"
    )
    assert "if (this._destroyed) return;" in _method(tg, "render")
    polling = _method(tg, "_startPolling")
    assert polling.index("if (this._destroyed) return;") < polling.index("setInterval"), (
        "un timer acceso da un widget congedato non lo spegne più nessuno"
    )
    assert "if (this._destroyed) { this._stopPolling(); return; }" in polling, (
        "anche il tick già schedulato deve poter scoprire il congedo"
    )
