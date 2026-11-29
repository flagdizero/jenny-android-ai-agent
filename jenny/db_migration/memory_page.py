"""Gli appunti di ``memory/MEMORY.md`` diventano pagine della chat principale.

Fino alla 2.x ``MEMORY.md`` era un file che entrava intero nel prompt di ogni
turno della chat personale, e che solo Dream scriveva. Con «una sola Jenny» la
chat principale è un posto come un quaderno: le sue pagine stanno in
``memory/wiki/``, in mano c'è l'elenco dei titoli, e una pagina si apre quando
serve. Qui il contenuto di ``MEMORY.md`` ci arriva.

**Alla lettera, e il file resta.** Ogni sezione ``## Titolo`` diventa una pagina
con quel titolo e il suo testo com'è, byte per byte; quel che sta prima della
prima sezione diventa una pagina col titolo del file. ``MEMORY.md`` non si
tocca: tornare a un APK di prima lo ritrova intero, e ridistribuire queste
pagine fra i quaderni è un lavoro che si fa dopo, a vista, chiedendolo.

**Ripetibile senza doppioni.** ``memory/.one-jenny.json`` tiene l'impronta di
ogni sezione già copiata e dove: una seconda corsa — il ripristino di uno
snapshot di prima riporta un ``MEMORY.md`` diverso — copia solo le sezioni che
non ha mai visto, e non riscrive una pagina che nel frattempo è cambiata.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from jenny.db_migration.registry import DONE, NOTHING, MigrationContext, MigrationResult

SOURCE = ("memory", "MEMORY.md")
PAGES = ("memory", "wiki")
MARK = ("memory", ".one-jenny.json")

_SECTION = re.compile(r"^##[ \t]+(.+?)[ \t]*$")
_TITLE = re.compile(r"^#[ \t]+(.+?)[ \t]*$")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_DEFAULT_TITLE = "Notes"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _has_content(body: str) -> bool:
    """Se *body* dice qualcosa: non solo righe vuote, commenti e segnaposto."""
    return any(
        line.strip() and not line.strip().startswith(("<", "(")) and line.strip() != "-"
        for line in _COMMENT.sub("", body).splitlines()
    )


def sections(text: str) -> list[tuple[str, str]]:
    """``(titolo, testo)`` di ogni sezione di primo livello, nell'ordine del file.

    Il testo è quello del file, righe intere: niente si riformatta. Le sezioni
    senza contenuto (il modello intatto, un titolo rimasto vuoto) si saltano.
    """
    title = _DEFAULT_TITLE
    out: list[tuple[str, list[str]]] = [("", [])]
    for line in text.splitlines():
        heading = _SECTION.match(line)
        if heading:
            out.append((heading.group(1), []))
            continue
        top = _TITLE.match(line)
        if top and len(out) == 1 and not "".join(out[0][1]).strip():
            title = top.group(1)
            continue
        out[-1][1].append(line)
    found = [(name or title, "\n".join(lines).strip("\n")) for name, lines in out]
    return [(name, body) for name, body in found if _has_content(body)]


def _slug(title: str) -> str:
    from jenny.utils.wiki_paths import slugify

    return slugify(title) or "notes"


def _read_mark(path: Path) -> dict[str, str]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    copied = raw.get("sections") if isinstance(raw, dict) else None
    return {k: v for k, v in (copied or {}).items() if isinstance(k, str) and isinstance(v, str)}


def _todo(ctx: MigrationContext) -> list[tuple[str, str, str]]:
    """Le sezioni da copiare: ``(impronta, titolo, testo)``."""
    source = ctx.workspace.joinpath(*SOURCE)
    try:
        text = source.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    copied = _read_mark(ctx.workspace.joinpath(*MARK))
    todo = [(_sha(f"{title}\n{body}"), title, body) for title, body in sections(text)]
    return [item for item in todo if item[0] not in copied]


def pending(ctx: MigrationContext) -> bool:
    return bool(_todo(ctx))


def run(ctx: MigrationContext) -> MigrationResult:
    from jenny.utils.path import atomic_write

    todo = _todo(ctx)
    if not todo:
        return MigrationResult(NOTHING)
    pages = ctx.workspace.joinpath(*PAGES)
    pages.mkdir(parents=True, exist_ok=True)
    mark_path = ctx.workspace.joinpath(*MARK)
    copied = _read_mark(mark_path)
    written = 0
    for key, title, body in todo:
        slug = _slug(title)
        target = pages / f"{slug}.md"
        number = 2
        # Una pagina con quel nome c'è già (l'utente, o una corsa di prima con
        # un altro testo): non si riscrive, la sezione va accanto.
        while target.exists():
            target = pages / f"{slug}-{number}.md"
            number += 1
        atomic_write(target, f"# {title}\n\n{body}\n")
        copied[key] = target.name
        written += 1
    atomic_write(mark_path, json.dumps({"sections": copied}, ensure_ascii=False, indent=2))
    return MigrationResult(DONE, sources=["/".join(SOURCE)], counts={"pages": written})
