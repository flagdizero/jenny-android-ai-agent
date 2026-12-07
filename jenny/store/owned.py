"""I pezzi tuoi: il pacchetto intero di ogni pezzo preso dalla bottega, tenuto nel workspace.

``<workspace>/.jenny/store/owned/<id>.jenny``, l'ultima versione presa. Sta nel
workspace apposta, quindi negli snapshot e nel Drive: un pezzo che hai resta tuo
anche senza rete, dopo un ripristino su un altro telefono, e anche il giorno che
esce dalla bottega. Serve a chi ha bisogno del pacchetto e non solo della sua
voce in vetrina: mettere un flusso già preso in un altro quaderno, riconoscere i
quaderni dove gira (``homes.py``), la migrazione delle skill di quaderno.

Un file che non si legge più si ignora: il pezzo si riscarica.
"""

from __future__ import annotations

import os
from pathlib import Path

from loguru import logger

from jenny.store.package import ID_RE, Package, PackageError, read_zip


def folder(workspace: Path) -> Path:
    return workspace / ".jenny" / "store" / "owned"


def _path(workspace: Path, pkg_id: str) -> Path | None:
    return folder(workspace) / f"{pkg_id}.jenny" if ID_RE.match(pkg_id) else None


def save(workspace: Path, pkg_id: str, data: bytes) -> None:
    path = _path(workspace, pkg_id)
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def get(workspace: Path, pkg_id: str) -> Package | None:
    path = _path(workspace, pkg_id)
    if path is None or not path.is_file():
        return None
    try:
        package = read_zip(path.read_bytes())
    except (OSError, PackageError) as exc:
        logger.warning("store: owned copy of {} is not readable: {}", pkg_id, exc)
        return None
    return package if package.id == pkg_id else None


def all_owned(workspace: Path) -> list[Package]:
    root = folder(workspace)
    if not root.is_dir():
        return []
    out = []
    for path in sorted(root.glob("*.jenny")):
        package = get(workspace, path.stem)
        if package is not None:
            out.append(package)
    return out
