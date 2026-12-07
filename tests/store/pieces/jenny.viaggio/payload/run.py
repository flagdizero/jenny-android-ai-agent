"""Viaggio: le funzioni che Jenny, lo schermo e il nocciolo chiamano.

Qui c'è solo l'incastro: leggere i dati, far fare il lavoro a ``lib``, salvare, e tornare
quel che serve a chi ha chiamato. Ogni funzione torna lo stato (``state``), la guida dei
prossimi turni (``guide``), l'elenco di quel che l'app aspetta (``wants``), il percorso e le
schedine che vede l'utente (``path``, ``show``) e, a Jenny, quel che deve leggere adesso
(``answer``). La logica sta in ``lib``:

- ``shape``    com'è fatto un viaggio: schede, liste, tappe, momenti, uscite;
- ``book``     i dati e quel che il codice ne calcola (date, alberghi per tratto, conti);
- ``days``     i giorni sulle date vere (accorpare, riempire, rivedere);
- ``steps``    cosa chiedere adesso;
- ``moments``  quando parlare, e cosa aspettare;
- ``stages``   da una tappa all'altra;
- ``talk``     quali frasi dire a Jenny;
- ``path``     il percorso e le schedine che vede l'utente.
"""

from datetime import datetime

from lib import days as day_steps
from lib import moments, stages, steps, talk
from lib import path as trip_path
from lib.book import Book
from lib.shape import OBJECTS, STAGE, does

MAX_NUDGES = 2  # quante volte si richiede a Jenny un passo che ha lasciato indietro


# ── l'incastro ──────────────────────────────────────────────────────────────

def _open(ctx):
    book = Book.load(ctx)
    book.now = datetime.fromisoformat(ctx.local).replace(tzinfo=None)
    book.zone = ctx.zone
    book.place = ctx.place
    book.to_local = ctx.to_local
    if book.run["stage"] is None and book.run["status"] == "active":
        stages.start(book)
    return book


def _close(ctx, book, step=None, **extra):
    if step is None:
        step, _crossed = stages.progress(book)
    out = {"state": talk.state(book), "guide": talk.guide(book, step),
           "wants": moments.wanted(book), "path": trip_path.path(book),
           "show": trip_path.show(book)}
    book.save(ctx)
    out.update(extra)
    return out


def _from_jenny(ctx):
    return ctx.event is None


def _given(**fields):
    return {k: v for k, v in fields.items() if v is not None}


def _place_items(book):
    """Per ogni momento «quando arrivi lì» ripetuto della tappa di adesso, i suoi posti."""
    stage = STAGE.get(book.run["stage"])
    if stage is None:
        return {}
    day = moments.day_item(book)
    return {t["id"]: moments.each_items(book, t, day) for t in moments.tasks(book, stage, day)
            if t["when"] == "place" and t["each"]}


def _write(ctx, writes):
    """Una scrittura di Jenny: ``[(oggetto, scrittura)]``. Prima quel che fa il codice (le
    sue voci, i suoi passi), poi la scrittura, il suo controllo, e i passaggi che chiude.
    Con un errore non si salva niente — tranne, durante un passo interno, il conto dei
    tentativi."""
    book = _open(ctx)
    steps.advance(book)
    pending = book.run["step"]
    snap = book.snapshot()
    stamps, span, sums_before = book.stamps(), book.span(), book.sums_lines()
    each_before = _place_items(book)
    errors = []
    for key, write in writes:
        errors += book.write(key, write, book.run["stage"], internal=pending is not None)
    checked = pending is not None and (bool(writes) or pending["kind"] == day_steps.REFIT)
    if not errors:
        book.fill()
        if checked:
            errors = day_steps.check(book, pending)
    if errors:
        book.restore(snap)
        if pending is None:
            raise ctx.Refuse("nothing was saved. Fix it and call again:\n- "
                             + "\n- ".join(errors))
        dropped = day_steps.fail(book)
        return _close(ctx, book, answer=[{"id": "rejected", "with": {"errors": errors}},
                                         *(["gave_up"] if dropped else [])])
    if checked:
        day_steps.finish(book)
    elif pending is None and book.stamps() != stamps:
        # Un orario è cambiato a cose fatte (il volo spostato): i giorni rivisti sugli
        # orari veri vanno rivisti di nuovo.
        book.run["refitted"] = False
    if span is not None and book.span() is not None and book.span() != span:
        # Arrivo e partenza ora danno un altro numero di giorni: la lista si riallinea.
        book.run["aligned"] = False
    where = moments.here(book)
    for task, now in _place_items(book).items():
        old = each_before.get(task) or []
        for i, el in enumerate(now):
            if i < len(old) and old[i] != el:
                # Un posto sostituito: il suo «quando arrivi lì» riparte.
                book.run["fired"].pop(moments.task_key(where, task, i), None)
    step, crossed = stages.progress(book)
    after = book.stamps()
    moved = frozenset((k[0], k[2]) for k in set(stamps) | set(after)
                      if stamps.get(k) != after.get(k))
    moments.rejudge(book, moved)
    return _close(ctx, book, step,
                  answer=talk.answer(book, step, crossed, bool(writes), sums_before))


def _rows(ctx, raws, what):
    if not isinstance(raws, list) or not raws:
        raise ctx.Refuse("`%s` is empty: write the whole list." % what)
    out = []
    for raw in raws:
        if not isinstance(raw, dict):
            raise ctx.Refuse("each item of `%s` is an object" % what)
        fields = {k: v for k, v in raw.items() if k != "state"}
        out.append({"fields": fields, **({"state": raw["state"]} if raw.get("state") else {})})
    return out


def _item(item, state, **fields):
    out = {"item": item, "fields": _given(**fields)}
    if state:
        out["state"] = state
    return out


# ── quel che scrive Jenny ───────────────────────────────────────────────────

def save_travellers(ctx, where=None, people=None, who=None, nights=None, when=None,
                    likes=None, budget=None, note=None):
    fields = _given(where=where, people=people, who=who, nights=nights, when=when,
                    likes=likes, budget=budget)
    if not fields and not note:
        raise ctx.Refuse("Nothing to save: pass at least one field the user just gave.")
    for key in ("people", "nights"):
        value = fields.get(key)
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                                  or value <= 0 or value != int(value)):
            raise ctx.Refuse("`%s` must be a whole number above zero." % key)
    if isinstance(fields.get("budget"), (int, float)) and fields["budget"] < 0:
        raise ctx.Refuse("`budget` cannot be negative.")
    return _write(ctx, [("travellers", {"fields": fields, "note": note})])


def write_days(ctx, days):
    return _write(ctx, [("days", {"items": _rows(ctx, days, "days")})])


def set_day(ctx, item, town=None, sleep_in=None, see=None, note=None):
    return _write(ctx, [("days", _item(item, None, town=town, sleep_in=sleep_in, see=see,
                                       note=note))])


def set_days(ctx, days):
    if not isinstance(days, list) or not days:
        raise ctx.Refuse("`days` is empty: pass the items to change.")
    writes = []
    for raw in days:
        if not isinstance(raw, dict) or not isinstance(raw.get("item"), int):
            raise ctx.Refuse("each change of `days` is an object with `item`, the day's number")
        writes.append(("days", _item(raw["item"], None, town=raw.get("town"),
                                     sleep_in=raw.get("sleep_in"), see=raw.get("see"),
                                     note=raw.get("note"))))
    return _write(ctx, writes)


def days_fit(ctx):
    book = _open(ctx)
    steps.advance(book)
    pending = book.run["step"]
    if pending is None or pending["kind"] != day_steps.REFIT:
        raise ctx.Refuse("There is nothing to review in the days now.")
    return _write(ctx, [])


def to_decide(ctx, what, by=None):
    return _write(ctx, [("decide", {"add": _given(what=what, by=by)})])


def decided(ctx, item, decided=None, state="done"):
    return _write(ctx, [("decide", _item(item, state, decided=decided))])


def book_trip(ctx, leg, by=None, from_place=None, to_place=None, departure=None,
              arrival=None, number=None, price=None):
    if leg not in ("outbound", "return"):
        raise ctx.Refuse('`leg` is "outbound" or "return".')
    fields = _given(by=by, from_place=from_place, to_place=to_place, departure=departure,
                    arrival=arrival, number=number, price=price)
    if not fields:
        raise ctx.Refuse("Nothing to save: pass at least one field the user just gave.")
    return _write(ctx, [(leg, {"fields": fields})])


def book_hotel(ctx, item, address=None, price=None, state=None):
    return _write(ctx, [("hotels", _item(item, state, address=address, price=price))])


def write_transfers(ctx, transfers):
    return _write(ctx, [("transfers", {"items": _rows(ctx, transfers, "transfers")})])


def set_transfer(ctx, item, by=None, from_place=None, to_place=None, departure=None,
                 arrival=None, number=None, seats=None, price=None, state=None):
    return _write(ctx, [("transfers", _item(
        item, state, by=by, from_place=from_place, to_place=to_place, departure=departure,
        arrival=arrival, number=number, seats=seats, price=price))])


def write_todo(ctx, items):
    return _write(ctx, [("todo", {"items": _rows(ctx, items, "items")})])


def set_todo(ctx, item, what=None, note=None, state=None):
    return _write(ctx, [("todo", _item(item, state, what=what, note=note))])


def check_in(ctx, done=None, seats=None):
    fields = _given(done=done, seats=seats)
    if not fields:
        raise ctx.Refuse("Nothing to save: pass `done` or `seats`.")
    return _write(ctx, [("checkin", {"fields": fields})])


def plan_moments(ctx, entries):
    """Il piano dei momenti «lo scegli tu» della tappa di adesso. Se la tappa ha già un
    piano se ne può rifare una parte: i momenti nominati."""
    book = _open(ctx)
    step, _crossed = stages.progress(book)
    where = moments.here(book)
    old = book.run["plans"].get(where) or {}
    only = None
    if old and isinstance(entries, list):
        only = {str(e.get("task")) for e in entries if isinstance(e, dict)}
    if not moments.to_plan(book, only):
        raise ctx.Refuse("This step has no moment for you to choose now: the app runs "
                         "its own by itself.")
    out, errors = moments.check_plan(book, entries, only)
    if errors:
        raise ctx.Refuse("nothing was scheduled. Fix it and call again:\n- "
                         + "\n- ".join(errors))
    again = {e["task"] for e in out}
    kept = [e for e in old.get("entries") or [] if only and e.get("task") not in only]
    plan = {"at": stages.stamp(book.now), "entries": [*kept, *out]}
    left = sorted(set(old.get("stale") or []) - again) if only else []
    if left:  # del piano da rifare ne è stata rifatta una parte
        plan["stale"] = left
    book.run["plans"][where] = plan
    for key in [k for k in book.run["fired"] if k.split(":")[1:3] in ([where, t] for t in again)]:
        del book.run["fired"][key]
    gaps = moments.gaps(book, out)
    answer = [{"id": "scheduled", "with": {"n": len(out)}}]
    if gaps:
        answer.append({"id": "plan_gaps", "with": {"gaps": gaps}})
    return _close(ctx, book, step, answer=answer)


def where_are_we(ctx):
    book = _open(ctx)
    step, _crossed = stages.progress(book)
    out = _close(ctx, book, step)
    return {**out, "answer": out["guide"]}


def show(ctx, what):
    """Un oggetto intero, quando la guida non lo mostra per lunghezza."""
    book = _open(ctx)
    key = next((k for k, o in OBJECTS.items()
                if str(what).strip().lower() in (k, o["name"].lower())), None)
    if key is None:
        raise ctx.Refuse("There is no `%s`: the trip has %s." % (what, ", ".join(OBJECTS)))
    return {"answer": [{"id": "shown", "with": {"name": key, "content": book.view(key)}}]}


# ── i tasti dello schermo ───────────────────────────────────────────────────

def confirm_days(ctx):
    if _from_jenny(ctx):
        raise ctx.Refuse("The itinerary closes when the user presses the Confirm button on "
                         "the app's screen, not when you call this. Tell them to press it "
                         "when the days are right.")
    book = _open(ctx)
    steps.advance(book)
    items = book.items("days")
    if not items or any(book.missing("days", v["fields"], v.get("closing")) for v in items):
        raise ctx.Refuse("There are no complete days to confirm yet.")
    if book.d["days"]["confirmed"]:
        return _close(ctx, book)
    book.d["days"]["confirmed"] = True
    step, crossed = stages.progress(book)
    if crossed:
        stages.entered(book)
    return _close(ctx, book, step, say="days_confirmed")


def go_to(ctx, phase, copy=None):
    """L'utente sposta il viaggio a mano, dal foglio del percorso del quaderno. Lo chiama
    solo il quaderno; un no torna all'utente così com'è, nella sua lingua."""
    book = _open(ctx)
    target = STAGE.get(phase)
    if target is None:
        raise ctx.Refuse(trip_path.say("unknown", ctx.language))
    if not book.applies(target):
        raise ctx.Refuse(trip_path.say("off", ctx.language))
    number = None
    if target["repeat"]:
        total = len(book.items("days"))
        day = int(copy) if isinstance(copy, str) and copy.isdigit() else None
        if day is not None and 1 <= day <= total:
            number = day - 1
        else:
            number = stages.pick_day(book)
        if number is None:
            raise ctx.Refuse(trip_path.say("no_days", ctx.language))
    if (phase, number) == (book.run["stage"], book.run["copy"]) \
            and book.run["status"] == "active":
        raise ctx.Refuse(trip_path.say("here", ctx.language))
    book.run["status"] = "active"
    stages.move(book, phase, number, "user")
    info = stages.entered(book)
    step = steps.advance(book)
    if step["kind"] == steps.CLOSED:
        step = steps.step(steps.IDLE)  # spostato a mano: resta lì anche se è tutto fatto
    return _close(ctx, book, step, say={"id": "moved_by_hand", "with": {
        "to": info["to"], "starts": info["starts"]}})


# ── quel che chiama il nocciolo ─────────────────────────────────────────────

def start(ctx):
    book = _open(ctx)
    return _close(ctx, book, say="open_trip")


def update(ctx):
    return _close(ctx, _open(ctx))


def after_turn(ctx):
    """Dopo ogni turno della chat: la guida e le attese si rifanno sull'ora di adesso, e
    un passo che Jenny doveva fare da sola (un passo interno, il piano dei momenti) ed è
    rimasto indietro si richiede, senza far ripetere l'utente. Due volte al più: poi lo
    ridice la guida del prossimo turno."""
    book = _open(ctx)
    step, _crossed = stages.progress(book)
    out = _close(ctx, book, step)
    plan = moments.plan_due(book) is not None
    asked = int((ctx.state or {}).get("nudged") or 0)
    if not talk.is_active(book) or not (step["internal"] or plan):
        return out
    out["state"]["nudged"] = min(asked + 1, MAX_NUDGES)
    if asked < MAX_NUDGES:
        out["say"] = "left_behind" if step["internal"] else "plan_wanted"
    return out


def _passage(info, place=None):
    values = {"from": info["from"], "to": info["to"] or "the end of the trip",
              "arrival": info["arrival"], "open": info["open"], "starts": info["starts"]}
    if place is not None:
        return {"id": "arrived_over" if info["over"] else "arrived_passage",
                "with": {**values, "place": place}, "ring": True}
    return {"id": "passage_over" if info["over"] else "passage", "with": values,
            "ring": bool(info["arrival"] or info["starts"])}


def wake(ctx):
    """Un momento che l'app aspettava è venuto: un'uscita a tempo, un momento della
    tappa, il richiamo di una cosa da decidere."""
    book = _open(ctx)
    parts = str(ctx.event["id"]).split(":")
    where, now = moments.here(book), book.now.strftime("%A %d %B %Y, %H:%M")
    if not talk.is_active(book):
        return _close(ctx, book)
    if parts[0] == "p":
        key = ctx.event["id"]
        n = int(parts[1])
        point = next((i for i, due in book.dated_points()
                      if moments.point_key(i, due) == key), None)
        if point is None or key in book.run["fired"]:
            return _close(ctx, book)  # chiusa, tolta, o con un'altra data
        book.run["fired"][key] = stages.stamp(book.now)
        left = (dict(book.dated_points())[n] - book.now.date()).days
        return _close(ctx, book, say={"id": "point_due", "with": {
            "n": n + 1, "point": book.view("decide")[n], "left": left}})
    if parts[1] != where:
        return _close(ctx, book)  # il viaggio è già altrove
    if parts[0] == "x":
        key = ctx.event["id"]
        if key in book.run["consumed"]:
            return _close(ctx, book)
        info = stages.leave(book, int(parts[2]), "clock")
        return _close(ctx, book, info["step"], say=_passage(info))
    stage, day = STAGE[book.run["stage"]], moments.day_item(book)
    task = next((t for t in moments.tasks(book, stage, day) if t["id"] == parts[2]), None)
    if task is None:
        return _close(ctx, book)
    each = moments.each_items(book, task, day)
    n = int(parts[3]) if len(parts) > 3 else None
    el = each[n] if n is not None and n < len(each) else None
    key = ctx.event["id"]
    values = {"now": now, "stage": stage["name"], "does": does(task["id"], el)}
    if task["when"] == "watch":
        obj = task["until"][0]
        return _close(ctx, book, say={"id": "task_watch", "with": {
            **values, "every": task["every"], "until": book.resolve(task["until"], day),
            "data": book.view(obj)}})
    if task["again"]:
        # Un momento che torna: la tappa è ancora aperta, quindi il prossimo lo chiede
        # il codice, come ogni piano che manca.
        plan = book.run["plans"].setdefault(where, {"entries": []})
        plan["stale"] = sorted({*(plan.get("stale") or []), task["id"]})
        return _close(ctx, book, say={"id": "task_again", "with": {**values,
                                                                  "task": task["id"]}})
    if not task["daily"]:
        book.run["fired"][key] = stages.stamp(book.now)
    return _close(ctx, book, say={"id": "task_time", "with": values})


def arrive(ctx):
    """L'utente è arrivato in un posto dove la tappa lo aspetta (lo dice la posizione, o
    lui). Se il posto chiude la tappa, il passaggio, con quel che la tappa chiedeva
    arrivando lì; se no, i momenti «quando arrivi lì» di quel posto."""
    book = _open(ctx)
    event = ctx.event
    ids = {event["id"], *(a.get("id") for a in event.get("also") or [])}
    waiting = moments.awaited(book)
    hit = [w for w in waiting if w["key"] in ids]
    if not hit:
        return _close(ctx, book)
    spots = {moments.spot_key(w["spot"]) for w in hit}
    hit = [w for w in waiting if moments.spot_key(w["spot"]) in spots]
    place = hit[0]["place"]
    closing = next((w for w in hit if w["kind"] == "exit"), None)
    if closing is not None:
        # Lo stesso posto può chiudere la tappa e avere i suoi momenti: vale l'uscita.
        # I momenti di quel posto li segna il passaggio; qui quelli di un posto accanto.
        there = moments.spot_key(closing["spot"])
        beside = [w for w in hit if w["kind"] == "task" and moments.spot_key(w["spot"]) != there]
        others = [w["text"] for w in beside]
        for w in beside:
            book.run["fired"][w["key"]] = stages.stamp(book.now)
        info = stages.leave(book, closing["index"], "user" if event.get("said") else "place",
                            said=bool(event.get("said")))
        info["arrival"] = [*info["arrival"], *others]
        return _close(ctx, book, info["step"], say=_passage(info, place))
    for w in hit:
        book.run["fired"][w["key"]] = stages.stamp(book.now)
    return _close(ctx, book, say={"id": "arrived_tasks", "ring": True, "with": {
        "place": place, "now": book.now.strftime("%A %d %B %Y, %H:%M"),
        "tasks": [w["text"] for w in hit]}})

