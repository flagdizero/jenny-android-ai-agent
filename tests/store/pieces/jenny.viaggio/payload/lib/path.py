"""Il percorso che il quaderno mostra all'utente, e le schedine sulla bacheca.

Le tappe sono quelle di ``shape.STAGES``; qui stanno solo i nomi per l'utente (in due
lingue: li legge la casa, non Jenny), le schedine di ogni tappa e la tappa scelta a mano
dal foglio del percorso (``go_to``). Quale tappa è adesso lo dice ``book.run``.
"""

from .book import OVER
from .shape import STAGE, STAGES

NAMES = {
    "planning": {"it": "Chi parte", "en": "Who travels"},
    "itinerary": {"it": "Itinerario", "en": "Itinerary"},
    "bookings": {"it": "Prenotazioni", "en": "Bookings"},
    "ready": {"it": "Tutto pronto", "en": "All set"},
    "checkin": {"it": "Check-in", "en": "Check-in"},
    "eve": {"it": "La vigilia", "en": "The day before"},
    "leaving": {"it": "Si parte", "en": "Leaving"},
    "arrived": {"it": "Appena arrivati", "en": "Just arrived"},
    "day": {"it": "In viaggio", "en": "On the trip"},
    "return": {"it": "Il rientro", "en": "The way back"},
}

# Le schedine di ogni tappa: gli id dei ``components`` di ``app.json``.
COMPONENTS = {
    "planning": ["chi"],
    "itinerary": ["itinerario"],
    "bookings": ["prenotazioni"],
    "ready": ["preparativi"],
    "checkin": ["prenotazioni"],
    "eve": ["preparativi"],
    "leaving": ["prenotazioni"],
    "arrived": ["oggi"],
    "day": ["oggi"],
    "return": ["rientro"],
}

_DAY = {"it": "Giorno %d", "en": "Day %d"}
_STEP = {"it": "giorno %d di %d", "en": "day %d of %d"}

# Le frasi di un no a una tappa scelta a mano: le legge l'utente sotto la tappa.
REFUSE = {
    "unknown": {"it": "Questa tappa non c'è.", "en": "There is no such stage."},
    "no_days": {"it": "Non ci sono ancora giorni: prima l'itinerario.",
                "en": "There are no days yet: the itinerary comes first."},
    "here": {"it": "Il viaggio è già qui.", "en": "The trip is already here."},
    "off": {"it": "Questa tappa non serve per questo viaggio.",
            "en": "This stage is not needed for this trip."},
}


def say(key, language):
    texts = REFUSE[key]
    return texts.get(language) or texts["en"]


def _days(book):
    return book.view("days")


def _copy_name(day):
    town = day.get("town")
    if isinstance(town, str) and town.strip():
        return "%d · %s" % (day["n"], town.strip()[:30])
    return {k: v % day["n"] for k, v in _DAY.items()}


def path(book):
    """``path`` per il nocciolo: le tappe, dov'è il viaggio, e il giorno di adesso."""
    over = book.run["status"] == OVER or book.run["stage"] is None
    days = _days(book)
    phases = []
    for stage in STAGES:
        phase = {"id": stage["key"], "name": NAMES[stage["key"]],
                 "components": COMPONENTS[stage["key"]]}
        if not book.applies(stage) or (stage["repeat"] and not days):
            phase["reachable"] = False
        if stage["repeat"]:
            phase["copies"] = [{"id": str(d["n"]), "name": _copy_name(d)} for d in days[:40]]
        phases.append(phase)
    key = book.run["stage"] or STAGES[-1]["key"]
    now = {"id": key}
    out = {"status": "done" if over else "active", "phases": phases, "now": now}
    number = book.run["copy"]
    if STAGE[key]["repeat"] and number is not None and number < len(days[:40]):
        now["copy"] = str(number + 1)
        out["step"] = {k: v % (number + 1, len(days)) for k, v in _STEP.items()}
    return out


def show(book):
    """Le schedine sulla bacheca adesso: quella della tappa per prima, poi quelle delle
    tappe già passate, dalla più vicina (chi parte, l'itinerario: si guardano per tutto
    il viaggio). Una tappa che per questo viaggio non serve non ne lascia. A viaggio
    finito, quelle di tutte le sue tappe."""
    keys = [s["key"] for s in STAGES if book.applies(s)]
    here = book.run["stage"]
    if book.run["status"] != OVER and here is not None:
        before = keys[:keys.index(here)] if here in keys else []
        keys = [here] + before[::-1]
    out = []
    for key in keys:
        out += [c for c in COMPONENTS[key] if c not in out]
    return out
