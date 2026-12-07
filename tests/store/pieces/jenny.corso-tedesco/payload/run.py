"""Il corso di tedesco: l'app conduce il quaderno, dall'inizio all'A1.

Quattro tappe, decise dai dati: lo scopo (perché, quanti minuti), da dove si parte (lo
sceglie l'utente sullo schermo), le lezioni una dopo l'altra, l'A1 finito. I conti sono in
``lib/course.py``, uguali a quelli dello schermo.
"""
from lib.course import STATE, STEP_NAMES, STEPS, course

LANGUAGES = {"it": "Italian", "id": "Indonesian", "en": "English", "fr": "French",
             "es": "Spanish"}
REMINDER = {"it": "Tedesco: il ripasso di oggi", "id": "Jerman: ulangan hari ini",
            "en": "German: today's review", "fr": "Allemand : la révision du jour",
            "es": "Alemán: el repaso de hoy"}
REMIND_AT = "18:30"

# Il percorso che il quaderno mostra all'utente: le tappe nella lingua scelta per il
# quaderno (le legge la casa, non Jenny), e le schedine di ogni tappa.
_LANGS = ("it", "id", "en", "fr", "es")
PHASES = {
    "start": {"it": "Lo scopo", "id": "Tujuan", "en": "Why", "fr": "Le but",
              "es": "El objetivo"},
    "where": {"it": "Da dove parti", "id": "Titik mulai", "en": "Where you start",
              "fr": "Point de départ", "es": "Punto de partida"},
    "lesson": {"it": "Le lezioni", "id": "Pelajaran", "en": "Lessons", "fr": "Les leçons",
               "es": "Las lecciones"},
    "done": {"it": "A1 finito", "id": "A1 selesai", "en": "A1 done", "fr": "A1 terminé",
             "es": "A1 terminado"},
}
SHOWS = {"start": [], "where": [], "lesson": ["oggi", "lezione"], "done": ["oggi"]}
_LESSON = {"it": "lezione %d di %d · %s", "id": "pelajaran %d dari %d · %s",
           "en": "lesson %d of %d · %s", "fr": "leçon %d sur %d · %s",
           "es": "lección %d de %d · %s"}
REFUSE = {
    "unknown": {"it": "Questa tappa non c'è.", "id": "Tahap ini tidak ada.",
                "en": "There is no such stage.", "fr": "Cette étape n'existe pas.",
                "es": "Esta etapa no existe."},
    "here": {"it": "Il corso è già qui.", "id": "Kursus sudah di sini.",
             "en": "The course is already here.", "fr": "Le cours est déjà ici.",
             "es": "El curso ya está aquí."},
    "data": {"it": "Questa tappa si chiude con quel che dici a Jenny, non da qui.",
             "id": "Tahap ini selesai dengan apa yang kamu katakan kepada Jenny.",
             "en": "This stage closes with what you tell Jenny, not from here.",
             "fr": "Cette étape se ferme avec ce que tu dis à Jenny, pas d'ici.",
             "es": "Esta etapa se cierra con lo que le dices a Jenny, no desde aquí."},
    "back": {"it": "Le lezioni fatte restano fatte: riaprila dall'app.",
             "id": "Pelajaran yang sudah selesai tetap selesai: buka lagi dari aplikasi.",
             "en": "Lessons done stay done: open it again from the app.",
             "fr": "Les leçons faites restent faites : rouvre-la depuis l'app.",
             "es": "Las lecciones hechas siguen hechas: ábrela de nuevo desde la app."},
}
STATE_KEYS = ("step", "due", "known", "unit_n", "unit_learned", "passed_through")


def _rows(ctx, name):
    # Il nocciolo aggiunge ``notebook`` a ogni riga: non è un dato del corso.
    return [{k: v for k, v in r.items() if k != "notebook"} for r in ctx.data(name).all()]


def _now(ctx):
    data = {name: _rows(ctx, name) for name in STATE}
    units = sorted(_rows(ctx, "units"), key=lambda u: u["n"])
    numbers = course(ctx.local[:10], _rows(ctx, "words"), units, data)
    goal = next((r for r in _rows(ctx, "goal") if r.get("id") == "goal"), {})
    missing = [label for key, label in (("why", "why they want to learn German"),
                                        ("minutes", "how many minutes a day"))
               if goal.get(key) in (None, "")]
    if missing:
        stage = "start"
    elif numbers["unit_n"] == 0:
        stage = "where"
    elif numbers["passed_through"] >= numbers["last"]:
        stage = "done"
    else:
        stage = "lesson"
    unit = next((u for u in units if u["n"] == numbers["unit_n"]), {})
    return {"numbers": numbers, "stage": stage, "missing": missing, "unit": unit,
            "language": LANGUAGES[numbers["language"]], "code": numbers["language"]}


def _guide(now):
    n, language = now["numbers"], now["language"]
    if now["stage"] == "start":
        return [{"id": "start", "with": {"language": language}},
                {"id": "start_missing", "with": {"missing": now["missing"]}}]
    if now["stage"] == "where":
        return [{"id": "where", "with": {"language": language}}]
    if now["stage"] == "done":
        return [{"id": "done", "with": {"language": language}}]
    names = STEP_NAMES[now["code"]]
    return [
        {"id": "lesson", "with": {"language": language, "n": n["unit_n"],
                                  **{"step%d" % (i + 1): names[s] for i, s in enumerate(STEPS)}}},
        {"id": "progress", "with": {"n": n["unit_n"], "of": n["last"],
                                    "title": now["unit"].get("title") or "",
                                    "step": n["step"], "learned": n["unit_learned"],
                                    "due": n["due"]}},
    ]


def _wants(ctx, now):
    if now["stage"] != "lesson":
        return []
    day, clock = ctx.local[:10], ctx.local[11:16]
    if clock >= REMIND_AT:  # l'ora di oggi è passata: domani
        from datetime import date, timedelta
        day = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    return [{"id": "review", "at": "%sT%s" % (day, REMIND_AT), "label": REMINDER[now["code"]]}]


def _path(ctx, now):
    """Il percorso del quaderno: lo scopo, da dove parti, le lezioni (una copia per
    lezione), l'A1. La tappa di adesso la dicono i dati, come la guida."""
    n = now["numbers"]
    units = sorted(_rows(ctx, "units"), key=lambda u: u["n"])
    phases = [
        {"id": "start", "name": PHASES["start"], "reachable": False},
        {"id": "where", "name": PHASES["where"], "reachable": False},
        {"id": "lesson", "name": PHASES["lesson"], "components": SHOWS["lesson"],
         "reachable": now["stage"] in ("where", "lesson"),
         "copies": [{"id": str(u["n"]),
                     "name": ("%d · %s" % (u["n"], u.get("title") or ""))[:40].strip(" ·")}
                    for u in units[:40]]},
        {"id": "done", "name": PHASES["done"], "components": SHOWS["done"], "reachable": False},
    ]
    out = {"status": "done" if now["stage"] == "done" else "active", "phases": phases,
           "now": {"id": now["stage"]}}
    if now["stage"] == "lesson" and any(str(u["n"]) == str(n["unit_n"]) for u in units[:40]):
        out["now"]["copy"] = str(n["unit_n"])
        # Il passo nella lingua di ogni scritta, non in quella del quaderno.
        out["step"] = {code: _LESSON[code] % (n["unit_n"], n["last"],
                                              STEP_NAMES[code].get(n["code"], n["step"]))
                       for code in _LANGS}
    return out


def _close(ctx, now=None, **extra):
    now = now or _now(ctx)
    return {"state": {k: now["numbers"][k] for k in STATE_KEYS}, "guide": _guide(now),
            "wants": _wants(ctx, now), "path": _path(ctx, now),
            "show": list(SHOWS[now["stage"]]), **extra}


def _no(ctx, key):
    texts = REFUSE[key]
    return ctx.Refuse(texts.get(ctx.language) or texts["en"])


def _unit(ctx, n):
    unit = next((u for u in _rows(ctx, "units") if u.get("n") == n), None)
    if unit is None:
        raise ctx.Refuse("There is no lesson %s: the course has lessons 1 to %d."
                         % (n, len(ctx.data("units"))))
    return unit


# ── quel che chiama Jenny ───────────────────────────────────────────────────

def unit(ctx, n):
    return {"unit": _unit(ctx, n)}


def set_goal(ctx, why=None, minutes=None):
    fields = {}
    if why is not None and str(why).strip():
        fields["why"] = str(why).strip()
    if minutes is not None:
        if isinstance(minutes, bool) or not 1 <= minutes <= 600:
            raise ctx.Refuse("`minutes` is how many minutes a day: a number from 1 to 600.")
        fields["minutes"] = minutes
    if not fields:
        raise ctx.Refuse("Nothing to save: pass `why` or `minutes`, as the user just said.")
    goal = ctx.data("goal")
    goal.set("goal", {**{k: v for k, v in (goal.get("goal") or {}).items()
                         if k in ("why", "minutes")}, **fields})
    out = _close(ctx)
    return {**out, "answer": ["saved", *out["guide"]]}


def open_unit(ctx, n):
    _unit(ctx, n)
    if not any(r.get("n") == n for r in ctx.data("opened").all()):
        ctx.data("opened").add(n=n)
    out = _close(ctx)
    if ctx.event is None:
        return {**out, "answer": [{"id": "opened", "with": {"n": n}}, *out["guide"]]}
    return out


def trial(ctx, n, ok, note=None):
    _unit(ctx, n)
    before = _now(ctx)
    ctx.data("trials").add(n=n, ok=bool(ok), **({"note": str(note)} if note else {}))
    now = _now(ctx)
    answer = ["saved"]
    if now["numbers"]["passed_through"] > before["numbers"]["passed_through"]:
        answer.append({"id": "passed", "with": {"n": n, "language": now["language"]}})
    out = _close(ctx, now)
    return {**out, "answer": [*answer, *out["guide"]]}


def add_word(ctx, de, tr, ex=None):
    ctx.data("mine").add(de=de, tr=tr, **({"ex": ex} if ex else {}))
    return {**_close(ctx), "answer": ["saved"]}


def add_error(ctx, de, tr, wrong=None):
    ctx.data("errors").add(de=de, tr=tr, **({"wrong": wrong} if wrong else {}))
    return {**_close(ctx), "answer": ["saved"]}


def where_are_we(ctx):
    out = _close(ctx)
    return {**out, "answer": out["guide"]}


# ── quel che chiama il quaderno ─────────────────────────────────────────────

def go_to(ctx, phase, copy=None):
    """L'utente sceglie una tappa sul foglio del percorso. Avanti a una lezione vale come
    il test d'ingresso dello schermo: le lezioni prima si danno per sapute. Le altre tappe
    le chiudono i dati (lo scopo, da dove parti), e indietro non si torna: una lezione
    fatta si riapre dall'app."""
    now = _now(ctx)
    if phase not in PHASES:
        raise _no(ctx, "unknown")
    if phase != "lesson":
        raise _no(ctx, "here" if phase == now["stage"] else "data")
    if now["stage"] not in ("where", "lesson"):
        raise _no(ctx, "data")
    target = int(copy) if isinstance(copy, str) and copy.isdigit() else now["numbers"]["unit_n"]
    _unit(ctx, target)
    current = now["numbers"]["unit_n"]
    if now["stage"] == "lesson" and target == current:
        raise _no(ctx, "here")
    if now["stage"] == "lesson" and target < current:
        raise _no(ctx, "back")
    if target > 1:
        ctx.data("placement").add(upto=target - 1)
    if not any(r.get("n") == target for r in ctx.data("opened").all()):
        ctx.data("opened").add(n=target)
    now = _now(ctx)
    return _close(ctx, now, say={"id": "placed", "with": {
        "n": now["numbers"]["unit_n"], "language": now["language"],
        "title": now["unit"].get("title") or ""}})


# ── quel che parte da solo ──────────────────────────────────────────────────

def start(ctx):
    now = _now(ctx)
    return _close(ctx, now, say={"id": "hello", "with": {"language": now["language"]}})


def update(ctx):
    return _close(ctx)


def changed(ctx):
    """I dati sono cambiati: lo schermo ha salvato un ripasso, una lettura, la partenza.
    Jenny si sveglia solo quando l'utente ha fatto un passo che la riguarda."""
    now = _now(ctx)
    out = _close(ctx, now)
    was, n = ctx.state or {}, now["numbers"]
    if (ctx.event or {}).get("by") != "screen" or now["stage"] == "start":
        return out
    if not was.get("unit_n") and n["unit_n"]:
        out["say"] = {"id": "placed", "with": {"n": n["unit_n"], "language": now["language"],
                                               "title": now["unit"].get("title") or ""}}
    elif n["passed_through"] > (was.get("passed_through") or 0):
        if now["stage"] == "done":
            out["say"] = {"id": "done", "with": {"language": now["language"]}}
        else:
            out["say"] = {"id": "passed_next", "with": {
                "n": n["passed_through"], "next": n["unit_n"], "language": now["language"],
                "title": now["unit"].get("title") or ""}}
    return out


def remind(ctx):
    now = _now(ctx)
    out = _close(ctx, now)
    if now["stage"] == "lesson" and (ctx.event or {}).get("id") == "review":
        n = now["numbers"]
        out["say"] = {"id": "reminder", "with": {"due": n["due"], "n": n["unit_n"],
                                                 "step": n["step"], "language": now["language"]}}
    return out
