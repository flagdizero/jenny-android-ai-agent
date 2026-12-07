"""Una skill che vive in un quaderno passa da ``skills/`` ai quaderni dove serve.

Fino alla 2.1 la skill di conversazione del corso di tedesco si installava fra le
skill generali (``skills/conversazione``): entrava nel prompt di ogni chat. Ora un
pezzo della bottega che vive in un quaderno (``Package.lives``) sta nella cartella
del quaderno, ``wikis/<nome>/skills/<cartella>/`` (``jenny/store/installer.py::
put_in_notebook``).

Per ogni voce del registro di una skill che il catalogo dice di quaderno: la copia
(così com'è sul telefono, anche se l'utente l'ha cambiata) entra in ogni quaderno
dove sta il pezzo che la include; poi la skill generale va nel cestino delle
skill (``skills/.trash/``, da dove si può ancora riprendere a mano) e la voce esce
dal registro. Un quaderno che ha già la sua copia la tiene.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jenny.db_migration.registry import DONE, NOTHING, MigrationContext, MigrationResult


def _moving(workspace: Path) -> list[tuple[Any, Any]]:
    """``(voce, pacchetto)`` delle skill generali che il catalogo dice di quaderno."""
    try:
        from jenny.store import catalog, ledger
        from jenny.store.installer import copied_to_notebook, root_of
    except ImportError:
        return []
    out = []
    for item in ledger.all_items(workspace):
        if item.kind != "skill" or item.trash_id is not None:
            continue
        package = catalog.find(item.id)
        if package is None or not copied_to_notebook(package):
            continue
        if (root_of(workspace, "skill") / item.folder / "SKILL.md").is_file():
            out.append((item, package))
    return out


def _home_notebooks(workspace: Path, piece_id: str) -> list[Path]:
    """I quaderni dove sta un pezzo che include *piece_id*: un'app che conduce il
    quaderno è sulla sua bacheca (``jenny/store/homes.py``)."""
    from jenny.store import catalog
    from jenny.store.homes import notebook_roots, notebooks_of

    roots = notebook_roots(workspace)
    names: set[str] = set()
    for parent in catalog.catalog():
        if piece_id in (parent.meta.get("includes") or []):
            names.update(notebooks_of(workspace, parent, roots))
    return [roots[name] for name in sorted(names)]


def pending(ctx: MigrationContext) -> bool:
    return bool(_moving(ctx.workspace))


def run(ctx: MigrationContext) -> MigrationResult:
    from jenny.store import ledger
    from jenny.store.installer import installed_files, put_in_notebook, root_of
    from jenny.store.trash import trash_folder

    moved: list[str] = []
    copies = 0
    for item, package in _moving(ctx.workspace):
        folder = root_of(ctx.workspace, "skill") / item.folder
        files = installed_files(folder, "skill")
        notebooks = _home_notebooks(ctx.workspace, item.id)
        # Prima esce dalle generali: finché c'è, il nome è suo e la copia prenderebbe
        # ``conversazione-2``.
        trash_folder(root_of(ctx.workspace, "skill"), item.folder)
        ledger.remove(ctx.workspace, item.id)
        for root in notebooks:
            put_in_notebook(ctx.workspace, package, root, files=files, version=item.version)
            copies += 1
        moved.append(f"skills/{item.folder}")
    if not moved:
        return MigrationResult(NOTHING)
    return MigrationResult(DONE, sources=moved, counts={"copies": copies})
