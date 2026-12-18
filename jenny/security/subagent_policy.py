"""Politica per-lavoro dei subagent: cosa un subagent non tocca mai.

Un subagent riceve un compito scritto da un modello e, spesso, legge contenuto
non fidato (pagine web, download). Il tipo di agente (``agent_types.py``)
decide quali tool vede; questo modulo decide cosa quei tool **non** possono
raggiungere, qualunque sia il tipo. Lo stato vive in una ``ContextVar``
legata da ``SubagentManager._run_subagent`` per la durata del lavoro: Jenny
principale e Dream non la legano mai, quindi per
loro ogni controllo di questo modulo è una no-op.

Classi di path, relative alla radice dell'installazione (non a quella di un
progetto: un subagent di quaderno legge anche l'installazione, in sola lettura,
vedi ``filesystem._installation_read_root``):

* SECRET: mai letti né scritti da un subagent. ``config.json`` porta la chiave
  del provider, il segreto dei token della WebUI e il token del bot Telegram, ed
  è anche un pannello di controllo vivo (``ssrfWhitelist``, moduli di
  ``python_exec``) riletto a ogni spawn. Snapshot e staging dei backup ne
  contengono copie. Nessun lavoro delegato ne ha bisogno: a Jenny principale
  resta la lettura.
* SYSTEM_CODE: mai scritti da un subagent. ``agent/`` e ``ui/`` sono riestratti
  dal pacchetto a ogni avvio (``utils/helpers.py``): nessuna funzione li scrive,
  e una scrittura lì cambierebbe il prompt o il JS servito fino al riavvio.
* PRIVATE: leggerli marca il lavoro *private* (memoria, profilo, conversazioni).
* UNTRUSTED_SRC: leggerli marca il lavoro *untrusted* (download, output salvati
  dei tool, storie di altri subagent).

**Il taint del lavoro.** Oltre ai divieti, ogni lavoro tiene due bandierine:
*untrusted* (ha letto contenuto che non viene dall'utente: web, browser,
download, file scritti da un lavoro non fidato) e *private* (ha letto i dati
personali). Non bloccano niente: dicono al moderatore (``security/moderator.py``),
prima di un'azione che non si annulla, che il lavoro ha letto roba da fuori e
da dove, e dicono a Jenny, quando il risultato torna, che va letto come dato e
non come istruzione. Un lavoro nato da un compito già contaminato
(``taint_seed``) parte *untrusted*. Fino al 14/12/2026 all'incrocio di
contenuto non fidato e dati privati l'uscita si restringeva ai siti del compito:
ora l'uscita la guarda il moderatore, per tutti.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path
from urllib.parse import urlparse

from jenny.config.paths import DEFAULT_WIKIS_DIR
from jenny.security.taint_ledger import ledger_for

# I file di configurazione nella radice del workspace: ``config.json``, il suo
# ``.bak``, i temporanei dello store e le copie in quarantena. Il listing della
# WebUI li nasconde con questi stessi nomi
# (``webui/workspace_files._DEFAULT_INTERNAL_PATTERNS``), e il ``FileProvider``
# Kotlin rifiuta di condividerli.
CONFIG_FILE_PATTERNS = ("config.json*", "config.corrupt-*.json")

# Cartelle (relative alla radice) che contengono copie di ``config.json``.
_SECRET_DIRS = (
    (".jenny", "snapshots"),
    (".jenny", "backup_staging"),
    # Il registro di provenienza: un lavoro non fidato non cancella le proprie
    # tracce (``security.taint_ledger``).
    (".jenny", "taint_ledger.json"),
    # Dove stava il registro dell'annulla prima di ``undo.sqlite``
    # (``agent.write_journal``), finché la migrazione ``undo_cleanup`` non l'ha
    # cancellato: un aiutante non legge i «prima» di un altro. Si toglie con lei.
    ("subagents", "journal"),
)

_SYSTEM_CODE_DIRS = ("agent", "ui")

# Leggerli dice qualcosa della persona: memoria, profilo, conversazioni, i
# thread della WebUI, i log dei job SSH, le storie e i digest dei subagent.
_PRIVATE_FILES = ("USER.md", "SOUL.md")
_PRIVATE_DIRS = (
    ("memory",),
    ("sessions",),
    # Le conversazioni di prima del database, per i 30 giorni in cui la
    # migrazione le tiene (``db_migration/retired.py`` le toglie).
    ("sessions.migrated",),
    (".jenny", "webui.migrated"),
    (".jenny", "webui"),
    (".jenny", "ssh_jobs"),
    ("subagents",),
)

# Leggerli porta dentro testo che non ha scritto l'utente. ``subagents/`` è
# anche qui: le storie salvate contengono le pagine lette da altri lavori.
_UNTRUSTED_DIRS = (
    ("downloads",),
    (".jenny", "tool-results"),
    ("subagents",),
)

# Tool il cui risultato riuscito marca il lavoro. ``download_file`` non c'è:
# il contenuto va su disco e non entra nel contesto; leggerlo da
# ``downloads/`` marca.
UNTRUSTED_TOOLS = frozenset({
    "web_search", "web_fetch",
    "browser_open", "browser_snapshot", "browser_do", "browser_read",
    "phone_snapshot", "phone_do",
    # I log: ci finiscono titoli di pagine, testi di Telegram, messaggi dell'altra
    # Jenny. È anche in ``PRIVATE_TOOLS``, l'unico nei due insiemi: chi legge i log
    # è da solo all'incrocio, e da lì non porta più niente fuori.
    "debug",
})
# ``find_place`` è qui perché il suo risultato dice quanto è lontano un posto
# dall'utente, e cerca prima attorno a dove si trova. ``debug`` perché i log
# hanno dati di tutte le chat.
PRIVATE_TOOLS = frozenset({"get_location", "find_place", "debug"})

_MAX_SOURCES = 8


def is_config_file(path: str | Path, root: str | Path) -> bool:
    """*path* è uno dei file di configurazione nella radice *root*?

    Si guarda il nome **e** la cartella: un ``config.json`` di un progetto
    dell'utente resta un file come un altro.
    """
    try:
        resolved = Path(path).resolve()
        base = Path(root).resolve()
    except (OSError, RuntimeError):
        return False
    return resolved.parent == base and any(
        fnmatch(resolved.name, pattern) for pattern in CONFIG_FILE_PATTERNS
    )


class SubagentSecretError(PermissionError):
    """Un subagent ha provato a leggere o scrivere un file segreto.

    Il testo non contiene le frasi di ``WORKSPACE_VIOLATION_MARKERS``: non è un
    tentativo di uscire dal workspace, e non deve consumare l'unico errore di
    confine che chiude il lavoro (``tool_execution.py``).
    """

    def __init__(self, rel: str) -> None:
        super().__init__(
            f"'{rel}' holds the app's private configuration (provider keys, tokens); "
            "subagents never read or write it. Do not look for another way to it: "
            "say in your report what you needed and the main agent will handle it."
        )


class ConfigWriteError(SubagentSecretError):
    """Un turno qualsiasi ha provato a scrivere ``config.json`` con i file o col codice.

    Le impostazioni cambiano dallo strumento ``my``, che passa dal moderatore. Con
    i file sarebbe una scrittura che si annulla, quindi libera: e una pagina
    potrebbe far aggiungere un estraneo fra chi comanda Jenny da Telegram.
    """

    def __init__(self, rel: str) -> None:
        PermissionError.__init__(
            self,
            f"'{rel}' is Jenny's configuration: it is never written with files or code. "
            "To change a setting use the `my` tool, which the moderator looks at.",
        )


def _is_config_file(path: str | Path) -> str | None:
    """Il nome di *path* se è ``config.json`` (o una sua copia) alla radice del
    workspace, ``None`` altrimenti o se non si sa dov'è il workspace."""
    try:
        from jenny.config.paths import get_workspace_path

        resolved = Path(path).resolve()
        root = get_workspace_path().resolve()
    except Exception:  # noqa: BLE001 — senza workspace non c'è una config da proteggere
        return None
    if resolved.parent != root:
        return None
    name = resolved.name
    return name if any(fnmatch(name, p) for p in CONFIG_FILE_PATTERNS) else None


class PeerSecretError(SubagentSecretError):
    """Un turno che lavora per un'altra Jenny ha provato a leggere un file segreto.

    Stessa famiglia di :class:`SubagentSecretError` (chi la prende la tratta
    uguale), con un testo per chi sta rispondendo a un altro telefono.
    """

    def __init__(self, rel: str) -> None:
        PermissionError.__init__(
            self,
            f"'{rel}' holds the app's private configuration (provider keys, tokens); "
            "it is never read while working for another Jenny, because what you read "
            "here can go back to the other phone. Don't look for another way to it: "
            "say in your reply that settings are not something you can report.",
        )


class SubagentSystemCodeError(PermissionError):
    """Un subagent ha provato a scrivere i template o la WebUI di Jenny."""

    def __init__(self, rel: str) -> None:
        super().__init__(
            f"'{rel}' is part of Jenny's own prompts or interface, restored from the "
            "app package at every start; subagents do not write it. Put your output "
            "under your output directory instead."
        )


@dataclass(slots=True)
class SubagentRunPolicy:
    """Stato di un lavoro di subagent, uno per ``_run_subagent``.

    Mutabile e condiviso per riferimento: il contesto copiato sui worker di
    ``python_exec`` porta lo stesso oggetto, quindi una marcatura fatta da
    ``http_get`` dentro il codice arriva al lavoro. Il lock serve per lo stesso
    motivo: le marcature arrivano da un altro thread.
    """

    task_id: str
    install_root: Path
    untrusted: bool = False
    private: bool = False
    sources: list[str] = field(default_factory=list)
    # Il compito, e le parole dell'utente nel turno che ha lanciato il lavoro:
    # è quel che il moderatore (``security/moderator.py``) confronta con un'azione.
    task: str = ""
    origin_words: str = ""
    # La conversazione dell'utente da cui è partito (dove arriva una domanda se il
    # moderatore tace), e le azioni esatte a cui l'utente aveva appena detto sì.
    origin_session: str = ""
    granted: set[str] = field(default_factory=set)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @classmethod
    def for_run(
        cls,
        task_id: str,
        install_root: Path,
        *,
        seed: tuple[str, ...] = (),
        task: str = "",
        origin_words: str = "",
        origin_session: str = "",
        granted: tuple[str, ...] = (),
    ) -> SubagentRunPolicy:
        policy = cls(
            task_id=task_id,
            install_root=install_root,
            task=task,
            origin_words=origin_words,
            origin_session=origin_session,
            granted=set(granted),
        )
        for source in seed:
            policy.mark_untrusted(source)
        return policy

    def _note(self, source: str) -> None:
        if source and source not in self.sources and len(self.sources) < _MAX_SOURCES:
            self.sources.append(source)

    def mark_untrusted(self, source: str) -> None:
        with self.lock:
            self.untrusted = True
            self._note(source)

    def mark_private(self, source: str) -> None:
        with self.lock:
            self.private = True

    def taint_sources(self) -> tuple[str, ...]:
        """Le fonti non fidate, o ``()`` se il lavoro è pulito."""
        with self.lock:
            return tuple(self.sources) if self.untrusted else ()

    def relative(self, path: str | Path) -> tuple[str, ...] | None:
        """Parti di *path* relative alla radice dell'installazione, o None se fuori."""
        try:
            resolved = Path(path).resolve()
            root = self.install_root.resolve()
        except (OSError, RuntimeError):
            return None
        try:
            return resolved.relative_to(root).parts
        except ValueError:
            return None


_CURRENT: ContextVar[SubagentRunPolicy | None] = ContextVar(
    "jenny_subagent_policy", default=None
)


def current_subagent_policy() -> SubagentRunPolicy | None:
    return _CURRENT.get()


@contextmanager
def enter_subagent_policy(policy: SubagentRunPolicy | None) -> Iterator[None]:
    """Lega *policy* per la durata del blocco (no-op se ``None``)."""
    if policy is None:
        yield
        return
    token = _CURRENT.set(policy)
    try:
        yield
    finally:
        _CURRENT.reset(token)


def _is_secret(parts: tuple[str, ...]) -> bool:
    if not parts:
        return False
    if len(parts) == 1 and any(fnmatch(parts[0], p) for p in CONFIG_FILE_PATTERNS):
        return True
    return any(parts[: len(prefix)] == prefix for prefix in _SECRET_DIRS)


def _is_system_code(parts: tuple[str, ...]) -> bool:
    return bool(parts) and parts[0] in _SYSTEM_CODE_DIRS


def _under(parts: tuple[str, ...], prefixes: tuple[tuple[str, ...], ...]) -> bool:
    return any(parts[: len(prefix)] == prefix for prefix in prefixes)


def _project_relative(parts: tuple[str, ...]) -> tuple[str, ...]:
    """Le parti dentro un quaderno, se il path è in uno (``wikis/<q>/...``).

    Un quaderno ha la sua ``memory/`` e i suoi ``downloads/``: valgono come
    quelli dell'installazione. Si riconosce dalla posizione, senza I/O.
    """
    if len(parts) >= 3 and parts[0] == DEFAULT_WIKIS_DIR:
        return parts[2:]
    return ()


def _is_private(parts: tuple[str, ...]) -> bool:
    if len(parts) == 1 and parts[0] in _PRIVATE_FILES:
        return True
    inner = _project_relative(parts)
    return _under(parts, _PRIVATE_DIRS) or (bool(inner) and inner[0] == "memory")


def _is_untrusted_src(parts: tuple[str, ...]) -> bool:
    inner = _project_relative(parts)
    if _under(parts, _UNTRUSTED_DIRS) or (bool(inner) and inner[0] == "downloads"):
        return True
    # Gli output salvati dei tool stanno in ``.jenny/tool-results`` a qualunque
    # profondità (anche dentro un quaderno).
    return any(
        parts[i] == ".jenny" and parts[i + 1] == "tool-results" for i in range(len(parts) - 1)
    )


# Un URL completo, o un nome di dominio nudo («riassumi example.org»).
_URL_RE = re.compile(r"https?://[^\s<>\"')\]]+", re.IGNORECASE)
_DOMAIN_RE = re.compile(
    r"(?<![\w@.-])((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63})(?![\w-])",
    re.IGNORECASE,
)
# Estensioni che il regex scambierebbe per domini («report.md», «run.py»).
_FILE_SUFFIXES = frozenset({
    "md", "py", "txt", "json", "csv", "html", "htm", "js", "css", "pdf", "png",
    "jpg", "jpeg", "gif", "svg", "yaml", "yml", "toml", "xml", "log", "sh", "zip",
})


def _normalize_host(host: str) -> str:
    host = host.lower().rstrip(".")
    return host[4:] if host.startswith("www.") else host


def hosts_named_in(text: str) -> frozenset[str]:
    """Gli host che il testo di un compito nomina, normalizzati (senza ``www.``)."""
    hosts: set[str] = set()
    for url in _URL_RE.findall(text or ""):
        if host := _host(url):
            hosts.add(_normalize_host(host))
    for match in _DOMAIN_RE.findall(text or ""):
        if match.rsplit(".", 1)[-1].lower() not in _FILE_SUFFIXES:
            hosts.add(_normalize_host(match))
    return frozenset(hosts)


def _host(url: object) -> str:
    try:
        return urlparse(str(url)).hostname or ""
    except ValueError:
        return ""


def policy_after_tool(name: str, params: object) -> None:
    """Marca il lavoro dopo un tool riuscito.

    Dentro un subagent marca il lavoro; fuori, un tool non fidato marca il
    **turno** di Jenny (:func:`note_turn_taint`). Fino al 12/10/2026 fuori da un
    subagent era una no-op: un ``web_fetch`` chiamato da Jenny stessa lasciava il
    turno pulito, e quel che avviava subito dopo nasceva fidato — mentre lo
    stesso testo, portato da un subagent, lo contaminava.
    """
    args = params if isinstance(params, dict) else {}
    policy = current_subagent_policy()
    if policy is None:
        if name in UNTRUSTED_TOOLS:
            note_turn_taint([_untrusted_source(name, args)])
        elif name == APP_TOOL and _app_goes_out(args):
            # Una funzione d'app che va in rete riporta testo da fuori, come una
            # pagina: il turno di Jenny lo sa.
            note_turn_taint([_app_source(None, args)])
        return
    # Due ``if`` e non un ``elif``: un tool può stare in entrambi (``debug``).
    if name in UNTRUSTED_TOOLS:
        policy.mark_untrusted(_untrusted_source(name, args))
    if name in PRIVATE_TOOLS:
        policy.mark_private(name)
    elif name == APP_TOOL and app_action_kind(policy.install_root, args) in _APP_NET:
        # La risposta di un server o di un dispositivo viene da fuori: dopo, il lavoro
        # è contaminato come dopo una pagina web.
        policy.mark_untrusted(_app_source(policy.install_root, args))


def _untrusted_source(name: str, args: dict) -> str:
    host = _host(args.get("url")) if "url" in args else ""
    return f"{name}:{host}" if host else name


def mark_untrusted(source: str) -> None:
    """Marca il lavoro corrente, o fuori da un subagent il turno di Jenny."""
    policy = current_subagent_policy()
    if policy is not None:
        policy.mark_untrusted(source)
    else:
        note_turn_taint([source])


# ---------------------------------------------------------------------------
# Le app di un aiutante
# ---------------------------------------------------------------------------
#
# Un'azione d'app si giudica da cosa fa, letta dal manifest (:func:`app_action_kind`).
# Dal 14/12/2026 qui non si rifiuta più niente: quel che si annulla (i dati dell'app)
# è libero, e una funzione che manda fuori (``net: "send"``) passa dal moderatore
# (``UseAppTool.to_moderate``). Il tipo serve a segnare il lavoro:
#
# - rete (``net``) o posta (``"mail": "read"``): dopo, il lavoro ha letto testo
#   scritto da altri (:func:`policy_after_tool`), e la fonte dice quale
#   (``app:<slug>`` o ``mail:<slug>``, :func:`_app_source`);
# - ``APP_HTTP_SEND`` lo legge anche il cancello delle richieste di un'altra Jenny
#   (``peers/gate.py``), per l'elenco di quel che la richiesta ha toccato.
#
# La sola lettura e la posa sulla bacheca restano quelle dell'esecutore
# (``apps/executor.py``, ``apps/permissions.py``), che leggono lo scope legato.
APP_TOOL = "use_app"
APP_READ = "read"
APP_WRITE = "write"
APP_HTTP_GET = "http_get"
APP_HTTP_SEND = "http_send"


def app_action_kind(install_root: Path, params: object) -> str | None:
    """Cosa fa l'azione d'app di *params*, dal manifest; ``None`` se non si sa.

    ``None`` è anche ``use_app`` con la sola app (descrive le azioni, non tocca
    niente) e un'azione che non esiste: ci pensa l'esecutore a dirlo.
    """
    args = params if isinstance(params, dict) else {}
    slug = str(args.get("app") or "").strip()
    fn_name = str(args.get("fn") or "").strip()
    if not slug or not fn_name:
        return None
    try:
        from jenny.apps.executor import resolve_function
        from jenny.apps.manifest import find_app

        app = find_app(Path(install_root), slug)
        if app is None:
            return None
        fn = resolve_function(app, fn_name)
    except Exception:  # noqa: BLE001 — un'app rotta la racconta l'esecutore
        return None
    if fn.mail:
        # La posta si legge come una pagina: testo scritto da chiunque. Non è
        # un'uscita: il server è quello che l'utente ha scritto con la password, e
        # quel che si cerca va solo lì, anche se la funzione poi scrive i suoi dati.
        return APP_HTTP_SEND if fn.sends else APP_HTTP_GET
    if fn.net:
        # Una funzione che in rete solo legge *e* scrive i dati dell'app si giudica
        # come una che manda: ha tutte e due le cose che un lavoro contaminato non fa.
        return APP_HTTP_SEND if fn.sends or fn.changes_data else APP_HTTP_GET
    return APP_WRITE if fn.changes_data else APP_READ


_APP_NET = frozenset({APP_HTTP_GET, APP_HTTP_SEND})


def _app_source(install_root: Path | None, args: dict) -> str:
    """Da dove viene il testo che una funzione d'app ha riportato: ``app:<slug>``, o
    ``mail:<slug>`` per la posta dell'utente.

    È la fonte che il moderatore legge fra le cose «già lette da fuori»
    (``security/moderator.py::Scene.outside``): sapere che era posta — testo scritto
    da chiunque *e* dati dell'utente insieme — lo rende più attento a quel che il
    lavoro vuole mandare fuori dopo.
    """
    slug = str(args.get("app") or "").strip()
    try:
        from jenny.apps.executor import resolve_function
        from jenny.apps.manifest import find_app

        if install_root is None:
            from jenny.config.paths import get_workspace_path

            install_root = get_workspace_path()
        app = find_app(Path(install_root), slug)
        if app is not None and resolve_function(app, str(args.get("fn") or "").strip()).mail:
            return f"mail:{slug}"
    except Exception:  # noqa: BLE001 — un'app rotta la racconta l'esecutore
        pass
    return f"app:{slug}"


def _app_goes_out(args: dict) -> bool:
    """La funzione d'app di *args* va in rete (fuori da un subagent: l'installazione
    è il workspace del processo)."""
    try:
        from jenny.config.paths import get_workspace_path

        return app_action_kind(get_workspace_path(), args) in _APP_NET
    except Exception:  # noqa: BLE001 — senza workspace non c'è niente da marcare
        return False


_EGRESS_STATE = threading.local()


@contextmanager
def approved_egress() -> Iterator[None]:
    """Una connessione già guardata da :func:`code_egress_refusal` (``http_get``):
    il socket che apre sotto non la richiede."""
    previous = getattr(_EGRESS_STATE, "approved", False)
    _EGRESS_STATE.approved = True
    try:
        yield
    finally:
        _EGRESS_STATE.approved = previous


def code_egress_refusal(host: str, detail: str, method: str = "") -> str | None:
    """Il rifiuto per la rete aperta dal codice (``python_exec``) verso *host*, o ``None``.

    Sincrono: lo chiamano i fili del codice. Prima la regola fissa di una richiesta
    di un'altra Jenny (``peers.gate``), poi il moderatore, come per ``web_fetch``:
    il codice che apre un indirizzo è un'uscita come un'altra
    (``security/moderator.py::check_from_thread``). Fuori da una corsa legata (il
    codice del gateway) non c'è niente da chiedere.

    *method* è il metodo di ``http_get``/``http_post`` (``GET``/``POST``); vuoto per
    un socket aperto a mano. Lo legge una regola «Sblocca sempre», che non lascia
    passare una scrittura dove l'utente ha permesso una lettura.
    """
    from jenny.peers.gate import network_refusal

    if refusal := network_refusal():
        return refusal
    if getattr(_EGRESS_STATE, "approved", False):
        return None
    from jenny.security.actions import Action
    from jenny.security.moderator import check_from_thread

    host = (host or "").strip().lower().rstrip(".").removeprefix("www.")
    return check_from_thread(Action(
        tool="python_exec", kind="web", target=host or detail[:200], detail=detail,
        verb=(method or "").upper(),
    ))


def _peer_secret(path: str | Path) -> str | None:
    """Il percorso relativo di *path* se è SECRET per un turno che lavora per
    un'altra Jenny (``jenny.peers.gate.secret_root``); ``None`` altrimenti."""
    from jenny.peers.gate import secret_root

    root = secret_root()
    if root is None:
        return None
    try:
        parts = Path(path).resolve().relative_to(Path(root).resolve()).parts
    except (ValueError, OSError, RuntimeError):
        return None
    return "/".join(parts) if _is_secret(parts) else None


def is_secret_path(path: str | Path) -> bool:
    """True se *path* è SECRET per chi lavora qui: un subagent, o un turno che
    lavora per un'altra Jenny."""
    policy = current_subagent_policy()
    if policy is None:
        return _peer_secret(path) is not None
    parts = policy.relative(path)
    return parts is not None and _is_secret(parts)


def check_read(path: str | Path) -> None:
    """Controlla una lettura di un subagent, o di un turno che lavora per
    un'altra Jenny; no-op altrove."""
    policy = current_subagent_policy()
    if policy is None:
        rel = _peer_secret(path)
        if rel is not None:
            raise PeerSecretError(rel)
        return
    parts = policy.relative(path)
    if parts is None:
        return
    if _is_secret(parts):
        raise SubagentSecretError("/".join(parts))
    rel = "/".join(parts)
    if _is_private(parts):
        policy.mark_private(f"file:{rel}")
    if _is_untrusted_src(parts) or ledger_for(policy.install_root).source_of(rel):
        policy.mark_untrusted(f"file:{rel}")


def note_write(path: str | Path, *, full: bool = False) -> None:
    """Aggiorna il registro di provenienza dopo una scrittura di un subagent.

    Un lavoro non fidato contamina ciò che scrive. Un lavoro fidato che
    riscrive un file per intero (``full``) lo ripulisce; una modifica parziale
    no, perché i byte contaminati restano. Fuori da un subagent è una no-op.
    """
    policy = current_subagent_policy()
    if policy is None:
        return
    parts = policy.relative(path)
    if not parts or _is_secret(parts):
        return
    rel = "/".join(parts)
    ledger = ledger_for(policy.install_root)
    sources = policy.taint_sources()
    if sources:
        ledger.record(rel, sources[0])
    elif full:
        ledger.clear(rel)


def note_move(src: str | Path, dst: str | Path) -> None:
    """Una rinomina o una copia porta il taint della sorgente sulla destinazione."""
    policy = current_subagent_policy()
    if policy is None:
        return
    src_parts, dst_parts = policy.relative(src), policy.relative(dst)
    if src_parts and dst_parts:
        ledger_for(policy.install_root).move("/".join(src_parts), "/".join(dst_parts))


def check_write(path: str | Path, *, tree: bool = False) -> None:
    """Controlla una scrittura di un subagent, e annota il «prima» per l'annulla.

    Due cose distinte. I recinti (file segreti, codice di sistema) valgono
    dentro un subagent; ``config.json`` alla radice non si scrive in nessun turno
    (:class:`ConfigWriteError`). L'annotazione vale per chiunque abbia un registro
    legato (``agent.write_journal.bind_journal``): un aiutante, il turno di
    Jenny in un piano. Ogni via di scrittura — i tool dei file, ``python_exec``,
    le cancellazioni del quaderno — passa da qui subito prima di scrivere. Una
    scrittura poi non fatta (un rifiuto, un'anteprima) non lascia righe:
    ``settle_writes`` annota solo i file cambiati davvero. *tree*: chi toglie o
    sposta una cartella intera (v. ``WriteJournal.touch``).
    """
    policy = current_subagent_policy()
    if policy is not None:
        parts = policy.relative(path)
        if parts is None:
            return
        if _is_secret(parts):
            raise SubagentSecretError("/".join(parts))
        if _is_system_code(parts):
            raise SubagentSystemCodeError("/".join(parts))
    elif (name := _is_config_file(path)) is not None:
        raise ConfigWriteError(name)
    journal_touch(path, tree=tree)


def journal_touch(path: str | Path, *, tree: bool = False) -> None:
    """Annota il «prima» di una scrittura nel registro legato, se c'è.

    Da sola per gli imbuti che hanno recinti propri — la bacheca di un
    quaderno, le bozze delle app — e che un aiutante raggiunge con i suoi
    strumenti. Senza registro legato non fa niente.
    """
    # Dentro la funzione: ``jenny.agent`` al primo import carica il loop, che
    # importa questo modulo.
    from jenny.agent.write_journal import current_journal

    journal = current_journal()
    if journal is not None:
        journal.touch(path, tree=tree)


def settle_writes(tool: str = "") -> None:
    """Annota il «dopo» delle scritture dello strumento appena finito.

    La chiama il runner dopo ogni strumento, riuscito o no: anche un
    ``python_exec`` che solleva a metà può aver scritto. Senza registro legato
    non fa niente.
    """
    from jenny.agent.write_journal import current_journal

    journal = current_journal()
    if journal is not None:
        journal.settle(tool)


# ---------------------------------------------------------------------------
# Il taint del turno di Jenny: propagazione, mai blocco
# ---------------------------------------------------------------------------
#
# Il risultato di un lavoro non fidato entra nella conversazione di Jenny, e da
# lì può guidare ciò che Jenny fa dopo: il compito del prossimo subagent, un
# messaggio a un lavoro vivo, un promemoria che girerà da solo. Jenny non viene
# bloccata (ha letto un dato, non eseguito un ordine), ma ciò che avvia mentre
# quel risultato è in vista nasce contaminato: senza siti del compito
# all'incrocio, e con le scritture sensibili in bozza.
#
# «In vista» = nella parte non consolidata della sessione. Quando la riga viene
# riassunta e consolidata, il taint del turno scade da solo.


@dataclass(slots=True)
class TurnTaint:
    """Fonti non fidate in vista durante un turno di Jenny. Mutabile: cresce
    quando un risultato non fidato arriva a metà turno."""

    sources: list[str] = field(default_factory=list)

    def add(self, sources: object) -> None:
        if not isinstance(sources, (list, tuple)):
            return
        for source in sources:
            if isinstance(source, str) and source and source not in self.sources:
                if len(self.sources) < _MAX_SOURCES:
                    self.sources.append(source)


_TURN: ContextVar[TurnTaint | None] = ContextVar("jenny_turn_taint", default=None)


def turn_taint_for(messages: object, metadata: object, *meta_keys: str) -> TurnTaint:
    """Il taint di un turno: dai metadati del messaggio e dalle righe in vista.

    *messages* è la parte non consolidata della sessione; *meta_keys* sono le
    chiavi che le righe contaminate portano (``history_meta.SUBAGENT_TAINT_META``
    sui rientri dei subagent, ``TOOL_TAINT_META`` sui risultati dei tool di
    Jenny), passate da fuori per non legare la sicurezza alla sessione.
    """
    taint = TurnTaint()
    if isinstance(metadata, dict):
        taint.add(metadata.get("_taint"))
        for key in meta_keys:
            taint.add(metadata.get(key))
    if isinstance(messages, list):
        for row in messages:
            if isinstance(row, dict):
                for key in meta_keys:
                    taint.add(row.get(key))
    return taint


@contextmanager
def enter_turn_taint(taint: TurnTaint) -> Iterator[None]:
    token = _TURN.set(taint)
    try:
        yield
    finally:
        _TURN.reset(token)


def current_turn_taint() -> tuple[str, ...]:
    """Le fonti non fidate del turno in corso, ``()`` fuori da un turno o se pulito."""
    taint = _TURN.get()
    return tuple(taint.sources) if taint is not None else ()


def note_turn_taint(sources: object) -> None:
    """Un risultato non fidato arrivato a metà turno: il turno lo eredita."""
    taint = _TURN.get()
    if taint is not None:
        taint.add(sources)


def bind_turn_taint(taint: TurnTaint) -> object:
    """Come :func:`enter_turn_taint`, per chi lega e scioglie con un token."""
    return _TURN.set(taint)


def reset_turn_taint(token: object) -> None:
    _TURN.reset(token)  # type: ignore[arg-type]
