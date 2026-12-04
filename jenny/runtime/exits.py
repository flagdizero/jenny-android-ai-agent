"""Come sono finiti gli avvii di prima: l'unica fonte vera è Android.

Su Android il processo di Jenny non si spegne quasi mai da sé: lo chiude il
sistema (memoria, aggiornamento, l'utente che lo ferma) o lo uccide un crash.
Una riga «avvio senza stop» nel log non distingue i casi normali dai guasti, e
darebbe allarmi a vuoto. ``ApplicationExitInfo`` (Android 11 e oltre, letto da
``DiagnosticsBridge.kt``) invece dice il motivo, e per ANR e crash nativi porta
la traccia.

A ogni avvio (``GatewayContainer.run``), e ogni volta che Jenny le chiede con
``debug action=exits``, le uscite nuove si aggiungono a ``logs/exits.jsonl``
(senza doppioni: ora + pid). Se una è un guasto, si salva subito il logcat
dell'app in ``logs/logcat/``: la coda del processo morto è ancora nel buffer
finché il telefono non si riavvia, e il buffer è piccolo.

Un crash di Python (il gateway che esaurisce i tentativi, ``run_gateway``) non
lo vede Android come tale: lo scrive :func:`note_python_crash`, nella stessa lista.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.runtime.chaquopy_bridge import BridgeCache
from jenny.runtime.context import get_android_context
from jenny.security.redact import redact

_BRIDGE = BridgeCache("com.flagdizero.jenny.DiagnosticsBridge")
_CALL_TIMEOUT_S = 15.0

EXITS_FILE = "exits.jsonl"
LOGCAT_DIR = "logcat"
#: Le righe tenute in ``exits.jsonl``.
KEEP_EXITS = 50
#: I logcat salvati: quattro da mezzo mega, dentro i ~10 MB del resto.
LOGCAT_MAX_BYTES = 512 * 1024
LOGCAT_KEEP = 4
#: Quanto prima della morte si prende il logcat.
LOGCAT_BEFORE_S = 10 * 60

#: Le uscite che sono guasti. Le altre (memoria, aggiornamento, l'utente che
#: ferma l'app, il sistema che la congela) su Android sono normali.
ABNORMAL = frozenset({
    "crash", "crash_native", "anr", "initialization_failure", "python_crash",
})


def reset_exits_state() -> None:
    """Il bridge in cache appartiene al giro di prima (``_reset_loop_bound_state``)."""
    _BRIDGE.reset()


def _resolve_bridge_class() -> Any:
    return _BRIDGE.resolve_class()


async def _get_bridge(context: Any) -> Any:
    return await _BRIDGE.get(context, resolve=_resolve_bridge_class)


async def _call(method: str, *args: Any, default: Any = None) -> Any:
    return await _BRIDGE.call(
        _get_bridge, get_android_context(), method, *args,
        timeout=_CALL_TIMEOUT_S, default=default,
    )


async def device_health() -> dict[str, Any] | None:
    """Lo stato del telefono (``DiagnosticsBridge.health``), o ``None`` fuori da Android."""
    raw = await _call("health")
    if not raw:
        return None
    try:
        data = json.loads(str(raw))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


async def dump_logcat(since_ms: int = 0, max_bytes: int = LOGCAT_MAX_BYTES) -> str:
    """Il logcat dell'app da *since_ms* (epoch ms), senza le righe di Python.

    Le righe ``python.stdout``/``python.stderr`` sono le stesse dei file di
    ``logfiles``: qui si tengono quelle di Kotlin, del WebView e di Android.
    """
    raw = await _call("dumpLogcat", int(since_ms), int(max_bytes), default="")
    text = str(raw or "")
    kept = [
        line for line in text.splitlines()
        if " python.stdout" not in line and " python.stderr" not in line
    ]
    return redact("\n".join(kept))


# ---------------------------------------------------------------------------
# exits.jsonl
# ---------------------------------------------------------------------------


def read_exits(logs_dir: Path) -> list[dict[str, Any]]:
    """Le uscite registrate, dalla più vecchia."""
    rows: list[dict[str, Any]] = []
    try:
        text = (Path(logs_dir) / EXITS_FILE).read_text(encoding="utf-8")
    except OSError:
        return rows
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get("timestamp"), int | float):
            rows.append(row)
    return rows


def _write_exits(logs_dir: Path, rows: list[dict[str, Any]]) -> None:
    logs_dir = Path(logs_dir)
    logs_dir.mkdir(parents=True, exist_ok=True)
    rows = sorted(rows, key=lambda r: r["timestamp"])[-KEEP_EXITS:]
    tmp = logs_dir / (EXITS_FILE + ".tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                   encoding="utf-8")
    os.replace(tmp, logs_dir / EXITS_FILE)


def merge_exits(logs_dir: Path, new_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggiunge le righe che non c'erano (ora + pid); torna quelle aggiunte."""
    rows = read_exits(logs_dir)
    seen = {(int(r["timestamp"]), int(r.get("pid") or 0)) for r in rows}
    added = []
    for row in new_rows:
        key = (int(row["timestamp"]), int(row.get("pid") or 0))
        if key in seen:
            continue
        seen.add(key)
        added.append(row)
    if added:
        _write_exits(logs_dir, rows + added)
    return added


def note_python_crash(logs_dir: Path, exc: BaseException, *, gave_up: bool) -> None:
    """Il gateway è caduto: una riga in ``exits.jsonl``. Non solleva."""
    try:
        merge_exits(logs_dir, [{
            "timestamp": int(time.time() * 1000),
            "pid": os.getpid(),
            "reason": "python_crash",
            "source": "python",
            "description": redact(f"{type(exc).__name__}: {exc}")[:500],
            "gave_up": gave_up,
        }])
    except Exception:  # noqa: BLE001 — chi annota un crash non ne fa un secondo
        logger.opt(exception=True).warning("Could not note the gateway crash")


def _save_logcat(logs_dir: Path, text: str, stamp_ms: int) -> Path | None:
    if not text.strip():
        return None
    folder = Path(logs_dir) / LOGCAT_DIR
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"logcat-{time.strftime('%Y%m%d-%H%M%S', time.localtime(stamp_ms / 1000))}.txt"
    path.write_text(text[-LOGCAT_MAX_BYTES:], encoding="utf-8")
    old = sorted(folder.glob("logcat-*.txt"))[:-LOGCAT_KEEP]
    for extra in old:
        extra.unlink(missing_ok=True)
    return path


async def collect_exits(logs_dir: Path | None) -> list[dict[str, Any]]:
    """Legge le uscite da Android e aggiunge le nuove. Torna le nuove. Non solleva.

    Con una nuova uscita anomala salva anche il logcat attorno alla morte.
    """
    if logs_dir is None:
        return []
    raw = await _call("exitReasons", 16)
    if not raw:
        return []
    try:
        data = json.loads(str(raw))
    except ValueError:
        return []
    exits = data.get("exits") if isinstance(data, dict) else None
    if not isinstance(exits, list):
        return []
    rows = []
    for item in exits:
        # Le uscite dei processi isolati del WebView non sono di Jenny; dal
        # 04/12/2026 le toglie già ``DiagnosticsBridge``, qui restano fuori quelle
        # di una build di prima.
        if isinstance(item, dict) and ":sandboxed_process" in str(item.get("process") or ""):
            continue
        if isinstance(item, dict) and isinstance(item.get("timestamp"), int | float):
            item = dict(item)
            item["source"] = "android"
            rows.append(item)
    try:
        added = merge_exits(logs_dir, rows)
    except OSError:
        logger.opt(exception=True).warning("Could not record the process exits")
        return []
    bad = [r for r in added if r.get("reason") in ABNORMAL]
    if bad:
        since = int(min(r["timestamp"] for r in bad)) - LOGCAT_BEFORE_S * 1000
        try:
            newest = int(max(r["timestamp"] for r in bad))
            path = _save_logcat(logs_dir, await dump_logcat(max(since, 0)), newest)
        except OSError:
            path = None
        for row in bad:
            logger.warning(
                "Previous run ended abnormally: {} at {} ({})",
                row.get("reason"), _fmt(row["timestamp"]), row.get("description") or "",
            )
        if path is not None:
            logger.info("Saved the app logcat around it: {}", path.name)
    return added


def _fmt(stamp_ms: Any) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(stamp_ms) / 1000))
    except (TypeError, ValueError, OverflowError):
        return "?"


def describe(row: dict[str, Any], *, with_trace: bool = False) -> str:
    """Una riga leggibile per il modello."""
    parts = [f"{_fmt(row.get('timestamp'))}  {row.get('reason', '?')}"]
    if row.get("source") == "python":
        parts.append("(the Python gateway)")
    if row.get("description"):
        parts.append(f"— {row['description']}")
    if row.get("pss_kb"):
        parts.append(f"[memory {int(row['pss_kb']) // 1024} MB]")
    text = " ".join(parts)
    if with_trace and row.get("trace"):
        text += "\n" + str(row["trace"])
    return text
