"""Il tool ``debug``: Jenny legge per intero i propri log, a pagine.

Copre le quattro sorgenti (tre su disco e l'anello in memoria), la paginazione
esatta (le pagine messe in fila sono il file), ``grep`` con livello, contesto e
finestre di tempo, ``verbose`` a tempo, i rifiuti nei turni per un'altra Jenny e
lo schema, che da qui in avanti non cambia (la lista dei tool apre la cache del
provider).

Buffer e sink di loguru sono stato di modulo: ogni test li ripulisce.
"""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

import pytest
from loguru import logger

from jenny.agent.tools import diagnostics
from jenny.agent.tools.diagnostics import (
    ACTIONS,
    BANNER,
    SOURCES,
    DebugTool,
    install_log_buffer,
    parse_when,
)
from jenny.diagnostics import logfiles


@pytest.fixture(autouse=True)
def _isolated_log_state():
    diagnostics._LOG_BUFFER.clear()
    logfiles.uninstall()
    yield
    if diagnostics._SINK_ID is not None:
        try:
            logger.remove(diagnostics._SINK_ID)
        except ValueError:
            pass
        diagnostics._SINK_ID = None
    diagnostics._LOG_BUFFER.clear()
    logfiles.uninstall()


def _line(stamp: str, level: str, text: str) -> str:
    return f"{stamp}.000 | {level: <8} | jenny.x:f:1 - {text}"


def _write(logs: Path, name: str, lines: list[str]) -> None:
    logs.mkdir(parents=True, exist_ok=True)
    (logs / name).write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Schema e registrazione
# ---------------------------------------------------------------------------


def test_the_module_registers_only_debug():
    assert diagnostics.TOOLS == [DebugTool]
    assert DebugTool().name == "debug"
    assert DebugTool().read_only is True


def test_schema_is_the_whole_final_one():
    """Le azioni dei tagli seguenti ci sono già: lo schema non cambierà."""
    params = DebugTool().parameters
    assert params["required"] == ["action"]
    assert set(params["properties"]) == {
        "action", "source", "from_line", "limit", "since", "until", "pattern",
        "context", "level", "on",
    }
    assert tuple(params["properties"]["action"]["enum"]) == ACTIONS
    assert tuple(params["properties"]["source"]["enum"]) == SOURCES


def test_scope_is_main_agent_and_debug_only():
    assert DebugTool._scopes == {"core", "orchestrator", "debug"}


@pytest.mark.parametrize("action", ["report", "exits", "manual"])
async def test_later_actions_say_they_are_not_there_yet(action, tmp_path):
    out = await DebugTool(tmp_path).execute(action=action)
    assert out.startswith("Not available yet")


# ---------------------------------------------------------------------------
# memory
# ---------------------------------------------------------------------------


async def test_memory_source_reads_real_loguru_lines(tmp_path):
    install_log_buffer()
    logger.debug("marker-debug-memory-token")
    out = await DebugTool(tmp_path).execute(action="read", source="memory")
    assert out.startswith(BANNER)
    assert "marker-debug-memory-token" in out


def test_install_log_buffer_is_idempotent():
    install_log_buffer()
    first = diagnostics._SINK_ID
    install_log_buffer()
    assert diagnostics._SINK_ID == first


async def test_memory_buffer_is_redacted(tmp_path):
    install_log_buffer()
    logger.info("calling https://x.test/v1?api_key=abcdef123456 now")
    out = await DebugTool(tmp_path).execute(action="grep", source="memory", pattern="calling")
    assert "abcdef123456" not in out
    assert "api_key=REDACTED" in out


# ---------------------------------------------------------------------------
# read: pagine
# ---------------------------------------------------------------------------


async def test_pages_put_together_are_the_whole_log(tmp_path):
    lines = [_line("2026-12-04 10:00:00", "INFO", f"row-{i}") for i in range(1, 451)]
    # Un traceback a metà: righe senza orario, che vanno lette come le altre.
    lines[200:200] = ["Traceback (most recent call last):", '  File "x.py", line 1', "Boom"]
    _write(tmp_path, "jenny.log", lines)
    tool = DebugTool(tmp_path)
    got: list[str] = []
    start = 1
    while True:
        out = await tool.execute(action="read", source="jenny", from_line=start, limit=100)
        body = out.splitlines()[2:]
        body = [b for b in body if not b.endswith("reads on.") and "reads the page before" not in b]
        got.extend(body)
        if "reads on." not in out:
            break
        start += 100
    assert got == lines


async def test_read_without_position_returns_the_newest_page(tmp_path):
    _write(tmp_path, "jenny.log", [_line("2026-12-04 10:00:00", "INFO", f"r{i}") for i in range(300)])
    out = await DebugTool(tmp_path).execute(action="read", limit=10)
    assert "jenny: lines 291-300 of 300." in out
    assert "r299" in out and "r289" not in out
    assert "290 earlier lines" in out


async def test_rotated_files_are_read_oldest_first(tmp_path):
    _write(tmp_path, "jenny.log.2", [_line("2026-12-01 10:00:00", "INFO", "oldest")])
    _write(tmp_path, "jenny.log.1", [_line("2026-12-02 10:00:00", "INFO", "middle")])
    _write(tmp_path, "jenny.log", [_line("2026-12-03 10:00:00", "INFO", "newest")])
    out = await DebugTool(tmp_path).execute(action="read", from_line=1)
    body = out.splitlines()
    assert [b.rsplit(" - ", 1)[1] for b in body[2:5]] == ["oldest", "middle", "newest"]


async def test_read_since_and_until(tmp_path):
    rows = [_line(f"2026-12-04 {h:02d}:00:00", "INFO", f"at-{h}") for h in range(8, 18)]
    _write(tmp_path, "jenny.log", rows)
    out = await DebugTool(tmp_path).execute(
        action="read", since="2026-12-04 10:00", until="2026-12-04 12:30"
    )
    assert "at-10" in out and "at-12" in out
    assert "at-9" not in out and "at-13" not in out


async def test_page_is_cut_by_size_not_only_by_lines(tmp_path):
    big = "x" * 1000
    _write(tmp_path, "jenny.log", [_line("2026-12-04 10:00:00", "INFO", big) for _ in range(100)])
    out = await DebugTool(tmp_path).execute(action="read", from_line=1, limit=100)
    assert len(out) < diagnostics.MAX_CHARS + 2000
    assert "reads on." in out


async def test_empty_and_missing_logs(tmp_path):
    out = await DebugTool(tmp_path / "nothing").execute(action="read", source="errors")
    assert "No lines in errors yet." in out
    out = await DebugTool(None).execute(action="sources")
    assert "no log files on this install" in out


async def test_bad_arguments_are_explained(tmp_path):
    tool = DebugTool(tmp_path)
    assert "Unknown source" in await tool.execute(action="read", source="disk")
    assert "Could not read since" in await tool.execute(action="read", since="ieri")
    assert "Invalid pattern" in await tool.execute(action="grep", pattern="(")
    assert "needs a pattern" in await tool.execute(action="grep")


# ---------------------------------------------------------------------------
# grep
# ---------------------------------------------------------------------------


async def test_grep_level_context_and_numbers(tmp_path):
    rows = [
        _line("2026-12-04 10:00:00", "INFO", "cron: job ok"),
        _line("2026-12-04 10:01:00", "ERROR", "cron: job failed"),
        "Traceback (most recent call last):",
        "ValueError: bad schedule",
        _line("2026-12-04 10:02:00", "INFO", "after"),
    ]
    _write(tmp_path, "jenny.log", rows)
    tool = DebugTool(tmp_path)
    out = await tool.execute(action="grep", pattern="cron", level="ERROR")
    assert "1 matches for 'cron'" in out
    assert "2: " in out and "job ok" not in out
    # Il seguito di una riga eredita il suo livello: il traceback si trova da ERROR.
    out = await tool.execute(action="grep", pattern="ValueError", level="ERROR", context=1)
    assert "4: ValueError: bad schedule" in out
    assert "3: Traceback" in out and "5: " in out


async def test_grep_shows_the_newest_matches_first_cut(tmp_path):
    _write(tmp_path, "jenny.log", [_line("2026-12-04 10:00:00", "INFO", f"hit {i}") for i in range(20)])
    out = await DebugTool(tmp_path).execute(action="grep", pattern="hit", limit=5)
    assert "20 matches" in out
    assert "hit 19" in out and "hit 14" not in out
    assert "15 older ones not shown" in out


# ---------------------------------------------------------------------------
# sources e verbose
# ---------------------------------------------------------------------------


async def test_sources_lists_every_log(tmp_path):
    _write(tmp_path, "jenny.log", [_line("2026-12-04 10:00:00", "INFO", "a")])
    _write(tmp_path, "errors.log", [_line("2026-12-04 10:00:00", "ERROR", "b")])
    out = await DebugTool(tmp_path).execute(action="sources")
    assert "- jenny: 1 lines in 1 file(s)" in out
    assert "- errors: 1 lines in 1 file(s)" in out
    assert "- verbose: 0 lines in 0 file(s)" in out
    assert "- memory:" in out
    assert "Verbose (DEBUG on disk) is off." in out


async def test_verbose_turns_on_and_off(tmp_path):
    tool = DebugTool(tmp_path)
    out = await tool.execute(action="verbose")
    assert "DEBUG lines go to disk until" in out
    assert logfiles.read_verbose_until(tmp_path) > time.time() + 7000
    assert "is on until" in await tool.execute(action="sources")
    out = await tool.execute(action="verbose", on=False)
    assert "no longer" in out
    assert logfiles.read_verbose_until(tmp_path) == 0.0


# ---------------------------------------------------------------------------
# I turni per un'altra Jenny
# ---------------------------------------------------------------------------


async def test_refused_in_a_request_to_act_from_another_jenny(tmp_path):
    from jenny.peers import gate

    with gate.entered({"peer": "a" * 32, "qid": "b" * 32}):
        out = await DebugTool(tmp_path).execute(action="sources")
    assert out.startswith("Refused")


async def test_refused_in_a_line_turn(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from jenny.agent.tools import context as tool_context
    from jenny.peers.line import LINE_PEER_META

    monkeypatch.setattr(
        tool_context, "current_request_context",
        lambda: SimpleNamespace(metadata={LINE_PEER_META: "c" * 32}),
    )
    out = await DebugTool(tmp_path).execute(action="sources")
    assert out.startswith("Refused")


def test_the_peer_gate_never_lets_it_run():
    from jenny.peers.gate import NEVER_TOOLS

    assert "debug" in NEVER_TOOLS


# ---------------------------------------------------------------------------
# Orari
# ---------------------------------------------------------------------------


def test_parse_when_forms():
    now = datetime(2026, 12, 4, 15, 0).timestamp()
    assert parse_when("-2h", now) == now - 7200
    assert parse_when("30m", now) == now - 1800
    assert parse_when("1d", now) == now - 86400
    assert parse_when("14:05", now) == datetime(2026, 12, 4, 14, 5).timestamp()
    # Un'ora che oggi non è ancora venuta è di ieri.
    assert parse_when("16:00", now) == datetime(2026, 12, 3, 16, 0).timestamp()
    assert parse_when("2026-12-01 08:30", now) == datetime(2026, 12, 1, 8, 30).timestamp()
    assert parse_when("ieri", now) is None
    assert parse_when("", now) is None
