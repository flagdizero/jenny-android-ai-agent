"""I dati del viaggio, e tutto quel che se ne può calcolare.

Jenny scrive quel che l'utente dice; il resto lo scrive il codice, qui: la data di ogni
giorno (dall'arrivo dell'andata), un albergo per ogni tratto di notti nello stesso posto
(col suo posto e le sue date), uno spostamento per ogni cambio di posto, e i conti.
Niente qui sa di Jenny né di file: :meth:`Book.load` e :meth:`Book.save` sono il solo
incastro con ``ctx``.

In memoria un oggetto è ``{"fields": {...}, "note": "", "items": [...], "confirmed":
bool}`` e una voce ``{"fields": {...}, "state": ..., "closing": True?}``; ``run`` è lo
stato della corsa (tappa, piano dei momenti, passo interno in corso).
"""

import json
import re
from datetime import date, datetime, timedelta

from .shape import (
    CLOSED,
    DONE,
    FORM,
    LATER,
    LIST,
    LIST_TYPES,
    MOMENT_TYPES,
    OBJECTS,
    OPEN,
    SKIPPED,
    STATES,
    by_label,
    label,
)

FORMS = "trip"  # la collezione delle schede: un record per scheda, con l'id della scheda
RUN = "run"     # e uno per lo stato della corsa
MAX_STANDING = 60
ACTIVE, OVER = "active", "done"

_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_TIME_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")
TYPE_HELP = {
    "text": "a text", "number": "a number, not a string", "date": '"YYYY-MM-DD"',
    "datetime": '"YYYY-MM-DDTHH:MM", the local time of that place',
    "place": "the full name of one real place", "bool": "true or false",
    "texts": "a list of texts", "places": "a list of names of real places",
}


def dumps(value):
    return json.dumps(value, ensure_ascii=False)


def _norm(value):
    """Il valore di un tratto: «Kyoto, Giappone» e «kyoto» sono lo stesso posto."""
    return str(value).split(",")[0].strip().lower() if value else None


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def tidy(value):
    out = round(value, 2)
    return int(out) if out == int(out) else out


def moment(value):
    """Una data o una data-e-ora come istante: una data sola vale la sua mezzanotte."""
    text = str(value)
    return datetime.fromisoformat(text if "T" in text else text + "T00:00")


def check_value(kind, value, options=None):
    """``(valore sistemato, None)`` o ``(None, errore)``. Un valore vuoto è ``(None, None)``."""
    if value is None or value == "":
        return None, None
    try:
        if kind in ("text", "place"):
            if not isinstance(value, str) or not value.strip():
                return None, "must be a non-empty text"
            return " ".join(value.split()), None
        if kind == "number":
            if number(value) is None:
                return None, "must be a number, not a text"
            return value, None
        if kind == "date":
            if not _DATE_RE.fullmatch(str(value)):
                raise ValueError
            date.fromisoformat(value)
            return value, None
        if kind == "datetime":
            if not _TIME_RE.fullmatch(str(value)):
                raise ValueError
            datetime.fromisoformat(value)
            return value, None
        if kind == "choice":
            hit = next((o for o in options or [] if isinstance(value, str)
                        and o.lower() == value.strip().lower()), None)
            if hit is None:
                return None, "must be exactly one of %s" % list(options or [])
            return hit, None
        if kind == "bool":
            if not isinstance(value, bool):
                return None, "must be true or false"
            return value, None
        if kind in LIST_TYPES:
            if isinstance(value, str) and value.strip():
                value = [value]  # un nome solo detto come testo è la lista di quel nome
            if not isinstance(value, list) \
                    or not all(isinstance(x, str) and x.strip() for x in value):
                return None, "must be a list of non-empty texts"
            return [" ".join(x.split()) for x in value], None
    except (ValueError, TypeError):
        return None, "has the wrong format, expected " + TYPE_HELP[kind]
    return None, "unknown type"


def _blank():
    return {"fields": {}, "note": "", "items": [], "confirmed": False}


def _run():
    return {"status": ACTIVE, "stage": None, "copy": None, "entered": None, "aligned": False,
            "refitted": False, "step": None, "plans": {}, "fired": {}, "consumed": [],
            "undo": None, "last": None}


_KERNEL = frozenset({"id", "ts", "notebook"})


class Book:
    def __init__(self, objects=None, run=None):
        self.d = {key: _blank() for key in OBJECTS}
        for key, value in (objects or {}).items():
            self.d[key].update(json.loads(json.dumps(value)))
        self.run = {**_run(), **json.loads(json.dumps(run or {}))}
        self.now = None      # l'ora dell'utente (naive), messa da chi carica
        self.zone = None     # il suo fuso (nome IANA)
        self.place = lambda name, near=None: None  # cosa sa la mappa di un posto
        self.to_local = lambda at, zone=None: at   # un'ora di un posto, sull'orologio suo
        self._loaded = None

    # ── caricare e salvare ──────────────────────────────────────────────

    @classmethod
    def load(cls, ctx):
        # Quel che il nocciolo aggiunge a ogni riga non è un campo del viaggio.
        objects, run = {}, None
        for row in ctx.data(FORMS).all():
            key = row.get("id")
            if key == RUN:
                run = {k: v for k, v in row.items() if k not in _KERNEL}
            elif key in OBJECTS:
                objects[key] = {"fields": {k: v for k, v in row.items()
                                           if k not in _KERNEL | {"note", "confirmed"}},
                                "note": row.get("note") or "",
                                "confirmed": row.get("confirmed") is True}
        for key, obj in OBJECTS.items():
            if obj["kind"] != LIST:
                continue
            rows = sorted(ctx.data(key).all(), key=lambda r: r.get("n") or 0)
            items = []
            for row in rows:
                item = {"fields": {k: v for k, v in row.items()
                                   if k not in _KERNEL | {"n", "state", "closing"}},
                        "state": row.get("state") if row.get("state") in STATES else OPEN}
                if row.get("closing") is True:
                    item["closing"] = True
                items.append(item)
            objects.setdefault(key, {})["items"] = items
        book = cls(objects, run)
        book._loaded = book.snapshot()
        return book

    def save(self, ctx):
        """Scrive solo quel che è cambiato da :meth:`load`."""
        before = json.loads(self._loaded) if self._loaded else {"d": {}, "run": None}
        forms = ctx.data(FORMS)
        for key, obj in OBJECTS.items():
            now, was = self.d[key], before["d"].get(key) or _blank()
            head = (now["fields"], now["note"], now["confirmed"])
            if head != (was["fields"], was["note"], was["confirmed"]):
                row = dict(now["fields"])
                if now["note"]:
                    row["note"] = now["note"]
                if now["confirmed"]:
                    row["confirmed"] = True
                forms.set(key, row)
            if obj["kind"] == LIST and now["items"] != was["items"]:
                ctx.data(key).replace([
                    {"n": n, "state": item["state"], **item["fields"],
                     **({"closing": True} if item.get("closing") else {})}
                    for n, item in enumerate(now["items"], 1)])
        if self.run != before["run"]:
            forms.set(RUN, self.run)
        self._loaded = self.snapshot()

    def snapshot(self):
        return dumps({"d": self.d, "run": self.run})

    def restore(self, snap):
        data = json.loads(snap)
        self.d, self.run = data["d"], data["run"]

    # ── campi e completezza ─────────────────────────────────────────────

    def fields(self, key):
        return self.d[key]["fields"]

    def items(self, key):
        return self.d[key]["items"]

    def touched(self, key):
        return bool(self.d[key]["fields"] or self.d[key]["items"])

    def missing(self, key, fields, free=False):
        """Le etichette dei campi obbligatori ancora vuoti. *free*: la voce aggiunta dal codice."""
        if free:
            return []
        return [f["label"] for f in OBJECTS[key]["fields"]
                if f["required"] and fields.get(f["key"]) in (None, "", [])]

    def complete(self, key):
        obj, s = OBJECTS[key], self.d[key]
        if obj["kind"] == FORM:
            return not self.missing(key, s["fields"])
        if obj["standing"]:  # sempre aperta: vuota è completa
            return all(v["state"] in CLOSED for v in s["items"])
        if not s["items"]:
            exp = self.expected(key)
            return bool(exp and exp[0] == 0)
        if obj["confirm"]:
            return s["confirmed"] and all(
                not self.missing(key, v["fields"], v.get("closing")) for v in s["items"])
        return all(v["state"] in CLOSED for v in s["items"])

    def view(self, key):
        """Un oggetto come lo legge Jenny: i campi con le chiavi che scrive."""
        obj, s = OBJECTS[key], self.d[key]
        order = [f["key"] for f in obj["fields"]]

        def row(fields):
            return {k: fields[k] for k in order if k in fields}

        if obj["kind"] == FORM:
            out = row(s["fields"])
            if s["note"]:
                out["note"] = s["note"]
            return out
        return [{"n": i + 1, **row(v["fields"]),
                 **({} if obj["confirm"] else {"state": v["state"]}),
                 **({"added_by_the_app": True} if v.get("closing") else {})}
                for i, v in enumerate(s["items"])]

    def labelled(self, key, fields):
        return {f["label"]: fields[f["key"]] for f in OBJECTS[key]["fields"]
                if f["key"] in fields}

    # ── riferimenti e condizioni ────────────────────────────────────────

    def resolve(self, ref, day=None, each=None):
        """Il valore di un riferimento (``shape``). *day*: il giorno di questa copia."""
        if not ref:
            return None
        if ref == "$":
            return each
        if ref == "@":
            return (day or {}).get("fields")
        if ref[0] == "@":
            return ((day or {}).get("fields") or {}).get(ref[1])
        return self.record(ref, day).get(ref[1])

    def record(self, ref, day=None):
        """La scheda o la voce da cui il riferimento prende il valore."""
        if ref[0] == "@":
            return (day or {}).get("fields") or {}
        s = self.d[ref[0]]
        if OBJECTS[ref[0]]["kind"] == FORM:
            return s["fields"]
        if not s["items"]:
            return {}
        return s["items"][-1 if len(ref) > 2 and ref[2] == "last" else 0]["fields"]

    def ref_label(self, ref):
        if ref == "$":
            return "that item"
        if ref == "@":
            return "this day"
        if ref[0] == "@":
            return "this day › " + label("days", ref[1])
        return "%s › %s" % (OBJECTS[ref[0]]["name"], label(ref[0], ref[1]))

    def _sibling(self, ref, day, link):
        """Il posto che il campo *ref* indica con *link* (``near`` o ``clock``): un altro
        campo della stessa voce. ``(nome, vicino a)`` o ``None``."""
        obj = "days" if ref[0] == "@" else ref[0]
        spec = next((f for f in OBJECTS[obj]["fields"] if f["key"] == ref[1]), None)
        other = spec.get(link) if spec else None
        if not other:
            return None
        record = self.record(ref, day)

        def text(key):
            value = record.get(key) if key else None
            return value.strip() if isinstance(value, str) and value.strip() else None

        name = text(other)
        again = next((f.get("near") for f in OBJECTS[obj]["fields"] if f["key"] == other), None)
        return (name, text(again)) if name else None

    def near(self, ref, day=None):
        spot = self._sibling(ref, day, "near")
        return spot[0] if spot else None

    def clock_spot(self, ref, day=None):
        return self._sibling(ref, day, "clock")

    def zone_of(self, ref, day=None):
        """Il fuso in cui è scritta l'ora del campo *ref*, o ``None`` (l'orologio dell'utente)."""
        spot = self.clock_spot(ref, day)
        found = self.place(*spot) if spot else None
        zone = found.get("tz") if isinstance(found, dict) else None
        return zone if isinstance(zone, str) and zone else None

    @staticmethod
    def matches(cond, value):
        if value is None:
            return False
        cur = ("true" if value else "false") if isinstance(value, bool) else str(value)
        return (cur == cond["value"]) != (cond["op"] == "not")

    def applies(self, thing, day=None):
        cond = thing.get("only_if")
        return True if not cond else self.matches(cond, self.resolve(cond["ref"], day))

    # ── tratti: giorni consecutivi con lo stesso «dove si dorme» ────────

    def runs(self):
        """``[[posto com'è scritto, primo giorno, ultimo]]``."""
        out, prev = [], None
        for i, v in enumerate(self.items("days")):
            raw = v["fields"].get("sleep_in")
            x = _norm(raw)
            if x is not None and x == prev:
                out[-1][2] = i
            elif x is not None:  # un giorno vuoto non conta, e spezza il tratto
                out.append([raw, i, i])
            prev = x
        return out

    def expected(self, key):
        """Quante voci deve avere una lista contata, e perché; ``None`` se non si può dire."""
        if key not in ("hotels", "transfers"):
            return None
        spans = self.runs()
        if not spans:
            return None
        if key == "hotels":
            return len(spans), "one for each run of nights in the same place: %s" % [
                _norm(s[0]) for s in spans]
        return len(spans) - 1, "one for each change of the place where the user sleeps: %s" % [
            _norm(s[0]) for s in spans]

    # ── quel che scrive il codice ───────────────────────────────────────

    def fill(self):
        """Le date dei giorni, gli alberghi per tratto, gli spostamenti che mancano, i conti.
        Da chiamare dopo ogni scrittura."""
        start = self.fields("outbound").get("arrival")
        if start:
            d0 = date.fromisoformat(str(start)[:10])
            for i, v in enumerate(self.items("days")):
                v["fields"]["date"] = (d0 + timedelta(days=i)).isoformat()
        self._stays()
        items, exp = self.items("transfers"), self.expected("transfers")
        if items and exp and exp[0] > len(items):
            # I cambi sono aumentati a lista fatta: le voci che mancano, in fondo, aperte.
            # Quali togliere se diminuiscono il codice non lo sa: restano.
            items += [{"fields": {}, "state": OPEN} for _ in range(exp[0] - len(items))]
        self.sums()

    def _stays(self):
        days = self.items("days")
        rows, dated = [], True
        for raw, a, b in self.runs():
            d1, d2 = days[a]["fields"].get("date"), days[b]["fields"].get("date")
            row = {"town": raw}
            if d1:
                row["from_day"] = d1
            if d2:
                row["to_day"] = (date.fromisoformat(d2) + timedelta(days=1)).isoformat()
            dated = dated and len(row) == 3
            rows.append(row)
        s = self.d["hotels"]
        mine = {"town", "from_day", "to_day"}
        untouched = all(v["state"] == OPEN and not (set(v["fields"]) - mine)
                        for v in s["items"])
        if len(s["items"]) == len(rows):
            for v, r in zip(s["items"], rows, strict=True):
                v["fields"].update(r)
        elif rows and dated and untouched and self.complete("return"):
            s["items"] = [{"fields": dict(r), "state": OPEN} for r in rows]
        elif rows and dated and s["items"]:
            # I tratti sono cambiati a lista già riempita: le voci seguono i tratti. Quella
            # di un tratto che c'è ancora, riconosciuto dal posto, tiene quel che l'utente
            # ha detto; un tratto nuovo ha una voce aperta, da chiedere.
            old, used, new = s["items"], set(), []
            for r in rows:
                name = _norm(r["town"])
                k = next((i for i, v in enumerate(old) if i not in used
                          and _norm(v["fields"].get("town")) == name), None)
                if k is None:
                    new.append({"fields": dict(r), "state": OPEN})
                else:
                    used.add(k)
                    old[k]["fields"].update(r)
                    new.append(old[k])
            s["items"] = new

    # ── i conti ─────────────────────────────────────────────────────────

    _PEOPLE = ("travellers", "people")
    _SPENT = [(("outbound", "price"), _PEOPLE, False), (("return", "price"), _PEOPLE, False),
              (("hotels", "price"), None, False), (("transfers", "price"), _PEOPLE, False)]
    SUMS = [("total", _SPENT, None), ("per_person", _SPENT, _PEOPLE),
            ("left", [(("travellers", "budget"), None, False),
                      (("costs", "per_person"), None, True)], None)]

    def _term(self, ref, times, known):
        """Un addendo: ``(valore o None, quel che non è ancora contato)``. Un valore che
        manca è «non ancora contato» solo se il campo è obbligatorio; le voci saltate di
        una lista non contano."""
        key, name = ref
        obj = OBJECTS[key]
        spec = next(f for f in obj["fields"] if f["key"] == name)
        where = "«%s»" % obj["name"]
        s = self.d[key]
        gaps, values = [], []
        if obj["kind"] == FORM:
            value = number(s["fields"].get(name))
            if value is None:
                return None, ["%s › %s" % (where, spec["label"])] if spec["required"] else []
            values.append(value)
            gaps += known.get(name) or [] if key == "costs" else []
        elif not s["items"]:
            return None, [where] if spec["required"] else []
        else:
            for i, v in enumerate(s["items"]):
                if v["state"] == SKIPPED or v.get("closing"):
                    continue
                value = number(v["fields"].get(name))
                if value is not None:
                    values.append(value)
                elif spec["required"]:
                    gaps.append("%s item %d › %s" % (where, i + 1, spec["label"]))
        if not values:
            return None, gaps
        factor = 1.0
        if times:
            factor = number(self.resolve(times))
            if factor is None:
                return None, [*gaps, self.ref_label(times)]
        return sum(values) * factor, gaps

    def sums(self):
        """Calcola i conti e li scrive nella scheda. Per ognuno ``{field, value, gaps,
        plain}``: ``gaps`` è quel che ancora non è contato (il numero è «finora»).
        In due passate: quel che resta del budget legge la quota a testa."""
        out, gaps_of = {}, {}
        costs = self.fields("costs")
        for _ in range(2):
            for name, terms, per in self.SUMS:
                total, plus, gaps, minus_used = 0.0, False, [], False
                for ref, times, minus in terms:
                    value, missing = self._term(ref, times, gaps_of)
                    gaps += [g for g in missing if g not in gaps]
                    if value is None:
                        continue
                    total += -value if minus else value
                    plus = plus or not minus
                    minus_used = minus_used or minus
                result = None
                if plus:
                    if per:
                        share = number(self.resolve(per))
                        if share:
                            result = tidy(total / share)
                        elif self.ref_label(per) not in gaps:
                            gaps.append(self.ref_label(per))
                    else:
                        result = tidy(total)
                if result is None:
                    costs.pop(name, None)
                else:
                    costs[name] = result
                gaps_of[name] = gaps
                # Un conto che toglie qualcosa, e da togliere non c'è ancora niente: è la
                # copia del suo punto di partenza, e non si dice.
                plain = any(t[2] for t in terms) and not minus_used
                out[name] = {"field": name, "value": result, "gaps": gaps, "plain": plain}
        return list(out.values())

    def sums_lines(self):
        """I conti, una riga per numero; vuoto se non c'è ancora niente da sommare."""
        lines = []
        for row in self.sums():
            if row["value"] is None or row["plain"]:
                continue
            line = "«Costs» › %s = %s" % (label("costs", row["field"]), row["value"])
            if row["gaps"]:
                line += " so far (not counted yet: " + ", ".join(row["gaps"]) + ")"
            lines.append(line)
        return lines

    # ── le cose da decidere ─────────────────────────────────────────────

    def open_points(self):
        """Le cose da decidere ancora aperte: ``{n, what, by?, due?}``."""
        today = self.now.date() if self.now is not None else None
        out = []
        for i, v in enumerate(self.items("decide")):
            if v["state"] in CLOSED:
                continue
            row = {"n": i + 1, **{k: x for k, x in v["fields"].items() if x not in (None, "")}}
            day = str(v["fields"].get("by") or "")[:10]
            if day and today is not None:
                try:
                    left = (date.fromisoformat(day) - today).days
                except ValueError:
                    left = None
                if left is not None:
                    row["due"] = ("overdue" if left < 0 else "today" if left == 0
                                  else "in %d day(s)" % left)
            out.append(row)
        return out

    def dated_points(self):
        """Le cose da decidere aperte che hanno una data: ``(indice, giorno)``."""
        out = []
        for i, v in enumerate(self.items("decide")):
            if v["state"] in CLOSED:
                continue
            try:
                out.append((i, date.fromisoformat(str(v["fields"].get("by") or "")[:10])))
            except ValueError:
                continue
        return out

    # ── fatti con una data ──────────────────────────────────────────────

    def stamps(self):
        """Ogni data-e-ora scritta, per ``(oggetto, voce o -1, campo)``: confrontata prima
        e dopo una scrittura dice se un momento si è spostato."""
        out = {}
        for key, obj in OBJECTS.items():
            names = [f["key"] for f in obj["fields"] if f["type"] == "datetime"]
            if not names:
                continue
            s = self.d[key]
            rows = [(-1, s["fields"])] if obj["kind"] == FORM else \
                [(i, v["fields"]) for i, v in enumerate(s["items"])]
            for i, fields in rows:
                for k in names:
                    if fields.get(k):
                        out[(key, i, k)] = fields[k]
        return out

    def span(self):
        """I giorni fra l'arrivo e la partenza del ritorno, a lista già allineata."""
        if not self.run["aligned"]:
            return None
        try:
            return (date.fromisoformat(str(self.fields("return").get("departure"))[:10])
                    - date.fromisoformat(str(self.fields("outbound").get("arrival"))[:10])).days
        except ValueError:
            return None

    def dated_facts(self, day=None, skip=None):
        """Le schede e le voci che hanno una data (in quel giorno, se dato), a parole."""
        out = []
        for key, obj in OBJECTS.items():
            if key == skip or obj["standing"]:
                continue  # una scadenza che l'utente si è dato non è un fatto del piano
            dated = [f["key"] for f in obj["fields"] if f["type"] in MOMENT_TYPES]
            if not dated:
                continue

            def hit(fields, dated=dated):
                vals = [str(fields.get(k) or "") for k in dated]
                return any(vals) and (day is None or any(x[:10] == day for x in vals))

            if obj["kind"] == FORM:
                if hit(self.fields(key)):
                    out.append("«%s»: %s" % (obj["name"], dumps(self.labelled(key, self.fields(key)))))
                continue
            for i, v in enumerate(self.items(key)):
                if v["state"] != SKIPPED and hit(v["fields"]):
                    out.append("«%s» item %d: %s" % (obj["name"], i + 1,
                                                    dumps(self.labelled(key, v["fields"]))))
        return out

    # ── una scrittura ───────────────────────────────────────────────────

    def check_fields(self, key, raw, where):
        """I campi scritti → ``({chiave: valore}, errori)``. Quel che scrive il codice non
        si prende: chi lo manda non sbaglia, semplicemente non conta."""
        if raw is None:
            return {}, []
        if not isinstance(raw, dict):
            return {}, ["%s: the fields must be an object" % where]
        obj = OBJECTS[key]
        out, errs = {}, []
        for name, value in raw.items():
            spec = by_label(key, name)
            if spec is None:
                errs.append('%s: unknown field "%s" (fields are: %s)' % (
                    where, name, ", ".join(f["key"] for f in obj["fields"])))
                continue
            if spec["key"] in obj["code"]:
                continue
            val, err = check_value(spec["type"], value, spec.get("options"))
            if err:
                errs.append('%s: "%s" %s' % (where, spec["key"], err))
            elif val is not None:
                out[spec["key"]] = val
        return out, errs

    def write(self, key, write, stage, internal=False):
        """Applica una scrittura a *key*: ``{"fields"}`` su una scheda; su una lista
        ``{"items"}`` (tutta), ``{"item": n, "fields", "state"}`` (una voce) o ``{"add"}``
        (una voce nuova, solo per le cose da decidere). Ritorna gli errori; con errori i
        dati possono essere cambiati a metà: chi chiama fotografa prima e rimette."""
        from .shape import STAGE_OF

        obj, s, name = OBJECTS[key], self.d[key], OBJECTS[key]["name"]
        if key == "costs":
            return ["the costs are computed by the app: never write them"]
        if STAGE_OF[key] != stage and not (obj["later"] or obj["standing"] or internal):
            return ['"%s" belongs to another step and cannot be changed now' % name]
        if obj["kind"] == FORM:
            fields, errs = self.check_fields(key, write.get("fields"), name)
            if errs:
                return errs
            s["fields"].update(fields)
            if isinstance(write.get("note"), str) and write["note"].strip():
                s["note"] = " ".join(write["note"].split())[:2000]
            return []

        def item_in(raw, where, old=None, closing=False):
            if not isinstance(raw, dict):
                return None, ["%s: each item must be an object" % where]
            closing = bool(closing or (old and old.get("closing")))
            fields, errs = self.check_fields(key, raw.get("fields"), where)
            if closing and key == "days" and fields.get("sleep_in"):
                errs.append('%s: "sleep_in" must stay empty in the item the app added' % where)
            merged = {**(old["fields"] if old else {}), **fields}
            state = raw.get("state") or (old["state"] if old else OPEN)
            if state not in STATES:
                errs.append('%s: "state" must be one of %s' % (where, list(STATES)))
            if state == SKIPPED and not obj["skip"]:
                errs.append('%s: this list does not allow "%s"' % (where, SKIPPED))
            missing = self.missing(key, merged, closing)
            if state == DONE and missing:
                errs.append('%s: cannot be "%s", still missing: %s' % (
                    where, DONE, ", ".join(missing)))
            out = {"fields": merged, "state": state}
            if closing:
                out["closing"] = True
            return out, errs

        if "add" in write:
            if len(s["items"]) >= MAX_STANDING:
                return ["%s: the list is full, close or skip an item first" % name]
            item, errs = item_in({"fields": write["add"]}, "%s new item" % name)
            if errs or item is None:
                return errs
            missing = self.missing(key, item["fields"])
            if missing:
                return ["%s new item: still missing %s" % (name, ", ".join(missing))]
            s["items"].append(item)
            return []
        if "items" in write:
            raws = write["items"]
            if not isinstance(raws, list) or not raws:
                return ["%s: the list is empty" % name]
            exp = self.expected(key)
            if exp and len(raws) != exp[0]:
                return ["%s: must have exactly %d items, %s. You wrote %d." % (
                    name, exp[0], exp[1], len(raws))]
            same = len(raws) == len(s["items"])  # stessa lunghezza: le voci tengono lo stato
            new, errs = [], []
            for i, raw in enumerate(raws):
                keep = s["items"][i]["state"] if same and isinstance(raw, dict) \
                    and not raw.get("state") else None
                if not same and isinstance(raw, dict) and raw.get("state") == LATER:
                    keep = OPEN  # una voce che nasce adesso è aperta, non rimandata
                item, e = item_in(raw if keep is None else {**raw, "state": keep},
                                  "%s item %d" % (name, i + 1),
                                  closing=bool(same and s["items"][i].get("closing")))
                errs += e
                if item is not None:
                    new.append(item)
            if errs:
                return errs
            s["items"] = new
            return []
        n = write.get("item")
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= len(s["items"]):
            return ["%s: there is no item %s (the items go from 1 to %d)" % (
                name, n, len(s["items"]))]
        item, errs = item_in(write, "%s item %d" % (name, n), s["items"][n - 1])
        if errs or item is None:
            return errs
        s["items"][n - 1] = item
        return []
