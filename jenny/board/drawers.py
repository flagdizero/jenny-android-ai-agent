"""Il cassetto di una scheda: come si compone, e quando è da riscrivere.

Lo scrive chi cambia le pagine di una scheda, con lo stesso strumento (``board
action=write_drawer``, ``jenny/agent/tools/board.py``): Jenny o l'editore dei
quaderni nel turno, e Dream alla chiusura della conversazione
(``jenny/agent/dream.py``). Fino al 27/11/2026 lo scriveva anche la passata
della bacheca del giardiniere. Le regole sono le stesse e stanno qui una volta
sola: le sezioni sono quelle dello scheletro, citano solo pagine della scheda,
stanno in due righe, e una sezione che non cambia testo tiene la sua data.

E una sola è l'impronta (:func:`pages_fingerprint`): fino al 09/10/2026 la
passata la calcolava sulle pagine che esistono e lo strumento, quando non
l'aveva in mano, su tutte — una pagina sparita lasciava la scheda «da
riscrivere» per sempre.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from jenny.board import model
from jenny.board.store import read_card_summary, write_card_summary

# Due righe per sezione: la sezione e' un indice, non la pagina.
MAX_SECTION_CHARS = 320
MAX_BRIEF_CHARS = 240


class DrawerError(ValueError):
    """Un cassetto rifiutato per intero: nessuna sezione valida."""


def _clip(value: Any, limit: int) -> str:
    """Il testo pulito, e se sfora *limit* tagliato all'ultima parola intera, con «…».

    ``clean_block`` taglia al carattere, e nel cassetto si leggeva «la divisione
    in du»: un taglio a metà parola sembra un errore, i puntini dicono che c'è
    dell'altro.
    """
    full = model.clean_block(value, limit + 1)
    if len(full) <= limit:
        return full
    cut = full[:limit - 1]
    space = cut.rfind(" ")
    if space > limit // 2:
        cut = cut[:space]
    return cut.rstrip(" ,;:.—-") + "…"


def page_text(root: Path, page: str) -> str:
    try:
        return (root / "wiki" / page).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def pages_fingerprint(pages: Iterable[str], titles: Iterable[str],
                      read: Callable[[str], str]) -> str:
    """L'impronta delle pagine di un cassetto che esistono (*titles*: quelle della wiki)."""
    known = set(titles)
    return model.fingerprint((p, read(p)) for p in pages if p in known)


def as_list(value: Any) -> list[Any]:
    """Una lista, anche se il modello l'ha mandata come stringa JSON."""
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value.strip().startswith("["):
        try:
            parsed = json.loads(value)
        except ValueError:
            return []
        return parsed if isinstance(parsed, list) else []
    return []


def as_dict(value: Any) -> dict[str, Any]:
    """Un oggetto, anche se il modello l'ha mandato come stringa JSON."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip().startswith("{"):
        try:
            parsed = json.loads(value)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _plain_links(root: Path) -> Callable[[Any], Any]:
    """:func:`model.plain_wikilinks` coi titoli veri delle pagine del quaderno.

    Al posto di ``[[Coltivazione-Prunus]]`` va «Coltivazione del prunus»: in
    scrittura il quaderno c'e', e il titolo si trova come lo trova il lettore.
    """
    from jenny.board.view import wiki_titles
    from jenny.utils.wiki_paths import resolve_wikilink

    pages_dir = root / "wiki"
    titles: dict[str, str] | None = None

    def title_of(target: str) -> str | None:
        nonlocal titles
        found = resolve_wikilink(root, target.split("#", 1)[0])
        if found is None:
            return None
        if titles is None:
            titles = wiki_titles(root)
        try:
            return titles.get(found.relative_to(pages_dir).as_posix())
        except ValueError:  # fuori da wiki/ (``audit/``): niente titolo, il nome basta
            return None

    return lambda value: model.plain_wikilinks(value, title_of)


def over_limit(root: Path, brief: Any, sections: Any) -> list[str]:
    """Quel che :func:`write_drawer` taglierebbe: una riga per testo troppo lungo.

    Un taglio toglie la coda di una frase, cioè fatti: chi scrive il cassetto
    lo deve sapere prima, e ridirlo più corto.
    """
    plain = _plain_links(root)
    out: list[str] = []
    size = len(model.clean_block(plain(brief), 20 * MAX_BRIEF_CHARS))
    if size > MAX_BRIEF_CHARS:
        out.append(f"the brief is {size} characters (limit {MAX_BRIEF_CHARS})")
    for raw in as_list(sections):
        item = as_dict(raw)
        size = len(model.clean_block(plain(item.get("text")), 20 * MAX_SECTION_CHARS))
        if size > MAX_SECTION_CHARS:
            title = model.clean_text(item.get("title"), model.MAX_TITLE)
            out.append(f"`{title}` is {size} characters (limit {MAX_SECTION_CHARS})")
    return out


def write_drawer(
    root: Path,
    card_id: str,
    *,
    pages: list[str],
    skeleton: list[str],
    brief: Any,
    sections: Any,
    fingerprint: str | None = None,
) -> tuple[list[dict[str, Any]], int, list[str]]:
    """Valida e scrive il cassetto di *card_id*.

    Restituisce le sezioni scritte, quante sono cambiate, e gli scarti.

    Una sezione fuori scheletro, o che cita pagine che non sono della scheda, si
    scarta con la sua ragione; se non ne resta nessuna valida il cassetto non si
    scrive (:class:`DrawerError`). Senza *fingerprint* si calcola qui.
    """
    old = read_card_summary(root, card_id) or {}
    old_by_title = {s["title"]: s for s in old.get("sections") or []}
    plain = _plain_links(root)
    stamp = model.now_iso()
    out: list[dict[str, Any]] = []
    problems: list[str] = []
    for raw in as_list(sections):
        item = as_dict(raw)
        title = model.clean_text(item.get("title"), model.MAX_TITLE)
        text = _clip(plain(item.get("text")), MAX_SECTION_CHARS)
        sources = [p for p in as_list(item.get("sources")) if isinstance(p, str)]
        if skeleton and title not in skeleton:
            problems.append(f"`{title}` is not a skeleton section")
            continue
        bad = [p for p in sources if p not in pages]
        if bad or not sources:
            problems.append(f"`{title}` cites pages that are not in this drawer: {bad or '(none)'}")
            continue
        if not text:
            continue
        before = old_by_title.get(title)
        changed = before["changed"] if before and before.get("text") == text and \
            before.get("changed") else stamp
        out.append({"title": title, "text": text, "sources": sources[:8], "changed": changed})
    if problems and not out:
        raise DrawerError("; ".join(problems))
    if fingerprint is None:
        from jenny.board.view import wiki_titles

        fingerprint = pages_fingerprint(pages, wiki_titles(root), lambda p: page_text(root, p))
    write_card_summary(root, card_id, {
        "generated": stamp,
        "fingerprint": fingerprint,
        "brief": _clip(plain(brief), MAX_BRIEF_CHARS),
        "sections": out,
    })
    return out, sum(1 for sec in out if sec["changed"] == stamp), problems

