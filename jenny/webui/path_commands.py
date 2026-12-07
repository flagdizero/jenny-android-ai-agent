"""I comandi ``path.*``: il percorso di un quaderno, letto e cambiato dall'utente.

Il percorso è dell'app che conduce il quaderno (``jenny/apps/path_state.py``). La casa
lo legge per la riga sotto la testata, il foglio e i segni nel filo
(``home-path.js``); dal foglio l'utente sceglie una tappa, e il quaderno lo chiede
all'app con la sua ``go_to``: decide lei, e se dice no la frase torna all'utente. Come
``places.*``, nessun tool del modello li raggiunge — Jenny va avanti con le funzioni
dell'app, e ``go_to`` chiamata da lei è rifiutata (``apps/executor.py``).

Il contratto (ogni risposta riuscita ha ``ok: true``):

- ``path.get {notebook}`` → la vista di ``apps/path_view.py``: ``{ok, notebook, app,
  path, copy, step, components, earlier, today, places, upcoming, passages}``, o
  ``path: null`` per un quaderno senza percorso.
- ``path.go_to {notebook, phase, copy?}`` → la vista nuova. Errori: ``not_found`` (il
  quaderno, o nessuna app lo conduce), ``refused`` (l'app ha detto di no: il messaggio
  è la sua frase), ``bad_request``, ``unavailable`` (l'app non risponde).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from jenny.webui.commands import CommandContext, CommandError


def _notebook(ctx: CommandContext, params: Mapping[str, Any]) -> tuple[Path, str, Path]:
    from jenny.session.places import notebook_place

    name = params.get("notebook")
    workspace = Path(ctx.get_workspace_root())
    place = notebook_place(workspace, name.strip()) \
        if isinstance(name, str) and name.strip() else None
    if place is None or not place.root.is_dir():
        raise CommandError("not_found", "no such notebook")
    return workspace, place.name, place.root


async def path_get(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    from jenny.apps.path_view import path_view

    workspace, notebook, root = _notebook(ctx, params)
    return path_view(workspace, notebook, root)


async def path_go_to(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    from jenny.apps.conduct import conductor
    from jenny.apps.executor import BY_NOTEBOOK, AppFunctionError, call_function
    from jenny.apps.manifest import GO_TO_FN
    from jenny.apps.path_view import path_view

    workspace, notebook, root = _notebook(ctx, params)
    phase, copy = params.get("phase"), params.get("copy")
    if not isinstance(phase, str) or not phase.strip():
        raise CommandError("bad_request", "phase required")
    if copy is not None and not isinstance(copy, str):
        raise CommandError("bad_request", "copy must be a string")
    app = conductor(workspace, root)
    if app is None:
        raise CommandError("not_found", "no app runs this notebook")
    args: dict[str, Any] = {"phase": phase.strip()}
    if copy:
        args["copy"] = copy
    try:
        await call_function(workspace, app.slug, GO_TO_FN, args, notebook=notebook,
                            by=BY_NOTEBOOK)
    except AppFunctionError as exc:
        if exc.status == 422:
            text = str(exc)
            raise CommandError("refused", text.removeprefix("Refused: ")) from exc
        if exc.status in (400, 404):
            raise CommandError("bad_request", str(exc)) from exc
        raise CommandError("unavailable", str(exc)) from exc
    return path_view(workspace, notebook, root)


PATH_COMMANDS = {
    "path.get": path_get,
    "path.go_to": path_go_to,
}
