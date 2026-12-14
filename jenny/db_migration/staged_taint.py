"""Il registro del taint nel database.

Fino alla 2.x il registro del taint era ``.jenny/taint_ledger.json`` =
``{"v": 1, "entries": {rel: {"t", "src"}}}``, e diventa la tabella
``taint_ledger``. Si fonde per percorso: una riga che il database ha già resta
com'è. Poi il file prende il suffisso ``.migrated``, e 30 giorni dopo se ne va.

Fino al 14/12/2026 portava anche le descrizioni delle bozze (``.jenny/staged/
<id>/meta.json``) nella tabella ``staged_drafts``: le bozze non ci sono più, e
quelle rimaste le scarta ``runtime/drafts_gone.py``, dicendolo all'utente. Il
nome della migrazione resta, perché la sua riga ``done`` è già nei database.
"""

from __future__ import annotations

import json
from pathlib import Path

from jenny.db_migration.registry import DONE, NOTHING, MigrationContext, MigrationResult

STAGED = (".jenny", "staged")
LEDGER = (".jenny", "taint_ledger.json")
_SUFFIX = ".migrated"


def pending(ctx: MigrationContext) -> bool:
    return ctx.workspace.joinpath(*LEDGER).is_file()


def run(ctx: MigrationContext) -> MigrationResult:
    from jenny import db
    from jenny.security.taint_ledger import SCHEMA as TAINT_SCHEMA

    ledger = ctx.workspace.joinpath(*LEDGER)
    if not ledger.is_file():
        return MigrationResult(NOTHING)
    database = db.database_for_workspace(ctx.workspace, db.STATE)
    database.require(TAINT_SCHEMA)

    raw = _json(ledger)
    entries = raw.get("entries") if isinstance(raw, dict) else None
    taints = [(k, v) for k, v in (entries or {}).items()
              if isinstance(k, str) and isinstance(v, dict)]

    counts = {"taint": 0}
    with database.write() as conn:
        have = {r["path"] for r in conn.execute("SELECT path FROM taint_ledger")}
        for rel, entry in taints:
            if rel in have:
                continue
            conn.execute("INSERT INTO taint_ledger(path, t, src) VALUES (?, ?, ?)",
                         (rel, int(entry.get("t") or 0), entry.get("src")))
            counts["taint"] += 1

    ledger.replace(ledger.with_name(ledger.name + _SUFFIX))
    return MigrationResult(DONE, sources=["/".join(LEDGER)], counts=counts)


def cleanup(ctx: MigrationContext) -> None:
    base = ctx.workspace.joinpath(*STAGED)
    if base.is_dir():
        for path in base.glob("*/meta.json" + _SUFFIX):
            path.unlink(missing_ok=True)
    ledger = ctx.workspace.joinpath(*LEDGER)
    ledger.with_name(ledger.name + _SUFFIX).unlink(missing_ok=True)


def _json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
