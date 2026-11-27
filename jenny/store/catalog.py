"""Il catalogo di serie: i pezzi della bottega che viaggiano dentro l'app.

Ogni pezzo è un ``.jenny`` già fatto in ``jenny/store/catalog/<id>.jenny``, e
``catalog/index.json`` li elenca per nome: sul telefono i file del pacchetto
Python si leggono per nome e non si elencano, e un file zip si legge in un
colpo solo (anche quando dentro c'è un ``.py``, che come file sciolto il
pacchetto non sempre ha). I sorgenti stanno in ``store/catalog-src/<id>/``,
fuori dal pacchetto: ``scripts/build_store_catalog.py`` rifà gli zip, sempre
con gli stessi byte, e un test controlla che siano allineati.

Un pezzo che non si legge, o di un tipo che questa Jenny non conosce, si salta:
la vetrina mostra gli altri.
"""

from __future__ import annotations

import json
from functools import lru_cache

from loguru import logger

from jenny.store.package import Package, PackageError, UnknownKindError, read_zip

_MODULE = "jenny.store"


def _read(path: str) -> bytes | None:
    from jenny.utils.android_assets import read_asset

    return read_asset(_MODULE, path)


@lru_cache(maxsize=1)
def catalog() -> tuple[Package, ...]:
    raw = _read("catalog/index.json")
    if raw is None:
        return ()
    try:
        ids = json.loads(raw.decode("utf-8")).get("packages") or []
    except (ValueError, AttributeError):
        logger.warning("store catalog: index.json is not valid")
        return ()
    out: list[Package] = []
    for pkg_id in ids:
        if not isinstance(pkg_id, str):
            continue
        data = _read(f"catalog/{pkg_id}.jenny")
        if data is None:
            logger.warning("store catalog: {} is listed but missing", pkg_id)
            continue
        try:
            package = read_zip(data)
        except UnknownKindError:
            continue
        except PackageError as exc:
            logger.warning("store catalog: {} refused: {}", pkg_id, exc)
            continue
        if package.id != pkg_id:
            logger.warning("store catalog: {} says it is {}", pkg_id, package.id)
            continue
        out.append(package)
    return tuple(out)


def find(pkg_id: str) -> Package | None:
    return next((p for p in catalog() if p.id == pkg_id), None)
