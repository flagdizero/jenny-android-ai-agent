"""Com'è fatto un viaggio: le schede, le liste, le tappe coi loro momenti e le loro uscite.

Solo tabelle: niente qui calcola. Chi le legge sta negli altri moduli di ``lib``
(``book`` i dati e i conti, ``days`` i giorni sulle date vere, ``steps`` cosa chiedere
adesso, ``moments`` quando parlare, ``stages`` quando si passa alla tappa dopo).
"""

FORM, LIST = "form", "list"
OPEN, DONE, SKIPPED, LATER = "open", "done", "skipped", "later"
STATES = (OPEN, DONE, SKIPPED, LATER)
CLOSED = (DONE, SKIPPED)
MEANS = ["plane", "train", "car", "bus", "ferry"]


def F(key, label, kind, required=False, **more):  # noqa: N802 — una riga di tabella
    return {"key": key, "label": label, "type": kind, "required": required, **more}


_LEG = [
    F("by", "By", "choice", True, options=MEANS),
    F("from_place", "From", "place", True),
    F("to_place", "To", "place", True),
    F("departure", "Departure", "datetime", True, clock="from_place"),
    F("arrival", "Arrival", "datetime", True, clock="to_place"),
    F("number", "Flight or train number", "text"),
]

# Ogni oggetto: che cos'è, i suoi campi, e le regole che il codice gli applica.
#   later     si corregge anche a tappa chiusa        standing  aperta per tutto il viaggio
#   confirm   la chiude il tasto dell'utente          skip      una voce si può saltare
#   after     si chiede solo quando quell'altro è completo
#   code      i campi che scrive il codice, mai Jenny
OBJECTS = {
    "travellers": {"name": "Travellers", "kind": FORM, "later": True, "fields": [
        F("where", "Where are you going?", "places", True),
        F("people", "How many of you?", "number", True),
        F("who", "Who are you?", "text", True),
        F("nights", "How many nights?", "number", True),
        F("when", "When?", "text", True),
        F("likes", "What do you like to do on a trip?", "texts", True),
        F("budget", "What budget per person?", "number", True)]},
    "decide": {"name": "To decide", "kind": LIST, "standing": True, "skip": True, "fields": [
        F("what", "What", "text", True),
        F("by", "By", "date"),
        F("decided", "Decided", "text")]},
    "days": {"name": "Days", "kind": LIST, "later": True, "confirm": True, "code": ["date"],
             "fields": [
        F("town", "Town", "place", True),
        F("sleep_in", "Sleep in", "place", True),
        F("see", "Things to see", "places", True, near="town"),
        F("date", "Date", "date"),
        F("note", "Note", "text")]},
    "outbound": {"name": "Outbound", "kind": FORM, "later": True, "fields": [
        *_LEG, F("price", "Price per person", "number", True)]},
    "return": {"name": "Return", "kind": FORM, "later": True, "fields": [
        *_LEG, F("price", "Price per person", "number", True)]},
    "hotels": {"name": "Hotels", "kind": LIST, "later": True, "after": "return",
               "code": ["town", "from_day", "to_day"], "fields": [
        F("town", "Town", "place", True),
        F("from_day", "From day", "date", True),
        F("to_day", "To day", "date", True),
        F("address", "Address", "place", True, near="town"),
        F("price", "Total price of the stay", "number", True)]},
    "transfers": {"name": "Transfers", "kind": LIST, "later": True, "after": "return",
                  "skip": True, "fields": [
        *_LEG, F("seats", "Seats", "text"), F("price", "Price per person", "number")]},
    "costs": {"name": "Costs", "kind": FORM, "code": ["total", "per_person", "left"],
              "fields": [
        F("total", "Total", "number"),
        F("per_person", "Per person", "number"),
        F("left", "Left of the budget per person", "number")]},
    "todo": {"name": "To sort out", "kind": LIST, "skip": True, "fields": [
        F("what", "What", "text", True),
        F("note", "Note", "text")]},
    "checkin": {"name": "Check-in", "kind": FORM, "fields": [
        F("done", "Done", "bool", True),
        F("seats", "Seats", "text")]},
}
for _key, _obj in OBJECTS.items():
    _obj["key"] = _key
    for _name in ("later", "standing", "confirm", "skip"):
        _obj.setdefault(_name, False)
    _obj.setdefault("after", None)
    _obj.setdefault("code", [])

MOMENT_TYPES = ("date", "datetime")
LIST_TYPES = ("texts", "places")


def field(obj, key):
    return next((f for f in OBJECTS[obj]["fields"] if f["key"] == key), None)


def label(obj, key):
    f = field(obj, key)
    return f["label"] if f else key


def by_label(obj, text):
    """Il campo di *obj* da come lo chiama chi scrive: la chiave, o l'etichetta."""
    want = " ".join(str(text).split()).lower()
    return next((f for f in OBJECTS[obj]["fields"]
                 if want in (f["key"], f["label"].lower())), None)


# ── le tappe ────────────────────────────────────────────────────────────────
#
# Un riferimento è ``(oggetto, campo)``, ``(oggetto, campo, "first" | "last")`` per una
# lista, ``("@", campo)`` per il giorno di questa copia della tappa, ``"$"`` per
# l'elemento di un momento ripetuto.
#
# Un momento (``tasks``): ``when`` dice chi sceglie l'ora — ``model`` Jenny (``basis``:
# in base a cosa; ``how``: il criterio; ``limits``: quel che il codice controlla),
# ``time`` un'ora fissa, ``start`` appena si entra, ``place`` all'arrivo lì, ``watch``
# un controllo a cadenza fino a un momento. Il testo di ognuno è la frase ``t_<id>`` di
# ``says``.
#
# Un'uscita (``exits``): ``complete`` un oggetto (o tutti: ``"*"``) è completo; ``value``
# un campo ha quel valore; ``time`` un giorno (``days`` di scarto) a mezzanotte, o con
# ``exact`` l'ora scritta nel campo (``minutes`` di scarto); ``place`` l'arrivo lì;
# ``end`` la fine del giorno. ``to``: la tappa dopo (``next``), una precisa, o ``end``.

def _before(ref, minutes, only_if=None):
    return {"kind": "before", "ref": ref, "minutes": minutes, "only_if": only_if}


def _after(ref, minutes=0):
    return {"kind": "after", "ref": ref, "minutes": minutes, "only_if": None}


def _later_than(task):
    return {"kind": "task", "task": task}


def _is(ref, value):
    return {"ref": ref, "op": "is", "value": value}


def _not(ref, value):
    return {"ref": ref, "op": "not", "value": value}


OUT_BY, OUT_DEP, OUT_ARR = ("outbound", "by"), ("outbound", "departure"), ("outbound", "arrival")
RET_BY, RET_DEP, RET_ARR = ("return", "by"), ("return", "departure"), ("return", "arrival")
TR_BY, TR_DEP, TR_ARR = ("transfers", "by"), ("transfers", "departure"), ("transfers", "arrival")
FIRST_HOTEL = ("hotels", "address", "first")
LAST_SEE = ("days", "see", "last")


def _T(key, when, **more):  # noqa: N802
    return {"id": key, "when": when, "each": None, "basis": None, "how": "", "limits": [],
            "only_if": None, "place": None, "until": None, "every": 0, "within": 0,
            "time": None, "daily": False, "again": False, **more}


def _leaving(by, dep, wake, go):
    """I limiti dei momenti di una partenza: quanto prima, secondo il mezzo."""
    return ([_before(dep, 30), _before(dep, 60, _not(by, "car")),
             _before(dep, 180, _is(by, "plane"))],
            [_later_than(wake), *go, _before(dep, 0), _before(dep, 20, _not(by, "car")),
             _before(dep, 120, _is(by, "plane"))])


_OUT_WAKE, _OUT_GO = _leaving(OUT_BY, OUT_DEP, "wake_up", [])
_RET_WAKE, _RET_GO = _leaving(RET_BY, RET_DEP, "ret_wake", [_later_than("ret_go")])

STAGES = [
    {"key": "planning", "name": "Planning", "objects": ["travellers", "decide"],
     "exits": [{"kind": "complete", "object": "travellers"}]},
    {"key": "itinerary", "name": "Itinerary", "objects": ["days"],
     "exits": [{"kind": "complete", "object": "days"}]},
    {"key": "bookings", "name": "Bookings",
     "objects": ["outbound", "return", "hotels", "transfers", "costs"],
     "exits": [{"kind": "complete", "object": "*"}]},
    {"key": "ready", "name": "Getting ready", "objects": ["todo"],
     "tasks": [_T("next_open", "time", time="19:00", daily=True)],
     "exits": [{"kind": "complete", "object": "todo"},
               {"kind": "time", "date": OUT_DEP, "days": -2}]},
    {"key": "checkin", "name": "Check-in", "objects": ["checkin"],
     "only_if": _is(OUT_BY, "plane"), "asks_from": {"date": OUT_DEP, "days": -2},
     "tasks": [_T("check_in", "model", basis=OUT_DEP, again=True,
                  how="as soon as the carrier opens online check-in: usually between 24 and "
                      "48 hours before departure, count the hours from the departure")],
     "exits": [{"kind": "value", "only_if": _is(("checkin", "done"), "true")},
               {"kind": "time", "date": OUT_DEP, "exact": True, "minutes": -1080}]},
    {"key": "eve", "name": "The day before leaving", "objects": [],
     "tasks": [_T("recap", "model", basis=OUT_DEP, how="the evening before leaving")],
     "exits": [{"kind": "time", "date": OUT_DEP, "days": 0}]},
    {"key": "leaving", "name": "The day of leaving", "objects": [],
     "tasks": [
         _T("wake_up", "model", basis=OUT_DEP, limits=_OUT_WAKE,
            how="in time to get ready and reach the departure with the margin that means "
                "of transport needs"),
         _T("to_departure", "model", basis=OUT_DEP, limits=_OUT_GO,
            how="when it is time to leave home"),
         _T("gate", "watch", only_if=_is(OUT_BY, "plane"), every=30, until=OUT_DEP,
            within=180),
         _T("jet_lag", "place", only_if=_is(OUT_BY, "plane"), place=("outbound", "from_place")),
     ],
     "exits": [{"kind": "place", "place": ("outbound", "to_place")},
               {"kind": "time", "date": OUT_ARR, "exact": True, "minutes": 60}]},
    {"key": "arrived", "name": "Just arrived", "objects": [],
     "tasks": [_T("greet", "start"), _T("to_hotel", "start"),
               _T("at_hotel", "place", place=FIRST_HOTEL)],
     "exits": [{"kind": "place", "place": FIRST_HOTEL}, {"kind": "end"}]},
    {"key": "day", "name": "A day of the trip", "objects": [], "repeat": True,
     "tasks": [
         _T("day_wake", "model", basis=("@", "see"), how="in time for the first thing to see",
            limits=[_before(TR_DEP, 45), _before(TR_DEP, 120, _is(TR_BY, "plane"))]),
         _T("go", "model", each=("@", "see"), basis="$",
            how="when it is time to move towards that place",
            limits=[_later_than("day_wake"), _after(TR_ARR)]),
         _T("explain", "place", each=("@", "see"), place="$"),
         _T("evening", "model", basis="@", how="when the day is over",
            limits=[_later_than("day_wake"), _later_than("go")]),
     ],
     "exits": [{"kind": "time", "date": RET_DEP, "days": 0, "to": "return"},
               {"kind": "end"}]},
    {"key": "return", "name": "The day of the return", "objects": [],
     "tasks": [
         _T("ret_wake", "model", basis=RET_DEP, limits=_RET_WAKE,
            how="in time for what there is to do before leaving"),
         _T("ret_go", "model", each=LAST_SEE, basis="$", limits=[_later_than("ret_wake")],
            how="when it is time to move towards that place, leaving time to depart"),
         _T("ret_explain", "place", each=LAST_SEE, place="$"),
         _T("ret_departure", "model", basis=RET_DEP, limits=_RET_GO,
            how="when it is time to go, with the margin that means of transport needs"),
         _T("ret_gate", "watch", only_if=_is(RET_BY, "plane"), every=30, until=RET_DEP,
            within=180),
         _T("welcome_back", "place", place=("return", "to_place")),
     ],
     "exits": [{"kind": "place", "place": ("return", "to_place"), "to": "end"},
               {"kind": "time", "date": RET_ARR, "exact": True, "minutes": 60, "to": "end"}]},
]
for _stage in STAGES:
    for _name, _default in (("tasks", []), ("only_if", None), ("asks_from", None),
                            ("repeat", False)):
        _stage.setdefault(_name, _default)
    for _ex in _stage["exits"]:
        _ex.setdefault("to", "next")
STAGE = {s["key"]: s for s in STAGES}
TASK = {t["id"]: (s, t) for s in STAGES for t in s["tasks"]}
# La tappa di ogni oggetto: quella dove lo si chiede.
STAGE_OF = {o: s["key"] for s in STAGES for o in s["objects"]}
# Quel che una tappa chiede e che la chiude. Non la lista sempre aperta (le sue voci
# nascono quando capita) né i conti (li fa il codice).
ASKS = {s["key"]: [o for o in s["objects"] if not OBJECTS[o]["standing"]] for s in STAGES}

# Cosa fa Jenny a ogni momento: ``(etichetta per la notifica, il compito)``.
DOES = {
    "next_open": ("Next thing to sort out",
                  "Propose the next thing still open, among those to sort out or those to "
                  "decide. If the user says \"later\", ask again tomorrow."),
    "check_in": ("Online check-in",
                 "Remind the user to check in online and ask for the seats."),
    "recap": ("Recap before leaving",
              "Last recap: how to reach the place of departure, when to leave home, a check "
              "for strikes or trouble. Then get the user excited."),
    "wake_up": ("Wake-up", "Wake-up, with some excitement."),
    "to_departure": ("Time to go",
                     "Guide the user to the departure: how to get there and what to do "
                     "before boarding."),
    "gate": ("Gate and delays",
             "Look up the flight's gate and delays. Speak only if the gate or the time changes."),
    "jet_lag": ("At the departure",
                "Explain how to keep jet lag down: when to sleep on the flight."),
    "greet": ("Arrived", "Greet the user in the local language."),
    "to_hotel": ("To the hotel", "Guide the user to the hotel."),
    "at_hotel": ("At the hotel",
                 "Depending on the time: say goodnight, or start the day, or say where to eat "
                 "something."),
    "day_wake": ("Wake-up",
                 "Wake-up: a recap of what there is to do today, strikes, weather, trouble. "
                 "If something is still to decide today, say it."),
    "go": ("Go here", "Say how to get there: go here."),
    "explain": ("You are here", "Explain the place."),
    "evening": ("End of the day", "End of the evening: ask for the diary and the photos."),
    "ret_wake": ("Wake-up",
                 "Wake-up: a recap of today and of the way back, strikes, weather, trouble. "
                 "If something is still to decide today, say it."),
    "ret_go": ("Go here", "Say how to get there: go here."),
    "ret_explain": ("You are here", "Explain the place."),
    "ret_departure": ("Time to go back",
                      "Guide the user to the return departure: how to get there and what to "
                      "do before boarding."),
    "ret_gate": ("Gate and delays",
                 "Look up the flight's gate and delays. Speak only if the gate or the time "
                 "changes."),
    "welcome_back": ("Welcome back",
                     "Welcome back: ask for the final diary and the best photos of the trip."),
}


def does(task, each=None):
    return DOES[task][1] + (" [%s]" % each if each else "")
