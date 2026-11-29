"""Le righe datate in fondo a una pagina: note prese, non ancora scritte in bella.

Una nota (``agent/tools/note.py``) che riguarda una pagina compare subito in
fondo a quella pagina, come riga datata scritta dal codice. Resta lì finché chi
riscrive la sezione giusta non la integra (``page replace_section settles=…``, o
Dream alla chiusura): «non ancora integrata» è una domanda a cui risponde il
file, senza un cursore a parte.

Il blocco è aperto da un **segno fisso**, e non da un titolo: una pagina è nella
lingua dell'utente, e un titolo si può prendere di mira per nome con uno
strumento che sostituisce le sezioni — il blocco è del codice. Tutto ciò che
sta dopo il segno è il blocco; il corpo della pagina è ciò che sta prima.
"""

from __future__ import annotations

from datetime import datetime

__all__ = [
    "NOTES_MARKER",
    "add_note",
    "format_note",
    "page_body",
    "pending_notes",
    "settle_notes",
    "split_notes",
    "with_body",
]

NOTES_MARKER = "<!-- jenny:notes -->"


def format_note(stamp: datetime, line: str) -> str:
    """``- 2026-11-26 14:05 — [said] testo``: una riga, senza a capo."""
    return f"- {stamp.strftime('%Y-%m-%d %H:%M')} — {' '.join(line.split())}"


def split_notes(text: str) -> tuple[str, list[str]]:
    """Il corpo della pagina e le righe del blocco, nell'ordine in cui stanno.

    Il corpo torna com'è scritto fino al segno, senza le righe vuote che lo
    separano dal blocco. Una pagina senza segno è tutta corpo.
    """
    head, marker, tail = text.partition(NOTES_MARKER)
    if not marker:
        return text, []
    notes = [line.rstrip() for line in tail.splitlines() if line.strip()]
    return head.rstrip("\n") + ("\n" if head.strip() else ""), notes


def page_body(text: str) -> str:
    return split_notes(text)[0]


def pending_notes(text: str) -> list[str]:
    return split_notes(text)[1]


def _join(body: str, notes: list[str]) -> str:
    if not notes:
        return body
    block = "\n".join([NOTES_MARKER, *notes]) + "\n"
    return f"{body.rstrip(chr(10))}\n\n{block}" if body.strip() else block


def with_body(text: str, body: str) -> str:
    """*text* col corpo sostituito da *body*, e le sue note lasciate dove sono."""
    return _join(body, split_notes(text)[1])


def add_note(text: str, note: str) -> str:
    """*text* con *note* aggiunta in fondo al blocco (che nasce se non c'è)."""
    body, notes = split_notes(text)
    return _join(body, [*notes, note.rstrip()])


def settle_notes(text: str, numbers: list[int]) -> tuple[str, list[str]]:
    """*text* senza le righe *numbers* (da 1, come si mostrano); torna anche quelle tolte.

    Un numero che non c'è si ignora: chi integra tre note e ne nomina quattro
    non deve vedersi rifiutare le tre. Tolta l'ultima, sparisce anche il segno.
    """
    body, notes = split_notes(text)
    wanted = {n for n in numbers if 1 <= n <= len(notes)}
    if not wanted:
        return text, []
    gone = [note for i, note in enumerate(notes, 1) if i in wanted]
    kept = [note for i, note in enumerate(notes, 1) if i not in wanted]
    return _join(body, kept), gone
