"""Rifà il catalogo di serie della bottega dai sorgenti.

``store/catalog-src/<id>/`` (``package.json``, ``payload/``, ``listing/``) →
``jenny/store/catalog/<id>.jenny`` più ``jenny/store/catalog/index.json``.
Gli zip escono sempre con gli stessi byte (``write_zip``), quindi rilanciarlo
senza cambiare niente non tocca git; ``tests/store/test_catalog.py`` fallisce
se un sorgente cambia e lo zip no.

Un flusso con ``"builtin": "<nome>"`` è un modello che Jenny ha già di serie
(``jenny/templates/flows/<nome>.<lingua>.json``): il suo payload si copia da lì
a ogni build, così le due copie non possono divergere.

Uso: ``python scripts/build_store_catalog.py``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SOURCES = REPO / "store" / "catalog-src"
TARGET = REPO / "jenny" / "store" / "catalog"
FLOW_TEMPLATES = REPO / "jenny" / "templates" / "flows"


def source_files(folder: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {"package.json": (folder / "package.json").read_bytes()}
    for sub in ("payload", "listing"):
        root = folder / sub
        if root.is_dir():
            for path in sorted(root.rglob("*")):
                if path.is_file() and not path.name.startswith("."):
                    files[f"{sub}/{path.relative_to(root).as_posix()}"] = path.read_bytes()
    meta = json.loads(files["package.json"])
    builtin = meta.get("builtin")
    if meta.get("kind") == "flow" and isinstance(builtin, str):
        for template in sorted(FLOW_TEMPLATES.glob(f"{builtin}.*.json")):
            lang = template.name.split(".")[1]
            files[f"payload/flow.{lang}.json"] = template.read_bytes()
    return files


def build() -> dict[str, bytes]:
    """``{nome di file: byte}`` di tutto il catalogo, senza scrivere niente."""
    sys.path.insert(0, str(REPO))
    from jenny.store.package import UnknownKindError, read_files, write_zip

    out: dict[str, bytes] = {}
    ids: list[str] = []
    for folder in sorted(p for p in SOURCES.iterdir() if p.is_dir()):
        try:
            package = read_files(source_files(folder))
        except UnknownKindError:
            # Un tipo che questo ramo non ha (un flusso, dove non ci sono i
            # flussi): lo zip resta quello costruito dove c'è, uguale su tutti i
            # rami, e l'indice lo elenca comunque.
            existing = TARGET / f"{folder.name}.jenny"
            if existing.is_file():
                out[existing.name] = existing.read_bytes()
                ids.append(folder.name)
            continue
        if package.id != folder.name:
            raise SystemExit(f"{folder.name}: package.json says {package.id}")
        out[f"{package.id}.jenny"] = write_zip(package)
        ids.append(package.id)
    out["index.json"] = (json.dumps({"packages": ids}, indent=2) + "\n").encode("utf-8")
    return out


def main() -> None:
    built = build()
    TARGET.mkdir(parents=True, exist_ok=True)
    for stale in TARGET.glob("*.jenny"):
        if stale.name not in built:
            stale.unlink()
    for name, data in built.items():
        (TARGET / name).write_bytes(data)
    print(f"{len(built) - 1} packages in {TARGET.relative_to(REPO)}")


if __name__ == "__main__":
    main()
