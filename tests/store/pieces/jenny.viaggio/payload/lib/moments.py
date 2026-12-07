"""Quando parlare: i momenti di una tappa, e quel che l'app aspetta (``wants``).

Jenny sceglie solo l'ora dei momenti «lo scegli tu» (``when == "model"``); gli altri — a
un'ora fissa, all'ingresso, all'arrivo in un posto, un controllo a cadenza — li calcola
il codice. Un piano è una lista di ``{"task", "item", "at": "YYYY-MM-DDTHH:MM"}``,
sull'orologio dell'utente, e il codice lo giudica con tre regole: il momento cade dentro
la tappa, un momento ripetuto segue l'ordine del suo elenco, e i limiti scritti sul
momento (almeno N minuti prima o dopo un dato, dopo un altro momento).

:func:`wanted` è l'elenco intero di quel che l'app aspetta adesso, rifatto a ogni giro:
i momenti accettati, i posti dove si arriva, le uscite a tempo e a luogo della tappa, e
le cose da decidere che hanno una data.
"""

import hashlib
import re
from datetime import date, datetime, time, timedelta

from . import shape
from .book import ACTIVE, dumps, moment
from .shape import DOES, SKIPPED, STAGE

STAMP = "%Y-%m-%dT%H:%M"
_AT_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")
WATCH_MAX_SPAN = timedelta(hours=24)  # un controllo a cadenza non gira per più di un giorno
PAST_GRACE = timedelta(hours=24)      # un momento più vecchio di così non nasce più
POINT_HOUR, POINT_LEAD = 10, timedelta(hours=3)
MAX_WANTS = 60


def pk(stage, copy=None):
    """La chiave di una tappa, o del giorno di «un giorno del viaggio»."""
    return stage if copy is None else "%s-%d" % (stage, copy)


def here(book):
    return pk(book.run["stage"], book.run["copy"])


def task_key(where, task, n=None):
    return "t:%s:%s" % (where, task) + ("" if n is None else ":%d" % n)


def exit_key(where, index):
    return "x:%s:%d" % (where, index)


def point_key(n, day):
    return "p:%d:%s" % (n, day.isoformat())


def day_item(book):
    """Il giorno per cui gira la copia di adesso di «un giorno del viaggio», o ``None``."""
    stage, number = STAGE.get(book.run["stage"]), book.run["copy"]
    if stage is None or not stage["repeat"] or number is None:
        return None
    items = book.items("days")
    return items[number] if 0 <= number < len(items) else None


def stage_day(book, stage, day):
    """Il giorno (la data) di questa copia di una tappa ripetuta, o ``None``."""
    if not stage["repeat"]:
        return None
    value = (day or {}).get("fields", {}).get("date")
    return str(value)[:10] if value else None


def tasks(book, stage, day=None):
    return [t for t in stage["tasks"] if book.applies(t, day)]


def each_items(book, task, day):
    """Gli elementi per cui gira un momento: uno solo (``None``) se non è ripetuto."""
    if not task["each"]:
        return [None]
    value = book.resolve(task["each"], day)
    return list(value) if isinstance(value, list) else []


def on_user_clock(book, at, zone):
    """Un'ora scritta nel fuso *zone*, portata sull'orologio dell'utente (senza fuso)."""
    if not zone:
        return at
    return datetime.fromisoformat(book.to_local(at.strftime(STAMP), zone))


def field_moment(book, ref, day):
    """L'istante scritto nel campo *ref*, sull'orologio dell'utente. Se il campo è l'ora
    di un posto e la mappa ne sa il fuso, si legge lì: le 14:30 di Lisbona, col telefono
    sul fuso di Roma, sono le 15:30. ``None`` senza il dato."""
    value = book.resolve(ref, day)
    if not value:
        return None
    return on_user_clock(book, moment(value), book.zone_of(ref, day))


def exit_moment(book, ex, day):
    """Quando scatta un'uscita a tempo: ``(sull'orologio dell'utente, com'è scritta, fuso)``.
    Il fuso c'è solo se l'ora è quella di un posto: allora non segue il telefono."""
    try:
        if ex.get("exact"):
            value = book.resolve(ex["date"], day)
            if not value:
                return None
            shift = timedelta(minutes=ex.get("minutes") or 0)
            zone = book.zone_of(ex["date"], day)
            raw = moment(value) + shift
            return on_user_clock(book, moment(value), zone) + shift, raw, zone
        value = book.resolve(ex["date"], day)
        if not value:
            return None
        at = datetime.combine(date.fromisoformat(str(value)[:10])
                              + timedelta(days=ex.get("days") or 0), time.min)
    except ValueError:
        return None
    return at, at, None


def stage_end(book, stage, day):
    """Quando la tappa finisce per forza: la prima tra le sue uscite a tempo e a fine
    giornata, come :func:`exit_moment`. ``None`` se non ne ha."""
    today = stage_day(book, stage, day)
    ends = []
    for ex in stage["exits"]:
        if ex["kind"] == "end":
            d0 = date.fromisoformat(today) if today else book.now.date()
            at = datetime.combine(d0 + timedelta(days=1), time.min)
            ends.append((at, at, None))
        elif ex["kind"] == "time":
            at = exit_moment(book, ex, day)
            if at is not None:
                ends.append(at)
    return min(ends, key=lambda e: e[0]) if ends else None


def bounds(book, task, day, today):
    """I limiti «prima o dopo un dato» di un momento, già calcolati: ``[(verso, limite,
    perché)]``. Un dato di una scheda vale sempre; un dato degli spostamenti vale per
    quelli che cadono in *today*. Di più limiti dello stesso verso resta il più stretto."""
    out = []
    for rule in task["limits"]:
        if rule["kind"] not in ("before", "after"):
            continue
        key, name = rule["ref"][0], rule["ref"][1]
        obj = shape.OBJECTS[key]
        vals = []
        if obj["kind"] == shape.FORM:
            if book.applies(rule, day):
                vals = [("%s › %s" % (obj["name"], shape.label(key, name)),
                         book.fields(key).get(name))]
        else:
            cond = rule["only_if"]
            for i, v in enumerate(book.items(key)):
                val = v["fields"].get(name)
                if v["state"] == SKIPPED or not val or str(val)[:10] != today:
                    continue
                if cond and not book.matches(cond, v["fields"].get(cond["ref"][1])):
                    continue  # la condizione guarda la stessa voce
                vals.append(("%s item %d › %s" % (obj["name"], i + 1, shape.label(key, name)),
                             val))
        for what, val in vals:
            if not val:
                continue
            mins, before = rule["minutes"], rule["kind"] == "before"
            why = (("at least %d minutes %s " % (mins, "before" if before else "after")
                    if mins else ("not after " if before else "not before "))
                   + "«%s» = %s" % (what, val))
            t = moment(val)
            out.append((rule["kind"], t - timedelta(minutes=mins) if before
                        else t + timedelta(minutes=mins), why))
    early = min((x for x in out if x[0] == "before"), key=lambda x: x[1], default=None)
    late = max((x for x in out if x[0] == "after"), key=lambda x: x[1], default=None)
    return [x for x in (late, early) if x]


def _hint(book, task, day, today):
    parts = ["%s %s (%s)" % ("not later than" if kind == "before" else "not earlier than",
                             bound.strftime(STAMP), why)
             for kind, bound, why in bounds(book, task, day, today)]
    parts += ["later than task %s" % r["task"] for r in task["limits"] if r["kind"] == "task"]
    if task["each"]:
        parts.append("the times follow the order of the list")
    return parts


def to_plan(book, only=None):
    """I momenti che Jenny deve scegliere adesso: ``[(momento, elementi)]``."""
    stage = STAGE.get(book.run["stage"])
    if book.run["status"] != ACTIVE or stage is None:
        return []
    day = day_item(book)
    return [(t, each_items(book, t, day)) for t in tasks(book, stage, day)
            if t["when"] == "model" and (not only or t["id"] in only)]


def plan_due(book):
    """La richiesta del piano, se serve: ``(solo questi momenti o None, da rifare)`` o
    ``None``. Serve se la tappa ha momenti da scegliere e non ha un piano, o se alcuni
    sono da rifare (``stale``)."""
    plan = book.run["plans"].get(here(book))
    if plan:
        stale = set(plan.get("stale") or [])
        return (stale, True) if stale and to_plan(book, stale) else None
    return (None, False) if to_plan(book) else None


def request(book):
    """Le frasi che chiedono a Jenny il piano dei momenti, o ``[]``."""
    due = plan_due(book)
    if due is None:
        return []
    only, redo = due
    stage, day = STAGE[book.run["stage"]], day_item(book)
    today = stage_day(book, stage, day) or book.now.date().isoformat()
    rows = []
    for task, items in to_plan(book, only):
        row = {"task": task["id"], "does": DOES[task["id"]][1]}
        if task["each"]:
            row["once_for_each"] = items
        if task["basis"]:
            row["based_on"] = {book.ref_label(task["basis"]):
                               book.resolve(task["basis"], day, "that item")}
        row["criterion"] = task["how"]
        limits = _hint(book, task, day, today)
        if limits:
            row["limits_the_app_checks"] = limits
        rows.append(row)
    out = ["plan_again" if redo else "plan_start"]
    if day is not None:
        out.append({"id": "plan_day", "with": {
            "n": book.run["copy"] + 1, "day": book.view("days")[book.run["copy"]],
            "facts": book.dated_facts(today, skip="days") if today else []}})
    end = stage_end(book, stage, day)
    out.append({"id": "plan_tasks", "with": {
        "tasks": rows, "end": end[0].strftime(STAMP) if end else "the step ends",
        "now": book.now.strftime(STAMP)}})
    return out


def check_plan(book, entries, only=None):
    """Un piano scritto da Jenny → ``(voci sistemate, errori)``. Con errori non si salva."""
    if not isinstance(entries, list) or not entries:
        return [], ["`entries` must be a non-empty list"]
    stage, day, now = STAGE[book.run["stage"]], day_item(book), book.now
    expect = {}
    for task, items in to_plan(book, only):
        for item in items:
            expect[(task["id"], item)] = task
    errs, out, seen = [], [], set()
    for entry in entries:
        if not isinstance(entry, dict):
            errs.append("each entry must be an object")
            continue
        tid, raw = entry.get("task"), entry.get("item")
        key = next((k for k in expect if k[0] == tid and (
            k[1] == raw or (isinstance(raw, str) and isinstance(k[1], str)
                            and k[1].strip().lower() == raw.strip().lower()))), None)
        if key is None:
            errs.append("entry task=%s item=%r matches no task to plan (ids and items must "
                        "be copied exactly)" % (tid, raw))
            continue
        if key in seen:
            errs.append("task %s%s appears twice" % (key[0], " [%s]" % key[1] if key[1] else ""))
            continue
        seen.add(key)
        at = entry.get("at")
        if at == "now":  # «lo scegli tu», e ha scelto adesso
            at = (now + timedelta(minutes=1)).strftime(STAMP)
        if not isinstance(at, str) or not _AT_RE.fullmatch(at):
            errs.append('task %s: `at` must be "YYYY-MM-DDTHH:MM"' % tid)
            continue
        try:
            when = datetime.fromisoformat(at)
        except ValueError:
            errs.append("task %s: `at` is not a real date and time" % tid)
            continue
        if when < now.replace(second=0, microsecond=0):
            errs.append("task %s: %s is in the past (now is %s)" % (tid, at, now.strftime(STAMP)))
        out.append({"task": key[0], "item": key[1], "at": at})
    for key in expect:
        if key not in seen:
            errs.append("missing entry for task %s" % key[0]
                        + (" item=%r" % key[1] if key[1] else ""))
    if errs:
        return [], errs
    errs = judge(book, stage, out, day)
    return ([], errs) if errs else (out, [])


def judge(book, stage, entries, day):
    """I controlli di sostanza su un piano ben formato."""
    errs = []
    by_id = {t["id"]: t for t in tasks(book, stage, day)}
    today = stage_day(book, stage, day) or book.now.date().isoformat()
    end = stage_end(book, stage, day)

    def at(entry):
        return datetime.fromisoformat(entry["at"])

    def tag(entry):
        return "task %s" % entry["task"] + (" [%s]" % entry["item"] if entry.get("item") else "")

    def moments_of(task_id):
        other = by_id.get(task_id)
        if other is None:
            return []
        if other["when"] == "time" and other["time"]:
            hh, mm = other["time"].split(":")
            return [datetime.combine(date.fromisoformat(today), time(int(hh), int(mm)))]
        return [at(x) for x in entries if x["task"] == task_id]

    for entry in entries:
        task, when = by_id[entry["task"]], at(entry)
        if end is not None and when >= end[0]:
            errs.append("%s: %s is too late, this step ends at %s: choose a time before that"
                        % (tag(entry), entry["at"], end[0].strftime(STAMP)))
        for kind, bound, why in bounds(book, task, day, today):
            if kind == "before" and when > bound:
                errs.append("%s: %s is too late: it must be %s, so not later than %s" % (
                    tag(entry), entry["at"], why, bound.strftime(STAMP)))
            elif kind == "after" and when < bound:
                errs.append("%s: %s is too early: it must be %s, so not earlier than %s" % (
                    tag(entry), entry["at"], why, bound.strftime(STAMP)))
        for rule in task["limits"]:
            if rule["kind"] == "task":
                others = moments_of(rule["task"])
                if others and when <= max(others):
                    errs.append("%s: %s must be later than task %s, which is at %s" % (
                        tag(entry), entry["at"], rule["task"], max(others).strftime(STAMP)))
    for task in by_id.values():
        if not task["each"] or task["when"] != "model":
            continue
        order = each_items(book, task, day)
        mine = sorted((e for e in entries if e["task"] == task["id"] and e["item"] in order),
                      key=lambda e: order.index(e["item"]))
        times = [at(e) for e in mine]
        if any(b < a for a, b in zip(times, times[1:], strict=False)):
            errs.append("task %s: the times must follow the order of the list %s" % (
                task["id"], dumps(order)))
    return errs


def gaps(book, entries):
    """Per ogni momento scelto «in base a» una data-e-ora, quanto ne dista: il conto lo fa
    il codice, e Jenny lo rilegge («apre 36 ore prima» con un promemoria 48 ore prima)."""
    stage, day = STAGE[book.run["stage"]], day_item(book)
    by_id = {t["id"]: t for t in tasks(book, stage, day)}
    out = []
    for entry in entries:
        task = by_id.get(entry["task"])
        if task is None or not task["basis"] or task["basis"] in ("$", "@"):
            continue
        basis = book.resolve(task["basis"], day)
        if not isinstance(basis, str) or "T" not in basis:
            continue
        gap = moment(basis) - moment(entry["at"])
        minutes = int(abs(gap.total_seconds()) // 60)
        days, rest = divmod(minutes, 1440)
        span = " ".join(x for x in ("%d d" % days if days else "",
                                    "%d h" % (rest // 60) if rest // 60 else "",
                                    "%d min" % (rest % 60) if rest % 60 else "") if x)
        where = "at the same time as" if not minutes else \
            "%s %s" % (span, "before" if gap.total_seconds() > 0 else "after")
        out.append("%s at %s: %s «%s» (%s)" % (task["id"], entry["at"], where,
                                               book.ref_label(task["basis"]), basis))
    return out


def rejudge(book, moved=frozenset()):
    """Dopo una scrittura: i momenti già scelti vanno ancora bene? Se un dato è cambiato e
    un momento da venire non sta più nei limiti, i momenti da venire tornano da scegliere
    (``stale``). Lo stesso un momento scelto in base a una data-e-ora che si è mossa
    (*moved*: ``(oggetto, campo)``), anche se nei limiti ci sta ancora."""
    stage = STAGE.get(book.run["stage"])
    plan = book.run["plans"].get(here(book)) if stage else None
    if book.run["status"] != ACTIVE or not isinstance(plan, dict):
        return False
    day = day_item(book)
    by_id = {t["id"]: t for t in tasks(book, stage, day)}
    ahead = []
    for entry in plan.get("entries") or []:
        try:
            if entry.get("task") in by_id and moment(entry.get("at")) > book.now:
                ahead.append(entry)
        except (TypeError, ValueError):
            continue
    stale = set(plan.get("stale") or [])
    fresh = [e for e in ahead if e["task"] not in stale]
    if not fresh:
        return False

    def reads(task):
        ref = task["basis"]
        if not ref or ref == "$":
            return set()
        if ref == "@":
            return {("days", None)}
        return {("days" if ref[0] == "@" else ref[0], ref[1])}

    if judge(book, stage, fresh, day):
        redo = {e["task"] for e in fresh}
    else:
        redo = {e["task"] for e in fresh
                if any((obj, name) in moved or (name is None and any(m[0] == obj for m in moved))
                       for obj, name in reads(by_id[e["task"]]))}
    if not redo:
        return False
    plan["stale"] = sorted(stale | redo)
    return True


# ── quel che l'app aspetta ──────────────────────────────────────────────────

def task_spot(book, task, day, each):
    """Il posto di un momento «quando arrivi lì», col suo «vicino a»."""
    own = task["place"] == "$"
    value = each if own else book.resolve(task["place"], day)
    if not value:
        return None
    return str(value), book.near(task["each"] if own else task["place"], day)


def exit_spot(book, ex, day):
    value = book.resolve(ex["place"], day)
    return (str(value), book.near(ex["place"], day)) if value else None


def spot_key(spot):
    def flat(value):
        return " ".join(str(value or "").lower().split())

    return flat(spot[0]) + (" @ " + flat(spot[1]) if flat(spot[1]) else "")


def awaited(book):
    """I posti dove la tappa di adesso aspetta l'utente e non l'ha ancora visto: le uscite
    a luogo ancora vive e i momenti «quando arrivi lì» non scattati."""
    stage = STAGE.get(book.run["stage"])
    if book.run["status"] != ACTIVE or stage is None:
        return []
    day, where = day_item(book), here(book)
    out = []
    for i, ex in enumerate(stage["exits"]):
        spot = exit_spot(book, ex, day) if ex["kind"] == "place" else None
        if spot and exit_key(where, i) not in book.run["consumed"]:
            out.append({"kind": "exit", "place": spot[0], "spot": spot, "index": i,
                        "key": exit_key(where, i)})
    for task in tasks(book, stage, day):
        if task["when"] != "place":
            continue
        for n, el in enumerate(each_items(book, task, day)):
            key = task_key(where, task["id"], n if task["each"] else None)
            spot = task_spot(book, task, day, el)
            if spot and key not in book.run["fired"]:
                out.append({"kind": "task", "place": spot[0], "spot": spot, "key": key,
                            "task": task["id"], "text": shape.does(task["id"], el)})
    return out


def all_places(book):
    """Ogni posto dove il viaggio aspetterà l'utente, in qualunque tappa, nell'ordine:
    si cercano sulla mappa prima che venga il loro giorno, quando c'è ancora tempo per
    correggere un posto finito altrove."""
    out = {}
    for stage in shape.STAGES:
        if not book.applies(stage):
            continue
        for day in (book.items("days") if stage["repeat"] else [None]):
            for task in tasks(book, stage, day):
                if task["when"] != "place":
                    continue
                for el in each_items(book, task, day):
                    spot = task_spot(book, task, day, el)
                    if spot:
                        out.setdefault(spot_key(spot), spot)
            for ex in stage["exits"]:
                spot = exit_spot(book, ex, day) if ex["kind"] == "place" else None
                if spot:
                    out.setdefault(spot_key(spot), spot)
    # E i posti di cui serve solo il fuso: quelli di cui è l'ora una partenza o un arrivo.
    for ref in (shape.OUT_DEP, shape.OUT_ARR, shape.RET_DEP, shape.RET_ARR):
        spot = book.clock_spot(ref)
        if spot:
            out.setdefault(spot_key(spot), spot)
    return out


def point_moment(day, now):
    """Quando richiamare una cosa da decidere «entro *day*»: la mattina della vigilia, o
    quella del giorno stesso se la vigilia è passata. ``None`` se è tardi anche per quella."""
    for back in (1, 0):
        at = datetime.combine(day - timedelta(days=back), time(POINT_HOUR))
        if at >= now + POINT_LEAD:
            return at
    return None


def _place(want_id, spot, label, **more):
    out = {"id": want_id, "place": spot[0][:120], "label": label[:80], **more}
    if spot[1]:
        out["near"] = spot[1][:120]
    return out


def wanted(book):
    """L'elenco intero di quel che l'app aspetta adesso (``wants``)."""
    out = []
    run, now = book.run, book.now
    stage = STAGE.get(run["stage"])
    armed = set()
    if run["status"] == ACTIVE and stage is not None:
        where, day = here(book), day_item(book)
        today = stage_day(book, stage, day)
        entered = moment(run["entered"]) if run["entered"] else now
        base_day = date.fromisoformat(today) if today else entered.date()
        plan = run["plans"].get(where) or {}
        stale = set(plan.get("stale") or [])
        planned = {(e.get("task"), e.get("item")): e.get("at")
                   for e in plan.get("entries") or [] if e.get("task") not in stale}
        end = stage_end(book, stage, day)
        until = {}
        if end is not None:
            # Dopo la fine della tappa in un posto non si aspetta più. Se la fine è l'ora
            # di un posto, resta scritta in quell'ora: non segue il fuso del telefono.
            until = {"until": end[1].strftime(STAMP), "zone": end[2]} if end[2] \
                else {"until": end[0].strftime(STAMP)}
        for task in tasks(book, stage, day):
            for n, el in enumerate(each_items(book, task, day)):
                key = task_key(where, task["id"], n if task["each"] else None)
                label = DOES[task["id"]][0] + (" · %s" % el if el else "")
                when = task["when"]
                if when == "time" and task["daily"]:
                    hh, mm = task["time"].split(":")
                    at = datetime.combine(now.date(), time(int(hh), int(mm)))
                    if at <= now:  # l'ora di oggi è passata: domani
                        at += timedelta(days=1)
                    out.append({"id": key, "at": at.strftime(STAMP), "label": label})
                    continue
                if key in run["fired"]:
                    continue
                if when == "model":
                    stamp = planned.get((task["id"], el))
                    if stamp and moment(stamp) >= now - PAST_GRACE:
                        out.append({"id": key, "at": stamp, "label": label})
                elif when == "place":
                    spot = task_spot(book, task, day, el)
                    if spot:
                        armed.add(spot_key(spot))
                        out.append(_place(key, spot, label, **until))
                elif when == "watch":
                    stop = field_moment(book, task["until"], day)
                    if stop is None or stop <= now:
                        continue
                    span = min(WATCH_MAX_SPAN, timedelta(minutes=task["within"])) \
                        if task["within"] else WATCH_MAX_SPAN
                    at = stop - span
                    every = timedelta(minutes=task["every"])
                    while at <= now:  # i giri stanno su una griglia che finisce alla fine
                        at += every
                    if at < stop:
                        # La griglia è appesa a un'ora di un posto (la partenza): il giro
                        # resta scritto in quell'ora, e non segue il fuso del telefono.
                        zone = book.zone_of(task["until"], day)
                        if zone:
                            raw = moment(book.resolve(task["until"], day)) - (stop - at)
                            out.append({"id": key, "at": raw.strftime(STAMP), "zone": zone,
                                        "label": label})
                        else:
                            out.append({"id": key, "at": at.strftime(STAMP), "label": label})
        for i, ex in enumerate(stage["exits"]):
            key = exit_key(where, i)
            if key in run["consumed"]:
                continue
            label = "→ " + _after(book, stage, ex)
            if ex["kind"] == "end":
                at = max(now, datetime.combine(base_day + timedelta(days=1), time.min))
                out.append({"id": key, "at": at.strftime(STAMP), "label": label})
            elif ex["kind"] == "time":
                at = exit_moment(book, ex, day)
                if at is None:
                    continue
                if at[0] <= now:
                    # Già passata (si è entrati tardi, o a mano): scatta adesso, quanto
                    # tardi sia. Senza, una tappa aperta in ritardo non si chiuderebbe più.
                    out.append({"id": key, "at": now.strftime(STAMP), "label": label})
                elif at[2]:
                    out.append({"id": key, "at": at[1].strftime(STAMP), "zone": at[2],
                                "label": label})
                else:
                    out.append({"id": key, "at": at[0].strftime(STAMP), "label": label})
            elif ex["kind"] == "place":
                spot = exit_spot(book, ex, day)
                if spot:
                    armed.add(spot_key(spot))
                    out.append(_place(key, spot, label, **until))
    if run["status"] == ACTIVE:
        for n, due in book.dated_points():
            key, at = point_key(n, due), point_moment(due, now)
            if key in run["fired"] or at is None:
                continue
            what = str(book.items("decide")[n]["fields"].get("what") or "To decide")
            out.append({"id": key, "at": at.strftime(STAMP), "label": "To decide · " + what})
        # I posti delle tappe a venire: cercati adesso, aspettati al loro giorno.
        for key, spot in all_places(book).items():
            if key in armed or len(out) >= MAX_WANTS:
                continue
            digest = hashlib.sha256(key.encode()).hexdigest()[:10]
            out.append(_place("l:" + digest, spot, spot[0], armed=False))
    return out[:MAX_WANTS]


def _after(book, stage, ex):
    """Il nome della tappa dove porta un'uscita, per l'etichetta di quel che si aspetta."""
    to = ex["to"]
    if to == "end":
        return "the end of the trip"
    if to != "next":
        return STAGE[to]["name"]
    if stage["repeat"] and book.run["copy"] is not None \
            and book.run["copy"] + 1 < len(book.items("days")):
        return stage["name"]
    index = shape.STAGES.index(stage)
    return next((s["name"] for s in shape.STAGES[index + 1:] if book.applies(s)),
                "the end of the trip")
