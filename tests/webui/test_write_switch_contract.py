"""L'interruttore scrittura / sola lettura, dal lato del client.

Passo **4.5** del piano dei progetti.

Risponde alla seconda metà della stessa domanda del chip — *cosa farà quel che
sto per mandare* — e per questo sta nella stessa riga: un messaggio partito
credendolo in sola lettura non si ritira, e l'unico istante in cui l'utente può
accorgersene è mentre guarda il composer.

Le tre proprietà che tengono in piedi quella promessa, e sono tutte la stessa
proprietà vista da tre lati:

1. **il flag parte con ogni messaggio**, e il server non lo tiene. Un server che
   lo tenesse potrebbe applicare al turno un modo diverso da quello che l'utente
   aveva sotto gli occhi;
2. **si vede senza aprire niente.** Esisteva già un display dell'access mode, ma
   dentro il popover "Info sessione", che non è un interruttore che si vede;
3. **lo dice anche il composer**, perché il placeholder è l'ultima cosa che
   l'occhio attraversa prima di premere invio.

Asserzioni sul sorgente, come ``test_scope_menu_contract.py`` e
``test_project_views_contract.py``: la WebUI non ha un runner JS con DOM.
"""

from __future__ import annotations

import re
from pathlib import Path

from support.js_harness import ASSETS

WS = ASSETS / "shared" / "ws-manager.js"


def _src(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _code(path: Path) -> str:
    """Il sorgente senza commenti.

    Serve perché più di un'asserzione qui sotto cerca l'*assenza* di qualcosa, e
    i commenti di questi file spiegano proprio le cose che non ci devono essere
    («non in localStorage», e via così). Già inciampato il 22/08 sul chip: v.
    ``test_scope_menu_contract.py``, dove un `assert not in` prendeva la riga
    che spiegava perché.
    """
    src = re.sub(r"/\*.*?\*/", "", _src(path), flags=re.S)
    return re.sub(r"(?m)^\s*//.*$|\s//.*$", "", src)


def _method(path: Path, name: str) -> str:
    body = re.search(rf"\n  (?:async |get )?{re.escape(name)}\([^)]*\)\s*\{{(.*?)\n  \}}",
                     _src(path), re.S)
    assert body, f"{name} non trovato in {path.name}"
    return body.group(1)


# ── Il flag parte con ogni messaggio ─────────────────────────────────────


def test_every_outgoing_message_carries_the_mode() -> None:
    """Non uno stato sul server: quel che vedi è quel che mandi."""
    body = _method(WS, "sendToChat")
    assert "AppState.readonlyTurn" in body
    assert "payload.readonly = true" in body


def test_only_true_is_sent() -> None:
    """Il gateway accende su ``True`` e ignora il resto: il client non deve mentirgli."""
    body = _method(WS, "sendToChat")
    assert re.search(r"readonlyTurn === true", body), (
        "il confronto deve essere stretto: un valore accidentalmente truthy manderebbe "
        "in sola lettura un turno che l'utente credeva scrivibile"
    )


# ── Un solo scrittore, come per l'aggancio delle viste ───────────────────


def test_only_the_compose_menu_publishes_the_mode() -> None:
    writers = [
        p.name
        for p in sorted(ASSETS.rglob("*.js"))
        if re.search(r"AppState\.set\(\s*['\"]readonlyTurn['\"]", _code(p))
    ]
    # Uno solo: il menu del composer della casa.
    assert writers == ["home-compose-menu.js"], (
        f"due scrittori sono due risposte alla stessa domanda; trovati: {writers}"
    )
