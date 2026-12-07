"""La vetrina dei test: i pezzi di ``tests/store/pieces/`` costruiti in memoria.

I pezzi veri della bottega stanno nel repo ``jenny-store`` e arrivano solo dalla
bottega in rete. Questi sono una loro copia ferma, fatta per i test (il corso ha due
unità sole): un test che vuole dei pezzi in vetrina li mette lui (:func:`put_on_shelf`).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from jenny.store import catalog as catalog_mod
from jenny.store.package import Package, read_files, read_zip, write_zip

REPO = Path(__file__).resolve().parents[2]
SOURCES = Path(__file__).resolve().parent / "pieces"


def source_files(folder: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {"package.json": (folder / "package.json").read_bytes()}
    for sub in ("payload", "listing"):
        root = folder / sub
        if root.is_dir():
            for path in sorted(root.rglob("*")):
                if path.is_file() and not path.name.startswith(".") and "__pycache__" not in path.parts:
                    files[f"{sub}/{path.relative_to(root).as_posix()}"] = path.read_bytes()
    return files


@lru_cache(maxsize=1)
def built() -> dict[str, bytes]:
    """``{id: byte del .jenny}``, nell'ordine delle cartelle."""
    out: dict[str, bytes] = {}
    for folder in sorted(p for p in SOURCES.iterdir() if p.is_dir()):
        package = read_files(source_files(folder))
        assert package.id == folder.name, f"{folder.name}: package.json says {package.id}"
        out[package.id] = write_zip(package)
    return out


def pieces() -> tuple[Package, ...]:
    return tuple(read_zip(data) for data in built().values())


def piece(pkg_id: str) -> Package:
    return read_zip(built()[pkg_id])


def put_on_shelf(monkeypatch: Any, *extra: Package) -> tuple[Package, ...]:
    """La vetrina di :func:`jenny.store.catalog.catalog` diventa questi pezzi (più *extra*)."""
    shelf = pieces() + tuple(extra)
    monkeypatch.setattr(catalog_mod, "catalog", lambda: shelf)
    return shelf
