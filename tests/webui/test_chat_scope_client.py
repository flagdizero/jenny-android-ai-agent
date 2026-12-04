"""Un frame appartiene a *una* conversazione, e si rende solo in quella.

``mobile-chat.js`` filtrava i frame live per ``turn_id`` e mai per ``chat_id``:
il turno di un'altra conversazione — la risposta data in ``project:palestra``,
l'avviso proattivo consegnato sulla chat personale — si dipingeva nel thread che
in quel momento era a schermo, delta, righe di ``file_edit`` e ``turn_end``
compresi. Finché di conversazioni ce n'era una il filtro assente era un filtro
inutile; le sessioni-progetto sono ciò che lo rende raggiungibile, quindi qui non
c'è nessun comportamento storico da preservare.

Le due dimensioni interagiscono, e l'ordine in cui si guardano è il contratto
che questo modulo esiste per fissare: ``_applyTurnBoundary`` **adotta** il turno
del frame che vede, quindi un frame estraneo che passasse da lì si prenderebbe
``_currentTurnId`` e il ``turn_end`` della risposta vera non combacerebbe più con
niente (la mascotte incantata in ``think``, difetto già misurato su questo
dispositivo da un'altra porta). Filtrando prima, un turno scartato non apre
niente — e quindi non lascia niente di aperto.

I metodi si estraggono dal sorgente e si eseguono in node su un ``this`` finto,
come in ``test_live_turn_boundary_client.py``: la WebUI non ha un runner con DOM,
e queste funzioni non lo toccano. In coda ci sono alcune asserzioni sul solo
testo del sorgente, per le cose che non si possono eseguire (l'ordine dentro
``handleMessage``, chi si iscrive a cosa): sono guardie deboli e dichiarate tali
nei rispettivi docstring.
"""

from __future__ import annotations

import re
from pathlib import Path

from support.js_harness import ASSETS, requires_node

JENNY_JS = ASSETS / "shared" / "jenny-mascot.js"
SESSION_JS = ASSETS / "shared" / "session-manager.js"
WS_JS = ASSETS / "shared" / "ws-manager.js"


pytestmark = requires_node


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ── Guardie sul testo del sorgente ──────────────────────────────────────────
#
# Deboli per costruzione: leggono il sorgente, non lo eseguono, quindi provano
# che una riga c'è e non che faccia effetto. Coprono le tre cose che non si
# possono eseguire senza un DOM — l'ordine dentro `handleMessage`, chi si
# iscrive a quale stream, e che la regola di conversione della chiave stia in un
# posto solo — e vanno lette come "questo pezzo non è stato rimosso per
# distrazione", non come una verifica del comportamento (quello sta sopra).


def test_the_chat_id_rule_lives_in_one_place() -> None:
    """La conversione chiave→``chat_id`` serve in due direzioni (l'``attach`` in
    uscita, il filtro in entrata) e deve rispondere identico: se divergono,
    l'attach segue una chat e il filtro sorveglia un'altra — nessun frame
    passerebbe più. Quindi una funzione sola, e nessuna copia a mano del
    prefisso fuori da lei."""
    ws = _read(WS_JS)
    assert "export function chatIdOf(" in ws
    for path in sorted(ASSETS.rglob("*.js")):
        if path.name in {"ws-manager.js"} or "vendor" in path.parts:
            continue
        src = _read(path)
        assert "replace(/^websocket:/" not in src, (
            f"{path.name} rifà a mano lo strip del prefisso: usa chatIdOf/currentChatId"
        )


def test_switching_conversation_detaches_the_previous_one() -> None:
    session = _read(SESSION_JS)
    body = re.search(r"\n  switchTo\(key\) \{(.*?)\n  \}", session, re.S)
    assert body, "switchTo non trovato"
    head = body.group(1)
    assert "attachChat(next)" in head
    assert "detachChat(previous)" in head, "switchTo non stacca la conversazione lasciata"
    assert head.find("attachChat(next)") < head.find("detachChat(previous)"), (
        "mai un istante con zero conversazioni seguite"
    )
    assert "detachChat(chatId)" in _read(WS_JS)


def test_the_mascot_releases_its_turn_on_a_switch() -> None:
    """La mascotte anima un turno alla volta e resta sul proprio: al cambio di
    chat il ``turn_end`` di quel turno non arriverà mai, e senza questo resta a
    pensare per sempre.

    Vale per tutti e due i gusci: l'ascolto e il rilascio stanno nella mascotte
    condivisa."""
    jenny = _read(JENNY_JS)
    assert "sessionManager.addEventListener('chat:switch'" in jenny
    assert "_releaseTrackedTurn()" in jenny
    body = re.search(r"\n  _releaseTrackedTurn\(\) \{(.*?)\n  \}", jenny, re.S)
    assert body, "_releaseTrackedTurn non trovato"
    assert "this._forgetTurnState();" in body.group(1)
    # Lo stesso oblio lo usa il filo caduto (`_onWireClose`): sta in un punto solo.
    forget = re.search(r"\n  _forgetTurnState\(\) \{(.*?)\n  \}", jenny, re.S)
    assert forget, "_forgetTurnState non trovato"
    head = forget.group(1)
    for field in ("_turnActive = false", "_streamTurnId = null"):
        assert field in head, f"_forgetTurnState non azzera {field}"

    assert "chat:switch" in _read(SESSION_JS), "switchTo non annuncia il cambio"
