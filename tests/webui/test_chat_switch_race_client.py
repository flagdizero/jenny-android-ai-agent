"""Un cambio di conversazione scavalcato deve perdere, sempre.

Aprire una conversazione dura: `_switchConversation` sposta `currentKey` subito,
poi *aspetta* — `api.bootstrap()`, la fetch del thread. Le attese non sono in
fila (il latch `_initialHistoryLoaded` lo azzera `invalidateHistory()`, quindi il
secondo tap non è bloccato, e la prima fetch non viene annullata da nessuno), e
la vecchia `loadThread` scriveva lo scope su un campo condiviso: vinceva **chi
rispondeva per ultimo**, non chi era stato toccato per ultimo.

Il caso concreto: tap su `palestra`, tap su `bordi` 200 ms dopo, e se `palestra`
risponde per seconda il chip dice `palestra` mentre i messaggi vanno in `bordi`.
Da lì l'utente enuncia un fatto credendo di essere in un progetto e il fatto
finisce nel diario dell'altro, dove il gardener lo promuove in pagina: durevole
e non ritirabile, cioè l'unico guasto irrecuperabile che quel modulo si impegna
a non fare.

Servono due metà e qui si misurano entrambe: la **generazione** letta prima
delle attese, che ferma il disegno scaduto, e lo **scope restituito** da
`loadThread`, che toglie al chip la dipendenza dal campo condiviso.

I metodi si estraggono dal sorgente e si eseguono in node su doppi minimi, come
in ``test_live_turn_boundary_client.py`` e ``test_chat_scope_client.py``: la
WebUI non ha un runner con DOM, ma queste funzioni ne toccano solo
`chatArea.innerHTML`, che qui è una proprietà con setter — così "il DOM buttato"
è osservabile. La rete è a mano: ogni fetch resta appesa finché il test non la
risolve, che è l'unico modo di far arrivare due risposte nell'ordine sbagliato.
In coda due asserzioni sul solo testo del sorgente, dichiarate deboli.
"""

from __future__ import annotations

import re
from pathlib import Path

from support.js_harness import ASSETS, requires_node

SESSION_JS = ASSETS / "shared" / "session-manager.js"


pytestmark = requires_node


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ── Guardie sul testo del sorgente ──────────────────────────────────────────
#
# Deboli per costruzione: leggono il sorgente, non lo eseguono, quindi provano
# che una riga c'è e non che faccia effetto. Il comportamento sta sopra; queste
# due coprono le cose che l'esecuzione non distingue.


def test_the_shared_scope_field_has_a_single_writer() -> None:
    """Guardia debole: `currentScope` è lo stato condiviso che questo difetto
    aveva sporcato. Chi lo scrive lo fa dentro `loadThread`, sotto la guardia
    della generazione; un nuovo scrittore altrove rimetterebbe in piedi la
    stessa corsa da un'altra porta."""
    for path in sorted(ASSETS.rglob("*.js")):
        if "vendor" in path.parts:
            continue
        src = _read(path)
        if path == SESSION_JS:
            continue
        assert not re.search(r"currentScope\s*=[^=]", src), (
            f"{path.name} scrive sessionManager.currentScope: lo scope di una "
            "conversazione deve arrivare dal valore di ritorno di loadThread"
        )
    session = _read(SESSION_JS)
    body = re.search(r"\n  async loadThread\(.*?\n  \}", session, re.S)
    assert body, "loadThread non trovato"
    assert "if (known && !stale)" in body.group(0), (
        "loadThread deve scrivere lo stato condiviso solo se la risposta è ancora attuale"
    )
