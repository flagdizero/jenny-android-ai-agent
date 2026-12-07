"""Quel che l'app dice a Jenny: la guida di ogni turno, e la risposta a una scrittura.

Qui si sceglie soltanto: ogni riga è l'id di una frase di ``says`` (``app.json``) coi
suoi valori. Il testo sta nel manifest.
"""

from . import moments, stages, steps
from .book import ACTIVE, OVER
from .shape import ASKS, OBJECTS, STAGE, STAGES

EARLIER_CHARS = 6000  # quanto dei dati delle tappe prima entra nelle righe di ogni turno
UNKNOWN_SHOWN = 5
OPEN_SHOWN = 6


def _len(value):
    from .book import dumps

    return len(dumps(value))


def head(book):
    stage = STAGE[book.run["stage"]]
    live = [s for s in STAGES if book.applies(s) or s is stage]
    values = {"n": live.index(stage) + 1, "of": len(live), "name": stage["name"]}
    number = book.run["copy"]
    if stage["repeat"] and number is not None:
        items = book.view("days")
        return {"id": "head_day", "with": {
            **values, "day": number + 1, "days": len(items),
            "content": items[number] if number < len(items) else {}}}
    return {"id": "head", "with": values}


def _earlier(book, stage):
    """I dati delle tappe prima, fin dove ci stanno, e i nomi di quelli lasciati fuori."""
    shown, hidden, left = {}, [], EARLIER_CHARS
    for prev in STAGES[:STAGES.index(stage)]:
        for key in prev["objects"]:
            if not book.touched(key):
                continue
            view = book.view(key)
            if _len(view) > left:
                hidden.append(key)
                continue
            left -= _len(view)
            shown[key] = view
    return shown, hidden


def _unknown(book):
    """I posti del viaggio che la mappa ha cercato e non ha trovato."""
    out = []
    for spot in moments.all_places(book).values():
        hit = book.place(*spot)
        if isinstance(hit, dict) and hit.get("found") is False:
            out.append(spot[0])
    return out


def _waits(book):
    """Per una tappa che aspetta l'utente in un posto: cosa aspetta, e cosa fare se
    l'utente dice di esserci già."""
    exits, tasks = [], []
    for w in moments.awaited(book):
        if w["kind"] == "task":
            tasks.append(w["place"])
            continue
        hit = book.place(*w["spot"]) or {}
        row = {"place": w["place"]}
        if hit.get("found"):
            row["on_the_map"] = hit.get("address") or hit.get("name") or ""
        else:
            row["on_the_map"] = None
        exits.append(row)
    tasks = list(dict.fromkeys(tasks))
    out = []
    if exits:
        out.append({"id": "waits_exit", "with": {"places": exits}})
    if tasks:
        out.append({"id": "waits_tasks", "with": {"places": tasks[:OPEN_SHOWN],
                                                  "more": max(0, len(tasks) - OPEN_SHOWN)}})
    if out:
        out.append("say_arrived")
    return out


def kept(book):
    """Quel che l'app tiene per tutto il viaggio e Jenny deve avere davanti a ogni turno:
    i conti, e le cose che l'utente ha rimandato."""
    out = []
    sums = book.sums_lines()
    if sums:
        out.append({"id": "sums", "with": {"sums": sums}})
    out.append({"id": "to_decide", "with": {"open": book.open_points()}})
    return out


def guide(book, step):
    """Le righe di ogni turno del quaderno, per il passo di adesso."""
    if book.run["status"] == OVER or book.run["stage"] is None:
        return ["trip_over"] if book.run["status"] == OVER else []
    stage = STAGE[book.run["stage"]]
    lines = [head(book), "i_" + stage["key"]]
    shown, hidden = _earlier(book, stage)
    if shown:
        lines.append({"id": "earlier", "with": {"data": shown}})
    open_still = [key for prev in STAGES[:STAGES.index(stage)] for key in ASKS[prev["key"]]
                  if OBJECTS[key]["later"]]
    if open_still:
        lines.append({"id": "later_open", "with": {"names": open_still}})
    if hidden:
        lines.append({"id": "earlier_hidden", "with": {"names": hidden}})
    lines += step["lines"] or (["nothing_to_ask"] if step["kind"] == steps.IDLE else [])
    if step["internal"]:
        lines.append("internal_now")
    lines += kept(book)
    unknown = _unknown(book)
    if unknown:
        lines.append({"id": "unknown_places", "with": {
            "names": unknown[:UNKNOWN_SHOWN], "more": max(0, len(unknown) - UNKNOWN_SHOWN)}})
    starts = stages.start_tasks(book)
    if starts:
        lines.append({"id": "do_now", "with": {"tasks": [text for _key, text in starts]}})
    lines += moments.request(book)
    lines += _waits(book)
    return [*lines, "how_to_save", "from_memory"]


def entering(book, info):
    """Le righe per chi ha appena fatto entrare il viaggio in una tappa (una scrittura,
    un arrivo detto a voce): la tappa, la sua istruzione, quel che c'è da fare subito."""
    if info["over"]:
        return ["trip_over"]
    lines = [{"id": "closed_step", "with": {"name": info["to"]}},
             "i_" + book.run["stage"]]
    if info["starts"]:
        lines.append({"id": "do_now", "with": {"tasks": info["starts"]}})
    return lines


def answer(book, step, crossed, wrote, sums_before):
    """Quel che Jenny legge subito dopo una scrittura: salvato, il passaggio se c'è
    stato, il passo dopo, e i conti se sono cambiati."""
    lines = ["saved" if wrote else "nothing_to_save"]
    if book.run["status"] == OVER:
        return [*lines, "trip_over"]
    if crossed:
        lines += entering(book, stages.entered(book))
    if step["kind"] == steps.IDLE:
        lines += step["lines"] or ["nothing_else"]
        lines.append("reply_now")
    else:
        lines += step["lines"]
        lines.append("internal_same_turn" if step["internal"] else "reply_now")
    sums = book.sums_lines()
    if sums and sums != sums_before:
        lines.append({"id": "sums_changed", "with": {"sums": sums}})
    if not step["internal"]:
        due = moments.plan_due(book)
        if due is not None and (due[1] or crossed):
            lines += moments.request(book)
    return lines


def state(book):
    """Lo stato per la striscia: la tappa, e quanto manca nel passo di adesso."""
    if book.run["status"] == OVER or book.run["stage"] is None:
        return {"step": "Done", "n": len(STAGES), "of": len(STAGES), "nudged": 0}
    values = head(book)["with"]
    name = values["name"]
    if "day" in values:
        name += " %d/%d" % (values["day"], values["days"])
    return {"step": name, "n": values["n"], "of": values["of"], "nudged": 0}


def is_active(book):
    return book.run["status"] == ACTIVE and book.run["stage"] is not None
