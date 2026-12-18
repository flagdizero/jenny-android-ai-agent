"""Le migrazioni tolte nella 3.1.0 lasciano solo la pulizia dei ``*.migrated``."""

from __future__ import annotations

from pathlib import Path

import pytest

from jenny import db as jdb
from jenny.db_migration import KEEP_MIGRATED_S, run_pending
from jenny.db_migration.registry import CLEANED, DONE, NOTHING, MigrationResult
from jenny.db_migration.retired import retired_migrations
from jenny.db_migration.runs import last_run, record

DONE_AT = 1_000_000.0


@pytest.fixture
def workspace(tmp_path: Path):
    ws = tmp_path / "workspace"
    ws.mkdir()
    yield ws
    jdb.close_all()


def _leftovers(ws: Path) -> list[Path]:
    """Quel che le otto migrazioni della 2.1.0 lasciavano accanto ai dati."""
    runtime = ws.parent
    dirs = [ws / "cron.migrated", runtime / "plans.migrated",
            ws / "subagents" / "records.migrated", ws / "subagents" / "running.migrated",
            ws / "subagents" / "activity.migrated", ws / "sessions.migrated",
            ws / ".jenny" / "webui.migrated"]
    for d in dirs:
        d.mkdir(parents=True)
        (d / "x.json").write_text("{}")
    files = [ws / ".jenny" / "staged" / "a" / "meta.json.migrated",
             ws / ".jenny" / "taint_ledger.json.migrated",
             ws / ".jenny" / "webui" / "token-usage.json.migrated"]
    for f in files:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("{}")
    return dirs + files


def test_a_phone_that_migrated_loses_the_copies_thirty_days_later(workspace: Path) -> None:
    state = jdb.database(workspace.parent, jdb.STATE)
    names = [m.name for m in retired_migrations()]
    for name in names:
        record(state, name, MigrationResult(DONE), started_at=DONE_AT, finished_at=DONE_AT)
    left = _leftovers(workspace)
    # La cartella viva accanto a una copia resta.
    (workspace / ".jenny" / "webui" / "keep.json").write_text("{}")

    before = run_pending(workspace, registry=retired_migrations(), now=DONE_AT + 60)
    assert set(before.values()) == {"skipped"}
    assert all(p.exists() for p in left)

    after = run_pending(workspace, registry=retired_migrations(),
                        now=DONE_AT + KEEP_MIGRATED_S + 60)
    assert after == dict.fromkeys(names, CLEANED)
    assert not [p for p in left if p.exists()]
    assert (workspace / ".jenny" / "webui" / "keep.json").exists()
    assert all(last_run(state, n)["status"] == CLEANED for n in names)


def test_a_new_phone_records_nothing_and_reads_nothing(workspace: Path) -> None:
    (workspace / "sessions").mkdir()
    (workspace / "sessions" / "old.jsonl").write_text("{}\n")
    outcome = run_pending(workspace, registry=retired_migrations(), now=DONE_AT)
    assert set(outcome.values()) == {NOTHING}
    assert (workspace / "sessions" / "old.jsonl").exists()
