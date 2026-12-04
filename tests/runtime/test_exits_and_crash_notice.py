"""Come sono finiti gli avvii di prima, e la riga in chat dopo un crash.

Il bridge Kotlin non c'è fuori dal telefono: si sostituisce ``exits._call``, il
punto da cui passa ogni chiamata.
"""

from __future__ import annotations

import json
import time
from typing import Any

import pytest

from jenny.agent.tools.diagnostics import DebugTool
from jenny.runtime import crash_notice, exits


class _Cron:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def meta(self, key: str) -> str | None:
        return self.data.get(key)

    def set_meta(self, key: str, value: str) -> None:
        self.data[key] = value


class _Agent:
    def __init__(self) -> None:
        self.said: list[tuple[str, str]] = []

    async def say_in_chat(self, chat_id: str, text: str) -> None:
        self.said.append((chat_id, text))


def _android(monkeypatch, rows: list[dict[str, Any]], logcat: str = "") -> list[tuple]:
    calls: list[tuple] = []

    async def fake_call(method: str, *args: Any, default: Any = None) -> Any:
        calls.append((method, *args))
        if method == "exitReasons":
            return json.dumps({"available": True, "exits": rows})
        if method == "dumpLogcat":
            return logcat
        return default

    monkeypatch.setattr(exits, "_call", fake_call)
    return calls


def _row(ts_ms: int, reason: str, pid: int = 100, **extra: Any) -> dict[str, Any]:
    return {"timestamp": ts_ms, "pid": pid, "reason": reason, **extra}


NOW = time.time()
NOW_MS = int(NOW * 1000)


# ---------------------------------------------------------------------------
# exits.jsonl
# ---------------------------------------------------------------------------


async def test_new_exits_are_added_once(tmp_path, monkeypatch):
    _android(monkeypatch, [_row(NOW_MS - 5000, "low_memory"), _row(NOW_MS - 1000, "user_requested", 101)])
    added = await exits.collect_exits(tmp_path)
    assert len(added) == 2
    assert await exits.collect_exits(tmp_path) == []
    assert [r["reason"] for r in exits.read_exits(tmp_path)] == ["low_memory", "user_requested"]
    assert all(r["source"] == "android" for r in exits.read_exits(tmp_path))


async def test_an_abnormal_exit_saves_the_logcat_around_it(tmp_path, monkeypatch):
    calls = _android(
        monkeypatch,
        [_row(NOW_MS - 2000, "crash", description="NullPointerException")],
        logcat="12-04 10:00 E AndroidRuntime: FATAL\n12-04 10:00 I python.stderr: dup\n"
               "token=abcdefghijk",
    )
    await exits.collect_exits(tmp_path)
    [dump] = [c for c in calls if c[0] == "dumpLogcat"]
    assert dump[1] == NOW_MS - 2000 - exits.LOGCAT_BEFORE_S * 1000
    [saved] = list((tmp_path / "logcat").glob("logcat-*.txt"))
    text = saved.read_text()
    assert "FATAL" in text
    assert "python.stderr" not in text
    assert "abcdefghijk" not in text


async def test_webview_sandbox_exits_are_not_jennys(tmp_path, monkeypatch):
    _android(monkeypatch, [
        _row(NOW_MS - 3000, "other", pid=7,
             process="com.google.android.webview:sandboxed_process0:x:0"),
        _row(NOW_MS - 2000, "low_memory", pid=8, process="com.flagdizero.jenny"),
    ])
    added = await exits.collect_exits(tmp_path)
    assert [r["pid"] for r in added] == [8]


async def test_normal_exits_save_no_logcat(tmp_path, monkeypatch):
    calls = _android(monkeypatch, [_row(NOW_MS, "low_memory")])
    await exits.collect_exits(tmp_path)
    assert not [c for c in calls if c[0] == "dumpLogcat"]
    assert not (tmp_path / "logcat").exists()


async def test_saved_logcats_are_capped(tmp_path, monkeypatch):
    for i in range(exits.LOGCAT_KEEP + 3):
        _android(monkeypatch, [_row(NOW_MS - 100_000 * (10 - i), "anr", pid=i)], logcat=f"dump {i}")
        await exits.collect_exits(tmp_path)
    assert len(list((tmp_path / "logcat").glob("logcat-*.txt"))) == exits.LOGCAT_KEEP


async def test_outside_android_nothing_happens(tmp_path):
    assert await exits.collect_exits(tmp_path) == []
    assert await exits.collect_exits(None) == []


def test_a_python_crash_is_recorded(tmp_path):
    exits.note_python_crash(tmp_path, RuntimeError("loop died, key sk-abcdefghijklmnopqrst"),
                            gave_up=True)
    [row] = exits.read_exits(tmp_path)
    assert row["reason"] == "python_crash" and row["gave_up"] is True
    assert "abcdefghijklmnopqrst" not in row["description"]


def test_only_the_newest_rows_are_kept(tmp_path):
    exits.merge_exits(tmp_path, [_row(i, "low_memory", pid=i) for i in range(exits.KEEP_EXITS + 10)])
    rows = exits.read_exits(tmp_path)
    assert len(rows) == exits.KEEP_EXITS
    assert rows[0]["timestamp"] == 10


# ---------------------------------------------------------------------------
# debug action=exits / source=android
# ---------------------------------------------------------------------------


async def test_debug_exits_lists_newest_first_and_marks_the_bad_ones(tmp_path, monkeypatch):
    _android(monkeypatch, [
        _row(NOW_MS - 9000, "low_memory", pid=1),
        _row(NOW_MS - 1000, "anr", pid=2, trace="main thread blocked in X"),
    ])
    out = await DebugTool(tmp_path).execute(action="exits")
    lines = out.splitlines()
    assert lines[2].startswith("! ") and "anr" in lines[2]
    assert "main thread blocked in X" in out
    assert any(line.startswith("- ") and "low_memory" in line for line in lines)


async def test_android_source_reads_crash_files_and_live_logcat(tmp_path, monkeypatch):
    (tmp_path / "crash-kotlin-20261204-100000-000.txt").write_text("kotlin boom\n  at X")
    _android(monkeypatch, [], logcat="12-04 11:00 W WebView: slow")
    out = await DebugTool(tmp_path).execute(action="grep", source="android", pattern="boom|WebView")
    assert "kotlin boom" in out and "WebView: slow" in out


# ---------------------------------------------------------------------------
# La riga in chat
# ---------------------------------------------------------------------------


async def test_first_run_starts_from_now_and_says_nothing(tmp_path, monkeypatch):
    _android(monkeypatch, [_row(NOW_MS - 60_000, "crash")])
    cron, agent = _Cron(), _Agent()
    assert not await crash_notice.announce_crashes(agent, tmp_path, cron, tmp_path, now=NOW)
    assert agent.said == []
    assert json.loads(cron.data[crash_notice.META_KEY])["until"] == NOW_MS - 60_000


async def test_an_exit_dated_in_the_future_does_not_silence_the_next_ones(tmp_path, monkeypatch):
    _android(monkeypatch, [_row(NOW_MS + 60 * 86_400_000, "other")])
    cron, agent = _Cron(), _Agent()
    await crash_notice.announce_crashes(agent, tmp_path, cron, tmp_path, now=NOW)
    assert json.loads(cron.data[crash_notice.META_KEY])["until"] == pytest.approx(NOW * 1000)
    _android(monkeypatch, [_row(NOW_MS + 5000, "crash", pid=9)])
    assert await crash_notice.announce_crashes(agent, tmp_path, cron, tmp_path, now=NOW + 10)


async def test_a_crash_is_said_once_in_the_personal_chat(tmp_path, monkeypatch):
    cron, agent = _Cron(), _Agent()
    _android(monkeypatch, [])
    await crash_notice.announce_crashes(agent, tmp_path, cron, tmp_path, now=NOW - 10)
    _android(monkeypatch, [_row(NOW_MS - 5000, "crash")])
    assert await crash_notice.announce_crashes(agent, tmp_path, cron, tmp_path, now=NOW)
    [(chat, text)] = agent.said
    assert chat == "default"
    assert "stopped unexpectedly" in text and "a crash" in text
    assert not await crash_notice.announce_crashes(agent, tmp_path, cron, tmp_path, now=NOW + 60)
    assert len(agent.said) == 1


async def test_normal_exits_are_never_said(tmp_path, monkeypatch):
    cron, agent = _Cron(), _Agent()
    _android(monkeypatch, [])
    await crash_notice.announce_crashes(agent, tmp_path, cron, tmp_path, now=NOW - 10)
    _android(monkeypatch, [_row(NOW_MS - 5000, r, pid=i) for i, r in enumerate(
        ("low_memory", "user_requested", "package_updated", "user_stopped", "freezer"))])
    assert not await crash_notice.announce_crashes(agent, tmp_path, cron, tmp_path, now=NOW)
    assert agent.said == []


async def test_at_most_one_line_a_day_and_the_next_sums_up(tmp_path, monkeypatch):
    cron, agent = _Cron(), _Agent()
    _android(monkeypatch, [])
    await crash_notice.announce_crashes(agent, tmp_path, cron, tmp_path, now=NOW - 10)
    _android(monkeypatch, [_row(NOW_MS - 5000, "crash", pid=1)])
    assert await crash_notice.announce_crashes(agent, tmp_path, cron, tmp_path, now=NOW)
    later = NOW + 3600
    _android(monkeypatch, [_row(int(later * 1000) - 10, "anr", pid=2)])
    assert not await crash_notice.announce_crashes(agent, tmp_path, cron, tmp_path, now=later)
    tomorrow = NOW + crash_notice.DAY_S + 60
    _android(monkeypatch, [_row(int(tomorrow * 1000) - 10, "python_crash", pid=3)])
    assert await crash_notice.announce_crashes(agent, tmp_path, cron, tmp_path, now=tomorrow)
    text = agent.said[-1][1]
    assert "2 times" in text
    assert "I stopped responding" in text and "my core gave up" in text


async def test_a_failed_delivery_is_retried(tmp_path, monkeypatch):
    cron = _Cron()
    _android(monkeypatch, [])
    await crash_notice.announce_crashes(_Agent(), tmp_path, cron, tmp_path, now=NOW - 10)
    _android(monkeypatch, [_row(NOW_MS - 5000, "crash")])

    class Broken:
        async def say_in_chat(self, chat_id: str, text: str) -> None:
            raise RuntimeError("no channel")

    with pytest.raises(RuntimeError):
        await crash_notice.announce_crashes(Broken(), tmp_path, cron, tmp_path, now=NOW)
    agent = _Agent()
    assert await crash_notice.announce_crashes(agent, tmp_path, cron, tmp_path, now=NOW + 5)


def test_both_languages_have_every_reason():
    from jenny.runtime.user_text import say

    for reason in exits.ABNORMAL:
        for lang in ("en", "it"):
            assert say(f"crash.reason.{reason}", lang)


def test_old_crashes_are_not_told(tmp_path):
    state = {"until": 0.0, "said": 0.0}
    old = _row(int((NOW - crash_notice.MAX_AGE_S - 60) * 1000), "crash")
    assert crash_notice.pending([old], state, NOW) == []


def test_paths_are_outside_the_workspace(tmp_path):
    from jenny.utils.locations import logs_dir_for

    ws = tmp_path / "workspace"
    assert logs_dir_for(ws) == (tmp_path / "logs").resolve()
    assert not str(logs_dir_for(ws)).startswith(str(ws.resolve()))


def test_logs_dir_is_named_like_the_kotlin_side():
    # CrashLog.kt scrive in ``filesDir/logs``; Python legge ``<runtime_root>/logs``.
    from support.kotlin_source import read_source

    kotlin = read_source("CrashLog")
    assert 'File(context.filesDir, "logs")' in kotlin
