"""Adapter di route HTTP per Jenny Apps (estratto da ws_http).

Gestisce lo static server delle app (``/apps/{slug}/...``), la lista
(``/api/webui/apps``) e l'esecuzione azioni (``/api/apps/{slug}/actions/{action}``).
Stesso pattern router di ``SkillsRoutes``/``WikiRoutes``/``WorkspaceRoutes``.
"""

from __future__ import annotations

import asyncio
import mimetypes
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from websockets.http11 import Request as WsRequest
from websockets.http11 import Response

from jenny.apps.drafts import app_dir
from jenny.apps.manifest import FUNCTION_REF_RE
from jenny.apps.manifest import SLUG_RE as APP_SLUG_RE
from jenny.channels.http_utils import (
    http_error,
    http_json_response,
    http_response,
    parse_query,
    query_first,
)
from jenny.webui.phone_only import refuse_if_remote

# Il nome di un'immagine di un'app: niente cartelle, niente punti in testa.
_MEDIA_NAME_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
# Request-line budget is 8192 bytes (websockets); leave headroom for path+token.
APP_PARAMS_MAX_CHARS = 6000
# App iframes run with an opaque origin (sandbox without allow-same-origin):
# every action fetch is cross-origin, so responses need ACAO on ALL statuses.
# Auth stays the explicit ?token= param (never cookies), so "*" is safe.
APP_CORS_HEADERS = [
    ("Access-Control-Allow-Origin", "*"),
    ("Cache-Control", "no-store"),
]
# Il sandbox dell'app detto dal **server**, non solo dall'iframe che la
# incornicia. `sandbox="allow-scripts"` sulla cornice e' cio' che le da'
# un'origine opaca, ma vale solo finche' l'app e' caricata da quella cornice: la
# stessa pagina aperta in un frame con `allow-same-origin` (la vista esterna di
# un'altra app che ci naviga) o a tutta pagina girerebbe con l'origine del
# gateway, cioe' col DOM e lo storage della SPA. Con la CSP `sandbox` il
# documento e' opaco comunque.
#
# **E la rete chiusa.** Fino al 27/11/2026 c'era solo ``sandbox``: lo schermo di
# un'app poteva leggere i suoi dati con un'azione e mandarli fuori con una
# ``fetch`` o un ``<img src>`` verso qualunque sito. Ora ogni sorgente e'
# ``'self'``, cioe' il gateway da cui e' arrivata la pagina: SDK, kit, font e
# vendor stanno gia' tutti li', e chi vuole dati da fuori passa da un'azione
# ``http`` (``apps/http.py``, con le protezioni SSRF). ``'self'`` vale anche
# in un documento sandboxato: Chromium lo confronta con l'URL della risposta,
# non con l'origine opaca (provato in Chrome 158). Niente origine scritta a
# mano, perche' il gateway risponde su due listener (la WebView e Tailscale).
# Il codice inline e ``eval`` restano permessi: la regola chiude la rete, non
# cambia come si scrive un'app. Resta aperta la navigazione della cornice
# stessa verso un altro indirizzo, che la CSP di Chromium non sa fermare.
# La vista esterna (``apps/proxy.py``) non passa di qui e non la riceve.
# Il prefisso sotto ``/apps/<slug>/`` da cui lo schermo legge le foto dell'app
# (``data/media/``). Il trattino basso lo separa dai file di ``app/``.
APP_MEDIA_PREFIX = "_media"

# **E l'origine detta anche per nome** (``app_sandbox_csp``). WebKit — Safari,
# e ogni browser su iPhone e iPad — in un documento sandboxato confronta
# ``'self'`` con l'origine opaca, che non combacia con niente: le ``fetch``
# dell'SDK morivano su ``connect-src`` e l'app restava senza dati. Sul telefono
# non si vede (la WebView e' Chromium); da un altro dispositivo via Tailscale
# si' (provato il 03/12/2026 con WebKit, anche su loopback). L'origine si legge
# dall'``Host`` della richiesta, che e' giusto su tutti e due i listener, e si
# aggiunge a ``'self'``: non apre niente che ``'self'`` non apra gia'.
_APP_CSP_TEMPLATE = (
    "sandbox allow-scripts; default-src {self}; "
    "script-src {self} 'unsafe-inline' 'unsafe-eval'; style-src {self} 'unsafe-inline'; "
    "img-src {self} data: blob:; font-src {self} data:; media-src {self} data: blob:; "
    "connect-src {self}; frame-src {self}; worker-src {self} blob:; "
    "form-action {self}; base-uri 'none'"
)
# Un nome o un IPv4 con la porta, e nient'altro: l'``Host`` finisce dentro un
# header, e un ``;`` o uno spazio vi aggiungerebbero una direttiva. Un IPv6 fra
# quadre non e' una sorgente CSP valida: li' resta il solo ``'self'``.
_CSP_HOST_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,252}[A-Za-z0-9])?(?::[0-9]{1,5})?")


def app_sandbox_csp(host: str | None) -> tuple[str, str]:
    """La CSP dello schermo di un'app, per la richiesta arrivata a *host*."""
    own = "'self'"
    if host and _CSP_HOST_RE.fullmatch(host.strip()):
        own = f"'self' http://{host.strip()}"
    return ("Content-Security-Policy", _APP_CSP_TEMPLATE.format(self=own))


class AppsRoutes:
    def __init__(
        self,
        *,
        check_api_token: Callable[[WsRequest], bool],
        get_workspace_root: Callable[[], Path],
        log: Any,
        check_app_token: Callable[[WsRequest, str], bool] | None = None,
        get_secret: Callable[[], str] | None = None,
    ) -> None:
        self._check_api_token = check_api_token
        # Le due route che la cornice di un'app chiama da sé — i suoi file e le
        # sue azioni — accettano anche il token **di quell'app** (v.
        # ``jenny/apps/token.py``). Tutte le altre, qui comprese quelle
        # ``/api/webui/apps`` che chiama la SPA, vogliono il segreto intero.
        # Senza collaboratore si resta sul solo segreto: chiuso, non aperto.
        self._check_app_token = check_app_token or (lambda request, _slug: check_api_token(request))
        # Il segreto da cui si deriva il token di un'app: solo per ``_token``.
        self._app_token_secret = get_secret or (lambda: "")
        self._get_workspace_root = get_workspace_root
        self._log = log
        # slug -> AppViewProxy vivo. Un solo proxy per app: riaprire la stessa
        # vista riusa il listener invece di lasciarne uno per apertura.
        #
        # Non c'e' un hook di shutdown nel container che li chiuda: i listener
        # sono nel processo del gateway e muoiono con lui, e per il caso in cui
        # la UI non mandi la chiusura c'e' l'idle timeout del proxy.
        self._view_proxies: dict[str, Any] = {}

    def _check_apps_enabled(self) -> Response | None:
        """Verifica ``config.apps.enabled``, fail-**closed**.

        Un ``except: pass`` faceva passare la richiesta quando ``load_config()``
        solleva, e questo gate protegge anche ``_static``, che serve byte
        arbitrari da ``workspace/apps/<slug>/app/``: un errore di config
        scavalcava in silenzio una feature dichiarata spenta. Il gemello in
        ``workspace_routes._require_workspace_flag`` risponde 503 nello stesso
        caso, con una docstring che spiega perché deve. Il token resta comunque
        richiesto, quindi era una falla di policy, non di autenticazione.
        """
        from jenny.config.loader import load_config

        try:
            enabled = load_config().apps.enabled
        except Exception:
            self._log.exception("apps gate: could not read config; refusing")
            return http_error(503, "apps are unavailable")
        if not enabled:
            return http_error(503, "apps are disabled")
        return None

    def _apps_config_values(self) -> tuple[float, int]:
        """I due limiti del runtime app, con i default che vengono dallo schema.

        I valori non si riscrivono a mano: duplicarli qui li fa divergere dallo
        schema alla prima modifica di uno dei due.
        """
        from jenny.config.loader import load_config
        from jenny.config.schema import AppsConfig

        try:
            apps = load_config().apps
        except Exception:
            apps = AppsConfig()
        return apps.http_timeout_s, apps.max_collection_bytes

    async def dispatch(self, request: WsRequest, path: str) -> Response | None:
        if path.startswith("/apps/"):
            return self._static(request, path)
        if path == "/api/webui/apps":
            return self._list(request)
        m = re.match(r"^/api/webui/apps/([^/]+)/view$", path)
        if m:
            return await self._view(request, m.group(1))
        m = re.match(r"^/api/webui/apps/([^/]+)/view/close$", path)
        if m:
            return await self._view_close(request, m.group(1))
        m = re.match(r"^/api/webui/apps/([^/]+)/token$", path)
        if m:
            return self._token(request, m.group(1))
        m = re.match(r"^/api/webui/apps/([^/]+)/media/([^/]+)$", path)
        if m:
            return await self._media(request, m.group(1), m.group(2))
        m = re.match(r"^/api/apps/([^/]+)/actions/([^/]+)$", path)
        if m:
            return await self._action(request, m.group(1), m.group(2))
        return None

    async def _media(self, request: WsRequest, raw_slug: str, raw_name: str) -> Response:
        """Un'immagine di un'app, per il blocco Foto della sua striscia.

        Solo col segreto della WebUI (la casa ne fa un ``blob:``), solo file
        diretti di ``data/media/`` con un'estensione d'immagine, non oltre
        ``MAX_MEDIA_BYTES``. Il resto di ``data/`` resta chiuso come prima.
        """
        if not self._check_api_token(request):
            return http_error(401, "Unauthorized")
        disabled = self._check_apps_enabled()
        if disabled is not None:
            return disabled
        from jenny.apps.slip_view import MAX_MEDIA_BYTES, MEDIA_MIMES
        from jenny.security.workspace_policy import is_path_within

        slug, name = unquote(raw_slug), unquote(raw_name)
        if not slug or APP_SLUG_RE.match(slug) is None:
            return http_error(400, "invalid app slug")
        mime = MEDIA_MIMES.get(Path(name).suffix.lower())
        if mime is None or _MEDIA_NAME_RE.match(name) is None:
            return http_error(400, "invalid media name")
        media = self._media_root(request, slug)
        candidate = media / name if media is not None else None
        if candidate is None or not is_path_within(candidate, media) or not candidate.is_file():
            return http_error(404, "not found")
        if candidate.stat().st_size > MAX_MEDIA_BYTES:
            return http_error(413, "image too large")
        body = await asyncio.to_thread(candidate.read_bytes)
        return http_response(
            body, content_type=mime,
            extra_headers=[("Cache-Control", "private, max-age=3600"),
                           ("X-Content-Type-Options", "nosniff")],
        )

    def _list(self, request: WsRequest) -> Response:
        if not self._check_api_token(request):
            return http_error(401, "Unauthorized")
        disabled = self._check_apps_enabled()
        if disabled is not None:
            return disabled
        from jenny.webui.apps_api import list_apps_payload

        return http_json_response(list_apps_payload(self._get_workspace_root()))

    def _resolve_view_app(self, raw_slug: str) -> tuple[str, str] | Response:
        """``(slug, base_url)`` per una vista esterna, o il ``Response`` d'errore."""
        slug = unquote(raw_slug)
        if not slug or APP_SLUG_RE.match(slug) is None:
            return http_error(400, "invalid app slug")
        from jenny.apps.manifest import find_app

        app = find_app(self._get_workspace_root(), slug)
        if app is None:
            return http_error(404, "app not found")
        if app.broken or app.manifest is None:
            return http_error(409, f"app is broken: {app.error}")
        if app.manifest.view_kind != "external":
            return http_error(400, "app has no external view")
        if not app.manifest.server_base_url:
            # _parse_manifest lo garantisce per view.kind 'external'; qui e' per
            # il type checker e per il caso in cui quella regola cambi.
            return http_error(409, "external view without a server.baseUrl")
        return slug, app.manifest.server_base_url

    async def _view(self, request: WsRequest, raw_slug: str) -> Response:
        """Apre (o riusa) il proxy su loopback e torna l'URL d'ingresso.

        L'URL torna alla SPA, che lo incornicia. Non e' un redirect: la SPA deve
        vedere l'URL per montare l'iframe con il sandbox giusto (v. openApp).
        """
        if not self._check_api_token(request):
            return http_error(401, "Unauthorized")
        if (refused := refuse_if_remote()) is not None:
            return refused
        disabled = self._check_apps_enabled()
        if disabled is not None:
            return disabled
        resolved = self._resolve_view_app(raw_slug)
        if isinstance(resolved, Response):
            return resolved
        slug, base_url = resolved

        existing = self._view_proxies.get(slug)
        if existing is not None and existing.closed:
            # Chiuso dall'idle timeout: il reaper non passa da qui, e riusarne
            # l'URL darebbe alla vista una porta su cui non ascolta nessuno.
            self._view_proxies.pop(slug, None)
            existing = None
        if existing is not None and existing.base_url == base_url:
            return http_json_response({"url": existing.entry_url}, extra_headers=APP_CORS_HEADERS)
        if existing is not None:
            # Il baseUrl e' cambiato sotto: il vecchio listener punta altrove.
            await existing.close()
            self._view_proxies.pop(slug, None)

        from jenny.apps.proxy import AppViewProxy, AppViewProxyError

        try:
            proxy = AppViewProxy(slug, base_url)
            url = await proxy.start()
        except AppViewProxyError as exc:
            return http_json_response({"ok": False, "error": str(exc)}, status=403,
                                      extra_headers=APP_CORS_HEADERS)
        except OSError as exc:
            self._log.warning("app view proxy for {} failed to bind: {}", slug, exc)
            return http_error(500, "internal error")
        self._view_proxies[slug] = proxy
        return http_json_response({"url": url}, extra_headers=APP_CORS_HEADERS)

    async def _view_close(self, request: WsRequest, raw_slug: str) -> Response:
        """Chiude il listener quando la UI chiude la vista."""
        if not self._check_api_token(request):
            return http_error(401, "Unauthorized")
        slug = unquote(raw_slug)
        if not slug or APP_SLUG_RE.match(slug) is None:
            return http_error(400, "invalid app slug")
        proxy = self._view_proxies.pop(slug, None)
        if proxy is not None:
            await proxy.close()
        return http_json_response({"ok": True}, extra_headers=APP_CORS_HEADERS)

    def _token(self, request: WsRequest, raw_slug: str) -> Response:
        """Il token con cui la SPA incornicia l'app *slug* (v. ``frameForApp``).

        Chiede il segreto intero: e' la SPA che lo domanda, per passarlo alla
        cornice al posto del segreto stesso.
        """
        if not self._check_api_token(request):
            return http_error(401, "Unauthorized")
        disabled = self._check_apps_enabled()
        if disabled is not None:
            return disabled
        slug = unquote(raw_slug)
        if not slug or APP_SLUG_RE.match(slug) is None:
            return http_error(400, "invalid app slug")
        secret = self._app_token_secret()
        if not secret:
            return http_error(503, "no gateway secret configured")
        from jenny.apps.token import app_token

        return http_json_response(
            {"token": app_token(secret, slug)}, extra_headers=[("Cache-Control", "no-store")]
        )

    async def _action(self, request: WsRequest, raw_slug: str, raw_action: str) -> Response:
        def respond(payload: dict, status: int) -> Response:
            return http_json_response(payload, status=status, extra_headers=APP_CORS_HEADERS)

        slug = unquote(raw_slug)
        if not self._check_app_token(request, slug):
            return respond({"ok": False, "error": "Unauthorized"}, 401)
        disabled = self._check_apps_enabled()
        if disabled is not None:
            return respond({"ok": False, "error": "apps are disabled"}, 503)

        action = unquote(raw_action)
        if not slug or APP_SLUG_RE.match(slug) is None:
            return respond({"ok": False, "error": "invalid app slug"}, 400)
        if not action or FUNCTION_REF_RE.match(action) is None:
            return respond({"ok": False, "error": "invalid action name"}, 400)

        raw_params = query_first(parse_query(request.path), "params") or ""
        if len(raw_params) > APP_PARAMS_MAX_CHARS:
            return respond(
                {"ok": False, "error": f"params exceed {APP_PARAMS_MAX_CHARS} chars"}, 413
            )

        from jenny.webui.apps_api import execute_app_action_payload, placed_notebook

        http_timeout_s, max_collection_bytes = self._apps_config_values()
        # Il quaderno da cui lo schermo (o un bottone della bacheca) chiama: vale solo se
        # l'app è posata lì. Serve alle azioni che tengono i dati per quaderno.
        notebook = placed_notebook(self._get_workspace_root(), slug,
                                   query_first(parse_query(request.path), "notebook"))
        try:
            payload, status = await execute_app_action_payload(
                self._get_workspace_root(),
                slug,
                action,
                raw_params,
                http_timeout_s=http_timeout_s,
                max_collection_bytes=max_collection_bytes,
                notebook=notebook,
            )
        except Exception as e:
            self._log.warning("app action {}/{} failed: {}", slug, action, e)
            return respond({"ok": False, "error": "internal error"}, 500)
        return respond(payload, status)

    def _media_root(self, request: WsRequest, slug: str) -> Path | None:
        """La cartella delle foto di *slug* per questa richiesta.

        Un'app di quaderno le tiene nel quaderno: quello di ``?notebook=``, valido solo
        dove l'app è posata (``placed_notebook``). Senza, nessuna foto.
        """
        from jenny.apps.data_home import media_dir
        from jenny.apps.manifest import LoadedApp, load_app
        from jenny.webui.apps_api import placed_notebook

        workspace = self._get_workspace_root()
        folder = app_dir(workspace, slug)
        app = load_app(folder) if (folder / "app.json").is_file() else LoadedApp(slug, folder)
        notebook = placed_notebook(workspace, slug,
                                   query_first(parse_query(request.path), "notebook"))
        return media_dir(workspace, app, notebook)

    def _app_media(self, request: WsRequest, slug: str, name: str) -> Response:
        from jenny.apps.slip_view import MAX_MEDIA_BYTES, MEDIA_MIMES
        from jenny.security.workspace_policy import is_path_within

        mime = MEDIA_MIMES.get(Path(name).suffix.lower())
        if mime is None or _MEDIA_NAME_RE.match(name) is None:
            return http_error(400, "invalid media name")
        media = self._media_root(request, slug)
        if media is None:
            return http_error(404, "Not Found")
        candidate = media / name
        if candidate.is_symlink() or not is_path_within(candidate, media) or not candidate.is_file():
            return http_error(404, "Not Found")
        if candidate.stat().st_size > MAX_MEDIA_BYTES:
            return http_error(413, "image too large")
        try:
            body = candidate.read_bytes()
        except OSError:
            return http_error(500, "Internal Server Error")
        return http_response(
            body, status=200, content_type=mime,
            extra_headers=[("Cache-Control", "private, max-age=3600"),
                           ("X-Content-Type-Options", "nosniff")],
        )

    def _static(self, request: WsRequest, got: str) -> Response:
        parts = got[len("/apps/") :].split("/", 1)
        slug = unquote(parts[0])
        if not self._check_app_token(request, slug):
            return http_error(401, "Unauthorized")
        disabled = self._check_apps_enabled()
        if disabled is not None:
            return disabled

        rel = unquote(parts[1]) if len(parts) > 1 and parts[1] else "index.html"
        if not slug or APP_SLUG_RE.match(slug) is None:
            return http_error(400, "invalid app slug")
        if ".." in rel.split("/") or rel.startswith("/"):
            return http_error(403, "Forbidden")

        # Le foto dell'app: ``/apps/<slug>/_media/<nome>`` serve
        # ``data/media/<nome>``, la stessa cartella del blocco Foto della casa.
        # Da quando lo schermo parla solo col gateway (``app_sandbox_csp``) una
        # foto presa dal web non si mostra piu' per indirizzo: si salva qui
        # (``download_file`` con ``app``) e si legge da qui. Solo immagini,
        # solo file diretti, con lo stesso tetto della casa.
        if rel.startswith(f"{APP_MEDIA_PREFIX}/"):
            return self._app_media(request, slug, rel[len(APP_MEDIA_PREFIX) + 1:])

        # Only the app/ subfolder is web-reachable: manifest, AGENT.md and
        # data/ stay off the wire — data is only accessible through actions.
        # La radice ``app/`` **non** si risolve: se fosse un symlink verso fuori,
        # il confronto letterale lo rifiuta. ``RuntimeError`` e' un loop di
        # symlink su Python 3.11, che prima usciva come eccezione.
        try:
            apps_root = (self._get_workspace_root() / "apps").resolve()
            candidate = (apps_root / slug / "app" / rel).resolve()
            candidate.relative_to(apps_root / slug / "app")
        except (OSError, RuntimeError, ValueError):
            return http_error(403, "Forbidden")
        if not candidate.is_file():
            return http_error(404, "Not Found")
        try:
            body = candidate.read_bytes()
        except OSError as e:
            self._log.warning("app static: failed to read {}: {}", candidate, e)
            return http_error(500, "Internal Server Error")
        ctype, _ = mimetypes.guess_type(candidate.name)
        if ctype is None:
            ctype = "application/octet-stream"
        if ctype.startswith("text/") or ctype in {"application/javascript", "application/json"}:
            ctype = f"{ctype}; charset=utf-8"
        return http_response(
            body,
            status=200,
            content_type=ctype,
            extra_headers=[
                ("Cache-Control", "no-store"),
                app_sandbox_csp(request.headers.get("Host")),
            ],
        )

