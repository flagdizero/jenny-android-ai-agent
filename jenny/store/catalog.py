"""Il catalogo: cosa c'è nella bottega, e dove si prende un pezzo intero.

Due domande diverse, due funzioni diverse:

- **cosa c'è in vetrina** (:func:`catalog`, :func:`find`): sincrono, **mai rete**.
  Legge l'ultimo indice buono che la bottega ha scaricato (``remote.cached_index``)
  e ne fa dei pezzi ``partial`` (:func:`jenny.store.package.from_outline`): il
  ``package.json`` e il profilo, senza il payload vero. Bastano alla vetrina, alla
  scheda, al tool ``store`` e a chi chiede solo «com'è fatto questo pezzo». Un
  pezzo che non si legge, o di un tipo che questa Jenny non conosce, si salta.
- **il pezzo intero** (:func:`package`, :func:`with_parts`): async. Prima i pezzi
  tuoi (``owned.py``) se sono la versione in vetrina, se no lo scarica
  (``remote.fetch_package``), controlla che dica di sé quello che dice l'indice, e lo
  tiene fra i tuoi. È l'unica strada da cui un pezzo arriva all'installatore.

Finché la bottega in rete non ha mai risposto la vetrina è vuota: nell'APK non c'è
un catalogo, e un pezzo intero arriva solo dal server, che decide anche il prezzo.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from loguru import logger

from jenny.store import owned, remote
from jenny.store.package import (
    Package,
    PackageError,
    UnknownKindError,
    from_outline,
    read_zip,
)


def current_workspace() -> Path | None:
    try:
        from jenny.config.paths import get_workspace_path

        return get_workspace_path()
    except Exception:  # noqa: BLE001 — senza workspace non c'è copia: vetrina vuota
        return None


_LISTINGS: dict[int, tuple[dict[str, Any], tuple[Package, ...]]] = {}


def _listings(index: dict[str, Any]) -> tuple[Package, ...]:
    memo = _LISTINGS.get(id(index))
    if memo is not None and memo[0] is index:
        return memo[1]
    out: list[Package] = []
    for entry in index.get("packages") or []:
        if not isinstance(entry, dict):
            continue
        try:
            out.append(from_outline(entry))
        except UnknownKindError:
            continue
        except PackageError as exc:
            logger.warning("shop: {} skipped: {}", entry.get("id"), exc)
    _LISTINGS.clear()
    _LISTINGS[id(index)] = (index, tuple(out))
    return tuple(out)


def from_shop() -> bool:
    """La vetrina viene dal server: c'è una copia buona del suo indice."""
    workspace = current_workspace()
    return workspace is not None and remote.cached_index(workspace) is not None


def catalog() -> tuple[Package, ...]:
    workspace = current_workspace()
    index = remote.cached_index(workspace) if workspace is not None else None
    if index is None:
        return ()
    return _listings(index)


def find(pkg_id: str) -> Package | None:
    return next((p for p in catalog() if p.id == pkg_id), None)


def retired(pkg_id: str) -> dict[str, Any] | None:
    """La voce dei ritirati per *pkg_id*, se la bottega l'ha ritirato."""
    workspace = current_workspace()
    index = remote.cached_index(workspace) if workspace is not None else None
    for entry in (index or {}).get("retired") or []:
        if isinstance(entry, dict) and entry.get("id") == pkg_id:
            return entry
    return None


def known(workspace: Path, pkg_id: str) -> Package | None:
    """Come :func:`find`, ma un pezzo uscito dalla vetrina si trova ancora fra i tuoi."""
    return find(pkg_id) or owned.get(workspace, pkg_id)


async def package(workspace: Path, pkg_id: str) -> Package:
    """Il pezzo intero, pronto per l'installatore. ``remote.ShopError`` se non si può."""
    listing = find(pkg_id)
    if listing is None:
        mine = owned.get(workspace, pkg_id)
        if mine is not None:
            return mine
        raise remote.ShopError("not_found", f"{pkg_id} is not in the shop")
    if not listing.partial:
        return listing  # già intero (un test che mette i pezzi in vetrina a mano)
    mine = owned.get(workspace, pkg_id)
    if mine is not None and mine.version == listing.version:
        return mine
    data = await remote.fetch_package(workspace, listing.remote or {})
    try:
        full = read_zip(data)
    except PackageError as exc:
        raise remote.ShopError("bad_package", f"{pkg_id}: {exc}") from exc
    if full.id != listing.id or full.version != listing.version or full.meta != listing.meta:
        raise remote.ShopError("bad_package", f"{pkg_id}: the package says other things "
                                              "than the shop window")
    owned.save(workspace, pkg_id, data)
    return full


async def with_parts(workspace: Path, pkg_id: str) -> dict[str, Package]:
    """Il pezzo e quelli che entrano con lui (``includes``), interi: ``{id: pezzo}``."""
    first = await package(workspace, pkg_id)
    out = {first.id: first}
    for part_id in first.meta.get("includes") or []:
        if isinstance(part_id, str) and part_id not in out:
            out[part_id] = await package(workspace, part_id)
    return out
