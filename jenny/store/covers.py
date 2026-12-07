"""Le immagini di un pezzo della bottega dove il pezzo vive, non solo in vetrina.

La vetrina le legge dalla copia dell'indice, che si svuota quando l'indice cambia;
un'app installata e un quaderno nato da un flusso le devono avere per sempre.
Quindi si copiano al momento in cui il pezzo arriva, accanto a lui, in una
cartella col punto davanti (``.jenny/``): fuori dall'impronta che dice «l'hai
cambiata tu» (``installer.installed_files`` salta i nomi col punto) e fuori dalle
pagine del quaderno.

- **App**: ``apps/<cartella>/.jenny/icon.<ext>``, scritta dentro la cartella in
  preparazione (``installer._place``), così un aggiornamento la porta nuova.
- **Quaderno pronto**: ``<quaderno>/.jenny/cover/`` con ``v.<ext>`` e ``h.<ext>``
  (le copertine su misura per la tessera alta e per le altre), ``icon.<ext>``
  (accanto al nome, dentro il quaderno) e ``cover.json`` (``{"from", "ink"}``:
  da quale pezzo viene e il colore del nome sopra le copertine).

Chi legge (:func:`app_icon_url`, :func:`notebook_cover`) dà ``data:`` URL, come la
vetrina: la casa le mostra come ``<img>`` o sfondo, mai come pagina.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

from jenny.store.package import Package

DIR = ".jenny"
COVER_DIR = "cover"
_TYPES = {"svg": "image/svg+xml", "png": "image/png", "webp": "image/webp", "jpg": "image/jpeg"}
# Un tetto anche in lettura: la cartella è del quaderno, e la lista dei quaderni le
# porta tutte in una risposta sola.
_MAX_BYTES = 200 * 1024


def _ext(name: str) -> str | None:
    ext = name.rsplit(".", 1)[-1].lower()
    return ext if ext in _TYPES else None


def _write(folder: Path, stem: str, image: tuple[str, bytes]) -> None:
    ext = _ext(image[0])
    if ext is None:
        return
    for old in folder.glob(f"{stem}.*"):
        old.unlink(missing_ok=True)
    (folder / f"{stem}.{ext}").write_bytes(image[1])


def _data_url(path: Path) -> str | None:
    ext = _ext(path.name)
    try:
        if ext is None or not path.is_file() or path.stat().st_size > _MAX_BYTES:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    return f"data:{_TYPES[ext]};base64,{base64.b64encode(data).decode('ascii')}"


def _find(folder: Path, stem: str) -> str | None:
    for ext in _TYPES:
        url = _data_url(folder / f"{stem}.{ext}")
        if url is not None:
            return url
    return None


# ── app ─────────────────────────────────────────────────────────────────


def put_app_icon(app_dir: Path, package: Package) -> None:
    """L'icona del pezzo nella cartella dell'app (quella in preparazione), se ne ha una."""
    if package.icon_image is None:
        return
    folder = app_dir / DIR
    folder.mkdir(parents=True, exist_ok=True)
    _write(folder, "icon", package.icon_image)


def app_icon_url(app_dir: Path) -> str | None:
    """L'icona dell'app come ``data:``, o ``None``: allora la casa disegna il glifo."""
    return _find(app_dir / DIR, "icon")


# ── quaderno ────────────────────────────────────────────────────────────


def put_notebook_cover(notebook_root: Path, package: Package) -> bool:
    """Le copertine del flusso *package* nel quaderno appena nato. ``False`` se non ne ha."""
    tiles = package.tiles
    if not tiles and package.icon_image is None:
        return False
    folder = notebook_root / DIR / COVER_DIR
    folder.mkdir(parents=True, exist_ok=True)
    for key, image in tiles.items():
        _write(folder, key, image)
    if package.icon_image is not None:
        _write(folder, "icon", package.icon_image)
    info: dict[str, Any] = {"from": package.id}
    if package.tile_ink is not None:
        info["ink"] = package.tile_ink
    (folder / "cover.json").write_text(json.dumps(info, sort_keys=True), encoding="utf-8")
    return True


def notebook_cover(notebook_root: Path) -> dict[str, Any] | None:
    """``{v, h, icon, ink}`` del quaderno (solo le voci che ci sono), o ``None``."""
    folder = notebook_root / DIR / COVER_DIR
    if not folder.is_dir():
        return None
    out: dict[str, Any] = {}
    for key in ("v", "h", "icon"):
        url = _find(folder, key)
        if url is not None:
            out[key] = url
    if not out:
        return None
    try:
        info = json.loads((folder / "cover.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        info = {}
    ink = info.get("ink") if isinstance(info, dict) else None
    if isinstance(ink, str) and len(ink) == 7 and ink.startswith("#"):
        out["ink"] = ink
    return out
