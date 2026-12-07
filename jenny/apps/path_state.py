"""Quel che un'app dice di sé alla casa: i componenti da mostrare e il percorso.

Due chiavi che una funzione può tornare, accanto a ``state tell wants guide say
answer``:

* ``show``: l'elenco **intero** dei componenti che la bacheca mostra adesso accanto
  all'icona (``[]``: solo l'icona). Finché una funzione non l'ha mai tornato valgono
  tutti i componenti dichiarati: un'app senza codice mostra le sue schedine senza
  scrivere niente.
* ``path`` (solo l'app che conduce un quaderno): le tappe, dov'è adesso, una riga
  su quel punto. La casa ne fa la riga sotto la testata del quaderno e il foglio
  del percorso (``path_view.py``); ogni volta che ``now`` cambia resta un passaggio
  (``_passages.jsonl``), che il filo della chat mostra come segno.

Si salvano accanto a ``wants.json``, nella cartella dei dati dell'app per quel
quaderno (``data_home.readings_dir``): ``show.json`` e ``path.json`` tornano interi
con l'annulla di un turno, i passaggi record per record
(``agent.write_journal._merge_kind``). Il nome dei passaggi comincia con ``_``: una
collezione dell'app non può chiamarsi così (``manifest.COLLECTION_RE``).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jenny.apps.summary_view import run_dir
from jenny.utils.path import atomic_write, read_json_dict, write_json

SHOW_KEY = "show"
PATH_KEY = "path"
SHOW_FILE = "show.json"
PATH_FILE = "path.json"
PASSAGES_FILE = "_passages.jsonl"

PATH_STATUSES = ("active", "done")
MAX_PHASES = 20
MAX_COPIES = 40
MAX_NAME = 40
MAX_STEP = 80
# I passaggi che si tengono: il filo ne mostra pochi, il foglio solo l'ultimo.
MAX_PASSAGES = 200
_ID_RE = re.compile(r"\A[a-z0-9][a-z0-9_-]{0,47}\Z")
_LANG_RE = re.compile(r"\A[a-z]{2,3}\Z")


def _text(raw: Any, where_: str, limit: int) -> Any:
    """Una scritta, o una scritta per lingua (``{"it": ..., "en": ...}``)."""
    if isinstance(raw, str) and raw.strip():
        return " ".join(raw.split())[:limit]
    if isinstance(raw, Mapping) and raw and all(
            isinstance(k, str) and _LANG_RE.match(k) and isinstance(v, str) and v.strip()
            for k, v in raw.items()):
        return {k: " ".join(v.split())[:limit] for k, v in raw.items()}
    raise ValueError(f"{where_} must be text, or one text per language code")


def validate_show(raw: Any, declared: list[str]) -> list[str]:
    """``show`` controllato: ids di componenti dichiarati, senza doppioni, in ordine."""
    if not isinstance(raw, list):
        raise ValueError("`show` must list the ids of the components the board shows now")
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str) or item not in declared:
            raise ValueError(f"show: {item!r} is not a component of this app "
                             f"({', '.join(declared) or 'it declares none'})")
        if item not in out:
            out.append(item)
    return out


def validate_path(raw: Any, declared: list[str]) -> dict[str, Any]:
    """``path`` controllato (vedi il modulo). ``ValueError`` con un messaggio che si legge."""
    if not isinstance(raw, Mapping):
        raise ValueError("`path` must be an object: {status, phases, now, step}")
    status = raw.get("status", "active")
    if status not in PATH_STATUSES:
        raise ValueError(f"path.status must be one of {list(PATH_STATUSES)}")
    phases_raw = raw.get("phases")
    if not isinstance(phases_raw, list) or not 1 <= len(phases_raw) <= MAX_PHASES:
        raise ValueError(f"path.phases must list 1 to {MAX_PHASES} stages")
    phases: list[dict[str, Any]] = []
    for i, ph in enumerate(phases_raw):
        where_ = f"path.phases[{i}]"
        if not isinstance(ph, Mapping):
            raise ValueError(f"{where_} must be an object: {{id, name}}")
        pid = ph.get("id")
        if not isinstance(pid, str) or not _ID_RE.match(pid):
            raise ValueError(f"{where_}.id must be a short id (lowercase, digits, - and _)")
        if any(p["id"] == pid for p in phases):
            raise ValueError(f"path.phases: two stages are called {pid!r}")
        out: dict[str, Any] = {"id": pid, "name": _text(ph.get("name"), f"{where_}.name",
                                                         MAX_NAME)}
        comps = ph.get("components")
        if comps is not None:
            out["components"] = validate_show(comps, declared)
        reachable = ph.get("reachable", True)
        if not isinstance(reachable, bool):
            raise ValueError(f"{where_}.reachable is true or false")
        out["reachable"] = reachable
        copies = ph.get("copies")
        if copies is not None:
            if not isinstance(copies, list) or len(copies) > MAX_COPIES:
                raise ValueError(f"{where_}.copies must list at most {MAX_COPIES} copies")
            seen: list[dict[str, Any]] = []
            for j, cp in enumerate(copies):
                if not isinstance(cp, Mapping) or not isinstance(cp.get("id"), str) \
                        or not _ID_RE.match(cp["id"]):
                    raise ValueError(f"{where_}.copies[{j}] must be {{id, name}}")
                seen.append({"id": cp["id"], "name": _text(cp.get("name"),
                                                           f"{where_}.copies[{j}].name",
                                                           MAX_NAME)})
            out["copies"] = seen
        phases.append(out)
    now_raw = raw.get("now")
    if not isinstance(now_raw, Mapping) or not isinstance(now_raw.get("id"), str):
        raise ValueError("path.now must be {id, copy?}: the stage the notebook is at")
    here = next((p for p in phases if p["id"] == now_raw["id"]), None)
    if here is None:
        raise ValueError(f"path.now.id: {now_raw['id']!r} is not one of path.phases")
    now: dict[str, Any] = {"id": here["id"]}
    copy = now_raw.get("copy")
    if copy is not None:
        if not any(c["id"] == copy for c in here.get("copies") or []):
            raise ValueError(f"path.now.copy: {copy!r} is not one of the copies of "
                             f"{here['id']!r}")
        now["copy"] = copy
    result: dict[str, Any] = {"status": status, "phases": phases, "now": now}
    if raw.get("step") is not None:
        result["step"] = _text(raw.get("step"), "path.step", MAX_STEP)
    return result


# ── i file ─────────────────────────────────────────────────────────────────


def _note(path: Path, journal: bool) -> None:
    from jenny.apps.storage import note_write

    note_write(path, journal)


def read_show(home: Path | None) -> list[str] | None:
    """L'ultimo ``show`` tornato, o ``None`` se nessuna funzione l'ha mai tornato."""
    if home is None:
        return None
    data = read_json_dict(run_dir(home) / SHOW_FILE)
    ids = data.get("show")
    return [i for i in ids if isinstance(i, str)] if isinstance(ids, list) else None


def shown(manifest: Any, home: Path | None) -> list[str]:
    """I componenti sulla bacheca adesso: l'ultimo ``show``, o tutti quelli dichiarati."""
    declared = [c.id for c in manifest.components] if manifest is not None else []
    last = read_show(home)
    if last is None:
        return declared
    return [i for i in last if i in declared]


def read_path(home: Path | None) -> dict[str, Any] | None:
    if home is None:
        return None
    data = read_json_dict(run_dir(home) / PATH_FILE)
    return data if isinstance(data.get("phases"), list) and isinstance(data.get("now"),
                                                                        dict) else None


def read_passages(home: Path | None) -> list[dict[str, Any]]:
    """I passaggi, il più vecchio per primo."""
    import json

    if home is None:
        return []
    try:
        text = (run_dir(home) / PASSAGES_FILE).read_text(encoding="utf-8")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get("to"), dict):
            out.append(row)
    return out


def store_show(home: Path, ids: list[str], *, journal: bool = False) -> bool:
    """Scrive ``show``; ``True`` se è cambiato."""
    if read_show(home) == ids:
        return False
    path = run_dir(home) / SHOW_FILE
    _note(path, journal)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, {"show": ids})
    return True


def _where(now: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(now, Mapping):
        return None
    out = {"id": now.get("id")}
    if now.get("copy") is not None:
        out["copy"] = now["copy"]
    return out


def store_path(home: Path, path_value: dict[str, Any], *, by: str, now: datetime,
               journal: bool = False) -> bool:
    """Scrive ``path``; se la tappa è cambiata lascia un passaggio. ``True`` se è cambiato."""
    import json

    from jenny.agent import turn_work

    before = read_path(home)
    if before == path_value:
        return False
    target = run_dir(home) / PATH_FILE
    _note(target, journal)
    target.parent.mkdir(parents=True, exist_ok=True)
    write_json(target, path_value)
    was, is_ = _where(before.get("now") if before else None), _where(path_value["now"])
    if was != is_ or (before or {}).get("status") != path_value["status"]:
        rows = read_passages(home)
        rows.append({
            "id": uuid.uuid4().hex[:10], "at": now.astimezone(timezone.utc).isoformat(
                timespec="seconds"),
            "from": was, "to": is_, "status": path_value["status"], "by": by,
            "turn": turn_work.current_turn() or "",
        })
        log = run_dir(home) / PASSAGES_FILE
        _note(log, journal)
        atomic_write(log, "".join(json.dumps(r, ensure_ascii=False) + "\n"
                                  for r in rows[-MAX_PASSAGES:]))
    return True
