"""Il percorso di un quaderno come la casa lo disegna: la riga, il foglio, i segni.

Il percorso è dell'app che conduce il quaderno (``conducts``): le sue tappe e dov'è
adesso li dice lei, tornando ``path`` (``path_state``). Qui si legge quel che ha
lasciato e lo si mette in una vista sola, già pronta da disegnare
(``home-path.js``): le tappe con il loro stato, i componenti della tappa di adesso
(le schedine, coi dati), «Oggi» (i posti dove l'app aspetta l'utente),
«In programma» (i momenti che aspetta), i componenti delle tappe di prima e i
passaggi. Solo lettura: cambiare tappa è ``go_to``, che decide l'app.

Un'app rotta, o che non risponde più, non sparisce: la vista lo dice
(``app.broken``), e la riga diventa gialla. Mai un'eccezione.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jenny.apps.manifest import LoadedApp, find_app

# Quanti momenti «in programma» al più, e quanti passaggi tornano per il filo.
MAX_UPCOMING = 8
MAX_MARKS = 30
_BAD_RUN = ("broken", "quarantined")


def _broken_conductor(workspace: Path, notebook: str, root: Path) -> LoadedApp | None:
    """Un'app posata che non si carica più ma ha lasciato un percorso nel quaderno."""
    from jenny.apps import path_state
    from jenny.apps.data_home import notebook_app_dir
    from jenny.board.placements import placed_slugs

    for slug in sorted(placed_slugs(root)):
        app = find_app(workspace, slug)
        if app is None or not app.broken:
            continue
        home = notebook_app_dir(workspace, notebook, slug)
        if path_state.read_path(home) is not None:
            return app
    return None


def _when(want: Mapping[str, Any]) -> str:
    return str(want.get("at") or "")


def _upcoming(data: Mapping[str, Any], now: datetime) -> list[dict[str, Any]]:
    """I momenti che l'app aspetta e non sono ancora suonati, il più vicino per primo."""
    from jenny.apps import wants

    tz = wants.user_tz()
    out = []
    for want in data.get("wants") or []:
        if "at" not in want or wants.fired(data, want):
            continue
        try:
            at = wants.instant(want, tz)
        except (KeyError, ValueError):
            continue
        if at < now - wants.PAST_GRACE:
            continue
        out.append({"id": want["id"], "label": str(want.get("label") or ""),
                    "at": at.astimezone(timezone.utc).isoformat(timespec="seconds"),
                    "local": _when(want), "zone": want.get("zone") or ""})
    out.sort(key=lambda w: w["at"])
    return out[:MAX_UPCOMING]


def _slips(workspace: Path, app: LoadedApp, notebook: str, ids: list[str],
           now: datetime) -> list[dict[str, Any]]:
    from jenny.apps.slip_view import slip_view

    out = []
    for cid in ids:
        slip = slip_view(workspace, app, {"notebook": notebook}, now=now, component=cid)
        if slip:
            out.append(slip)
    return out


def path_view(workspace: Path, notebook: str, root: Path, *,
              now: datetime | None = None) -> dict[str, Any]:
    """La vista del percorso del quaderno *notebook* (cartella *root*).

    ``{"path": None}`` per un quaderno che nessuna app conduce, o il cui conduttore non
    ha ancora detto le sue tappe.
    """
    from jenny.apps import path_state, wants
    from jenny.apps.conduct import conductor
    from jenny.apps.data_home import notebook_app_dir, readings_dir, user_language
    from jenny.apps.slip_spec import LangText, localized
    from jenny.apps.summary_view import read_run_state

    workspace = Path(workspace)
    current = now or datetime.now(timezone.utc)
    app = conductor(workspace, root)
    if app is None:
        broken = _broken_conductor(workspace, notebook, root)
        if broken is None:
            return {"ok": True, "notebook": notebook, "path": None}
        home = notebook_app_dir(workspace, notebook, broken.slug)
        raw = path_state.read_path(home)
        return {"ok": True, "notebook": notebook,
                "app": {"slug": broken.slug, "name": broken.slug, "icon": "ti-apps",
                        "broken": True, "error": broken.error},
                "path": _localize(raw, None, LangText, localized),
                "passages": _marks(path_state.read_passages(home))}
    assert app.manifest is not None
    manifest = app.manifest
    home = readings_dir(workspace, app, notebook)
    raw = path_state.read_path(home)
    run = read_run_state(app.dir)
    status = str(run.get("status") or "")
    app_view = {"slug": app.slug, "name": manifest.name_for(user_language(workspace, app, notebook)),
                "icon": manifest.icon,
                "hasScreen": manifest.view_kind == "external"
                or (app.dir / "app" / "index.html").is_file(),
                "broken": status in _BAD_RUN,
                "error": str(run.get("lastError") or "") if status in _BAD_RUN else ""}
    if raw is None:
        return {"ok": True, "notebook": notebook, "app": app_view, "path": None}
    language = user_language(workspace, app, notebook)
    path = _localize(raw, language, LangText, localized)
    phases = path["phases"]
    here = path["now"]
    index = {p["id"]: i for i, p in enumerate(phases)}
    ci = index.get(here["id"], 0)
    for i, phase in enumerate(phases):
        phase["state"] = "now" if i == ci else "done" if i < ci else "next"
        if path["status"] == "done":
            phase["state"] = "done"
    phase_now = phases[ci]
    copy = None
    copies = phase_now.get("copies") or []
    if here.get("copy") is not None:
        n = next((k for k, c in enumerate(copies) if c["id"] == here["copy"]), None)
        if n is not None:
            copy = {"n": n + 1, "of": len(copies), "name": copies[n]["name"]}
    shown = path_state.shown(manifest, home)
    now_ids = phase_now.get("components") if phase_now.get("components") is not None else shown
    earlier_ids: list[str] = []
    for phase in phases[:ci]:
        for cid in phase.get("components") or []:
            if cid not in now_ids and cid not in earlier_ids:
                earlier_ids.append(cid)
    data = wants.read(home) if home is not None else {"wants": [], "fired": {}}
    places = wants.place_rows(workspace, notebook, app)
    return {
        "ok": True, "notebook": notebook, "app": app_view, "path": path,
        "copy": copy, "step": path.get("step") or "",
        "components": _slips(workspace, app, notebook, list(now_ids), current),
        "earlier": _slips(workspace, app, notebook, earlier_ids, current),
        "today": [p for p in places if p.get("armed")],
        "places": places,
        "upcoming": _upcoming(data, current),
        "passages": _marks(path_state.read_passages(home)),
    }


def _localize(raw: Mapping[str, Any] | None, language: str | None, lang_text: Any,
              localized: Any) -> dict[str, Any] | None:
    """Il percorso con ogni scritta per lingua già scelta.

    Le scritte di un percorso stanno in tre posti, e solo lì si traducono: il nome di
    una tappa, il nome di una copia, ``step``. Indovinare dalla forma non regge: ``id``
    è una chiave di ``now`` e anche il codice dell'indonesiano.
    """
    if raw is None:
        return None

    def text(value: Any) -> Any:
        return localized(lang_text(value), language) if isinstance(value, dict) else value

    out = dict(raw)
    out["phases"] = []
    for phase in raw.get("phases") or []:
        phase = dict(phase)
        phase["name"] = text(phase.get("name"))
        if isinstance(phase.get("copies"), list):
            phase["copies"] = [{**c, "name": text(c.get("name"))} for c in phase["copies"]]
        out["phases"].append(phase)
    if "step" in out:
        out["step"] = text(out["step"])
    out["now"] = dict(raw.get("now") or {})
    return out


def _marks(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """I passaggi per il filo: solo quelli fra due tappe, gli ultimi."""
    out = [r for r in rows if isinstance(r.get("from"), dict) and isinstance(r.get("to"), dict)]
    return out[-MAX_MARKS:]
