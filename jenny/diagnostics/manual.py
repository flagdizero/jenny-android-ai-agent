"""Leggere il manuale (``jenny/manual``): l'indice, una pagina, una ricerca.

Sul telefono i file stanno nell'APK e una cartella del pacchetto non si elenca:
l'elenco delle pagine è l'indice stesso (``- sezione/nome — titolo``), generato con le
pagine da ``scripts/build_manual.py``. Le pagine non cambiano mentre Jenny gira, e
si tengono in memoria dopo la prima lettura.
"""

from __future__ import annotations

import re
from functools import lru_cache

PACKAGE = "jenny.manual"
INDEX = "index.md"
MAPS = "maps"
GUIDE = "guide"

_ROW = re.compile(r"^- ([a-z]+/[\w.-]+) — (.+)$")
_WORD = re.compile(r"[\w.-]{2,}", re.UNICODE)


def _read(rel: str) -> str | None:
    from jenny.utils.android_assets import read_asset

    data = read_asset(PACKAGE, rel)
    return data.decode("utf-8") if data is not None else None


@lru_cache(maxsize=1)
def index() -> str:
    return _read(INDEX) or ""


@lru_cache(maxsize=1)
def pages() -> tuple[tuple[str, str], ...]:
    """``(nome, titolo)`` di ogni pagina, nell'ordine dell'indice."""
    rows = []
    for line in index().splitlines():
        match = _ROW.match(line.strip())
        if match:
            rows.append((match.group(1), match.group(2).strip()))
    return tuple(rows)


def normalize(name: str) -> str:
    """``using/scheduling``, ``guide/using/scheduling.md``, ``(page x#y)`` → il nome."""
    name = name.strip().strip("[]()").strip()
    if name.startswith("page "):
        name = name[5:]
    name = name.split("#", 1)[0].strip().strip("/")
    if name.endswith(".md"):
        name = name[:-3]
    if name.startswith(GUIDE + "/"):
        name = name[len(GUIDE) + 1:]
    return name


def _rel(name: str) -> str:
    return f"{name}.md" if name.startswith(MAPS + "/") else f"{GUIDE}/{name}.md"


@lru_cache(maxsize=128)
def page(name: str) -> str | None:
    """Il testo della pagina *name*, o ``None`` se non è nell'indice."""
    name = normalize(name)
    if name not in {n for n, _t in pages()}:
        return None
    return _read(_rel(name))


def _words(text: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(text)]


def search(query: str, *, limit: int = 8, snippets: int = 3) -> list[dict]:
    """Le pagine che contengono le parole di *query*, dalla più pertinente.

    Conta quante parole diverse ha la pagina (prima), poi quante volte compaiono;
    una parola nel titolo vale di più. Per ogni pagina, le righe che ne hanno di più.
    """
    wanted = list(dict.fromkeys(_words(query)))
    if not wanted:
        return []
    found = []
    for name, title in pages():
        text = page(name) or ""
        low = text.lower()
        present = [w for w in wanted if w in low]
        if not present:
            continue
        hits = sum(low.count(w) for w in present)
        in_title = sum(1 for w in wanted if w in title.lower() or w in name.lower())
        lines = []
        for number, line in enumerate(text.splitlines(), 1):
            lower = line.lower()
            score = sum(1 for w in present if w in lower)
            if score:
                lines.append((score, number, line.strip()))
        lines.sort(key=lambda row: (-row[0], row[1]))
        found.append({
            "name": name,
            "title": title,
            "score": (len(present) + in_title, in_title, hits),
            "lines": [(n, line) for _s, n, line in lines[:snippets]],
        })
    found.sort(key=lambda row: row["score"], reverse=True)
    return found[:limit]


def reset_cache() -> None:
    index.cache_clear()
    pages.cache_clear()
    page.cache_clear()
