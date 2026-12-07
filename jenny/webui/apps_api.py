"""WebUI payload builders for Jenny Apps (list + typed-action execution).

Transport note: the gateway's HTTP layer (websockets http11) rejects any
non-GET method and any request body at the parser level, so app actions are
executed via ``GET /api/apps/<slug>/actions/<name>?params=<url-encoded JSON>``.
Do NOT "fix" this to POST — it cannot work without replacing the HTTP layer.
The jenny-sdk.js hides the transport from app HTML.
"""

from __future__ import annotations

import json
from pathlib import Path

from jenny.apps.executor import AppFunctionError, call_function
from jenny.apps.manifest import scan_apps
from jenny.runtime.user_text import current_language
from jenny.store.covers import app_icon_url


def list_apps_payload(workspace: Path) -> dict:
    """Payload for GET /api/webui/apps. Never raises."""
    from jenny.apps import keyring
    from jenny.apps.manifest import per_notebook

    apps = []
    for app in scan_apps(workspace):
        entry: dict = {
            "slug": app.slug,
            "broken": app.broken,
        }
        if app.manifest is not None:
            entry.update(
                {
                    "name": app.manifest.name_for(current_language()),
                    "description": app.manifest.description,
                    "icon": app.manifest.icon,
                    # L'icona venuta con l'app dalla bottega, se c'è: la casa la usa
                    # al posto del glifo (``store/covers.py``).
                    "icon_image": app_icon_url(app.dir),
                    "has_server": app.manifest.server_base_url is not None,
                    # La SPA deve saperlo *prima* di aprire: una vista esterna
                    # non incornicia app/index.html, chiede l'URL del proxy e
                    # usa un sandbox diverso (v. openApp in shared/apps-actions.js).
                    "view_kind": app.manifest.view_kind,
                    # Un'app senza schermo (solo funzioni) non si apre: il
                    # tocco mostra il suo foglio, col valore.
                    "has_screen": app.manifest.view_kind == "external"
                    or (app.dir / "app" / "index.html").is_file(),
                    # La vista compatta per un cassetto della bacheca, se l'app
                    # ne dichiara una: il menu «Aggiungi sezione» propone solo
                    # queste, e chiede i parametri che la sezione vuole.
                    "section": (
                        {"params": app.manifest.section.params}
                        if app.manifest.section is not None
                        else None
                    ),
                    # Un'app che tiene i dati per quaderno si apre da un quaderno: dalla
                    # pagina App la casa chiede quale, fra quelli dove è posata.
                    "per_notebook": per_notebook(app),
                    # Le chiavi che l'app chiede all'utente (il foglio dell'app ha la
                    # voce «Chiavi» solo se ce ne sono), e quali mancano. Mai il valore.
                    "secrets": keyring.status(workspace, app.slug, app.manifest),
                }
            )
            if per_notebook(app):
                entry["notebooks"] = _placed_in(workspace, app.slug)
                # Un'app che vive dentro un flusso della bottega (il corso): posata
                # da nessuna parte, la casa apre l'avvio di quel flusso, non uno schermo vuoto.
                entry["part_of"] = _part_of(workspace, app.slug)
        else:
            entry.update(
                {
                    "name": app.slug,
                    "description": "",
                    "icon": "ti-alert-triangle",
                    "has_server": False,
                    "view_kind": None,
                }
            )
        if app.broken:
            entry["error"] = app.error
        apps.append(entry)
    return {"apps": apps}


def _part_of(workspace: Path, slug: str) -> str | None:
    try:
        from jenny.store import catalog, ledger

        item = ledger.by_folder(workspace, "app", slug)
        if item is None or item.trash_id is not None:
            return None
        package = catalog.find(item.id)
        value = item.meta.get("part_of") or (package.meta.get("part_of") if package else None)
        return value if isinstance(value, str) else None
    except Exception:  # noqa: BLE001 — l'elenco delle app non si rompe per questo
        return None


def _placed_in(workspace: Path, slug: str) -> list[str]:
    try:
        from jenny.board.placements import all_placements

        return sorted({p["notebook"] for p in all_placements(workspace) if p["app"] == slug})
    except Exception:  # noqa: BLE001 — l'elenco delle app non si rompe per questo
        return []


async def execute_app_action_payload(
    workspace: Path,
    slug: str,
    action_name: str,
    raw_params_json: str,
    *,
    http_timeout_s: float,
    max_collection_bytes: int,
    notebook: str | None = None,
) -> tuple[dict, int]:
    """Execute one action; returns (payload, http_status).

    Errors come back as ``{"ok": False, "error": ...}`` payloads with the
    matching status so the sandboxed iframe can always read a structured body.
    """
    if raw_params_json:
        try:
            params = json.loads(raw_params_json)
        except json.JSONDecodeError as exc:
            return {"ok": False, "error": f"params is not valid JSON: {exc}"}, 400
        if not isinstance(params, dict):
            return {"ok": False, "error": "params must be a JSON object"}, 400
    else:
        params = {}

    try:
        result = await call_function(
            workspace,
            slug,
            action_name,
            params,
            max_collection_bytes=max_collection_bytes,
            notebook=notebook,
        )
    except AppFunctionError as exc:
        return {"ok": False, "error": str(exc)}, exc.status
    return result, 200


def placed_notebook(workspace: Path, slug: str, raw: str | None) -> str | None:
    """Il quaderno chiesto da una richiesta (lo schermo aperto da una bacheca, un bottone
    della striscia), se l'app è davvero posata lì; altrimenti ``None``."""
    if not raw:
        return None
    from jenny.board.placements import all_placements

    try:
        places = all_placements(workspace)
    except Exception:  # noqa: BLE001 — senza elenco non si accetta nessun quaderno
        return None
    return raw if any(p["app"] == slug and p["notebook"] == raw for p in places) else None
