"""Cosa c'è da fare adesso in una tappa: lo decide il codice, non Jenny.

:func:`advance` guarda i dati e torna un passo: il campo da chiedere, la lista da
creare, la voce su cui lavorare, un passo interno (che Jenny fa senza l'utente), oppure
«la tappa è chiusa» con l'uscita che vale. Un passo è ``{"kind", "lines", "object",
"internal", "exit"}``: ``lines`` sono frasi di ``says`` (``app.json``) coi loro valori.
"""

from . import days
from .book import ACTIVE
from .shape import ASKS, FORM, LATER, LIST, OBJECTS, OPEN, STAGE, STAGES

CLOSED, IDLE, FIELD, CREATE, ITEM, CONFIRM, VALUE = (
    "closed", "idle", "field", "create", "item", "confirm", "value")

# Con che funzione Jenny scrive ogni oggetto: (tutta la lista o la scheda, una voce).
FN = {"travellers": ("save_travellers", None), "days": ("write_days", "set_day"),
      "outbound": ("book_trip", None), "return": ("book_trip", None),
      "hotels": (None, "book_hotel"), "transfers": ("write_transfers", "set_transfer"),
      "todo": ("write_todo", "set_todo"), "checkin": ("check_in", None)}


def step(kind, lines=(), obj=None, internal=False, exit=None):  # noqa: A002
    return {"kind": kind, "lines": list(lines), "object": obj, "internal": internal,
            "exit": exit}


def asked(book, stage):
    """Gli oggetti che la tappa chiede e che la chiudono."""
    return ASKS[stage["key"]]


def asks_from(book, stage):
    """Il giorno da cui la tappa comincia a chiedere, se è ancora da venire."""
    from datetime import date, timedelta

    rule = stage["asks_from"]
    if not rule or book.now is None:
        return None
    try:
        day = date.fromisoformat(str(book.resolve(rule["date"]) or "")[:10])
    except ValueError:
        return None
    day += timedelta(days=rule["days"])
    return day if book.now.date() < day else None


def _closing_exit(book, stage, objs):
    """L'uscita dal contenuto che vale adesso: un oggetto completo, o un campo con un
    valore. «Tutto completo» vuole almeno un oggetto."""
    every = bool(objs) and all(book.complete(o) for o in objs)
    for ex in stage["exits"]:
        if ex["kind"] == "value":
            if book.applies(ex):
                return ex
        elif ex["kind"] == "complete":
            if every if ex["object"] == "*" else book.complete(ex["object"]):
                return ex
    return None


def _object(book, key):
    obj, s = OBJECTS[key], book.d[key]
    if obj["kind"] == FORM:
        missing = book.missing(key, s["fields"])
        intro = {"id": "ask_" + key, "with": {"content": book.view(key), "missing": missing}}
        return step(FIELD, [intro, {"id": "ask_next", "with": {"field": missing[0]}}], key)
    rule = "rule_" + key
    if key == "todo":
        rule = {"id": rule, "with": {"where": book.fields("travellers").get("where") or []}}
    lines = [rule]
    exp = book.expected(key)
    if exp and not obj["code"]:
        lines.append({"id": "count", "with": {"n": exp[0], "why": exp[1]}})
    if not s["items"]:
        if FN[key][0] is None:  # le voci le crea il codice, e non ha ancora i dati
            return step(IDLE, [], key)
        return step(CREATE, [*lines, {"id": "list_create", "with": {"fn": FN[key][0]}}],
                    key, internal=True)
    content = {"id": "content", "with": {"content": book.view(key)}}
    if obj["confirm"]:
        bad = [i + 1 for i, v in enumerate(s["items"])
               if book.missing(key, v["fields"], v.get("closing"))]
        more = [{"id": "days_bad", "with": {"bad": bad}}] if bad else []
        return step(CONFIRM, [*lines, content, *more, "days_confirm"], key,
                    internal=bool(bad))
    opened = [k for k, v in enumerate(s["items"]) if v["state"] == OPEN]
    later = [k for k, v in enumerate(s["items"]) if v["state"] == LATER]
    i = opened[0] if opened else later[0]
    work = {"id": "work_item_skip" if obj["skip"] else "work_item", "with": {
        "open": [k + 1 for k in opened], "later": [k + 1 for k in later], "n": i + 1,
        "missing": book.missing(key, s["items"][i]["fields"]), "fn": FN[key][1]}}
    return step(ITEM, [*lines, content, *([] if opened else ["back_to_later"]), work], key)


def _reopened(book, stage):
    """Un oggetto di una tappa prima, correggibile dopo, che non è più completo: una
    correzione gli ha aggiunto qualcosa da chiedere (una notte in più, e il suo albergo).
    Si chiede quando la tappa di adesso non ha altro da chiedere."""
    for prev in STAGES:
        if prev["key"] == stage["key"]:
            return None
        for key in ASKS[prev["key"]]:
            obj = OBJECTS[key]
            if not obj["later"] or key == "costs":
                continue
            if book.touched(key) and not book.complete(key) \
                    and not (obj["kind"] == LIST and obj["confirm"]):
                return key
    return None


def advance(book):
    """Il passo di adesso nella tappa. Può cambiare i dati: aggiunge le voci del codice
    e apre i passi interni; chi chiama li salva."""
    stage = STAGE.get(book.run["stage"])
    if book.run["status"] != ACTIVE or stage is None:
        return step(IDLE)
    book.fill()
    if not book.run["step"]:
        days.start_align(book)
    if not book.run["step"]:
        days.start_refit(book)
    if book.run["step"]:
        return step(book.run["step"]["kind"], days.lines(book), "days", internal=True)
    objs = asked(book, stage)
    ex = _closing_exit(book, stage, objs)
    if ex is not None:
        return step(CLOSED, exit=ex)
    waits = asks_from(book, stage)
    if waits is not None:
        # La tappa non chiede ancora niente: resta solo quel che una correzione ha riaperto.
        reopened = _reopened(book, stage)
        if reopened is not None:
            return _object(book, reopened)
        return step(IDLE, [{"id": "asks_later", "with": {"day": waits.isoformat()}}])
    focus = next((o for o in objs if not book.complete(o) and (
        not OBJECTS[o]["after"] or book.complete(OBJECTS[o]["after"]))), None)
    if focus is not None:
        return _object(book, focus)
    # Prima quel che una correzione ha riaperto (un dato che manca), poi la domanda che
    # la tappa tiene sempre aperta («fatto?»).
    reopened = _reopened(book, stage)
    if reopened is not None:
        return _object(book, reopened)
    value = next((e for e in stage["exits"] if e["kind"] == "value"), None)
    if value is not None:
        key, name = value["only_if"]["ref"]
        return step(VALUE, [{"id": "ask_again_" + key, "with": {
            "content": book.view(key), "now": book.fields(key).get(name)}}], key)
    return step(IDLE)
