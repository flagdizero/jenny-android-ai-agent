"""Le sezioni di una pagina: trovarne una per titolo, sostituirne il corpo, spostarle.

Per ``page`` (``agent/tools/page.py``), che non riscrive mai una pagina intera:
sostituisce il corpo di **una** sezione, o ne sposta alcune **alla lettera** in
una pagina nuova. Qui c'è solo il testo: niente file, niente recinti.

Una sezione è un titolo markdown (``#``…``######``) e ciò che lo segue fino al
prossimo titolo dello stesso livello o più alto. Per il titolo di primo livello
— quello della pagina — la sezione è solo l'introduzione, fino al primo titolo
qualunque: altrimenti «sostituisci la sezione col titolo della pagina» sarebbe
una riscrittura intera travestita. I titoli dentro un blocco di codice non
contano, e l'intestazione YAML non è corpo.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from jenny.utils.wiki_paths import FRONTMATTER_RE, fold

__all__ = [
    "Section",
    "append_section",
    "SectionNotFoundError",
    "find_section",
    "headings",
    "replace_section",
    "sections",
    "take_sections",
]

_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})")


@dataclass(frozen=True)
class Section:
    level: int
    title: str
    # Indici di riga nel testo intero: il titolo, la prima riga del corpo, la
    # prima riga che non è più della sezione.
    start: int
    body_start: int
    end: int


class SectionNotFoundError(LookupError):
    """Nessuna sezione con quel titolo; ``near`` sono i titoli che gli somigliano."""

    def __init__(self, heading: str, near: list[str]) -> None:
        super().__init__(heading)
        self.heading = heading
        self.near = near


def _key(title: str) -> str:
    return " ".join(fold(title).replace("*", "").replace("`", "").split())


def sections(text: str) -> list[Section]:
    """Le sezioni di *text*, nell'ordine in cui compaiono."""
    lines = text.split("\n")
    first = 0
    front = FRONTMATTER_RE.match(text)
    if front:
        first = text[: front.end()].count("\n")
    found: list[tuple[int, int, str]] = []
    fence = ""
    for i in range(first, len(lines)):
        opened = _FENCE.match(lines[i])
        if opened:
            mark = opened.group(1)[0]
            if not fence:
                fence = mark
            elif mark == fence:
                fence = ""
            continue
        if fence:
            continue
        hit = _HEADING.match(lines[i])
        if hit:
            found.append((i, len(hit.group(1)), hit.group(2).strip()))
    out: list[Section] = []
    for n, (line, level, title) in enumerate(found):
        end = len(lines)
        for later, later_level, _ in found[n + 1:]:
            if level == 1 or later_level <= level:
                end = later
                break
        out.append(Section(level=level, title=title, start=line, body_start=line + 1, end=end))
    return out


def headings(text: str) -> list[str]:
    return [section.title for section in sections(text)]


def find_section(text: str, heading: str) -> Section:
    """La sezione col titolo *heading* (a meno di maiuscole, accenti e ``#``).

    Due sezioni con lo stesso titolo: la prima. Nessuna: :class:`SectionNotFoundError`
    con i titoli che contengono le stesse parole, per chi ha sbagliato di poco.
    """
    wanted = _key(heading.lstrip("#").strip())
    every = sections(text)
    for section in every:
        if _key(section.title) == wanted:
            return section
    words = set(wanted.split())
    near = [s.title for s in every if words and words & set(_key(s.title).split())]
    raise SectionNotFoundError(heading, near)


def _clean_body(new_body: str, title: str) -> list[str]:
    """Il corpo nuovo, senza il titolo se chi scrive l'ha ripetuto in testa."""
    rows = new_body.strip("\n").split("\n")
    if rows:
        hit = _HEADING.match(rows[0])
        if hit and _key(hit.group(2)) == _key(title):
            rows = rows[1:]
    while rows and not rows[0].strip():
        rows = rows[1:]
    return rows


def replace_section(text: str, heading: str, new_body: str) -> tuple[str, str]:
    """*text* col corpo della sezione *heading* sostituito; torna anche il corpo di prima.

    Il titolo resta com'è scritto. Tutto il resto della pagina — intestazione,
    altre sezioni, ciò che segue — non si tocca di un byte.
    """
    section = find_section(text, heading)
    lines = text.split("\n")
    old = "\n".join(lines[section.body_start:section.end]).strip("\n")
    body = _clean_body(new_body, section.title)
    tail = lines[section.end:]
    block = ["", *body, ""] if body else [""]
    # In fondo alla pagina non resta una riga vuota in più: il file finisce con
    # un solo a capo, come prima.
    if not any(row.strip() for row in tail):
        block = ["", *body] if body else []
        tail = [""] if text.endswith("\n") else []
    return "\n".join([*lines[:section.body_start], *block, *tail]), old


def append_section(text: str, heading: str, body: str, *, level: int = 2) -> str:
    """*text* con una sezione nuova in fondo."""
    rows = _clean_body(body, heading)
    base = text.rstrip("\n")
    block = "\n".join([f"{'#' * level} {heading.lstrip('#').strip()}", "", *rows]).rstrip("\n")
    return (f"{base}\n\n" if base.strip() else "") + block + "\n"


def take_sections(text: str, wanted: list[str]) -> tuple[str, str, list[str]]:
    """Toglie da *text* le sezioni *wanted* e le restituisce **alla lettera**.

    Torna ``(ciò che resta, le sezioni tolte una dopo l'altra, i titoli non
    trovati)``. I byte delle sezioni li sposta questa funzione: nessuno li
    riscrive, quindi nessun nome o numero può cadere per strada.
    """
    lines = text.split("\n")
    taken: list[Section] = []
    missing: list[str] = []
    for heading in wanted:
        try:
            section = find_section(text, heading)
        except SectionNotFoundError:
            missing.append(heading)
            continue
        if section.level == 1:
            # Il titolo della pagina non si sposta: la pagina resterebbe senza.
            missing.append(heading)
            continue
        if not any(s.start <= section.start < s.end for s in taken):
            taken.append(section)
    taken.sort(key=lambda s: s.start)
    moved: list[str] = []
    drop: set[int] = set()
    for section in taken:
        moved.append("\n".join(lines[section.start:section.end]).strip("\n"))
        drop.update(range(section.start, section.end))
    rest = [row for i, row in enumerate(lines) if i not in drop]
    return _tidy("\n".join(rest), text), "\n\n".join(moved), missing


def _tidy(rest: str, original: str) -> str:
    """Via le righe vuote in fila lasciate da una sezione tolta."""
    out = re.sub(r"\n{3,}", "\n\n", rest).rstrip("\n")
    return out + "\n" if original.endswith("\n") or out else out
