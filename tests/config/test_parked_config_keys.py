"""Le manopole dei lavori a orario tolti: nel file restano, e nessuno le nomina.

Il 27/11/2026 sono usciti il giardiniere, il Dream a intervalli coi suoi tetti
e la sua revisione, e l'interruttore che compattava le chat dei quaderni. Un
``config.json`` scritto prima li porta tutti. Due cose devono valere insieme:

- **nessun avviso**: «Config keys not recognised» suonava a ogni lettura della
  config, cioè più volte al minuto (visto sull'emulatore al primo avvio);
- **restano nel file**, anche dopo una scrittura: tornare alla versione di
  prima col file com'è deve ritrovarle. È la differenza da una chiave ritirata
  (``RETIRED_KEY_PATHS``), che alla prima scrittura cade.
"""

from __future__ import annotations

import json
from pathlib import Path

from loguru import logger as loguru_logger

from jenny.config.loader import load_config_with_raw
from jenny.config.schema import CURRENT_CONFIG_VERSION
from jenny.config.store import mutate

_BEFORE = {
    "configVersion": CURRENT_CONFIG_VERSION,
    "agents": {"defaults": {
        "compactProjectsWhenIdle": True,
        "gardener": {"enabled": True, "intervalMin": 30, "idleMin": 30,
                     "minHoursBetweenPasses": 6},
        "dream": {"enabled": False, "intervalH": 2, "memoryBudgetChars": 3000,
                  "userBudgetChars": 3000, "soulBudgetChars": 6000, "reviewEveryRuns": 12},
    }},
}


def _warnings_while(fn) -> list[str]:
    records: list[str] = []
    handler = loguru_logger.add(lambda m: records.append(str(m)), level="WARNING")
    try:
        fn()
    finally:
        loguru_logger.remove(handler)
    return [r for r in records if "not recognised" in r]


def test_the_old_worker_settings_are_read_without_a_word(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps(_BEFORE), encoding="utf-8")

    assert _warnings_while(lambda: load_config_with_raw(path)) == []
    config, _raw = load_config_with_raw(path)
    # Quel che questa versione legge ancora lo legge: Dream era spento, e resta spento.
    assert config.agents.defaults.dream.enabled is False


async def test_a_write_keeps_them_in_the_file(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps(_BEFORE), encoding="utf-8")

    def change(config) -> None:
        config.agents.defaults.dream.max_passes_per_day = 5

    await mutate(change, config_path=path)

    after = json.loads(path.read_text(encoding="utf-8"))["agents"]["defaults"]
    assert after["compactProjectsWhenIdle"] is True
    assert after["gardener"] == _BEFORE["agents"]["defaults"]["gardener"]
    assert after["dream"]["intervalH"] == 2 and after["dream"]["reviewEveryRuns"] == 12
    assert after["dream"]["maxPassesPerDay"] == 5


def test_a_key_nobody_ever_wrote_still_warns(tmp_path: Path) -> None:
    """L'elenco è chiuso: un refuso accanto a una manopola vecchia si dice ancora."""
    path = tmp_path / "config.json"
    data = json.loads(json.dumps(_BEFORE))
    data["agents"]["defaults"]["dream"]["intervalHours"] = 3
    path.write_text(json.dumps(data), encoding="utf-8")

    hits = _warnings_while(lambda: load_config_with_raw(path))

    assert len(hits) == 1 and "agents.defaults.dream.intervalHours" in hits[0]
    assert "gardener" not in hits[0] and "intervalH," not in hits[0]
