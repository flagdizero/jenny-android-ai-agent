"""I numeri del corso dai dati dell'app: le stesse regole di ``app/srs.js``."""
from datetime import date, timedelta

STEPS = ("incontro", "parole", "lettura", "scena")  # i passi di una lezione, in ordine
STATE = ("placement", "progress", "opened", "reads", "trials", "mine", "errors", "language")
# Il passo come lo legge chi studia, nella lingua scelta per il quaderno (gli stessi nomi
# dello schermo, ``app/strings.js``); i codici restano quelli qui sopra.
STEP_NAMES = {
    "it": {"incontro": "incontro", "parole": "parole", "lettura": "lettura", "scena": "scena",
           "inizio": "inizio", "fine": "fine"},
    "id": {"incontro": "perkenalan", "parole": "kosakata", "lettura": "bacaan",
           "scena": "bermain peran", "inizio": "mulai", "fine": "selesai"},
    "en": {"incontro": "introduction", "parole": "words", "lettura": "reading",
           "scena": "role-play", "inizio": "start", "fine": "done"},
    "fr": {"incontro": "présentation", "parole": "mots", "lettura": "lecture",
           "scena": "jeu de rôle", "inizio": "début", "fine": "fin"},
    "es": {"incontro": "presentación", "parole": "palabras", "lettura": "lectura",
           "scena": "juego de rol", "inizio": "inicio", "fine": "fin"},
}


def _h(text):
    h = 0
    for ch in str(text):
        h = (h * 31 + ord(ch)) % 1000003
    return h


def _day(text, plus=0):
    return (date.fromisoformat(text) + timedelta(days=plus)).isoformat()


def course(day, words, units, d):
    place = d["placement"]
    upto = max([int(r.get("upto") or 0) for r in place] or [-1])
    at = max([str(r.get("ts") or "")[:10] for r in place] or ["2026-01-01"])
    prog = {p["id"]: p for p in d["progress"]}
    unit_of = {i: u["n"] for u in units for i in u.get("words") or []}

    def eff(wid):
        if wid in prog:
            return prog[wid]
        if unit_of.get(wid, 999) <= upto:
            off = 4 + _h(wid) % 28
            return {"rb": 3, "rd": _day(at, off), "pb": 3, "pd": _day(at, off + 2)}
        return None

    opened = {int(r.get("n") or 0) for r in d["opened"]}
    read = {r.get("text") for r in d["reads"]
            if float(r.get("score") or 0) * 2 >= float(r.get("total") or 1)}
    tried = {int(r.get("n") or 0) for r in d["trials"] if r.get("ok") in (True, "true")}
    info = {}
    for u in units:
        ws = u.get("words") or []
        learned = sum(1 for i in ws if eff(i) is not None) / (len(ws) or 1)
        texts = u.get("texts") or []
        done = {"incontro": u["n"] in opened or u["n"] <= upto,
                "parole": learned >= 1 or not ws,
                "lettura": all(t in read for t in texts),
                "scena": u["n"] in tried}
        info[u["n"]] = (learned, done, u["n"] <= upto or all(done.values()))
    through = 0
    for u in units:
        if not info[u["n"]][2]:
            break
        through = u["n"]
    last = units[-1]["n"] if units else 0
    started = upto >= 0 or bool(opened)
    n = min(through + 1, last) if started else 0
    step, learned = ("fine", 1.0) if started else ("inizio", 0.0)
    if n in info and not info[n][2]:
        learned, done, _p = info[n]
        step = next(s for s in STEPS if not done[s])
    due = 0
    for w in words + d["mine"] + d["errors"]:
        p = eff(w["id"])
        if p is None:
            continue
        due += p["rd"] <= day
        due += p["rb"] >= 1 and p["pd"] <= day
    known = sum(1 for w in words if (eff(w["id"]) or {"rb": 0})["rb"] >= 2)
    lang = next((str(r.get("code")) for r in d["language"] if r.get("id") == "language"), "it")
    names = STEP_NAMES.get(lang) or STEP_NAMES["it"]
    return {"due": due, "known": known, "unit_n": n, "step": names.get(step, step),
            "code": step, "language": lang if lang in STEP_NAMES else "it", "last": last,
            "unit_learned": round(learned * 100),
            "passed_through": through}
