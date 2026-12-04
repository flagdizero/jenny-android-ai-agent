"""Il rapporto di salute: i controlli leggono oggetti finti, il rapporto li mette in fila."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from jenny.agent.tools.diagnostics import DebugTool
from jenny.diagnostics import health
from jenny.diagnostics.health import Finding

NOW = datetime(2026, 12, 4, 15, 0).timestamp()


def _clock() -> float:
    return NOW


def _log(stamp: float, level: str, where: str, text: str) -> str:
    t = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stamp))
    return f"{t}.000 | {level: <8} | {where} - {text}"


# ---------------------------------------------------------------------------
# Registro e rapporto
# ---------------------------------------------------------------------------


async def test_a_slow_or_broken_check_is_a_line_not_a_hole():
    async def slow() -> list[Finding]:
        await asyncio.Event().wait()  # non arriva mai: lo ferma il tempo massimo
        return []

    async def broken() -> list[Finding]:
        raise RuntimeError("boom sk-abcdefghijklmnopqrstu")

    async def fine() -> list[Finding]:
        return [Finding("ok", "all good")]

    results = await health.run_checks({"slow": slow, "broken": broken, "fine": fine},
                                      timeout=0.05)
    out = dict(results)
    assert "did not answer" in out["slow"][0].text
    assert "RuntimeError: boom" in out["broken"][0].text
    assert "abcdefghijklmnopqrstu" not in out["broken"][0].text
    assert out["fine"][0].text == "all good"


def test_render_puts_faults_first_and_counts():
    text = health.render([
        ("a", [Finding("ok", "fine")]),
        ("b", [Finding("attention", "look", "debug action=grep pattern=b")]),
        ("c", [Finding("fault", "broken", "here")]),
        ("d", []),
    ], now=NOW)
    lines = text.splitlines()
    assert lines[0].startswith("Health report, 2026-12-04 15:00: 1 fault(s), 1 thing(s)")
    assert lines[1].startswith("FAULT c: broken  → here")
    assert lines[2].startswith("LOOK  b: look")
    assert lines[3] == "ok    a: fine"
    assert "(nothing to say: d)" in text


async def test_report_uses_the_registry_and_falls_back_to_the_logs(tmp_path):
    out = await DebugTool(tmp_path).execute(action="report")
    assert out.startswith("Health report")
    assert "life:" in out and "errors:" in out

    async def only() -> list[Finding]:
        return [Finding("fault", "the only check")]

    health.register("only", only)
    out = await DebugTool(tmp_path).execute(action="report")
    assert "FAULT only: the only check" in out
    assert "life:" not in out


async def test_report_is_refused_for_another_jenny(tmp_path):
    from jenny.peers import gate

    with gate.entered({"peer": "a" * 32, "qid": "b" * 32}):
        out = await DebugTool(tmp_path).execute(action="report")
    assert out.startswith("Refused")


# ---------------------------------------------------------------------------
# I controlli
# ---------------------------------------------------------------------------


async def test_life_counts_boots_and_reports_bad_exits(tmp_path):
    lines = [_log(NOW - 3600 * i, "INFO", "jenny.android_entry:x:1", "BOOT jenny 2 pid 1")
             for i in range(5)]
    lines.append(_log(NOW - 3 * 86400, "INFO", "jenny.android_entry:x:1", "BOOT jenny 2 pid 1"))
    (tmp_path / "jenny.log").write_text("\n".join(lines) + "\n")
    (tmp_path / "exits.jsonl").write_text(
        json.dumps({"timestamp": int((NOW - 600) * 1000), "pid": 3, "reason": "anr"}) + "\n"
        + json.dumps({"timestamp": int((NOW - 600) * 1000), "pid": 4, "reason": "low_memory"})
        + "\n")
    found = await health.life_check(tmp_path, now=_clock)()
    assert found[0].level == "attention" and "started 5 time(s)" in found[0].text
    [bad] = found[1:]
    assert bad.level == "fault" and "anr" in bad.text


async def test_provider_fault_only_while_the_last_call_failed():
    from jenny.providers import base
    from jenny.providers.base import LLMResponse

    base.reset_recent_outcomes()
    assert (await health.provider_check()())[0].level == "ok"
    base.note_outcome(LLMResponse(content="Error: 401 api_key=abcdefgh12345", finish_reason="error",
                                  error_kind="auth"), "m1")
    [f] = await health.provider_check()()
    assert f.level == "fault" and "m1" in f.text and "abcdefgh12345" not in f.text
    base.note_outcome(LLMResponse(content="hi"), "m1")
    [f] = await health.provider_check()()
    assert f.level == "attention" and "later calls worked" in f.text


async def test_tools_reports_the_tools_off_at_start():
    failure = SimpleNamespace(tool="web_fetch", stage="create", error=ValueError("no proxy"))
    agent = SimpleNamespace(tool_load_failures=[failure])
    [f] = await health.tools_check(lambda: agent)()
    assert f.level == "fault" and "web_fetch" in f.text and "no proxy" in f.text
    [f] = await health.tools_check(lambda: None)()
    assert "not running" in f.text


@dataclass
class _State:
    last_status: str | None = None
    last_error: str | None = None
    last_run_at_ms: int | None = None
    next_run_at_ms: int | None = None
    consecutive_could_not_check: int = 0


@dataclass
class _Job:
    id: str
    name: str
    state: _State = field(default_factory=_State)
    kind: str = "agent_turn"

    @property
    def payload(self) -> Any:
        return SimpleNamespace(kind=self.kind)

    # ``job_display_name`` legge questi.
    @property
    def schedule(self) -> Any:
        return SimpleNamespace(kind="every")


class _Cron:
    def __init__(self, jobs: list[_Job], wakes: list[dict[str, Any]] | None = None) -> None:
        self.jobs, self._wakes = jobs, wakes or []

    def list_jobs(self, include_disabled: bool = False) -> list[_Job]:
        return self.jobs

    def wakes(self, since_ms: int) -> list[dict[str, Any]]:
        return self._wakes


async def test_reminders_failed_late_and_too_many_wakes(monkeypatch):
    from jenny.cron import types

    monkeypatch.setattr(types, "job_display_name", lambda job: job.name)
    now_ms = int(NOW * 1000)
    cron = _Cron([
        _Job("a1", "water", _State(last_status="error", last_error="KeyError: x",
                                   last_run_at_ms=now_ms - 60_000)),
        _Job("b2", "post", _State(next_run_at_ms=now_ms - 3600_000)),
        _Job("c3", "fine", _State(last_status="ok", next_run_at_ms=now_ms + 60_000)),
    ], wakes=[{"job_id": "b2", "name": "post", "n": 70}])
    found = await health.reminders_check(lambda: cron, now=_clock)()
    texts = [(f.level, f.text) for f in found]
    assert ("fault", "reminder 'water' failed at 14:59: KeyError: x") in texts
    assert any(level == "attention" and "'post' should have run at 14:00" in t
               for level, t in texts)
    assert any("woke the model 70 times" in t for _l, t in texts)
    quiet = await health.reminders_check(lambda: _Cron([_Job("c3", "fine")]), now=_clock)()
    assert quiet[0].level == "ok" and "1 reminder(s) on" in quiet[0].text


async def test_helpers_failed_today_only():
    spec = SimpleNamespace(label="find flights")
    rec = lambda state, ended: SimpleNamespace(  # noqa: E731
        state=state, ended_at=ended, spec=spec, lineage_id="L1", error="timeout",
        stop_reason=None)
    manager = SimpleNamespace(list_records=lambda: [
        rec("failed", NOW - 600), rec("done", NOW - 600), rec("failed", NOW - 3 * 86400)])
    found = await health.helpers_check(lambda: SimpleNamespace(subagents=manager), now=_clock)()
    assert len(found) == 1 and "find flights" in found[0].text and "timeout" in found[0].text


async def test_plans_peers_and_dream(monkeypatch):
    plans = SimpleNamespace(list_all=lambda: [
        SimpleNamespace(status="blocked", title="Garden", blocked={"kind": "drafts"}),
        SimpleNamespace(status="running", title="Other", blocked=None),
    ])
    [f] = await health.plans_check(lambda: plans)()
    assert "Garden" in f.text and "drafts" in f.text

    class Link:
        async def status(self) -> dict[str, Any]:
            return {"peers": [{"name": "Work", "queued": 3, "last_error": "timeout",
                               "last_seen_ms": 0},
                              {"name": "Home", "queued": 0, "last_error": "old"}]}

    [f] = await health.peers_check(lambda: Link(), now=_clock)()
    assert "3 message(s) waiting for Work, never reached" in f.text

    from jenny.agent import dream

    monkeypatch.setattr(dream, "_FAILURES", {"nb:garden": 3})
    [f] = await health.dream_check()()
    assert f.level == "fault" and "nb:garden" in f.text


async def test_errors_grouped_by_module(tmp_path):
    lines = [
        _log(NOW - 60, "ERROR", "jenny.cron.service:_run:10", "job crashed"),
        "Traceback (most recent call last):",
        _log(NOW - 30, "ERROR", "jenny.cron.service:_run:10", "job crashed again"),
        _log(NOW - 20, "WARNING", "jenny.peers.link:send:5", "slow"),
        _log(NOW - 2 * 86400, "ERROR", "jenny.old:x:1", "long ago"),
    ]
    (tmp_path / "errors.log").write_text("\n".join(lines) + "\n")
    [f] = await health.errors_check(tmp_path, now=_clock)()
    assert f.text.startswith("2 error(s) from jenny.cron.service in 24 h, the last: job crashed again")
    assert "pattern=jenny.cron.service" in f.where
    (tmp_path / "errors.log").write_text(lines[3] + "\n")
    [f] = await health.errors_check(tmp_path, now=_clock)()
    assert f.level == "ok" and "1 warning(s)" in f.text


async def test_phone_settings_that_break_reminders(monkeypatch):
    from jenny.runtime import exits

    async def fake() -> dict[str, Any]:
        return {"sdk": 37, "release": "17", "device": "Google sdk", "app_version": "2.1 (21)",
                "accessibility": {"screen": True, "hands": False}, "notifications": False,
                "overlay": True, "battery_exempt": False, "exact_alarms": True,
                "location": False}

    monkeypatch.setattr(exits, "device_health", fake)
    found = await health.phone_check()()
    levels = [f.level for f in found]
    assert levels == ["fault", "attention", "ok"]
    assert "screen reading on" in found[-1].text and "phone use off" in found[-1].text


async def test_storage(tmp_path, monkeypatch):
    usage = SimpleNamespace(total=0, used=0, free=100 * 1024 * 1024)
    monkeypatch.setattr(health.shutil, "disk_usage", lambda _p: usage)
    [f] = await health.storage_check(tmp_path)()
    assert f.level == "fault"


# ---------------------------------------------------------------------------
# Il gancio delle estensioni e il container
# ---------------------------------------------------------------------------


def test_extensions_bring_their_checks():
    from jenny import extensions
    from jenny.extensions import Extension, HealthHook

    async def run(_host: Any) -> list[Any]:
        return []

    extensions.reset_for_tests((Extension(name="x", health_checks=(HealthHook("x copy", run),)),))
    try:
        assert [h.name for h in extensions.health_hooks()] == ["x copy"]
    finally:
        extensions.reset_for_tests(None)


def test_the_drive_registers_a_check():
    from jenny_extensions.drive import EXTENSION

    assert [h.name for h in EXTENSION.health_checks] == ["drive copy"]


def test_checks_have_no_name_of_an_extension():
    text = Path("jenny/diagnostics/health.py").read_text()
    assert "drive" not in text.lower()
