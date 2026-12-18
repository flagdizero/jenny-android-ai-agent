"""Le migrazioni tolte nella 3.1.0: ne resta solo la pulizia dei ``*.migrated``.

Otto migrazioni della 2.1.0 (``undo_cleanup``, ``cron``, ``plans``,
``subagents``, ``staged_taint``, ``small_state``, ``sessions``,
``transcripts``) sono scadute con la 3.1.0 e il codice che leggeva i formati
vecchi non c'è più. Un telefono che le ha fatte con la 2.1.0 o la 3.0.0 ha però
ancora le copie ``*.migrated`` che ognuna toglieva 30 giorni dopo il ``done``:
senza questo modulo resterebbero per sempre (decine di MB sul telefono di
prova). Le righe tengono gli stessi nomi, così ``migration_runs`` ritrova la
data del ``done`` e la pulizia arriva al suo giorno.

``run`` non legge niente: su un telefono che non le aveva fatte (una 2.0.0
installata a mano sopra) non c'è più niente da convertire, e la 3.1.0 si offre
in aggiornamento solo da una build che le aveva (``min_supported_code`` del
manifest). Da togliere con la 3.2.0, quando i 30 giorni sono passati per tutti.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from jenny.db_migration.registry import NOTHING, Migration, MigrationContext, MigrationResult

REMOVE_AFTER = "3.2.0"


def _nothing(_ctx: MigrationContext) -> MigrationResult:
    return MigrationResult(status=NOTHING)


def _rmtree(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


def _cron(ctx: MigrationContext) -> None:
    _rmtree(ctx.workspace / "cron.migrated")


def _plans(ctx: MigrationContext) -> None:
    _rmtree(ctx.runtime_root / "plans.migrated")


def _subagents(ctx: MigrationContext) -> None:
    for name in ("records", "running", "activity"):
        _rmtree(ctx.workspace / "subagents" / f"{name}.migrated")


def _staged_taint(ctx: MigrationContext) -> None:
    staged = ctx.workspace / ".jenny" / "staged"
    if staged.is_dir():
        for path in staged.glob("*/meta.json.migrated"):
            path.unlink(missing_ok=True)
    (ctx.workspace / ".jenny" / "taint_ledger.json.migrated").unlink(missing_ok=True)


def _small_state(ctx: MigrationContext) -> None:
    (ctx.workspace / ".jenny" / "webui" / "token-usage.json.migrated").unlink(missing_ok=True)


def _sessions(ctx: MigrationContext) -> None:
    _rmtree(ctx.workspace / "sessions.migrated")


def _transcripts(ctx: MigrationContext) -> None:
    _rmtree(ctx.workspace / ".jenny" / "webui.migrated")


def retired_migrations() -> tuple[Migration, ...]:
    """Le righe delle migrazioni tolte, solo per la pulizia (``undo_cleanup`` non ne aveva)."""
    cleanups = (
        ("cron", _cron), ("plans", _plans), ("subagents", _subagents),
        ("staged_taint", _staged_taint), ("small_state", _small_state),
        ("sessions", _sessions), ("transcripts", _transcripts),
    )
    return tuple(Migration(name, remove_after=REMOVE_AFTER, run=_nothing, cleanup=cleanup)
                 for name, cleanup in cleanups)
