"""Jenny App functions, reached by the agent through one tool: ``use_app``.

Each function in ``<workspace>/apps/<slug>/app.json`` — one generated from
``data.<collection>.ops`` or a Python one from ``run.py`` — is callable as
``use_app(app=<slug>, fn=<name>, args={...})``. The prompt lists every app's
functions as short signatures (``apps/summary.py``); ``use_app`` with only
``app`` returns the full parameters.

Fino al 03/11/2026 ogni azione era un tool nativo ``<slug>_<action>``, con la
sua descrizione completa in ogni chiamata: sul telefono di prova 32 tool su 56,
~12 mila caratteri, che crescevano con ogni app installata, usata o no. E nella
chat di un quaderno la lista cambiava quando si posava un'app, cioe' la cache
del provider si perdeva. Ora la lista dei tool resta la stessa: c'e' un tool
solo, e i permessi (la posa, la sola lettura) li controlla l'esecutore.

``AppToolsSyncer`` diffs the apps folder on every turn: ``use_app`` exists
while at least one app has a function, so a user without apps pays nothing.
It is not in the loader's ``TOOLS`` lists: the syncer owns its lifecycle.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.agent.tools.base import Tool
from jenny.agent.tools.result import ToolResult
from jenny.apps.executor import BY_JENNY, AppFunctionError, call_function
from jenny.apps.manifest import (
    AppFunction,
    LoadedApp,
    function_param_schema,
    function_signature,
    scan_apps,
)
from jenny.security.actions import Action

USE_APP_TOOL = "use_app"


def _apps_runtime_config() -> tuple[bool, int]:
    """(enabled, max_collection_bytes) — lazy, safe defaults."""
    try:
        from jenny.config.loader import load_config

        apps = load_config().apps
        return apps.enabled, apps.max_collection_bytes
    except Exception:
        return True, 5_000_000


def _what(fn: AppFunction) -> str:
    """Cosa fa una funzione, in due parole, per chi la sceglie."""
    if fn.kind == "data":
        return "changes data" if fn.changes_data else "reads"
    parts = []
    if fn.net:
        parts.append("sends to its server" if fn.sends else "asks its server")
    if fn.mail:
        parts.append("reads the user's mail")
    if fn.changes_data:
        parts.append("changes data")
    if fn.background:
        parts.append("runs in the background")
    return ", ".join(parts) or "computes"


class UseAppTool(Tool):
    """Every function of every Jenny App, behind one tool."""

    def __init__(self, workspace: Path, syncer: AppToolsSyncer) -> None:
        self._workspace = Path(workspace)
        self._syncer = syncer

    @property
    def name(self) -> str:
        return USE_APP_TOOL

    @property
    def description(self) -> str:
        return (
            "Use one of the user's Jenny Apps: call one of its functions. The Jenny Apps "
            "section lists each app's functions as `name(param, optional?)`. Pass `app` (the "
            "slug), `fn` and `args` (the parameters, as an object). With only `app` you get "
            "its functions and their full parameters. App data changes only through this "
            "tool, never by editing files under apps/. This is not the `app` tool: `app` "
            "writes, fixes and places an app's code; `use_app` uses the app."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "app": {"type": "string", "description": "The app's slug."},
                "fn": {
                    "type": "string",
                    "description": "The function to call. Omit it to list the app's functions.",
                },
                "args": {
                    "type": "object",
                    "description": "The function's parameters.",
                    "additionalProperties": True,
                },
            },
            "required": ["app"],
        }

    def _app(self, slug: str) -> LoadedApp | None:
        return self._syncer.apps().get(slug)

    def _apps_list(self) -> str:
        names = sorted(s for s, a in self._syncer.apps().items()
                       if a.manifest and a.manifest.functions)
        return ", ".join(f"`{s}`" for s in names) or "none"

    def _describe(self, app: LoadedApp) -> str:
        assert app.manifest is not None
        lines = [f"App {app.manifest.name} (`{app.slug}`): {app.manifest.description}"]
        for fn in app.manifest.functions:
            lines.append(f"\n- `{function_signature(fn)}` ({_what(fn)}): {fn.description}")
            lines.append("  parameters: " + json.dumps(
                function_param_schema(fn)["properties"], ensure_ascii=False))
        if (app.dir / "AGENT.md").is_file():
            lines.append(f"\nBefore working with it, read `apps/{app.slug}/AGENT.md`.")
        return "\n".join(lines)

    def outside_undo(self, params: dict[str, Any]) -> dict[str, str] | None:
        """Quel che una funzione scrive nei dati dell'app torna indietro col turno
        (``apps/storage.note_write``). Non torna quel che è uscito dal telefono — una
        funzione che in rete cambia qualcosa (``sends``) — né quel che una funzione
        ``background`` scriverà dopo, a turno finito."""
        slug, name = params.get("app"), params.get("fn")
        loaded = self._app(slug) if isinstance(slug, str) else None
        if loaded is None or loaded.manifest is None or not isinstance(name, str):
            return None
        fn = loaded.manifest.function(name)
        if fn is None or not (fn.sends or (fn.background and fn.acts)):
            return None
        return {"what": "app", "label": f"{loaded.manifest.name}: {name}"}

    async def to_moderate(self, params: dict[str, Any]) -> list[Action]:
        """Una funzione che manda o comanda fuori dal telefono (``net: "send"``):
        quel che scrive nei dati dell'app torna indietro col turno, quel che esce no."""
        slug, name = params.get("app"), params.get("fn")
        loaded = self._app(slug) if isinstance(slug, str) else None
        if loaded is None or loaded.manifest is None or not isinstance(name, str):
            return []
        fn = loaded.manifest.function(name)
        if fn is None or not fn.sends:
            return []
        app = loaded.manifest.name or str(slug)
        args = json.dumps(params.get("args") or {}, ensure_ascii=False, default=str)[:300]
        return [Action(tool=self.name, kind="app_send", target=f"{slug}.{name}",
                       detail=f"{app}: {name} {args}", names=(app, str(slug)),
                       label=f"{app}: {name}")]

    async def execute(self, app: str = "", fn: str | None = None,
                      args: Any = None, **extra: Any) -> ToolResult:
        loaded = self._app(app)
        if loaded is not None and loaded.broken:
            return ToolResult.failure(
                f"The app `{app}` is broken: {loaded.error}", code="app_action")
        if loaded is None or loaded.manifest is None or not loaded.manifest.functions:
            return ToolResult.failure(
                f"No app `{app}` with functions. Apps you can use: {self._apps_list()}.",
                code="app_action")
        if not fn and extra.get("action"):
            # Il nome di prima non si capisce da sé: le regole di sicurezza giudicano
            # ``fn`` (``subagent_policy.app_action_kind``, ``peers/gate``), e una chiamata
            # letta qui in un altro modo passerebbe senza giudizio.
            return ToolResult.failure(
                "`use_app` takes `fn`, not `action`: call it again with "
                f"fn=\"{extra['action']}\".", code="app_action")
        if not fn:
            return ToolResult.success(self._describe(loaded))
        match = loaded.manifest.function(fn)
        if match is None:
            known = ", ".join(f"`{function_signature(f)}`" for f in loaded.manifest.functions)
            return ToolResult.failure(
                f"`{app}` has no function `{fn}`. Its functions: {known}.", code="app_action")
        if isinstance(args, str):
            # Un modello che manda gli argomenti come testo JSON: si legge, invece di
            # rispondere con un errore che lo costringe a rifare la chiamata.
            try:
                args = json.loads(args) if args.strip() else {}
            except ValueError:
                return ToolResult.failure("`args` must be an object.", code="app_action")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return ToolResult.failure("`args` must be an object.", code="app_action")
        _, max_collection_bytes = _apps_runtime_config()
        from jenny.security.workspace_access import current_place

        # Il quaderno del turno: un'app che tiene i dati per quaderno legge e scrive quelli
        # di questo quaderno. Dalla chat principale non c'è, e l'esecutore lo dice.
        place = current_place()
        notebook = place.name if place is not None and not place.is_main else None
        try:
            result = await call_function(
                self._workspace, app, fn, args,
                max_collection_bytes=max_collection_bytes, notebook=notebook,
                by=BY_JENNY,
            )
        except AppFunctionError as exc:
            message = str(exc)
            if message.startswith("invalid params"):
                message += (f". Expected `{function_signature(match)}`, parameters: "
                            + json.dumps(function_param_schema(match)["properties"],
                                         ensure_ascii=False))
            return ToolResult.failure(message, code="app_action")
        # L'avviso alla WebUI lo manda l'esecutore (``apps.notify``), come per una
        # scrittura dallo schermo: da qualunque canale venga il turno, e dopo il
        # ricalcolo se una funzione dell'app ascolta le scritture.
        return ToolResult.success(json.dumps(result, ensure_ascii=False))


class AppToolsSyncer:
    """Keeps ``use_app`` and the apps it reaches in sync with ``<workspace>/apps``.

    Cheap when nothing changed: one stat per app.json. On change, the apps are
    rescanned; broken apps contribute no functions. ``use_app`` is registered
    while at least one app has a function, and removed otherwise.
    """

    def __init__(self, workspace: Path) -> None:
        self._workspace = Path(workspace)
        self._mtimes: dict[str, object] = {}
        self._apps: dict[str, LoadedApp] = {}
        self._tool = UseAppTool(self._workspace, self)

    def _manifest_mtimes(self) -> dict[str, object]:
        """Una firma per app: la data del suo manifest."""
        apps_root = self._workspace / "apps"
        mtimes: dict[str, object] = {}
        if not apps_root.is_dir():
            return mtimes
        for entry in apps_root.iterdir():
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            manifest = entry / "app.json"
            try:
                mtime = manifest.stat().st_mtime_ns
            except OSError:
                mtime = -1  # folder without readable manifest
            mtimes[entry.name] = mtime
        return mtimes

    def apps(self) -> dict[str, LoadedApp]:
        """The apps as of the last sync, by slug (broken ones included)."""
        return self._apps

    def sync(self, registry: Any) -> tuple[list[str], bool]:
        """Rescan the apps when a manifest changed; returns (``slug:function`` names, changed)."""
        enabled, _ = _apps_runtime_config()
        current = self._manifest_mtimes() if enabled else {}
        changed = current != self._mtimes
        if changed:
            apps = {app.slug: app for app in scan_apps(self._workspace)} if current else {}
            for app in apps.values():
                if app.broken:
                    logger.warning("App '{}' is broken, no functions: {}", app.slug, app.error)
            self._apps = {slug: app for slug, app in apps.items() if slug in current}
            self._mtimes = current
        actions = [
            f"{slug}:{fn.name}"
            for slug, app in sorted(self._apps.items())
            if app.manifest is not None and not app.broken
            for fn in app.manifest.functions
        ]
        existing = registry.get(USE_APP_TOOL)
        if actions and existing is None:
            registry.register(self._tool)
        elif not actions and isinstance(existing, UseAppTool):
            registry.unregister(USE_APP_TOOL)
        elif actions and not isinstance(existing, UseAppTool):
            logger.warning("Tool '{}' already exists and is not the apps tool; apps unreachable",
                           USE_APP_TOOL)
        return actions, changed
