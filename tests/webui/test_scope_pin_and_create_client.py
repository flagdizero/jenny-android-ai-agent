"""Il chip non aspetta il backend, e un progetto appena creato si apre.

Due difetti dello stesso modulo, entrambi sul «dopo».

**(a) la risposta arrivava un giro di rete in ritardo.** `select()` cambiava il
chip e chiamava `onSwitch`, ma il resto si raggiungeva solo da
`syncFromSession`, cioè dalla risposta del backend al caricamento del thread.
Se quel caricamento **falliva** — il caso normale su un telefono, e proprio
quello per cui `loadInitialHistory` ha una riga d'errore — `syncFromSession`
non arrivava affatto. La risposta la sapeva già `select`: l'utente l'aveva
appena toccata.

**Di (a) e' rimasto il patto, non il meccanismo.** Quel giro pubblicava anche
`AppState.pinnedWiki`, l'aggancio che diceva alle viste wiki e grafo
dell'officina quale progetto mostrare. Quelle viste sono uscite il 21/09/2026 —
elenco, mappa e lettore vivono in casa, dove il quaderno aperto **e'** la
conversazione aperta — e il 21/09/2026 se n'e' andata anche la pubblicazione,
che da allora era scritta e mai letta. Quel che i banchi qui sotto misurano e'
percio' lo scope del chip, che e' la cosa vera: quando cambia, chi lo decide, e
che il backend resti l'ultima parola.

**(b) creare un progetto non ci portava dentro.** Dopo il nome e la riga di scope
il chip faceva `this.open()`: la tendina si riapriva sopra il toast, l'utente
restava nella conversazione personale e gli toccava un secondo tocco sulla riga
appena comparsa. Il seguito ovvio di aver nominato un progetto e detto di cosa si
occupa è *lavorarci*.

E il rovescio di (b): un **rifiuto** non porta dentro niente. Il server ne ha due
— «ce l'hai già» e «c'è una cartella di mezzo che non è un progetto» — e nel
secondo caso entrare vorrebbe dire aprire una conversazione su una cartella che
non è una wiki, con il chip che nomina un progetto inesistente. In mezzo c'è il
caso per cui lo scaffolder è a top-up: l'albero rimasto a metà, che il server
**completa** invece di rifiutare — e in quel caso si entra, perché il progetto
adesso c'è.

E come si dice, quel rifiuto. `err.message` è il testo di un `CommandError`,
quindi **inglese**: interpolato nel toast localizzato dava «Creazione fallita:
project already exists: palestra». A schermo va la chiave che corrisponde al
*codice* — la sola parte della risposta pensata per un programma — e il messaggio
va in console. Il complemento è la validazione: la regex del client era più larga
di `keys.py::_PROJECT_NAME_RE` in tre modi (primo carattere, `..`, i 64
caratteri), quindi `.hidden` attraversava due dialoghi per farsi rifiutare in
inglese. Adesso è la stessa — *la stessa*, non più stretta: un nome che il server
accetta deve arrivarci, altrimenti il primo a rompersi è il recupero di un
albero rimasto a metà, che il server completa invece di rifiutare.

I metodi si estraggono dal sorgente e si eseguono in node, come in
``test_chat_switch_race_client.py`` e ``test_scope_chip_load_failure_client.py``.
"""

from __future__ import annotations

import re
from pathlib import Path

from support.js_harness import ASSETS, requires_node

# Le due domande e le cinque regole non stanno più nel chip: stanno qui,
# perché le usa anche il pannello della casa.
CREATE_JS = ASSETS / "shared" / "project-create.js"


pytestmark = requires_node


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _const(source: str, name: str) -> str:
    """La riga di una costante di modulo, presa dal sorgente e non riscritta.

    `VALID_NAME` decide quali nomi arrivano al server: una copia a mano nel test
    smetterebbe di misurare la regola vera al primo cambio.
    """
    m = re.search(rf"(?m)^const {re.escape(name)} = .*;$", source)
    assert m, f"const {name} non trovata"
    return m.group(0)


def _const_block(source: str, name: str) -> str:
    """Come :func:`_const`, per una costante su più righe (la mappa dei codici)."""
    m = re.search(rf"(?ms)^export const {re.escape(name)} = \{{.*?^\}};$", source)
    assert m, f"const {name} non trovata"
    return m.group(0)


# ── T5.5 (b) La validazione è la stessa domanda del server ─────────────────


def test_every_word_the_flow_names_exists_in_both_languages() -> None:
    """Una chiave che manca stampa se stessa: `scope.createRejected` a schermo.

    Il giro non conosce nessuna stringa: conosce dei *posti* (`words`), e il
    vocabolario è uno solo, quello dei quaderni. Quindi si controlla il
    vocabolario intero, non solo la mappa dei codici — compreso il ripiego per un
    codice sconosciuto, che è la sola voce raggiungibile senza essere nominata
    dalla mappa.
    """
    import json

    flow = _read(CREATE_JS)
    slots = set(re.findall(r"(?m)^\s*(\w+): '([^']+)'", _const_block(flow, "NOTEBOOK_WORDS")))
    keys = {key for _, key in slots}
    assert len(keys) >= 15, f"il vocabolario si è accorciato: {sorted(keys)}"
    # Ogni posto che la mappa dei codici nomina deve esistere nel vocabolario.
    codes = set(re.findall(r"(?m)^\s*\w+: '([^']+)'", _const_block(flow, "CREATE_ERROR_KEYS")))
    names = {name for name, _ in slots}
    assert codes <= names, f"la mappa dei codici nomina posti che non esistono: {codes - names}"
    assert "internal" in names, "manca il ripiego per un codice che il client non conosce"

    for locale in ("it", "en"):
        data = json.loads((ASSETS / "i18n" / f"{locale}.json").read_text(encoding="utf-8"))
        for key in sorted(keys):
            leaf = data
            for part in key.split("."):
                assert isinstance(leaf, dict) and part in leaf, f"{locale}: manca {key}"
                leaf = leaf[part]
            assert isinstance(leaf, str) and leaf.strip(), f"{locale}: {key} è vuota"
    # E il nome che l'utente ha scritto entra nelle due frasi che lo nominano.
    for locale in ("it", "en"):
        data = json.loads((ASSETS / "i18n" / f"{locale}.json").read_text(encoding="utf-8"))
        for key in ("createRejected", "nameTaken"):
            assert "{name}" in data["scope"][key], f"{locale}: scope.{key} non nomina il progetto"
