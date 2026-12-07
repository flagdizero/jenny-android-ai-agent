"""Il riassunto di un'app: quel che il cassetto e la copertina mostrano di lei.

**Lo calcola il codice, mai il modello.** Legge i dati dell'app — le letture
del suo stato, o una sua collezione — filtrati dai parametri della posa
(quale sensore), e li porta in **una forma sola**: valore, stato, andamento,
chip, righe. Cosi' il cassetto ha un solo modo di disegnare un dato vivo,
chiunque l'abbia prodotto, e la copertina di una scheda ne prende un pezzo.

Gli stati sono quelli dei dati (``ok``, ``alarm``, ``stale``, ``empty``) finché
il codice va; diventano quelli del codice (``broken``, ``quarantined``,
``paused``) quando non va, e allora il valore resta l'ultimo buono.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.apps.manifest import AppSection, LoadedApp
from jenny.utils.path import read_json, read_json_dict

# Le righe di una lista: le stesse di una micro app.
MAX_ROWS = 20
# Lo stato che le funzioni tornano sta in questa collezione dell'app.
READINGS = "readings"
# Le righe intere dell'ultima lettura (liste e tabelle), accanto alle letture.
LATEST_FILE = "latest.json"
# Lo stato dei giri: quando una funzione ha girato, se e' rotta.
STATE_FILE = "state.json"


def run_dir(app_dir: Path) -> Path:
    """Dove stanno letture, righe e stato dei giri: ``data/`` dell'app."""
    return app_dir / "data"


def _filters(section: AppSection, params: Mapping[str, Any]) -> dict[str, Any]:
    return {
        key: params.get(val[1:]) if isinstance(val, str) and val.startswith("$") else val
        for key, val in section.where.items()
    }


def _in_a_notebook(app: LoadedApp) -> bool:
    """I dati di *app* stanno nei quaderni. Non quelli di una bozza: la sua lettura
    di prova sta nella sua cartella, di quaderno o no (``reader._run_per_notebook``)."""
    from jenny.apps.data_home import lives_in_notebook
    from jenny.apps.drafts import DRAFTS_DIRNAME

    return lives_in_notebook(app) and app.dir.parent.name != DRAFTS_DIRNAME


def _notebook(params: Mapping[str, Any]) -> str | None:
    name = params.get("notebook")
    return name if isinstance(name, str) and name else None


def _section_of(app: LoadedApp, component: str | None) -> AppSection | None:
    """Il riassunto del componente *component*, o del primo."""
    comp = app.manifest.component(component) if app.manifest else None
    return comp.section if comp is not None else None


def matching_records(app: LoadedApp, params: Mapping[str, Any],
                     workspace: Path | None = None, *,
                     component: str | None = None) -> list[dict[str, Any]]:
    """I record che il riassunto guarda: la sua collezione, filtrata per la posa.

    Per un'app di quaderno, quelli del quaderno della posa (``params["notebook"]``,
    messo dalla bacheca): mai quelli di un altro quaderno.
    """
    from jenny.apps.data_home import language_of, read_rows
    from jenny.apps.storage import StorageError, read_collection

    section = _section_of(app, component)
    if section is None:
        return []
    filters = _filters(section, params)
    try:
        if _in_a_notebook(app):
            rows = (read_rows(workspace, app, section.collection, _notebook(params))
                    if workspace is not None else [])
        else:
            # Un'app generale si legge nella sua cartella (anche una bozza, che
            # read_rows non conosce), nella lingua scelta per lei se ne ha una.
            language = language_of(workspace, app, None) if workspace is not None else None
            rows = read_collection(app.dir, section.collection, language)
        return [r for r in rows if all(r.get(k) == v for k, v in filters.items())]
    except (StorageError, OSError) as exc:
        logger.warning("apps: summary of {} unreadable: {}", app.slug, exc)
        return []


def _readings_home(app: LoadedApp, params: Mapping[str, Any],
                   workspace: Path | None) -> Path | None:
    """La cartella (a forma di app) delle letture che la posa guarda."""
    from jenny.apps.data_home import readings_dir

    if not _in_a_notebook(app):
        return app.dir
    if workspace is None:
        return None
    return readings_dir(workspace, app, _notebook(params))


def _latest_rows(home: Path | None, field: str, series: str | None) -> list[dict[str, Any]]:
    if home is None:
        return []
    data = read_json(run_dir(home) / LATEST_FILE)
    if not isinstance(data, dict):
        return []
    if series is not None and isinstance(data.get("series"), dict):
        data = data["series"].get(series) or {}
    rows = (data.get("rows") or {}).get(field) if isinstance(data, dict) else None
    return rows if isinstance(rows, list) else []


def read_run_state(app_dir: Path) -> dict[str, Any]:
    return read_json_dict(run_dir(app_dir) / STATE_FILE)


def _record_time(record: Mapping[str, Any]) -> datetime | None:
    from jenny.board import model

    stamp = model.parse_iso(record.get("ts"))
    return stamp.astimezone(timezone.utc) if stamp else None


# Quanti punti al più ha l'andamento di una sezione: uno al giorno.
_TREND_POINTS = 31


def records_view(
    records: list[dict[str, Any]],
    *,
    field_name: str,
    latest: str = "ts",
    alarm: Mapping[str, Any] | None = None,
    stale_after_minutes: int | None = None,
    trend_days: int = 0,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Lo stato di una serie di letture: l'ultimo valore, l'allarme, il dato fermo, l'andamento.

    **Un solo motore** per le sezioni mini app, che i record vengano da una
    collezione dell'app o dal suo stato (``readings.jsonl``): stessi
    record ``{id, ts, ...}``, stessi stati, stesso andamento — cosi' la vista, gli
    eventi di diario e le attese a condizione non sanno chi ha prodotto il dato.
    ``record`` e' l'ultima lettura intera, per chi vuole anche gli altri campi.
    """
    from jenny.board import model

    if not records:
        return {"state": "empty", "value": None, "at": "", "trend": [], "record": None}

    def order(record: Mapping[str, Any]) -> tuple[int, float, str]:
        return model.instant_order(record.get(latest))

    # A parita' d'ora vince l'ultima scritta: ``max`` tiene la prima, e due
    # letture nello stesso secondo (una prova e la versione nuova) mostravano
    # quella vecchia.
    last = max(reversed(records), key=order)
    value = last.get(field_name)
    at = _record_time(last)
    current = now or datetime.now(timezone.utc)
    state = "ok"
    # L'allarme guarda il *suo* campo dell'ultima lettura, non quello mostrato:
    # ``{"field": "online", "op": "==", "value": false}`` su una striscia
    # dell'umidità confrontava l'umidità con ``false``, e non scattava mai.
    if alarm and model.compare(
        last.get(alarm.get("field") or field_name), alarm["op"], alarm["value"]
    ):
        state = "alarm"
    if stale_after_minutes and (
        at is None or current - at > timedelta(minutes=stale_after_minutes)
    ):
        state = "stale"
    trend: list[Any] = []
    if trend_days:
        since = current - timedelta(days=trend_days)
        daily: dict[str, Any] = {}
        for record in sorted(records, key=order):
            stamp = _record_time(record)
            if stamp is None or stamp < since:
                continue
            daily[stamp.date().isoformat()] = record.get(field_name)
        trend = [v for v in daily.values() if isinstance(v, (int, float))][-_TREND_POINTS:]
    return {
        "state": state,
        "value": value,
        "at": at.isoformat(timespec="seconds") if at else "",
        "trend": trend,
        "record": last,
    }


def _count_view(section: AppSection, records: list[dict[str, Any]],
                now: datetime) -> dict[str, Any]:
    """``aggregate: count``: quanti record passano il filtro, e i piu' recenti come righe."""
    from jenny.board import model

    ordered = sorted(records, key=lambda r: model.instant_order(r.get(section.latest)),
                     reverse=True)
    value = len(records)
    newest = _record_time(ordered[0]) if ordered else None
    state = "ok"
    if section.alarm and model.compare(value, section.alarm["op"], section.alarm["value"]):
        state = "alarm"
    if records and section.stale_after_minutes and (
        newest is None or now - newest > timedelta(minutes=section.stale_after_minutes)
    ):
        state = "stale"
    rows = [
        {col: r.get(col) for col in section.columns} for r in ordered[:MAX_ROWS]
    ] if section.columns else []
    return {
        "state": state, "value": value, "at": newest.isoformat(timespec="seconds") if newest
        else "", "trend": [], "record": ordered[0] if ordered else None, "rows": rows,
    }


def summary_view(
    workspace: Path,
    app: LoadedApp,
    params: Mapping[str, Any],
    *,
    now: datetime | None = None,
    component: str | None = None,
) -> dict[str, Any]:
    """Il riassunto di *app* (del suo componente *component*, del primo senza) per una
    posa con *params*. Mai un'eccezione."""
    manifest = app.manifest
    base: dict[str, Any] = {
        "slug": app.slug, "app": app.slug,
        "name": manifest.name if manifest else app.slug,
        "icon": manifest.icon if manifest else "ti-apps",
        "hasScreen": bool(manifest) and (
            manifest.view_kind == "external" or (app.dir / "app" / "index.html").is_file()),
        "params": dict(params),
    }
    section = _section_of(app, component)
    if manifest is None or section is None:
        return {**base, "state": "no_section"}
    current = now or datetime.now(timezone.utc)
    records = matching_records(app, params, workspace, component=component)
    if section.aggregate == "count":
        view = _count_view(section, records, current)
    else:
        view = records_view(
            records, field_name=section.field, latest=section.latest, alarm=section.alarm,
            stale_after_minutes=section.stale_after_minutes, trend_days=section.trend_days,
            now=current,
        )
    record = view.pop("record", None) or {}
    rows = view.pop("rows", None)
    columns = [{"field": c, **cv} for c, cv in section.columns.items()]
    if section.type == "rows":
        series = None
        key = manifest.state_key
        if key and isinstance(section.where.get(key), str):
            series = _filters(section, params).get(key)
        rows = _latest_rows(_readings_home(app, params, workspace), section.field, series)
    # I chip: quelli dichiarati, o (con uno stato) tutti gli scalari per la
    # forma ``chips`` e al piu' due oltre al principale per le altre.
    fields = section.fields
    chip_names = list(section.chips)
    if not chip_names and fields:
        scalars = [n for n, f in fields.items() if f["type"] != "rows"
                   and n != manifest.state_key]
        chip_names = scalars if section.view == "chips" else [
            n for n in scalars if n != section.field][:2]
    extras = [
        {"field": name, "label": fields.get(name, {}).get("label", name),
         "unit": fields.get(name, {}).get("unit", ""),
         "type": fields.get(name, {}).get("type", ""), "value": record.get(name)}
        for name in chip_names
    ]
    reader = manifest.state
    state = read_run_state(app.dir) if reader else {}
    reader_status = str(state.get("status") or "")
    data_state = view["state"]
    shown = data_state
    if reader_status in ("broken", "quarantined", "paused"):
        shown = reader_status
    out = {
        **base,
        "label": section.label or section.field or "",
        "unit": section.unit,
        "field": section.field,
        "type": section.type or ("number" if isinstance(view.get("value"), (int, float))
                                  and not isinstance(view.get("value"), bool) else ""),
        "view": section.view,
        "aggregate": section.aggregate,
        "rows": rows or [],
        "columns": columns,
        "min": 0,
        "max": section.max,
        **view,
        "state": shown,
        "dataState": data_state,
        "extras": extras,
        "source": record.get("_source", "") if isinstance(record.get("_source"), str) else "",
        "codeStatus": reader_status or "ok",
        "lastError": state.get("lastError", "") if reader_status not in ("", "ok") else "",
        "failures": int(state.get("failures") or 0),
    }
    if reader:
        from jenny.board.micro import next_run_at

        due = next_run_at(reader, state)
        out.update({
            "every": reader["every"], "net": reader["net"], "uses": reader["uses"],
            "lastRunAt": state.get("lastRunAt", ""),
            "nextRunAt": due.isoformat(timespec="seconds") if due else "",
        })
    return out


def field_value(app: LoadedApp, params: Mapping[str, Any], field_name: str, *,
                now: datetime | None = None,
                workspace: Path | None = None) -> tuple[Any, bool]:
    """L'ultimo valore di *field_name* per una posa, e se è fresco.

    Per un riassunto a conteggio, il suo campo (o ``count``) è il conteggio.
    """
    from jenny.board import model

    manifest = app.manifest
    if manifest is None or manifest.section is None:
        return None, False
    section = manifest.section
    records = matching_records(app, params, workspace)
    current = now or datetime.now(timezone.utc)
    if section.aggregate == "count" and field_name in ("count", section.field, ""):
        view = _count_view(section, records, current)
        return view["value"], view["state"] != "stale"
    if not records:
        return None, False
    latest = max(records, key=lambda r: model.instant_order(r.get(section.latest)))
    at = _record_time(latest)
    fresh = at is not None and (
        not section.stale_after_minutes
        or current - at <= timedelta(minutes=section.stale_after_minutes)
    )
    return latest.get(field_name), fresh
