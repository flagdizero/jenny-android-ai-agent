"""Un promemoria scritto da un'altra build non perde i campi che questa non conosce.

Il servizio rilegge ogni riga in un ``CronJob`` e la riscrive intera a ogni
salvataggio. Fino al 27/11/2026 quel che ``_parse_job`` non leggeva spariva al
primo salvataggio: una build senza una funzione, installata sopra una che l'ha —
la via di ritorno dopo un aggiornamento, o un ramo con una funzione in più —
cancellava in silenzio i suoi campi da ogni promemoria, e la build di prima,
rimessa, non li ritrovava più.
"""

from __future__ import annotations

import asyncio
import copy
import time

import pytest

from jenny.cron import store as cron_store
from jenny.cron.service import _KNOWN_KEYS, CronService
from jenny.cron.types import CronSchedule

_HOUR = 3_600_000


@pytest.fixture
async def running(tmp_path):
    service = CronService(tmp_path / "workspace", on_job=lambda _: asyncio.sleep(0))
    service._running = True
    yield service
    service.stop()


def _row_from_a_newer_build(job_id: str = "j1") -> dict:
    now = int(time.time() * 1000)
    return {
        "id": job_id,
        "name": "annaffia",
        "enabled": True,
        "tier": "gold",
        "schedule": {"kind": "every", "everyMs": _HOUR, "atMs": None, "expr": None, "tz": None,
                     "jitterMs": 500},
        "payload": {
            "kind": "agent_turn", "mode": "reminder", "message": "annaffia il ficus",
            "sessionKey": "websocket:default", "originChannel": "websocket",
            "originChatId": "default", "originMetadata": {},
            "why": "wiki/ficus.md",
            "board": {"notebook": "piante", "card": "c1", "section": "s1",
                      "lane": {"id": "l1", "step": 2}},
            "voice": "calm",
        },
        "state": {"nextRunAtMs": now + _HOUR, "runHistory": [], "streak": 4},
        "createdAtMs": now,
        "updatedAtMs": now,
    }


def _stored(service: CronService, job_id: str = "j1") -> dict:
    return next(r for r in cron_store.load_rows(service._db) if r["id"] == job_id)


async def test_fields_this_build_does_not_know_survive_a_save(running) -> None:
    service = running
    cron_store.save_rows(service._db, [_row_from_a_newer_build()])

    job = service.get_job("j1")
    assert job is not None
    service.set_paused("j1", True)

    row = _stored(service)
    assert row.get("pausedAtMs"), "il salvataggio c'è stato"
    assert row["tier"] == "gold"
    assert row["schedule"]["jitterMs"] == 500
    assert row["payload"]["voice"] == "calm"
    assert row["payload"]["board"]["lane"] == {"id": "l1", "step": 2}
    assert row["state"]["streak"] == 4


async def test_a_known_field_the_user_cleared_does_not_come_back(running) -> None:
    """Il rischio di «riporta quel che manca»: un campo tolto apposta che ritorna."""
    service = running
    cron_store.save_rows(service._db, [_row_from_a_newer_build()])
    service._load_store()
    job = next(j for j in service._store.jobs if j.id == "j1")

    job.payload.why = None
    job.payload.board = None
    service._save_store()

    row = _stored(service)
    assert "why" not in row["payload"]
    assert "board" not in row["payload"], "i campi in più del legame non lo ricreano"
    assert row["payload"]["voice"] == "calm"


async def test_a_new_schedule_drops_the_extra_fields_of_the_old_one(running) -> None:
    service = running
    cron_store.save_rows(service._db, [_row_from_a_newer_build()])

    service.update_job("j1", schedule=CronSchedule(kind="every", every_ms=2 * _HOUR))

    row = _stored(service)
    assert row["schedule"]["everyMs"] == 2 * _HOUR
    assert "jitterMs" not in row["schedule"]
    assert row["tier"] == "gold"


async def test_a_removed_job_restored_keeps_them(running) -> None:
    service = running
    cron_store.save_rows(service._db, [_row_from_a_newer_build()])
    assert service.remove_job("j1") == "removed"
    assert service.restore_job("j1") == "restored"
    assert _stored(service)["payload"]["board"]["lane"] == {"id": "l1", "step": 2}


async def test_every_field_the_service_writes_is_declared_known(running) -> None:
    """Un campo scritto ma non dichiarato si porterebbe dietro il valore vecchio.

    Chi aggiunge un campo a ``_job_to_dict`` e dimentica ``_KNOWN_KEYS`` non rompe
    niente oggi, e fra due salvataggi ha un campo che non si riesce più a
    svuotare. Questo test lo ferma qui.
    """
    service = running
    job = service.add_job(
        name="arrivo", message="sei arrivato", session_key="websocket:default",
        origin_channel="websocket", origin_chat_id="default",
        schedule=CronSchedule(kind="zone", lat=45.0, lng=9.0, radius_m=200.0,
                              zone_name="casa", until_ms=int(time.time() * 1000) + 10 * _HOUR),
    )
    job = copy.deepcopy(job)
    job.schedule.precision = "exact"
    job.payload.board = {"notebook": "piante", "card": "c1", "section": "s1"}
    job.payload.why = "wiki/ficus.md"
    job.payload.condition = {"kind": "x"}
    job.payload.autonomous = True
    job.paused_at_ms = 1

    row = CronService._job_to_dict(job)
    levels = {"": row, "schedule": row["schedule"], "payload": row["payload"],
              "state": row["state"], "board": row["payload"]["board"]}
    for level, written in levels.items():
        assert set(written) <= _KNOWN_KEYS[level], (level, set(written) - _KNOWN_KEYS[level])
