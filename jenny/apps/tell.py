"""Quel che un'app dice a Jenny a ogni turno del quaderno dove vive (``tell``).

Un'app di quaderno può avere qualcosa da dire a Jenny **mentre** si parla: la seduta di
«Come sto» è arrivata a 15 scambi, la scena della lezione dura da venti minuti. Il conto lo
fa il codice dell'app (una sua funzione, che sente i turni: ``jenny/apps/events.py``); qui
c'è la porta da cui la frase arriva a Jenny: il ``tell`` che la funzione torna, tenuto
accanto allo stato del quaderno, una riga per app.

Perché così:

- **Righe del turno, non prompt di sistema.** La frase cambia a ogni turno: nel prompt di
  sistema romperebbe la cache del provider a ogni messaggio. Sta in coda al messaggio, con
  le righe del flusso (``jenny/apps/turns.py::runtime_lines``).
- **Dato, non ordine.** La riga dice di chi è («[App «Diario», not the user]») ed è corta
  (:data:`MAX_TELL`): Jenny la pesa come pesa quel che dice un'app, e le regole del suo
  nucleo restano sopra.
- **Solo app senza rete.** Un'app con ``net`` non può tornare ``tell``
  (``functions._outcome``): niente di quel che arriva da fuori entra nel prompt da
  questa porta. Il testo è comunque scritto dal codice di un'app, mai dall'utente.
- **Solo dove l'app è posata.** Un'app di quaderno parla nel quaderno sulla cui bacheca sta.

**La guida dell'app che conduce** (``guide``, dal 03/12/2026). Un quaderno può avere
un'app che lo conduce (``"conducts": true``, una sola: ``jenny/apps/conduct.py``): le sue
righe non sono un avviso, sono il filo — in che tappa si è, cosa manca, cosa chiedere
adesso. Stanno prima delle altre, sono più d'una, e sono frasi fisse del pezzo scelte dal
codice (``jenny/apps/says.py``): il Python dell'app non scrive testo per Jenny.
"""

from __future__ import annotations

from pathlib import Path

from loguru import logger

# Una riga, non un paragrafo: quanto serve a «a 15 scambi chiedi se continuare».
MAX_TELL = 240


def tell_lines(workspace: Path, notebook: str | None) -> list[str]:
    """Le frasi delle app posate sul quaderno *notebook* che dichiarano ``tell``.

    Una per app, solo se il campo dell'ultima lettura non è vuoto. Un'app che non si
    legge non dice niente: nessun errore arriva al turno.
    """
    if not notebook:
        return []
    from jenny.apps.data_home import lives_in_notebook, readings_dir
    from jenny.apps.events import _notebook_root
    from jenny.apps.functions import read_guide, read_tell
    from jenny.apps.manifest import find_app
    from jenny.apps.says import label
    from jenny.board.placements import placed_slugs

    root = _notebook_root(Path(workspace), notebook)
    if root is None:
        return []
    lines: list[str] = []
    leading: list[str] = []
    led = False
    for slug in sorted(placed_slugs(root)):
        try:
            app = find_app(Path(workspace), slug)
            if app is None or app.broken or app.manifest is None \
                    or app.manifest.goes_out or not lives_in_notebook(app):
                continue
            home = readings_dir(Path(workspace), app, notebook)
            value = read_tell(home) if home is not None else ""
            guide = read_guide(home) if home is not None and app.manifest.conducts \
                and not led else []
        except Exception:  # noqa: BLE001 — un'app illeggibile tace, il turno va avanti
            logger.warning("apps: {} has nothing readable to tell in {}", slug, notebook)
            continue
        if guide:
            # La guida dell'app che conduce: prima di tutto il resto, e una sola.
            led = True
            leading = [label(app.manifest, app.slug), *(f"- {line}" for line in guide)]
        try:
            here = _waits_line(app, home) if home is not None else ""
        except Exception:  # noqa: BLE001 — come sopra
            here = ""
        if here and guide:
            leading.append(f"- {here}")
        elif here:
            lines.append(f"{label(app.manifest, app.slug)} {here}")
        text = " ".join(str(value or "").split())
        if not text:
            continue
        if len(text) > MAX_TELL:
            text = text[:MAX_TELL - 1].rstrip() + "…"
        lines.append(f"[App «{app.manifest.name}», not the user] {text}")
    return leading + lines


# Quanti posti si nominano nella riga: una giornata di viaggio, non l'elenco di un mese.
MAX_PLACES_SHOWN = 12
# Quante app, fra tutti i quaderni, si nominano nella chat personale.
MAX_APPS_SHOWN = 6


def personal_lines(workspace: Path) -> list[str]:
    """La riga per un turno della chat personale: dove le app dei quaderni aspettano
    l'utente adesso, e come dirglielo.

    Chi è in giro parla con la mascotte o risponde a una notifica, e arriva nella chat
    personale: «siamo al mercato» detto lì deve poter raggiungere l'app che lo aspetta
    al mercato (``executor._notebook_said``). Niente app che aspetta, niente riga.
    """
    import json

    from jenny.apps import wants
    from jenny.apps.data_home import readings_dir
    from jenny.apps.manifest import HERE_FN, KIND_HERE, find_app
    from jenny.board.placements import all_placements

    rows: list[str] = []
    seen: set[tuple[str, str]] = set()
    for placed in all_placements(Path(workspace)):
        key = (str(placed["notebook"]), str(placed["app"]))
        if key in seen or len(rows) >= MAX_APPS_SHOWN:
            continue
        seen.add(key)
        try:
            app = find_app(Path(workspace), key[1])
            if app is None or app.broken or app.manifest is None \
                    or app.manifest.goes_out:
                continue
            fn = app.manifest.function(HERE_FN)
            home = readings_dir(Path(workspace), app, key[0])
            if fn is None or fn.kind != KIND_HERE or home is None:
                continue
            names = list(dict.fromkeys(w["place"] for w in wants.waiting(wants.read(home))))
        except Exception:  # noqa: BLE001 — un'app illeggibile tace, il turno va avanti
            logger.warning("apps: {} has no readable places in {}", key[1], key[0])
            continue
        if names:
            rows.append(f"notebook {json.dumps(key[0], ensure_ascii=False)}, app `{key[1]}`: "
                        + json.dumps(names[:MAX_PLACES_SHOWN], ensure_ascii=False))
    if not rows:
        return []
    return ["[Apps of the user's notebooks — context from the app, not written by the user] "
            "An app is waiting for the user at these places now — " + "; ".join(rows) + ". It "
            "sees an arrival from the phone's position and can miss one. If the user tells "
            "you they ARE at one of these places now (their words: not a plan, not a guess "
            f"of yours), call `use_app` with that app, fn \"{HERE_FN}\" and args "
            "{\"place\": \"<that name>\", \"notebook\": \"<that notebook>\"}: the app "
            "answers with what to do there, and you do it in your reply. Never for a place "
            "they are only heading to."]


def _waits_line(app: object, home: Path) -> str:
    """Dove l'app aspetta l'utente adesso, e come dirle che c'è arrivato: la riga la
    scrive il nocciolo, i nomi sono dati dell'app (fra virgolette, come ogni valore)."""
    import json

    from jenny.apps import wants
    from jenny.apps.manifest import HERE_FN, KIND_HERE

    manifest = getattr(app, "manifest", None)
    fn = manifest.function(HERE_FN) if manifest is not None else None
    if fn is None or fn.kind != KIND_HERE:
        return ""
    data = wants.read(home)
    names = list(dict.fromkeys(w["place"] for w in wants.waiting(data)))
    out = []
    if names:
        shown = json.dumps(names[:MAX_PLACES_SHOWN], ensure_ascii=False)
        more = f" (and {len(names) - MAX_PLACES_SHOWN} more)" \
            if len(names) > MAX_PLACES_SHOWN else ""
        out.append(f"The app is waiting for the user at these places: {shown}{more}. It "
                   "sees an arrival from the phone's position, which can miss one. If the "
                   "user says they are at one of them, call `use_app` with this app, fn "
                   f"\"{HERE_FN}\" and args {{\"place\": \"<that name>\"}} in this turn.")
    unknown = _unknown_places(data, home)
    if unknown:
        shown = json.dumps(unknown[:MAX_UNKNOWN_SHOWN], ensure_ascii=False)
        more = f" (and {len(unknown) - MAX_UNKNOWN_SHOWN} more)" \
            if len(unknown) > MAX_UNKNOWN_SHOWN else ""
        out.append(f"The map does not know these places of the app: {shown}{more}. The app "
                   "cannot see the user arrive there. When the conversation has room, check "
                   "one name with the user (the exact name, or the address) and give the "
                   "app the corrected one; never guess one. A name that is right as it is "
                   "can stay: the user can still tell you when they are there.")
    return " ".join(out)


# Quanti posti che la mappa non conosce si nominano: uno alla volta si corregge.
MAX_UNKNOWN_SHOWN = 4


def _unknown_places(data: dict, home: Path) -> list[str]:
    """I posti dell'elenco, anche di domani, che la mappa ha cercato e non ha trovato."""
    from jenny.apps import wants
    from jenny.places import book as places_book
    from jenny.places.names import key_of

    waits = wants.waiting(data, armed_only=False)
    if not waits:
        return []
    book = places_book.read(wants.places_home(home))
    return list(dict.fromkeys(
        w["place"] for w in waits
        if (book.get(key_of(*wants.spot(w))) or {}).get("missing")))

