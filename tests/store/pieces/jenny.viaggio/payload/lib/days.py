"""I giorni dell'itinerario sulle date vere.

L'utente dice «cinque notti»; i biglietti dicono da quando a quando. Appena andata e
ritorno hanno le loro date, il codice porta la lista dei giorni a quelle: aggiunge i
giorni che mancano e la voce dell'ultimo giorno (``closing``: il giorno in cui si parte,
senza «dove si dorme»), oppure chiede a Jenny di accorpare quelli di troppo. Quando le
prenotazioni sono complete le chiede di rivedere i giorni che hanno un arrivo o una
partenza. Sono tre **passi interni** — ``merge``, ``fill``, ``refit`` — che Jenny fa
senza l'utente, e che il codice controlla dopo la scrittura (:func:`check`): mai un
posto perso, mai toccato quel che non c'entra. Dopo :data:`MAX_TRIES` scritture
sbagliate il passo si lascia.

Il passo in corso sta in ``book.run["step"]`` con quel che serve per controllarlo.
"""

import unicodedata
from datetime import date

from .book import dumps
from .shape import OBJECTS, OPEN, SKIPPED

MERGE, FILL, REFIT = "merge", "fill", "refit"
MAX_TRIES = 4
SAME_NAME = 0.75  # quanto due nomi devono somigliarsi per essere lo stesso posto ritoccato
_LISTS = ("see",)


def _matching(a, b):
    """Quanti caratteri hanno in comune, in ordine, due testi: il blocco uguale più
    lungo, poi lo stesso a sinistra e a destra di quello."""
    best, at_a, at_b = 0, 0, 0
    runs = {}
    for i, ch in enumerate(a):
        fresh = {}
        for j, other in enumerate(b):
            if ch == other:
                k = fresh[j] = runs.get(j - 1, 0) + 1
                if k > best:
                    best, at_a, at_b = k, i - k + 1, j - k + 1
        runs = fresh
    if not best:
        return 0
    return (best + _matching(a[:at_a], b[:at_b])
            + _matching(a[at_a + best:], b[at_b + best:]))


def likeness(a, b):
    """Quanto due nomi si somigliano, da 0 a 1."""
    return 2.0 * _matching(a, b) / (len(a) + len(b)) if a or b else 1.0


def plain(text):
    base = unicodedata.normalize("NFKD", text)
    return " ".join("".join(c for c in base if not unicodedata.combining(c)).lower().split())


def _places(book):
    """Per ogni giorno, le sue cose da vedere."""
    return [sorted(str(x).strip().lower() for x in v["fields"].get("see") or [])
            for v in book.items("days")]


def gone(before, after):
    """I posti di *before* che in *after* non ci sono più, nemmeno ritoccati nel nome:
    «Oceanario» diventato «Oceanário de Lisboa» è lo stesso posto scritto meglio."""
    fresh = [plain(x) for x in after - before]
    out = []
    for name in sorted(before - after):
        old = plain(name)
        if not any(old in new or new in old
                   or likeness(old, new) >= SAME_NAME for new in fresh):
            out.append(name)
    return out


def _fixed(book, drop):
    return [{k: x for k, x in v["fields"].items() if k not in drop} for v in book.items("days")]


def _ends(book):
    return book.fields("outbound").get("arrival"), book.fields("return").get("departure")


def start_align(book):
    """Appena arrivo e partenza ci sono, la lista va fino al giorno prima della partenza
    e il codice aggiunge la voce dell'ultimo giorno. Lo rifà quando le date cambiano a
    lista già allineata (chi scrive toglie ``aligned``): la vecchia voce di chiusura
    torna un giorno come gli altri."""
    run, items = book.run, book.items("days")
    start, end = _ends(book)
    if run["aligned"] or not start or not end or not items:
        return
    run["aligned"] = True
    target = (date.fromisoformat(str(end)[:10]) - date.fromisoformat(str(start)[:10])).days
    if target < 0:  # la partenza è prima dell'arrivo: niente da allineare
        return
    closing = bool(items[-1].get("closing"))
    nights = len(items) - closing
    if closing and nights == target:
        return  # stessi giorni, altre date: le riscrive ``fill``
    if closing:
        items[-1].pop("closing")
    if len(items) > target:
        run["step"] = {"kind": MERGE, "target": target, "tries": 0, "redo": closing,
                       "places": sorted({x for day in _places(book) for x in day})}
        return
    add_closing(book, target, kept=nights if closing else None)


def add_closing(book, target, kept=None):
    """Aggiunge i giorni che mancano e la voce dell'ultimo giorno, e apre ``fill``.
    *kept*: quante voci in testa non vanno toccate; in un riallineamento una in meno,
    perché la vecchia voce di chiusura ora è un giorno intero e va completata."""
    items = book.items("days")
    redo = kept is not None
    kept = len(items) if kept is None else kept
    before = _fixed(book, {"date"})[:kept]
    items += [{"fields": {}, "state": OPEN} for _ in range(max(0, target - len(items)))]
    items.append({"fields": {}, "state": OPEN, "closing": True})
    book.fill()
    book.run["step"] = {"kind": FILL, "kept": kept, "n": len(items), "before": before,
                        "tries": 0, "redo": redo}


def start_refit(book):
    """A prenotazioni complete: i giorni che hanno un arrivo o una partenza vanno rivisti,
    e quel che non ci sta spostato."""
    from .shape import ASKS

    run = book.run
    if run["refitted"] or not run["aligned"]:
        return
    if not all(book.complete(key) for key in ASKS["bookings"]):
        return
    run["refitted"] = True
    timed = []  # i fatti con un orario: (giorno, testo)
    for key, obj in OBJECTS.items():
        stamps = [f for f in obj["fields"] if f["type"] == "datetime"]
        if not stamps:
            continue
        if obj["kind"] == "form":
            rows = [(obj["name"], book.fields(key))]
        else:
            rows = [("%s item %d" % (obj["name"], i + 1), v["fields"])
                    for i, v in enumerate(book.items(key)) if v["state"] != SKIPPED]
        for name, fields in rows:
            for f in stamps:
                if fields.get(f["key"]):
                    timed.append((str(fields[f["key"]])[:10], "«%s» %s = %s  (%s)" % (
                        name, f["label"], fields[f["key"]], dumps(book.labelled(key, fields)))))
    days = []
    for i, v in enumerate(book.items("days")):
        facts = [t for d, t in timed if d == v["fields"].get("date")]
        if facts and not v.get("closing"):
            days.append("item %d (%s): %s" % (i + 1, v["fields"].get("date"), "; ".join(facts)))
    if not days:
        return
    run["step"] = {"kind": REFIT, "n": len(book.items("days")), "fixed": _fixed(book, _LISTS),
                   "places": _places(book), "days": days, "tries": 0}


def check(book, step):
    """Gli errori di una scrittura fatta durante un passo interno, o ``[]``."""
    items = book.items("days")
    if step["kind"] == MERGE:
        if len(items) != step["target"]:
            return ["the list must have exactly %d items, it has %d" % (step["target"], len(items))]
        lost = gone(set(step["places"]), {x for day in _places(book) for x in day})
        return ["you deleted these places: %s. Move them to another day instead" % lost] \
            if lost else []
    if step["kind"] == FILL:
        n, kept = step["n"], step["kept"]
        if len(items) != n:
            return ["the list must keep %d items" % n]
        errs = []
        bare = _fixed(book, {"date"})
        if bare[:kept] != step["before"]:
            errs.append("you changed items 1-%d: write only the added item(s)" % kept)
        for i in range(kept, n - 1):
            missing = book.missing("days", items[i]["fields"])
            if missing:
                errs.append("item %d: still missing %s" % (i + 1, ", ".join(missing)))
        if not bare[n - 1]:  # la voce aggiunta va scritta, anche se dentro ci sta poco
            errs.append("item %d is still empty: write it with fn \"set_day\", at least the "
                        "town where the user is that day" % n)
        return errs
    if len(items) != step["n"]:
        return ["the list must keep %d items" % step["n"]]
    errs = []
    if _fixed(book, _LISTS) != step["fixed"]:
        errs.append("you changed something else: only `see` may change")
    lost = gone({x for day in step["places"] for x in day},
                {x for day in _places(book) for x in day})
    if lost:
        errs.append("you deleted these places: %s. Move them to another day instead" % lost)
    return errs


def finish(book):
    """Il passo in corso è riuscito: si chiude, e un ``merge`` apre il suo ``fill``."""
    step = book.run["step"]
    book.run["step"] = None
    if step and step["kind"] == MERGE:
        add_closing(book, step["target"])
    book.fill()


def fail(book):
    """Una scrittura sbagliata durante il passo: conta, e dopo :data:`MAX_TRIES` si lascia.
    ``True`` se il passo è stato lasciato."""
    step = book.run["step"]
    if not step:
        return False
    step["tries"] = int(step.get("tries") or 0) + 1
    if step["tries"] >= MAX_TRIES:
        book.run["step"] = None
        return True
    return False


def lines(book):
    """Le frasi del passo interno in corso (``says``), coi loro valori."""
    step = book.run["step"]
    content = book.view("days")
    start, end = _ends(book)
    head = {"id": "dates_changed" if step.get("redo") else "dates_known",
            "with": {"facts": book.dated_facts(skip="days")}}
    if step["kind"] == MERGE:
        return [head, {"id": "merge_days", "with": {
            "have": len(book.items("days")), "start": str(start)[:10], "end": str(end)[:10],
            "target": step["target"], "content": content}}]
    if step["kind"] == FILL:
        n, kept = step["n"], step["kept"]
        out = [head]
        if n - 1 > kept:
            out.append({"id": "fill_were_leaving" if step.get("redo") else "fill_gaps",
                        "with": {"first": kept + 1, "last": n - 1}})
        out.append({"id": "fill_last", "with": {"n": n, "end": str(end)[:10],
                                               "content": content}})
        return out
    return [{"id": "refit_days", "with": {"days": step["days"], "content": content}}]
