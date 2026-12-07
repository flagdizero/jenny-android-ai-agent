"""Quanto pesa la lista degli strumenti che Jenny riceve a ogni turno.

Sta in testa a ogni richiesta al provider. Dal 26/11/2026 Jenny ha anche
``note``, ``page``, ``board`` e ``notebook`` in ogni posto, perché una modifica
non costi un aiutante: questo file tiene il conto di quel che è costato, e
impedisce che cresca senza che nessuno lo decida. I numeri sono tetti, non
obiettivi: abbassarli quando uno schema si accorcia.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jenny.agent.tools.context import ToolContext
from jenny.agent.tools.file_state import FileStates
from jenny.agent.tools.loader import ToolLoader
from jenny.agent.tools.registry import ToolRegistry
from jenny.config.schema import ToolsConfig

# Lo scope dell'orchestratore come lo dà il loader, senza i servizi che un test
# non ha (lo scheduler, le altre Jenny, il telefono): è la parte che questo
# taglio ha cambiato. Su ``main`` il 26/11/2026 erano 30.684 caratteri.
# 39.000 su main dal 04/12/2026: ``debug`` (≈1.600) ha preso il posto di
# ``get_recent_logs`` (≈600) con lo schema già completo dei tagli seguenti
# (``report``/``exits``/``manual``), deciso con l'utente perché la lista non cambi
# più; con il ``debugger`` in ``spawn`` fanno ≈1.200 caratteri in più.
# Su questo ramo ci sono anche i due strumenti dei flussi (``flow``, 3.486
# caratteri, e ``flow_arrived``): 4.500 sopra il tetto di main.
_ORCHESTRATOR_MAX_CHARS = 43_500

_PER_TOOL_MAX_CHARS = {
    "note": 2_000,
    "page": 2_200,
    "board": 4_600,
    "notebook": 3_300,
}


@pytest.fixture
def schemas(tmp_path: Path) -> dict[str, int]:
    ctx = ToolContext(config=ToolsConfig(), workspace=str(tmp_path),
                      file_states=FileStates(), orchestrator=True)
    registry = ToolRegistry()
    ToolLoader().load(ctx, registry, scope="orchestrator")
    return {
        d["function"]["name"]: len(json.dumps(d, ensure_ascii=False))
        for d in registry.get_definitions()
    }


def test_the_orchestrator_tool_list_stays_under_its_ceiling(schemas: dict[str, int]) -> None:
    total = sum(schemas.values())
    heaviest = sorted(schemas.items(), key=lambda kv: -kv[1])[:5]

    assert total <= _ORCHESTRATOR_MAX_CHARS, (
        f"the tool list is {total} characters (ceiling {_ORCHESTRATOR_MAX_CHARS}); "
        f"heaviest: {heaviest}"
    )


@pytest.mark.parametrize("name", sorted(_PER_TOOL_MAX_CHARS))
def test_the_tools_jenny_writes_with_stay_narrow(schemas: dict[str, int], name: str) -> None:
    assert schemas[name] <= _PER_TOOL_MAX_CHARS[name], (
        f"`{name}` is {schemas[name]} characters (ceiling {_PER_TOOL_MAX_CHARS[name]})"
    )


def test_jenny_has_the_three_writes_and_the_bulk_read(schemas: dict[str, int]) -> None:
    assert {"note", "page", "board", "notebook"} <= set(schemas)
    assert "journal_append" not in schemas, "the old name is an alias, never a listed tool"
