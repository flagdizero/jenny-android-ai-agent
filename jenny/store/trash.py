"""Il cestino delle skill e dei modelli di flusso, come quello delle app.

Fino alla bottega una skill si toglieva solo a mano. Ora «Togli» la sposta in
``<radice>/.trash/<nome>-<UTC>/`` così com'è, e da lì si rimette. La cartella
comincia con un punto: il caricatore delle skill guarda solo le cartelle con un
``SKILL.md`` dentro, quindi una skill nel cestino non arriva al modello.

Le app hanno il loro cestino (``jenny/apps/trash.py``), con la bozza e le
pagine della casa da staccare: l'installatore passa da lì.
"""

from __future__ import annotations

import os
import re
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

TRASH_DIRNAME = ".trash"
NAME_RE = re.compile(r"\A[a-z0-9]+(?:-[a-z0-9]+)*\Z")
_ENTRY_RE = re.compile(r"\A(?P<name>[a-z0-9]+(?:-[a-z0-9]+)*)-(?P<at>\d{8}T\d{6}Z)\Z")


def _folder(root: Path, name: str) -> Path:
    if not name or NAME_RE.match(name) is None:
        raise ValueError("invalid name")
    return Path(root) / name


def trash_folder(root: Path, name: str, *, now: datetime | None = None) -> str:
    """Sposta ``root/name`` nel cestino; torna l'id della voce (``<nome>-<UTC>``)."""
    source = _folder(root, name)
    if not source.is_dir() or source.is_symlink():
        raise FileNotFoundError(f"'{name}' not found")
    at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    bin_dir = Path(root) / TRASH_DIRNAME
    bin_dir.mkdir(parents=True, exist_ok=True)
    while (bin_dir / f"{name}-{at.strftime('%Y%m%dT%H%M%SZ')}").exists():
        at += timedelta(seconds=1)
    entry = f"{name}-{at.strftime('%Y%m%dT%H%M%SZ')}"
    os.replace(source, bin_dir / entry)
    return entry


def _entry(root: Path, trash_id: str) -> tuple[Path, str]:
    match = _ENTRY_RE.match(trash_id or "")
    if match is None:
        raise ValueError("invalid trash id")
    path = Path(root) / TRASH_DIRNAME / trash_id
    if not path.is_dir():
        raise FileNotFoundError(f"'{trash_id}' is not in the trash")
    return path, match.group("name")


def restore_folder(root: Path, trash_id: str) -> str:
    """Rimette una voce al suo nome; ``FileExistsError`` se il nome è preso."""
    path, name = _entry(root, trash_id)
    target = _folder(root, name)
    if target.exists():
        raise FileExistsError(f"'{name}' already exists")
    os.replace(path, target)
    return name


def purge_folder(root: Path, trash_id: str) -> str:
    """Cancella per sempre una voce del cestino."""
    path, name = _entry(root, trash_id)
    shutil.rmtree(path)
    return name
