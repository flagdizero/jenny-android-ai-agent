"""In quali quaderni sta un pezzo che vive nei quaderni, e la macchina che non ha più casa.

Un pezzo ``lives: notebook`` non è «installato»: sta nei quaderni che l'hanno
preso. Dove sta lo si legge dai quaderni stessi, mai da un registro a parte, così
una cartella rinominata o cancellata a mano dice il vero:

- un'app sta nei quaderni che l'hanno sulla bacheca;
- una skill sta nei quaderni che ne hanno una copia (``.piece.json``).

Il codice di un'app di quaderno sta una volta sola nelle cartelle generali
(``apps/<slug>/``): quando nessun quaderno lo usa
più, :func:`remove_homeless` lo toglie (nel cestino della bottega, da dove la
bottega lo rimette). Lo chiamano la cancellazione di un quaderno e l'avvio.
"""

from __future__ import annotations

from pathlib import Path

from loguru import logger

from jenny.store import ledger
from jenny.store.package import Package


def notebook_roots(workspace: Path) -> dict[str, Path]:
    """I quaderni: ``{nome: cartella}``."""
    from jenny.config.paths import get_wikis_path
    from jenny.utils.wiki_paths import discover_wiki_roots

    return dict(sorted(discover_wiki_roots(get_wikis_path(workspace)).items(),
                       key=lambda kv: kv[0].lower()))


def has_app(root: Path, slug: str) -> bool:
    from jenny.board.placements import placed_slugs

    try:
        return slug in placed_slugs(root)
    except (OSError, ValueError):
        return False


def notebooks_of(workspace: Path, package: Package,
                 roots: dict[str, Path] | None = None) -> list[str]:
    """I nomi dei quaderni dove *package* sta."""
    from jenny.store.installer import notebook_copy

    roots = notebook_roots(workspace) if roots is None else roots
    if package.kind == "app":
        item = ledger.get(workspace, package.id)
        slug = item.folder if item is not None and item.trash_id is None else package.name
        return [n for n, r in roots.items() if has_app(r, slug)]
    return [n for n, r in roots.items() if notebook_copy(r, package.id) is not None]


def item_lives_in_notebook(workspace: Path, item: ledger.Item) -> bool:
    """La voce del registro è di un pezzo che vive nei quaderni (un'app di quaderno)."""
    if item.kind != "app":
        return False
    from jenny.apps.data_home import lives_in_notebook
    from jenny.apps.manifest import load_app

    try:
        return lives_in_notebook(load_app(workspace / "apps" / item.folder))
    except Exception:  # noqa: BLE001 — un'app che non si legge non si tocca
        return False


def own_notebook_apps_on(workspace: Path, root: Path) -> list[str]:
    """Le app di quaderno fatte da Jenny (non dalla bottega) posate sulla bacheca di *root*."""
    from jenny.apps.data_home import lives_in_notebook
    from jenny.apps.manifest import find_app
    from jenny.board.placements import placed_slugs

    try:
        slugs = placed_slugs(root)
    except (OSError, ValueError):
        return []
    from_store = {i.folder for i in ledger.all_items(workspace)
                  if i.kind == "app" and i.trash_id is None}
    return sorted(s for s in slugs
                  if s not in from_store and lives_in_notebook(find_app(workspace, s)))


def without_a_board(workspace: Path, slugs: list[str]) -> list[str]:
    """Di *slugs*, quelle che nessuna bacheca ha più."""
    roots = notebook_roots(workspace).values()
    return [s for s in slugs if not any(has_app(r, s) for r in roots)]


def homeless(workspace: Path) -> list[ledger.Item]:
    """Le voci del registro che vivono nei quaderni e che nessun quaderno usa più."""
    roots = notebook_roots(workspace)
    out = []
    for item in ledger.all_items(workspace):
        if item.trash_id is not None or not item_lives_in_notebook(workspace, item):
            continue
        if any(has_app(r, item.folder) for r in roots.values()):
            continue
        out.append(item)
    return out


def remove_homeless(workspace: Path) -> list[str]:
    """Toglie la macchina che nessun quaderno usa: gli id tolti. Non solleva.

    Un pezzo per volta, senza trascinare le parti (``installer.remove`` toglierebbe
    con un corso anche un'app che un altro quaderno ha sulla bacheca): ognuna è
    giudicata per sé.
    """
    from jenny.store.installer import StoreError, remove_alone

    gone: list[str] = []
    try:
        items = homeless(workspace)
    except Exception:  # noqa: BLE001 — una pulizia, non un guasto
        logger.opt(exception=True).warning("Store: homeless pieces not checked")
        return gone
    for item in items:
        try:
            remove_alone(workspace, item.id)
        except (StoreError, OSError) as exc:
            logger.warning("Store: {} not removed ({})", item.id, exc)
            continue
        gone.append(item.id)
    if gone:
        logger.info("Store: removed pieces no notebook uses: {}", ", ".join(gone))
    return gone
