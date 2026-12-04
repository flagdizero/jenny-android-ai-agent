"""«Nessun progetto ancora» non si dice quando non lo si sa.

`_loadProjects` legge `/api/projects` e il suo `catch` faceva una cosa sola:
`this._projects = []`. Cioè trasformava *qualunque* guasto — 401, 500, gateway a
metà avvio, telefono offline — nella frase «Nessun progetto ancora», e nel farlo
buttava via l'elenco buono letto un minuto prima. La risposta ovvia a quello
schermo è ricreare il progetto: è così che nasce un doppione, due wiki con lo
stesso scopo e la storia divisa fra le due, che nessuna delle due poi contiene.
E un doppione non si ritira: quel che il gardener ha già promosso in pagina resta
dove è finito.

Quindi: la cache non si tocca su un fallimento, e la tendina lo dichiara con una
nota sua (`scope.loadFailed`) distinta dall'elenco vuoto — sopra le righe, perché
quelle possono essere vecchie e questa nota è l'unica cosa che lo dice.

I metodi si estraggono dal sorgente e si eseguono in node, come in
``test_chat_switch_race_client.py``. Serve un DOM finto perché `_renderMenu`
costruisce nodi veri: qui un elemento è un oggetto che sa fare `appendChild`,
`className`, `textContent`, e niente più — quanto basta a leggere cosa la tendina
ha scritto.
"""

from __future__ import annotations

import re

from support.js_harness import ASSETS, requires_node

LIST_JS = ASSETS / "shared" / "conversation-list.js"
I18N_DIR = ASSETS / "i18n"


pytestmark = requires_node


# ── 3. Chiave e stile ───────────────────────────────────────────────────────


def test_the_catch_no_longer_empties_the_cache() -> None:
    """Grep, non comportamento: la riga che causava il doppione non torni.

    Il `catch` si e' spostato in `conversation-list.js` insieme al resto della
    lettura; la riga da cui nasceva il doppione e' la stessa, e il grep la cerca
    dove sta adesso.
    """
    m = re.search(r"\n  async load\(\)\s*\{(.*?)\n  \}",
                  LIST_JS.read_text(encoding="utf-8"), re.S)
    assert m, "load() non trovato in conversation-list.js"
    src = m.group(1)
    catch = src[src.index("} catch"):]
    # Senza i commenti: il commento accanto *cita* la riga rimossa per dire
    # perché è stata rimossa, e un grep ingenuo la ritroverebbe lì.
    catch = re.sub(r"/\*.*?\*/", "", catch, flags=re.S)
    catch = re.sub(r"^\s*//.*$", "", catch, flags=re.M)
    assert "this.projects = []" not in catch, (
        "un guasto torna a dichiarare che l'utente non ha progetti"
    )
    assert "this.loadFailed = true" in catch
