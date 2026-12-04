"""Workspace-scoped token usage telemetry (persistence, hook and read views).

Shared low-level module: the runtime and command layers record usage here,
while the WebUI read view (`token_usage_payload`) surfaces the aggregates.

I conti stanno in ``state.sqlite``, una riga per giorno (``token_usage_days``):
viaggiano con gli snapshot e il backup, a pezzi per mese. Fino alla 2.x erano
``.jenny/webui/token-usage.json``; lo importa ``db_migration/small_state.py``.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.agent.hook import AgentHook, AgentHookContext
from jenny.db.schema import Schema
from jenny.session.keys import internal_session_kind
from jenny.utils.helpers import safe_zoneinfo

TOKEN_USAGE_SCHEMA_VERSION = 1
_MAX_DAYS_RETAINED = 400
_USAGE_KEYS = (
    "prompt_tokens",
    "completion_tokens",
    "cached_tokens",
    "total_tokens",
    "provider_tokens",
    "estimated_tokens",
)
_REQUEST_KEYS = ("requests", "provider_requests", "estimated_requests")
# ``"atlas"`` e' un bucket **legacy**: il lavoratore che ci spendeva non esiste
# piu' e niente puo' piu' finirci (non e' in ``_INTERNAL_KIND_TO_SOURCE``), ma i
# giorni gia' scritti in ``token-usage.json`` lo portano. Toglierlo da qui li
# farebbe ripiegare su ``"system"`` alla prossima lettura (``_clean_source``),
# cioe' cambierebbe etichetta a una spesa passata: un registro e' l'unico posto
# dove la storia deve restare com'era.
# ``mascot`` era il sidecar dell'umore della mascotte: una richiesta piccola per
# turno WebUI, fuori dal turno. Dal 24/09/2026 l'umore si legge dagli emoji e
# non scrive piu' qui; il bucket resta per la stessa ragione di sopra — i giorni
# gia' registrati lo portano.
_SOURCE_KEYS = ("user", "api", "cron", "dream", "atlas", "gardener", "mascot", "system")
# Mappa *locale* kind interno -> bucket di ``_SOURCE_KEYS``. Il vocabolario dei
# kind e' condiviso (``jenny.session.keys.internal_session_kind``), la
# partizione in bucket no: e' una scelta di contabilita di questo modulo.
# I kind assenti (``internal``, ``subagent``) finiscono in ``"user"`` per
# fallthrough — come prima di questa condivisione. Un subagent pero' non si conta
# con una chiave ``subagent:``: il suo runner porta la chiave della sessione che
# l'ha lanciato, e il bucket e' quello (``SubagentManager.usage_hooks``). Allo
# stesso modo una consolidazione si conta sotto la sessione consolidata
# (``Consolidator.usage_hooks``). Un tempo nessuna delle due arrivava qui:
# l'hook stava solo sui turni di ``AgentLoop``, e quella spesa non si vedeva.
_INTERNAL_KIND_TO_SOURCE = {
    "dream": "dream",
    "cron": "cron",
    # Il giardiniere, ritirato con la 2.0.0: il bucket resta perche' i conti gia'
    # sul disco lo nominano. Era suo e non ``cron``, benche' fosse il cron a farlo
    # partire: girava **una volta per progetto**, quindi il suo costo cresceva con
    # il numero di wiki e non con il numero di job. Nel secchio del cron quella
    # crescita e' invisibile. Senza questa riga cadrebbe nel fallthrough
    # ``"user"``, cioe' il lavoro di manutenzione verrebbe addebitato alla chat
    # dell'utente — peggio di un bucket generico, perche' e' plausibile.
    "gardener": "gardener",
    # Le risposte a un'altra Jenny (``jenny.peers``): lavoro che non ha chiesto
    # l'utente di questo telefono, quindi non nella sua chat.
    "peer": "system",
}
_WRITE_LOCK = threading.Lock()


SCHEMA = Schema(
    "token_usage",
    ("CREATE TABLE token_usage_days ("
     "day TEXT PRIMARY KEY, updated_at TEXT NOT NULL, data TEXT NOT NULL);",),
    # Negli snapshot un pezzo per mese: i mesi passati non cambiano più.
    shards={"token_usage_days": "substr(day, 1, 7)"},
)


def _workspace() -> Path:
    """Il workspace dei conti; i test lo sostituiscono con uno loro."""
    from jenny.config.paths import get_workspace_path

    return get_workspace_path()


def _db():
    from jenny import db

    return db.store_database(_workspace(), db.STATE, SCHEMA)


def default_token_usage_state() -> dict[str, Any]:
    return {
        "schema_version": TOKEN_USAGE_SCHEMA_VERSION,
        "days": {},
        "updated_at": None,
    }


def _utc_now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _zone(timezone_name: str | None) -> tzinfo:
    """Il fuso dei conti per giorno: quello dell'utente, se no quello del telefono.

    Come l'ora che il modello legge (``helpers.current_time_str``): senza un
    fuso in config il «giorno» è quello locale, non quello di UTC, che in
    Italia girava all'una o alle due di notte. Un nome che non esiste non
    solleva (``safe_zoneinfo``): prima un ``ValueError`` usciva da qui.
    """
    if not timezone_name:
        return datetime.now().astimezone().tzinfo or timezone.utc
    return safe_zoneinfo(timezone_name)


def _local_day(now: datetime | None = None, *, timezone_name: str | None = None) -> str:
    dt = now or datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(_zone(timezone_name)).date().isoformat()


def _clean_int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _clean_source(value: str | None) -> str:
    return value if value in _SOURCE_KEYS else "system"


def _source_from_session_key(session_key: str | None) -> str:
    """Bucket di contabilita di una session key. Funzione *totale* su ``_SOURCE_KEYS``.

    Non e' un predicato "interno si/no": e' una mappa in un enum chiuso, per cui
    da :mod:`jenny.session.keys` prende solo il **vocabolario** (quali prefissi
    esistono e come si chiamano) e tiene locale la mappa kind -> bucket. I kind
    che non compaiono in ``_INTERNAL_KIND_TO_SOURCE`` cadono nel fallthrough
    ``"user"`` come hanno sempre fatto.
    """
    key = session_key or ""
    kind = internal_session_kind(key)
    if kind is not None:
        source = _INTERNAL_KIND_TO_SOURCE.get(kind)
        if source is not None:
            return source
    if key.startswith("api:"):
        return "api"
    if key.startswith("system:"):
        return "system"
    return "user"


def _normalize_usage(raw: dict[str, Any] | None) -> dict[str, int]:
    if not isinstance(raw, dict):
        return {}
    usage = {key: _clean_int(raw.get(key)) for key in _USAGE_KEYS}
    fallback_total = usage["prompt_tokens"] + usage["completion_tokens"]
    if usage["total_tokens"] <= 0:
        usage["total_tokens"] = fallback_total
    if usage["estimated_tokens"] <= 0 and usage["provider_tokens"] <= 0:
        usage["provider_tokens"] = usage["total_tokens"]
    elif usage["estimated_tokens"] > 0 and usage["provider_tokens"] <= 0:
        usage["estimated_tokens"] = min(usage["estimated_tokens"], usage["total_tokens"])
    elif usage["provider_tokens"] > 0 and usage["estimated_tokens"] <= 0:
        usage["provider_tokens"] = min(usage["provider_tokens"], usage["total_tokens"])
    return usage if usage["total_tokens"] > 0 else {}


def _normalize_usage_row(row: dict[str, Any]) -> dict[str, int]:
    cleaned = {key: _clean_int(row.get(key)) for key in _USAGE_KEYS}
    if cleaned["total_tokens"] <= 0:
        cleaned["total_tokens"] = cleaned["prompt_tokens"] + cleaned["completion_tokens"]
    if cleaned["provider_tokens"] <= 0 and cleaned["estimated_tokens"] <= 0:
        cleaned["provider_tokens"] = cleaned["total_tokens"]
    requests = {key: _clean_int(row.get(key)) for key in _REQUEST_KEYS}
    if (
        requests["requests"] > 0
        and requests["provider_requests"] <= 0
        and requests["estimated_requests"] <= 0
    ):
        if cleaned["estimated_tokens"] > 0 and cleaned["provider_tokens"] <= 0:
            requests["estimated_requests"] = requests["requests"]
        else:
            requests["provider_requests"] = requests["requests"]
    return {**cleaned, **requests}


def _normalize_sources(raw: Any, fallback: dict[str, int]) -> dict[str, dict[str, int]]:
    sources: dict[str, dict[str, int]] = {}
    if isinstance(raw, dict):
        for source, row in raw.items():
            if not isinstance(row, dict):
                continue
            normalized = _normalize_usage_row(row)
            if normalized["total_tokens"] <= 0 and normalized["requests"] <= 0:
                continue
            source_key = _clean_source(str(source))
            current = sources.get(source_key)
            if current is None:
                sources[source_key] = normalized
            else:
                for key in (*_USAGE_KEYS, *_REQUEST_KEYS):
                    current[key] = _clean_int(current.get(key)) + normalized[key]
    if not sources and (fallback["total_tokens"] > 0 or fallback["requests"] > 0):
        sources["user"] = {key: fallback[key] for key in (*_USAGE_KEYS, *_REQUEST_KEYS)}
    return sources


def normalize_token_usage_state(raw: Any) -> dict[str, Any]:
    state = default_token_usage_state()
    if not isinstance(raw, dict):
        return state
    days_raw = raw.get("days")
    if not isinstance(days_raw, dict):
        return state

    days: dict[str, dict[str, Any]] = {}
    for date, row in sorted(days_raw.items())[-_MAX_DAYS_RETAINED:]:
        if not isinstance(date, str) or len(date) != 10 or not isinstance(row, dict):
            continue
        normalized = _normalize_usage_row(row)
        if normalized["total_tokens"] <= 0 and normalized["requests"] <= 0:
            continue
        days[date] = {
            "date": date,
            **normalized,
            "sources": _normalize_sources(row.get("sources"), normalized),
        }

    state["days"] = days
    updated_at = raw.get("updated_at")
    state["updated_at"] = updated_at if isinstance(updated_at, str) else None
    return state


def read_token_usage_state() -> dict[str, Any]:
    rows = _db().read("SELECT day, updated_at, data FROM token_usage_days ORDER BY day")
    days: dict[str, Any] = {}
    for row in rows:
        try:
            days[row["day"]] = json.loads(row["data"])
        except ValueError:
            logger.warning("token usage of {} unreadable, skipped", row["day"])
    updated = max((row["updated_at"] for row in rows), default=None)
    return normalize_token_usage_state({"days": days, "updated_at": updated})


def _write_day(day: str, row: dict[str, Any]) -> None:
    """Il giorno *day* salvato; oltre ``_MAX_DAYS_RETAINED`` giorni cadono i più vecchi."""
    with _db().write() as conn:
        conn.execute(
            "INSERT INTO token_usage_days(day, updated_at, data) VALUES (?, ?, ?) "
            "ON CONFLICT(day) DO UPDATE SET updated_at = excluded.updated_at, "
            "data = excluded.data",
            (day, _utc_now_iso(), json.dumps(row, ensure_ascii=False, sort_keys=True)),
        )
        conn.execute(
            "DELETE FROM token_usage_days WHERE day NOT IN "
            "(SELECT day FROM token_usage_days ORDER BY day DESC LIMIT ?)",
            (_MAX_DAYS_RETAINED,),
        )


def record_token_usage(
    usage: dict[str, Any] | None,
    *,
    source: str = "user",
    timezone_name: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    normalized = _normalize_usage(usage)
    if not normalized:
        return read_token_usage_state()

    with _WRITE_LOCK:
        state = read_token_usage_state()
        day = _local_day(now, timezone_name=timezone_name)
        row = dict(state["days"].get(day) or {"date": day, "requests": 0})
        for key in _USAGE_KEYS:
            row[key] = _clean_int(row.get(key)) + normalized.get(key, 0)
        row["requests"] = _clean_int(row.get("requests")) + 1
        if normalized.get("estimated_tokens", 0) > 0 and normalized.get("provider_tokens", 0) <= 0:
            row["estimated_requests"] = _clean_int(row.get("estimated_requests")) + 1
        else:
            row["provider_requests"] = _clean_int(row.get("provider_requests")) + 1

        source_key = _clean_source(source)
        sources = dict(row.get("sources") or {})
        source_row = dict(sources.get(source_key) or {"requests": 0})
        for key in _USAGE_KEYS:
            source_row[key] = _clean_int(source_row.get(key)) + normalized.get(key, 0)
        source_row["requests"] = _clean_int(source_row.get("requests")) + 1
        if normalized.get("estimated_tokens", 0) > 0 and normalized.get("provider_tokens", 0) <= 0:
            source_row["estimated_requests"] = _clean_int(source_row.get("estimated_requests")) + 1
        else:
            source_row["provider_requests"] = _clean_int(source_row.get("provider_requests")) + 1
        sources[source_key] = source_row
        row["sources"] = sources

        _write_day(day, row)
        return read_token_usage_state()


def token_usage_payload(
    *,
    timezone_name: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    state = read_token_usage_state()
    today = datetime.fromisoformat(_local_day(now, timezone_name=timezone_name)).date()
    last_30_start = today - timedelta(days=29)
    last_30 = [
        row
        for date, row in state["days"].items()
        if last_30_start.isoformat() <= date <= today.isoformat()
    ]
    last_365_start = today - timedelta(days=364)
    last_365 = [
        row
        for date, row in state["days"].items()
        if last_365_start.isoformat() <= date <= today.isoformat()
    ]
    active_dates = {
        datetime.fromisoformat(date).date()
        for date, row in state["days"].items()
        if _clean_int(row.get("total_tokens")) > 0
    }
    current_streak = 0
    cursor = today
    while cursor in active_dates:
        current_streak += 1
        cursor -= timedelta(days=1)

    longest_streak = 0
    running_streak = 0
    for cursor in sorted(active_dates):
        if cursor - timedelta(days=1) in active_dates:
            running_streak += 1
        else:
            running_streak = 1
        longest_streak = max(longest_streak, running_streak)

    all_rows = list(state["days"].values())
    # I trenta giorni uno per uno, dal più vecchio a oggi, vuoti compresi: è il
    # disegno del mese, e un giorno senza richieste è una colonna a zero.
    days_30 = []
    for offset in range(29, -1, -1):
        date = (today - timedelta(days=offset)).isoformat()
        days_30.append({
            "date": date,
            "total_tokens": _clean_int((state["days"].get(date) or {}).get("total_tokens")),
        })
    return {
        "days_30": days_30,
        "total_tokens": sum(_clean_int(row.get("total_tokens")) for row in all_rows),
        "total_tokens_30d": sum(_clean_int(row.get("total_tokens")) for row in last_30),
        "total_tokens_365d": sum(_clean_int(row.get("total_tokens")) for row in last_365),
        "peak_day_tokens": max([_clean_int(row.get("total_tokens")) for row in all_rows] or [0]),
        "current_streak_days": current_streak,
        "longest_streak_days": longest_streak,
        "active_days_30d": sum(1 for row in last_30 if _clean_int(row.get("total_tokens")) > 0),
        "requests_30d": sum(_clean_int(row.get("requests")) for row in last_30),
        "updated_at": state.get("updated_at"),
    }


class TokenUsageHook(AgentHook):
    """Persist provider-reported token usage without coupling it to chat messages."""

    def __init__(self, *, timezone_name: str | None = None) -> None:
        super().__init__()
        self._timezone_name = timezone_name

    def runs_when_ephemeral(self) -> bool:
        """Misurare non e' parlare: v. ``AgentHook.runs_when_ephemeral``.

        E' l'unico hook che lo dichiara, e la ragione e' che il lavoro effimero —
        Dream, la revisione — e' esattamente quello che
        l'utente non ha chiesto e non vede arrivare, cioe' quello che conviene
        misurare di piu'.
        """
        return True

    async def after_iteration(self, context: AgentHookContext) -> None:
        try:
            record_token_usage(
                context.usage,
                source=_source_from_session_key(context.session_key),
                timezone_name=self._timezone_name,
            )
        except Exception:
            logger.exception("failed to record token usage")
