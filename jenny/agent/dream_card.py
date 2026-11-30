"""La scheda di un riordino che ha tolto qualcosa: cosa, con le sue parole.

Un passaggio di Dream partito da solo parla solo quando serve l'utente
(``dream.Outcome.needs_the_user``). Quando una riscrittura ha fatto cadere nomi o
numeri (``Outcome.lost``), in chat non arriva più una frase con un elenco di
parole staccate dal loro posto («non ci sono più: 3, Ada»), che l'utente non sa
leggere, ma una scheda che la casa disegna (``agent_ui.dream_lost``,
``shared/lost-card.js``) e che il codice costruisce qui:

- **le parti sparite**, con le loro parole: un titolo tolto con l'inizio del suo
  testo, o una frase. Vengono dalla differenza riga per riga fra il testo di prima
  (quello che il registro del turno ha salvato) e la pagina dopo. Una riga che c'è
  ancora altrove — una nota scritta nella sua sezione — non è sparita, e una parte
  conta solo se dentro c'è un nome o un numero caduto: lo stesso criterio che fa
  parlare il passaggio (``anchors.delta``), così la scheda non elenca le frasi
  solo riscritte;
- **«Prima e dopo»** (:func:`compare`, servito da ``turn.compare``): la pagina
  com'era, con segnato quel che adesso non c'è, e i tratti uguali accorciati.

Il testo del messaggio resta ``dream.describe``: è il ripiego per chi la scheda
non la disegna, ed è quel che Jenny rilegge nella sua cronologia.
"""

from __future__ import annotations

import difflib
import re
import time
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.agent import anchors
from jenny.utils.page_notes import NOTES_MARKER

#: La chiave della scheda in ``agent_ui``. Sta nel verbale: non cambia senza
#: una migrazione.
CARD_KEY = "dream_lost"

#: Quante parti per pagina viaggiano con la scheda; le altre si contano. La casa
#: ne mostra tre in tutto, e il resto è in «Prima e dopo».
MAX_ITEMS = 12
#: Quante pagine in «Prima e dopo»: un passaggio non ne scrive di più.
MAX_PAGES = 5
#: Quante righe per pagina in «Prima e dopo»; oltre, la vista si ferma.
MAX_ROWS = 200
#: Le righe uguali tenute intorno a una sparita, perché si capisca dov'era.
CONTEXT = 1
_HEAD_CHARS = 140
_EX_CHARS = 160
_GAP_HEADINGS = 3
# Sotto questa lunghezza una riga non si cerca dentro il testo di dopo: «Piantati.»
# si troverebbe per caso in un'altra frase.
_INSIDE_CHARS = 16
# Quanto deve somigliare a una riga di dopo una riga riscritta, e da quante lettere
# una parola conta per dire che una nota è stata scritta nella pagina.
_REWRITTEN = 0.6
_WORD_CHARS = 4

_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+")
# Il trattino di una voce, l'ora di una nota in fondo alla pagina e il suo segno
# (``- 2026-11-26 18:02 — [said] testo``): per chi legge contano le parole.
_LEAD_RE = re.compile(
    r"^\s*(?:[-*+•>]\s+)?(?:\d{4}-\d{2}-\d{2}\s+)?(?:\d{1,2}:\d{2}\s+—\s+)?(?:\[[a-z]+\]\s+)?")
_WIKILINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_EMPHASIS_RE = re.compile(r"(\*\*|__|\*|`)(?=\S)(.+?)(?<=\S)\1")


def plain(line: str) -> str:
    """La riga come la legge una persona: senza ``#``, trattini, ore e markdown."""
    text = _HEADING_RE.sub("", line)
    text = _LEAD_RE.sub("", text)
    text = _WIKILINK_RE.sub(lambda m: m.group(2) or m.group(1), text)
    text = _LINK_RE.sub(r"\1", text)
    text = _EMPHASIS_RE.sub(r"\2", text)
    return " ".join(text.split())


def _level(line: str) -> int:
    match = _HEADING_RE.match(line)
    return len(match.group(1)) if match else 0


def _blank(line: str) -> bool:
    """Una riga che non dice niente: vuota, un commento del codice, un separatore."""
    text = line.strip()
    return not text or text.startswith("<!--") or set(text) <= set("-*_ ")


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _notes_from(lines: list[str]) -> int:
    """Dove cominciano le note in attesa (``<!-- jenny:notes -->``), o la fine."""
    return next((i for i, line in enumerate(lines) if line.strip() == NOTES_MARKER), len(lines))


def _content_words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", text.casefold()) if len(w) >= _WORD_CHARS}


def _gone(before: list[str], after: list[str]) -> list[bool]:
    """Per ogni riga di prima: se adesso non c'è più, né lì né altrove.

    Una riga c'è ancora se è uguale a una riga di dopo, o — se è abbastanza lunga
    da non trovarsi per caso — se sta dentro il testo di dopo: è il caso di una
    nota in fondo alla pagina che il riordino ha scritto dentro una frase della
    sua sezione («Annaffiare ogni dieci giorni. Rinvasato nel vaso da 30 cm.»).

    C'è ancora anche, se non ha perso nessun nome né numero (``anchors.delta``),
    una riga **riscritta** — somiglia a una riga di dopo — e una **nota in
    attesa** di cui almeno metà delle parole stanno nella pagina di dopo: il
    riordino la scrive con parole sue dentro una frase («Soffritto lento con un
    chiodo di garofano…»). Il 30/11/2026, su jenny_s22, «Prima e dopo» segnava in
    rosso tutte e due, come se fossero perse.
    """
    old = [plain(line) for line in before]
    new = [plain(line) for line in after]
    lines = {text.casefold() for text in new if text}
    body = "\n".join(new).casefold()
    words = _content_words(body)
    notes = _notes_from(before)

    def kept_anchors(text: str) -> bool:
        return not anchors.delta(text, body)[0]

    def rewritten(i: int) -> bool:
        if i >= notes:
            mine = _content_words(old[i])
            return bool(mine) and len(mine & words) * 2 >= len(mine)
        return any(difflib.SequenceMatcher(None, old[i].casefold(), x.casefold()).ratio()
                   >= _REWRITTEN for x in new if x)

    def still(i: int) -> bool:
        text = old[i].casefold().rstrip(" .;:")
        if old[i].casefold() in lines:
            return True
        if _level(before[i]):
            return False
        if len(text) < _INSIDE_CHARS:
            return False
        return text in body or (rewritten(i) and kept_anchors(old[i]))

    gone = [False] * len(before)
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for tag, i1, i2, _, _ in matcher.get_opcodes():
        if tag in ("delete", "replace"):
            for i in range(i1, i2):
                gone[i] = not _blank(before[i]) and not still(i)
    return gone


def _blocks(lines: list[str], gone: list[bool]) -> list[list[int]]:
    """Le righe sparite, raccolte in parti.

    Una riga vuota non spezza una parte; una riga rimasta sì. Un titolo sparito
    apre una parte, che tiene le sue sottosezioni sparite con lei: un titolo dello
    stesso livello o più in alto ne apre un'altra.
    """
    blocks: list[list[int]] = []
    current: list[int] = []
    opened = 0
    for i, line in enumerate(lines):
        if not gone[i]:
            if not _blank(line) and current:
                blocks.append(current)
                current, opened = [], 0
            continue
        level = _level(line)
        if level and current and (not opened or level <= opened):
            blocks.append(current)
            current, opened = [], 0
        if level and not current:
            opened = level
        current.append(i)
    if current:
        blocks.append(current)
    return blocks


def _item(lines: list[str], keys: frozenset[str]) -> dict[str, str]:
    """Una parte sparita per la scheda: il titolo e l'inizio del testo, o la frase.

    Di una parte senza titolo si mostrano le righe che portavano via un nome o un
    numero: un paragrafo vicino, sparito ma solo riscritto, non è la notizia.
    Di una sezione, l'inizio del testo che ne portava uno, o il primo.
    """
    def hit(line: str) -> bool:
        return bool(anchors.words(line) & keys)

    if _level(lines[0]):
        body = [x for x in lines[1:] if not _blank(x) and not _level(x)]
        first = next((x for x in body if hit(x)), body[0] if body else "")
        item = {"kind": "section", "head": _clip(plain(lines[0]), _HEAD_CHARS)}
        if first:
            item["ex"] = _clip(plain(first), _EX_CHARS)
        return item
    shown = [x for x in lines if not _blank(x) and hit(x)] or [x for x in lines if not _blank(x)]
    return {"kind": "text", "head": _clip(" ".join(plain(x) for x in shown), _HEAD_CHARS)}


def _whole_section(lines: list[str], block: list[int]) -> bool:
    """Una sezione tolta col suo testo: conta anche senza un nome o un numero.

    Quando la scheda c'è (è caduto un nome altrove), dire «ho tolto una parte»
    e tacere la sezione intera che non c'è più è contare male. Un titolo solo,
    col testo rimasto sotto un altro titolo, non è una perdita.
    """
    return bool(_level(lines[block[0]])) and any(
        not _level(lines[i]) and not _blank(lines[i]) for i in block[1:])


def lost_parts(before: str, after: str, dropped: Iterable[str]) -> dict[str, Any]:
    """Le parti di *before* sparite in *after* che portavano via un'ancora di
    *dropped*, e le sezioni tolte intere (:func:`_whole_section`).

    ``{"items": [{"kind": "section"|"text"|"names", "head", "ex"?}], "more": n}``.
    Un'ancora caduta senza una riga sparita intorno (una parola tolta da una frase
    rimasta quasi uguale) va in una voce ``names`` con le parole com'erano scritte.
    """
    keys = frozenset(dropped)
    if not keys:
        return {"items": [], "more": 0}
    lines = before.splitlines()
    gone = _gone(lines, after.splitlines())
    items: list[dict[str, str]] = []
    covered: set[str] = set()
    for block in _blocks(lines, gone):
        hit = anchors.words("\n".join(lines[i] for i in block)) & keys
        if hit or _whole_section(lines, block):
            covered |= hit
            items.append(_item([lines[i] for i in block], keys))
    rest = keys - covered
    if rest:
        forms = anchors.surface_forms([before])
        items.append({"kind": "names",
                      "head": ", ".join(sorted(forms.get(k, k) for k in rest))})
    return {"items": items[:MAX_ITEMS], "more": max(0, len(items) - MAX_ITEMS)}


def card(place_id: str, turn: str, lost: Mapping[str, tuple[str, ...]],
         parts: Mapping[str, Mapping[str, Any]], tell: str = "") -> dict[str, Any] | None:
    """La scheda di un passaggio che ha perso qualcosa, o ``None`` se non ha perso niente."""
    if not lost:
        return None
    pages: list[dict[str, Any]] = []
    for title, names in lost.items():
        part = parts.get(title) or {}
        items = list(part.get("items") or ()) or [{"kind": "names", "head": ", ".join(names)}]
        pages.append({"title": title, "items": items, "more": int(part.get("more") or 0)})
    out: dict[str, Any] = {"turn": turn, "place": place_id, "at": int(time.time() * 1000),
                           "pages": pages}
    if tell:
        out["tell"] = tell
    return out


# ── «Prima e dopo» ───────────────────────────────────────────────────────────


def view(before: str, after: str) -> list[dict[str, Any]]:
    """La pagina com'era, con segnato quel che non c'è più.

    Righe ``{"text", "gone", "h"}``; i tratti uguali lontani da una riga sparita
    diventano una riga ``{"gap": [titoli]}``, con i titoli che saltano perché si
    capisca dove si è. Vuota se non manca niente.
    """
    lines = before.splitlines()
    gone = _gone(lines, after.splitlines())
    if not any(gone):
        return []
    shown: set[int] = set()
    for i, out in enumerate(gone):
        if out:
            shown.update(range(max(0, i - CONTEXT), min(len(lines), i + CONTEXT + 1)))
    rows: list[dict[str, Any]] = []
    skipped: list[str] = []
    for i, line in enumerate(lines):
        if _blank(line):
            continue
        if i not in shown:
            if _level(line):
                skipped.append(plain(line))
            if not rows or "gap" not in rows[-1]:
                rows.append({"gap": []})
            continue
        if rows and "gap" in rows[-1]:
            rows[-1]["gap"] = skipped[:_GAP_HEADINGS]
            skipped = []
        rows.append({"text": plain(line), "gone": gone[i], "h": bool(_level(line))})
        if len(rows) >= MAX_ROWS:
            break
    if rows and "gap" in rows[-1]:
        rows[-1]["gap"] = skipped[:_GAP_HEADINGS]
    return rows


def compare(root: Path, turn: str) -> list[dict[str, Any]]:
    """«Prima e dopo» delle pagine che il turno *turn* ha cambiato.

    Il prima è il contenuto che il registro del turno ha salvato alla prima
    scrittura; il dopo è la pagina com'è adesso — se l'utente l'ha ritoccata,
    o il riordino è stato disfatto, la vista lo dice. Solo le pagine di un posto
    (``wiki/``), e solo quelle a cui manca qualcosa.
    """
    from jenny.agent.tools.place_files import page_title
    from jenny.agent.turn_work import turn_journal_key
    from jenny.agent.write_journal import journal_for
    from jenny.session.places import place_of_path

    root = Path(root)
    journal = journal_for(root, turn_journal_key(turn))
    first: dict[str, Any] = {}
    for entry in journal.entries():
        first.setdefault(str(entry.get("path") or ""), entry.get("before"))
    pages: list[dict[str, Any]] = []
    for rel, sha in first.items():
        if len(pages) >= MAX_PAGES:
            break
        if not rel.endswith(".md") or not isinstance(sha, str):
            continue
        path = (root / rel).resolve()
        place = place_of_path(root, path)
        if place is None or place.pages_dir.resolve() not in path.parents:
            continue
        raw = journal.saved_content(sha)
        if raw is None:
            continue
        try:
            before = raw.decode("utf-8")
            after = path.read_text(encoding="utf-8") if path.is_file() else ""
        except (OSError, UnicodeDecodeError):
            logger.opt(exception=True).debug("dream card: {} not compared", rel)
            continue
        rows = view(before, after)
        if not rows:
            continue
        try:
            title = page_title(place.root, path)
        except Exception:  # noqa: BLE001 — il nome del file basta
            title = path.stem
        pages.append({"title": title, "rows": rows})
    return pages
