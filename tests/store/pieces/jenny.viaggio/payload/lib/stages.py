"""Da una tappa all'altra: chi sposta il viaggio, e dove.

Una tappa si chiude dal contenuto (tutto quel che chiedeva c'è), a un'ora, all'arrivo
in un posto, alla fine del giorno, o a mano dallo schermo. :func:`progress` fa i
passaggi che il contenuto chiude; :func:`leave` quello di un'uscita che è scattata.
«Un giorno del viaggio» è una tappa sola che si ripete, una copia per giorno
(``run["copy"]``).
"""

from datetime import timedelta

from . import moments, steps
from .book import ACTIVE, OVER
from .shape import FORM, LATER, OBJECTS, OPEN, STAGE, STAGES

MAX_HOPS = 12    # quanti passaggi di fila può fare una sola scrittura
UNDO_HOURS = 24  # per quanto un passaggio si può annullare
OPEN_SHOWN = 6


def stamp(now):
    return now.strftime("%Y-%m-%dT%H:%M:%S")


def pick_day(book):
    """Il giorno del viaggio in cui si entra adesso: quello di oggi, o il prossimo."""
    items = book.items("days")
    if not items:
        return None
    today = book.now.date().isoformat()
    dates = [str(v["fields"].get("date") or "")[:10] for v in items]
    for i, day in enumerate(dates):
        if day and day >= today:
            return i
    return 0 if not any(dates) else len(items) - 1


def target(book, ex):
    """Dove porta un'uscita: ``(tappa, copia)``, o ``(None, None)`` per la fine."""
    run = book.run
    to = ex.get("to") or "next"
    if to == "end":
        return None, None
    if to != "next":
        return to, pick_day(book) if STAGE[to]["repeat"] else None
    cur = STAGE.get(run["stage"])
    if cur is not None and cur["repeat"] and run["copy"] is not None \
            and run["copy"] + 1 < len(book.items("days")):
        return cur["key"], run["copy"] + 1
    start = STAGES.index(cur) + 1 if cur is not None else 0
    for stage in STAGES[start:]:
        if not book.applies(stage):  # «solo se» non vale: la tappa si salta
            continue
        if stage["repeat"]:
            number = pick_day(book)
            if number is None:
                continue
            return stage["key"], number
        return stage["key"], None
    return None, None


def move(book, to, number, by, *, exit_kind=None, undoable=True, key=None):
    """Sposta la corsa. Toglie quel che restava di una permanenza di prima nella tappa in
    cui si entra: il piano dei momenti, e chi aveva già suonato."""
    run, now = book.run, book.now
    prev, prev_copy = run["stage"], run["copy"]
    if to is not None:
        where = moments.pk(to, number)
        run["plans"].pop(where, None)
        for k in [k for k in run["fired"] if k.split(":")[1:2] == [where]]:
            del run["fired"][k]
        if to == "checkin" and (run.get("seen") or {}).get(to):
            # Rientrando, la risposta di prima («fatto») non deve chiudere subito la tappa.
            book.fields("checkin").pop("done", None)
    last = {"at": stamp(now), "from": prev, "from_copy": prev_copy, "to": to, "copy": number,
            "by": by, "exit": exit_kind, "key": key}
    if to is None:
        run.update(status=OVER, stage=None, copy=None, entered=None, undo=None)
    else:
        run["undo"] = {"from": prev, "from_copy": prev_copy, "entered": run["entered"],
                       "until": stamp(now + timedelta(hours=UNDO_HOURS)), "key": key} \
            if undoable and prev is not None else None
        run.update(stage=to, copy=number, entered=stamp(now))
        run.setdefault("seen", {})[to] = True
    run["last"] = last


def progress(book):
    """Il passo di adesso, facendo i passaggi che il contenuto chiude. Ritorna il passo
    e le tappe attraversate (l'ultima è quella di adesso; ``None`` è la fine)."""
    crossed = []
    for _ in range(MAX_HOPS):
        if book.run["status"] != ACTIVE or book.run["stage"] is None:
            return steps.step(steps.IDLE), crossed
        step = steps.advance(book)
        if step["kind"] != steps.CLOSED:
            return step, crossed
        to, number = target(book, step["exit"])
        move(book, to, number, "content", exit_kind=step["exit"]["kind"])
        crossed.append(to)
    return steps.step(steps.IDLE), crossed


def start(book):
    """Il viaggio parte dalla prima tappa."""
    to, number = target(book, {"to": "next"})
    move(book, to, number, "user", undoable=False)
    return progress(book)


def left_open(book, stage):
    """Quel che una tappa lascia a metà quando l'orologio la chiude: una riga per ogni
    suo oggetto non completo. Un'uscita a data non aspetta nessuno, e senza questo le
    voci ancora aperte uscivano dal discorso senza che l'utente lo sapesse."""
    out = []
    for key in steps.asked(book, stage):
        if book.complete(key):
            continue
        obj = OBJECTS[key]
        if obj["kind"] == FORM:
            missing = book.missing(key, book.fields(key))
            if missing:
                out.append("«%s»: still without %s" % (obj["name"], ", ".join(missing)))
            continue
        first = obj["fields"][0]["key"]
        names = [str(v["fields"].get(first) or "item %d" % (i + 1))
                 for i, v in enumerate(book.items(key)) if v["state"] in (OPEN, LATER)]
        if names:
            more = " and %d more" % (len(names) - OPEN_SHOWN) if len(names) > OPEN_SHOWN else ""
            out.append("«%s»: %s%s" % (obj["name"], ", ".join(names[:OPEN_SHOWN]), more))
    return out


def start_tasks(book):
    """I momenti «all'ingresso» della tappa non ancora fatti: ``[(chiave, testo)]``."""
    from .shape import does

    stage = STAGE.get(book.run["stage"])
    if book.run["status"] != ACTIVE or stage is None:
        return []
    where, day = moments.here(book), moments.day_item(book)
    out = []
    for task in moments.tasks(book, stage, day):
        if task["when"] != "start":
            continue
        key = moments.task_key(where, task["id"])
        if key not in book.run["fired"]:
            out.append((key, does(task["id"])))
    return out


def leave(book, index, by, said=False):
    """Un'uscita della tappa di adesso è scattata (un'ora, un posto): il passaggio.

    Quel che la tappa chiedeva di fare arrivando in quel posto lo dice chi annuncia il
    passaggio, e risulta fatto. Ritorna ``{from, to, kind, arrival, open, starts, over}``.
    """
    stage = STAGE[book.run["stage"]]
    ex = stage["exits"][index]
    where, day = moments.here(book), moments.day_item(book)
    key = moments.exit_key(where, index)
    open_still = left_open(book, stage)
    arrival = []
    if ex["kind"] == "place":
        there = moments.spot_key(moments.exit_spot(book, ex, day))
        for w in moments.awaited(book):
            if w["kind"] == "task" and moments.spot_key(w["spot"]) == there:
                book.run["fired"][w["key"]] = stamp(book.now)
                arrival.append(w["text"])
    to, number = target(book, ex)
    move(book, to, number, by, exit_kind=ex["kind"], key=key)
    if said:
        book.run["last"]["said"] = True
    step, _crossed = progress(book)
    return {"from": stage["name"], "kind": ex["kind"], "arrival": arrival,
            "open": open_still, "step": step, **entered(book)}


def entered(book):
    """Quel che serve a chi annuncia l'ingresso nella tappa di adesso; i momenti
    «all'ingresso» risultano fatti: li dice lui."""
    starts = start_tasks(book)
    for key, _text in starts:
        book.run["fired"][key] = stamp(book.now)
    stage = STAGE.get(book.run["stage"])
    return {"to": stage["name"] if stage else None, "over": book.run["status"] == OVER,
            "starts": [text for _key, text in starts]}


def undo(book):
    """Annulla l'ultimo passaggio, entro le 24 ore. I dati scritti restano. Se l'aveva
    fatto un'ora o un posto, quell'uscita non riscatta da sola: da lì si passa a mano."""
    from .book import moment

    back = book.run.get("undo")
    if not back or moment(back["until"]) <= book.now:
        return False
    run = book.run
    if back.get("key"):
        run["consumed"] = sorted({*run["consumed"], back["key"]})
    run.update(status=ACTIVE, stage=back["from"], copy=back["from_copy"],
               entered=back["entered"] or run["entered"], undo=None)
    return True
