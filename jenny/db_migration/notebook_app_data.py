"""I dati di un'app di quaderno passano dalla cartella dell'app ai quaderni.

Fino alla 2.1 un'app con dati per quaderno (il corso di tedesco) teneva tutto in
``apps/<slug>/data/``, ogni riga segnata col **nome** del quaderno nel campo
``notebook``. Cancellare il quaderno lasciava le righe lì — un quaderno nuovo con lo
stesso nome le ereditava —, rinominarlo le perdeva. Ora quei dati stanno nel quaderno,
``wikis/<nome>/apps/<slug>/data/`` (``jenny/apps/data_home.py``).

Per ogni app che vive in un quaderno e per ogni sua collezione che non è condivisa: le
righe vanno
nel quaderno che nominano, senza il campo ``notebook``; quelle di un quaderno che non
c'è più (o senza nome) vanno in ``apps/<slug>/data/orphans/<collezione>.jsonl``, che
nessuno legge ma nessuno butta. Il file vecchio diventa ``*.jsonl.migrated`` e si toglie
dopo 30 giorni.

**Ripetibile senza doppioni**: una riga il cui ``id`` c'è già nella collezione del
quaderno non si riscrive.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from jenny.db_migration.registry import DONE, NOTHING, MigrationContext, MigrationResult

MIGRATED = ".migrated"
ORPHANS = "orphans"


def _notebook_apps(workspace: Path) -> list[Any]:
    from jenny.apps.data_home import lives_in_notebook
    from jenny.apps.manifest import scan_apps

    return [a for a in scan_apps(workspace) if lives_in_notebook(a)]


def _old_files(app: Any) -> list[Path]:
    """Le collezioni del quaderno ancora nella cartella dell'app."""
    from jenny.apps.data_home import is_shared

    folder = app.dir / "data"
    if not folder.is_dir():
        return []
    return [p for p in sorted(folder.glob("*.jsonl")) if not is_shared(app, p.stem)]


def _rows(path: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def _append(path: Path, rows: list[dict[str, Any]]) -> int:
    """Aggiunge a *path* le righe con un ``id`` che non c'è ancora; quante."""
    have = {r.get("id") for r in _rows(path)} if path.is_file() else set()
    fresh = [r for r in rows if r.get("id") is None or r.get("id") not in have]
    if not fresh:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        for row in fresh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    return len(fresh)


def pending(ctx: MigrationContext) -> bool:
    return any(_old_files(app) for app in _notebook_apps(ctx.workspace))


def run(ctx: MigrationContext) -> MigrationResult:
    from jenny.apps.data_home import notebook_app_dir

    moved = orphans = 0
    sources: list[str] = []
    for app in _notebook_apps(ctx.workspace):
        for path in _old_files(app):
            by_notebook: dict[str | None, list[dict[str, Any]]] = {}
            for row in _rows(path):
                name = row.pop("notebook", None)
                by_notebook.setdefault(name if isinstance(name, str) and name else None,
                                       []).append(row)
            for name, rows in by_notebook.items():
                home = notebook_app_dir(ctx.workspace, name, app.slug) if name else None
                if home is not None:
                    moved += _append(home / "data" / path.name, rows)
                else:
                    if name:
                        for row in rows:
                            row["notebook"] = name
                    orphans += _append(app.dir / "data" / ORPHANS / path.name, rows)
            os.replace(path, path.with_name(path.name + MIGRATED))
            sources.append(f"apps/{app.slug}/data/{path.name}")
    if not sources:
        return MigrationResult(NOTHING)
    return MigrationResult(DONE, sources=sources, counts={"rows": moved, "orphans": orphans})


def cleanup(ctx: MigrationContext) -> None:
    apps = ctx.workspace / "apps"
    if not apps.is_dir():
        return
    for path in apps.glob(f"*/data/*.jsonl{MIGRATED}"):
        path.unlink(missing_ok=True)
