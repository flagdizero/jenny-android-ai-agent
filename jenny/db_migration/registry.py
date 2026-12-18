"""Le migrazioni, in ordine, e cosa porta ciascuna.

Ogni migrazione legge da sola i file di un formato vecchio (con
``utils.path.read_json``/``iter_jsonl``, mai con le classi che li scrivevano:
quelle non ci sono più) e scrive attraverso l'interfaccia pubblica del nuovo
archivio. Così cancellarne il modulo non tocca niente del core.

``remove_after`` è la versione di Jenny da cui il modulo va cancellato:
``tests/db_migration/test_expiry.py`` diventa rosso quando ``pyproject.toml`` la
raggiunge. Di partenza, tre versioni minori dopo quella che la introduce.

Il salto da 2.1.0 a 3.0.0 (14/12/2026) le avrebbe fatte scadere tutte alla prima
release dopo quella che le porta: un telefono ancora sulla 2.0.0 avrebbe
aggiornato senza convertire niente. Le scadenze si sono spostate della stessa
distanza (2.3.0 → 3.1.0, 2.4.0 → 3.2.0): contano le release, non il numero.
Le otto scadute con la 3.1.0 (18/12/2026) sono tolte; ne resta la pulizia, in
``retired.py``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jenny.db.database import Database

DONE = "done"
NOTHING = "nothing"
FAILED = "failed"
CLEANED = "cleaned"


@dataclass(frozen=True)
class MigrationContext:
    workspace: Path
    runtime_root: Path
    state: Database
    undo: Database


@dataclass
class MigrationResult:
    status: str  # DONE | NOTHING | FAILED
    sources: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    error: str | None = None


@dataclass(frozen=True)
class Migration:
    name: str
    remove_after: str
    run: Callable[[MigrationContext], MigrationResult]
    # I resti da togliere 30 giorni dopo il ``done`` (i ``*.migrated``): fino ad
    # allora tornare a un APK vecchio ritrova i dati.
    cleanup: Callable[[MigrationContext], None] | None = None
    # Se ci sono ancora file vecchi da portare. Una migrazione ``done`` rigira
    # quando tornano: il ripristino di uno snapshot di prima riporta i file
    # vecchi nel workspace, e la riga ``done`` non deve lasciarli lì.
    pending: Callable[[MigrationContext], bool] | None = None


def migrations() -> tuple[Migration, ...]:
    """L'elenco, letto a ogni boot: un modulo per archivio, in ordine."""
    from jenny.db_migration import memory_page, notebook_app_data, notebook_skills
    from jenny.db_migration.retired import retired_migrations

    return (
        # Le otto della 2.1.0, tolte nella 3.1.0: ne resta la pulizia dei
        # ``*.migrated`` (v. ``retired``).
        *retired_migrations(),
        # Non tocca il database e non rinomina niente: copia gli appunti di
        # ``MEMORY.md`` in pagine, e il file resta (v. il suo modulo).
        Migration("memory_page", remove_after="3.2.0", run=memory_page.run,
                  pending=memory_page.pending),
        # Non tocca il database: sposta file da ``apps/`` ai quaderni (v. il suo modulo).
        Migration("notebook_app_data", remove_after="3.2.0", run=notebook_app_data.run,
                  pending=notebook_app_data.pending, cleanup=notebook_app_data.cleanup),
        # Sposta le skill di quaderno da ``skills/`` ai quaderni (v. il suo modulo).
        Migration("notebook_skills", remove_after="3.2.0", run=notebook_skills.run,
                  pending=notebook_skills.pending),
    )
