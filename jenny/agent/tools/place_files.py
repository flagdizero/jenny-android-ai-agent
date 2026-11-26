"""Le pagine di un posto, per gli strumenti che le indicano per nome.

``note`` e ``page`` non prendono un percorso: prendono il nome di una pagina, e
il codice la trova o risponde con le più vicine. Una scrittura passa da qui per
gli stessi recinti dei tool dei file — sola lettura esclusa, che ogni strumento
chiede per sé prima di decidere dove scrivere.
"""

from __future__ import annotations

from pathlib import Path

from jenny.agent.memory_search import similarity
from jenny.security.subagent_policy import StagedWriteRequiredError, must_stage, note_write
from jenny.security.subagent_policy import check_write as check_subagent_write
from jenny.security.workspace_policy import refuse_board_write, resolve_allowed_path
from jenny.utils.path import atomic_write
from jenny.utils.wiki_paths import (
    WIKI_INDEX_FILENAME,
    extract_title,
    fold,
    iter_wiki_pages,
    resolve_wikilink,
)

__all__ = ["fenced_path", "find_page", "page_title", "write_page"]

PAGES_DIRNAME = "wiki"

# Quante pagine vicine si propongono quando il nome non ne trova una.
_CANDIDATES = 3


def fenced_path(root: Path, target: Path) -> Path:
    """*target* risolto dentro *root*, dopo i recinti di una scrittura.

    Gli stessi di ``_FsTool._resolve_write``: il confine del posto, la bacheca e
    il codice delle app, il quaderno tenuto da un piano, i file segreti e di
    sistema per un aiutante. Un file che Jenny carica da sola non si cambia da
    qui in un lavoro non fidato: quelli passano dalle bozze.
    """
    resolved = resolve_allowed_path(target, allowed_root=root)
    refuse_board_write(resolved)
    check_subagent_write(resolved)
    if must_stage(resolved):
        raise StagedWriteRequiredError(target.name)
    return resolved


def find_page(root: Path, name: str) -> tuple[Path | None, list[str]]:
    """La pagina *name* del posto con radice *root*, o ``None`` e le più vicine.

    *name* è come la direbbe una persona: il titolo, il nome del file, un
    percorso relativo a ``wiki/``. La mappa (``index.md``) non è una pagina in
    cui scrivere.
    """
    wanted = " ".join((name or "").split()).strip("[]")
    pages_dir = root / PAGES_DIRNAME
    if not wanted or not pages_dir.is_dir():
        return None, []
    found = resolve_wikilink(root, wanted)
    if found is not None and found.name == WIKI_INDEX_FILENAME and found.parent == pages_dir:
        found = None
    pages = iter_wiki_pages(pages_dir, titles=True)
    if found is None:
        key = fold(wanted)
        for rel, title in pages:
            if fold(title) == key:
                return pages_dir / rel, []
    if found is not None:
        return found, []
    scored = sorted(
        pages,
        key=lambda item: max(similarity(wanted, item[1]), similarity(wanted, Path(item[0]).stem)),
        reverse=True,
    )
    return None, [title or rel for rel, title in scored[:_CANDIDATES]]


def page_title(root: Path, path: Path) -> str:
    """Il titolo con cui si nomina *path* a una persona; ripiega sul nome del file."""
    try:
        title = extract_title(path.read_text(encoding="utf-8"))
    except OSError:
        title = None
    return title or path.stem


def write_page(root: Path, path: Path, text: str) -> Path:
    """Scrive *text* in *path*, che deve stare nel posto con radice *root*."""
    resolved = fenced_path(root, path)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(resolved, text)
    note_write(resolved)
    return resolved
