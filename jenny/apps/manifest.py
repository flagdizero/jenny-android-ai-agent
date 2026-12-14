"""Jenny App manifest loading and validation (format 3).

An app is a folder in ``<workspace>/apps/<slug>/`` with an ``app.json``: **data**
(JSONL collections), **functions** (what Jenny, a button of the screen, the clock,
or an event can call), a **screen** (``app/index.html``) and, when a function
is Python, ``run.py`` with its own ``lib/``. See ``docs/contribute/write-a-mini-app.md``
and the ``app-creator`` skill. Loading never raises: a malformed app comes back as
``LoadedApp(broken=True, error=...)`` so the grid can show it as broken without ever
crashing the gateway.

Fino alla 2.1 il manifest aveva ``actions`` (storage o http dichiarato) e un
``reader`` (l'unico Python, girato dall'orologio). Dal formato 3 c'è una cosa
sola, la **funzione**: quelle sui dati si generano da ``data.<collezione>.ops``,
le altre sono ``def nome(ctx, **params)`` in ``run.py``. Un manifest senza
``"format": 3`` è un'app rotta con un errore che dice di riscriverla: non c'è
traduzione dal formato di prima (i file dei dati non cambiano, quindi
riscrivere ``app.json``/``run.py`` li ritrova).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jenny.board.model import CONDITION_OPS

FORMAT = 3
OLD_FORMAT_ERROR = (
    'app.json: old format — rewrite it with the app tool as "format": 3 '
    "(data + functions; the data files stay as they are)"
)

# I nomi validi di app, funzioni e collezioni: una sola copia, qui.
SLUG_RE = re.compile(r"\A[a-z0-9]+(-[a-z0-9]+)*\Z")
FUNCTION_NAME_RE = re.compile(r"\A[a-z][a-z0-9_]*\Z")
COLLECTION_RE = re.compile(r"\A[a-z0-9]+(-[a-z0-9]+)*\Z")
# Il nome con cui si chiama una funzione: ``cerca_voli``, o ``voli.add`` per una sui dati.
FUNCTION_REF_RE = re.compile(r"\A[a-z0-9][a-z0-9_-]*(\.[a-z]+)?\Z")
SECRET_NAME_RE = re.compile(r"\A[A-Z][A-Z0-9_]{0,39}\Z")
_HEADER_RE = re.compile(r"\A[A-Za-z][A-Za-z0-9-]{0,63}\Z")
_QUERY_PARAM_RE = re.compile(r"\A[A-Za-z_][A-Za-z0-9_.-]{0,63}\Z")
_HOST_RE = re.compile(r"\A[a-z0-9.-]{1,253}\Z")
# Quel che ``data.<collezione>.ops`` può generare: una funzione pronta per voce,
# chiamata ``<collezione>.<op>``.
DATA_OPS = ("add", "set", "update", "delete", "query")
WRITE_OPS = frozenset({"add", "set", "update", "delete"})
# Le letture dello stato (``state``) stanno in una collezione riservata.
STATE_COLLECTION = "readings"
MAX_SLUG_LEN = 32
MAX_NET_HOSTS = 4
MAX_SECRETS = 4
# Quante caselle può tenere il segreto ``mail`` di un'app: le aggiunge l'utente
# dalla schermata dell'app, non il manifest (``jenny/apps/keyring.py``).
MAX_MAILBOXES = 8
# Quanto può durare una funzione: il default è quello di un giro dell'orologio,
# il tetto quello di ``python_exec``. Una funzione che l'orologio o un evento
# fanno girare da soli resta corta: gira in un gruppo di due thread, per tutte.
DEFAULT_TIMEOUT_S = 20.0
MAX_TIMEOUT_S = 600.0
MAX_UNATTENDED_TIMEOUT_S = 60.0
MIN_EVERY_MINUTES = 15
MAX_EVERY_MINUTES = 24 * 60
# Su cosa una funzione può girare da sola oltre che all'ora: ``write`` (i dati
# dell'app sono cambiati) più gli eventi del quaderno (``jenny/apps/events.py``).
ON_WRITE = "write"
# Le chiamate del nocciolo a un'app (``jenny/apps/wants.py``, ``functions.started``):
# ``wake`` (il momento che aspettava è arrivato), ``arrive`` (l'utente è nel posto che
# aspettava), ``update`` (è arrivata una versione nuova dell'app: i dati vecchi sono
# ancora lì). Non stanno nel registro degli eventi del quaderno: sono chiamate, non fatti
# da contare.
ON_WAKE = "wake"
ON_ARRIVE = "arrive"
ON_UPDATE = "update"
# ``start``: l'app è appena stata posata sulla bacheca di un quaderno. È da lì che
# un'app che conduce apre la conversazione (``say``) e dice cosa fare per primo.
ON_START = "start"
CALL_EVENTS = (ON_WAKE, ON_ARRIVE, ON_UPDATE, ON_START)
# La funzione che il nocciolo aggiunge a un'app che ascolta ``arrive``: «sono qui».
HERE_FN = "arrived"
KIND_HERE = "here"
# Le frasi per Jenny (``says``): quante, e quanto lunghe. Sono testo del pezzo, in
# inglese; il codice sceglie quale e ci mette i valori (``jenny/apps/says.py``).
SAY_ID_RE = re.compile(r"\A[a-z][a-z0-9_]{0,47}\Z")
MAX_SAYS = 300
MAX_SAY_CHARS = 3000
# Kind ammessi per il blocco ``view``. "external" vuol dire: lo schermo dell'app
# e' la UI del suo ``server.baseUrl``, servita attraverso il proxy su loopback
# (``apps/proxy.py``) invece di ``app/index.html``. Esiste perche' la policy
# cleartext dell'APK rifiuta un iframe verso un ``http://`` non-loopback.
VIEW_KINDS = {"external"}
# Gli operatori di un allarme del riassunto: quelli delle attese a condizione
# della bacheca, la stessa tupla.
SECTION_OPS = CONDITION_OPS
SECTION_PARAM_RE = re.compile(r"\A[a-z][a-zA-Z0-9_]*\Z")
MAX_SECTION_TREND_DAYS = 31
# Il parametro che la piattaforma mette fra quelli di una posa: il quaderno
# della bacheca (``$notebook`` nei filtri di un riassunto).
NOTEBOOK_PARAM = "notebook"
# Dove vive un'app (la chiave ``lives`` del manifest).
LIVES = ("general", "notebook")
# I componenti: le pagine dell'app che la bacheca mostra da leggere, legate all'icona.
COMPONENT_ID_RE = re.compile(r"\A[a-z][a-z0-9_]{0,31}\Z")
# Una pagina dell'app: la casa la apre con ``?page=<nome>#<nome>`` (``jenny.page``).
PAGE_RE = re.compile(r"\A[a-z0-9][a-z0-9_-]{0,31}\Z")
MAX_COMPONENTS = 8
# La funzione con cui il quaderno chiede a un'app che conduce di passare a una tappa.
GO_TO_FN = "go_to"


@dataclass
class AppFunction:
    """Una funzione dell'app: quel che si può chiamare.

    ``kind`` è ``data`` (generata da ``data.<collezione>.ops``: ``op`` e
    ``collection``), ``py`` (``def name(ctx, **params)`` in ``run.py``) o ``here`` (la
    porta «sono qui» che il nocciolo dà a chi ascolta ``arrive``: :data:`HERE_FN`).
    """

    name: str
    description: str
    kind: str  # "data" | "py" | "here"
    params: dict = field(default_factory=dict)
    required: list = field(default_factory=list)
    # data
    op: str | None = None
    collection: str | None = None
    # py: le collezioni che può scrivere, se va in rete, quanto può durare
    writes: tuple[str, ...] = ()
    net: bool = False
    # py: in rete può anche cambiare qualcosa (un dispositivo, un server), non solo leggere
    sends: bool = False
    # py: legge la posta delle caselle del segreto ``mail`` (``ctx.mail``,
    # ``jenny/apps/mail.py``). Per ora solo in lettura.
    mail: bool = False
    timeout_s: float = DEFAULT_TIMEOUT_S
    # py: torna subito e finisce da sola; alla fine può svegliare Jenny
    background: bool = False
    wake: bool = False
    # py: gira da sola ogni ``every`` minuti e/o quando succede ``on``
    every: int | None = None
    on: tuple[str, ...] = ()

    @property
    def changes_data(self) -> bool:
        if self.kind == KIND_HERE:
            return True  # un posto risulta visto, e la zona se ne va
        return self.op in WRITE_OPS if self.kind == "data" else bool(self.writes)

    @property
    def acts(self) -> bool:
        """Cambia qualcosa: i dati dell'app, o qualcosa là fuori."""
        return self.changes_data or self.sends

    @property
    def goes_out(self) -> bool:
        """Esce dal telefono: verso gli host di ``net``, o verso un server di posta."""
        return self.net or self.mail

    @property
    def unattended(self) -> bool:
        return self.every is not None or bool(self.on)


@dataclass
class AppSecret:
    """Un segreto del portachiavi dell'app (``jenny/apps/keyring.py``), e come si usa.

    Due usi. Con ``header``/``query`` va in una richiesta HTTPS verso ``host``, che
    scrive l'autore nel manifest. Con ``mail`` è la password di una casella di posta:
    il server lo scrive l'utente insieme a lei, perché l'autore non sa qual è il suo
    fornitore; ``host`` resta vuoto e un segreto così tiene più caselle.
    """

    name: str
    host: str = ""
    header: str | None = None
    query: str | None = None
    prefix: str = ""
    label: str = ""
    mail: bool = False


@dataclass
class AppManifest:
    # ``name`` è il nome che legge Jenny (inglese, se l'app ne dà uno per lingua);
    # ``names`` quelli che legge l'utente: vedi :meth:`name_for`.
    name: str
    description: str
    icon: str = "ti-apps"
    names: dict[str, str] = field(default_factory=dict)
    # Solo per ``view.kind == "external"``: lo schermo dell'app è quel server.
    server_base_url: str | None = None
    view_kind: str | None = None
    # Le collezioni dichiarate: ``{nome: {"fields": {...}, "required": [...]}}``.
    data: dict[str, dict] = field(default_factory=dict)
    functions: list[AppFunction] = field(default_factory=list)
    # Lo stato: quel che una funzione torna in ``state`` e che bacheca, attese e
    # flussi leggono. La spec normalizzata (``jenny/board/micro.py::normalize_spec``:
    # campi, forma, principale, allarme, ``staleAfter``), o None.
    state: dict | None = None
    # Il campo testo che distingue le serie di uno stato che ne ha piu' d'una
    # (un hub con tre sensori: ``sensor``). None per una serie unica.
    state_key: str | None = None
    # Gli host che le funzioni con ``net`` possono chiamare, e le chiavi che Jenny
    # aggiunge alle richieste verso di loro.
    net: tuple[str, ...] = ()
    secrets: dict[str, AppSecret] = field(default_factory=dict)
    # I componenti (``components`` nel manifest): le pagine dell'app che la bacheca
    # mostra da leggere accanto alla sua icona. Vuoto per un'app che si apre e basta.
    components: "list[AppComponent]" = field(default_factory=list)
    # Il riassunto: il primo componente, che fa anche da vista compatta nel cassetto,
    # in copertina e per Jenny. None per un'app senza componenti.
    section: "AppSection | None" = None
    # Dove vive: ``general`` (uno strumento, i dati nella sua cartella) o
    # ``notebook`` (i dati di ogni quaderno nel quaderno, ``jenny/apps/data_home.py``).
    lives: str = "general"
    # Le frasi che l'app può dire a Jenny: ``{id: testo con {segnaposto}}``.
    says: dict[str, str] = field(default_factory=dict)
    # L'app conduce il quaderno dove è posata: è lei che dice a Jenny cosa fare adesso
    # (``guide``). Una per quaderno (``jenny/apps/conduct.py``).
    conducts: bool = False

    def name_for(self, language: str | None) -> str:
        """Il nome dell'app nella lingua dell'utente; senza quella lingua, ``name``."""
        return self.names.get(language or "") or self.name

    def function(self, name: str) -> AppFunction | None:
        return next((f for f in self.functions if f.name == name), None)

    def component(self, component_id: str | None) -> "AppComponent | None":
        """Il componente *component_id*; il primo con ``None``."""
        if component_id is None:
            return self.components[0] if self.components else None
        return next((c for c in self.components if c.id == component_id), None)

    @property
    def has_python(self) -> bool:
        return any(f.kind == "py" for f in self.functions)

    @property
    def mail_secret(self) -> AppSecret | None:
        """Il segreto che tiene le caselle di posta dell'app, se ne ha uno."""
        return next((s for s in self.secrets.values() if s.mail), None)

    @property
    def mail(self) -> bool:
        """L'app legge la posta: ha un segreto ``mail``."""
        return self.mail_secret is not None

    @property
    def goes_out(self) -> bool:
        """Porta dentro testo scritto da altri: dalla rete (``net``) o dalla posta."""
        return bool(self.net) or self.mail

    def listening(self, event: str) -> list[AppFunction]:
        return [f for f in self.functions if event in f.on]



@dataclass
class AppSection:
    """La vista compatta di un'app dentro il cassetto di un soggetto.

    Un valore (l'ultimo record di una collezione, filtrato dai parametri della
    sezione), uno stato (vecchio oltre una soglia, o in allarme), un andamento
    sugli ultimi giorni, e al più due azioni. **Solo lettura dei dati**: la
    sezione non chiama l'app, legge quel che il suo cron le ha lasciato.

    *params* sono i parametri che la sezione chiede quando la si aggancia a un
    cassetto (``{"sensor": {"type": "string"}}``): la stessa app sta nel cassetto
    di due piante con due sensori diversi. Nei filtri si scrivono ``$nome``.
    """

    collection: str
    field: str
    params: dict = field(default_factory=dict)
    where: dict = field(default_factory=dict)
    latest: str = "ts"
    unit: str = ""
    label: str = ""
    stale_after_minutes: int | None = None
    alarm: dict | None = None
    trend_days: int = 0
    # ── dal 06/10/2026: il riassunto ha una forma, come le micro app ──
    # value | chips | progress | list | table (``jenny/board/micro.py::VIEWS``).
    view: str = "value"
    # last: il campo dell'ultimo record. count: quanti record passano il filtro
    # («7 da comprare»); le righe di una lista sono quei record.
    aggregate: str = "last"
    # I campi da mostrare accanto al principale (chip), in ordine.
    chips: list[str] = field(default_factory=list)
    # Le colonne di una lista o tabella: ``{col: {label, type, unit}}``.
    columns: dict = field(default_factory=dict)
    # La meta di ``progress``.
    max: float | None = None
    # Il tipo del campo principale, quando lo stato lo dichiara.
    type: str = ""
    # Le etichette e le unita' dei campi dello stato, per i chip.
    fields: dict = field(default_factory=dict)
    # ── dal 06/10/2026: la striscia sulla bacheca (``jenny/apps/slip_spec.py``) ──
    # I blocchi convalidati, il dato in alto, la taglia (S/M/L/XL). Le forme di
    # prima arrivano qui tradotte in blocchi: la bacheca ne conosce una sola.
    blocks: list = field(default_factory=list)
    meta: dict | None = None
    size: str = ""




@dataclass
class AppComponent:
    """Una pagina dell'app come la bacheca la mostra: da leggere, coi blocchi della casa.

    *name* è una scritta o una scritta per lingua (``slip_spec.LangText``); *opens* la
    pagina dell'app che il tocco apre (``None``: la home).
    """

    id: str
    name: Any
    opens: str | None
    section: AppSection


@dataclass
class LoadedApp:
    slug: str
    dir: Path
    manifest: AppManifest | None = None
    broken: bool = False
    error: str = ""


def per_notebook(app: LoadedApp) -> bool:
    """L'app vive in un quaderno (``"lives": "notebook"``)."""
    return app.manifest is not None and app.manifest.lives == "notebook"


def function_param_schema(fn: AppFunction) -> dict:
    """Root JSON Schema for a function's parameters (provider/tool compatible)."""
    return {
        "type": "object",
        "properties": dict(fn.params),
        "required": list(fn.required),
        "additionalProperties": False,
    }


def function_signature(fn: AppFunction) -> str:
    """``add_todo(text, due?)``: the function as the prompt lists it; optional
    parameters end in ``?``."""
    required = list(fn.required)
    optional = [name for name in fn.params if name not in required]
    return f"{fn.name}({', '.join(required + [f'{name}?' for name in optional])})"


def _params(raw: dict, where: str) -> tuple[dict, list]:
    params = raw.get("params", {})
    if not isinstance(params, dict):
        raise ValueError(f"{where}: 'params' must be an object mapping name -> JSON Schema")
    for pname, schema in params.items():
        if not isinstance(pname, str) or not pname.isidentifier():
            raise ValueError(f"{where}: param {pname!r} must be a valid identifier")
        if not isinstance(schema, dict) or "type" not in schema:
            raise ValueError(f"{where}: param '{pname}' must be a JSON Schema object with 'type'")
    required = raw.get("required", [])
    # ``isinstance`` prima dell'``in``: un elemento lista o dict non e' hashable,
    # e il ``TypeError`` che ne usciva non lo raccoglieva nessuno.
    if not isinstance(required, list) or any(
        not isinstance(r, str) or r not in params for r in required
    ):
        raise ValueError(f"{where}: 'required' must list a subset of params {sorted(params)}")
    return params, required


_OP_TEXT = {
    "add": "Add a record to `{c}`.",
    "set": "Write the whole record `id` of `{c}` (created if missing).",
    "update": "Change some fields of the record `id` of `{c}`.",
    "delete": "Delete the record `id` of `{c}`.",
    "query": "Read the records of `{c}`, filtered by the fields you pass.",
}
_ID_PARAM = {"type": "string", "description": "Record id (assigned when the record is added)"}
_LIMIT_PARAM = {"type": "integer",
                "description": "Max records returned (default 200); not a filter"}


def _parse_data(raw: object) -> tuple[dict[str, dict], list[AppFunction]]:
    """Il blocco ``data``: le collezioni, i loro campi e le funzioni pronte.

    ``{"todos": {"fields": {"text": {"type": "string"}}, "required": ["text"],
    "ops": ["add", "update", "delete", "query"]}}``. Ogni voce di ``ops`` genera
    la funzione ``todos.<op>`` coi parametri giusti: i campi per ``add``, ``id``
    più i campi per ``set``/``update``, ``id`` per ``delete``, i campi come filtro
    (e ``limit``) per ``query``. ``ops`` può essere un oggetto ``{op: descrizione}``
    quando la descrizione generata non basta a Jenny.
    """
    if raw is None:
        return {}, []
    if not isinstance(raw, dict):
        raise ValueError("app.json: 'data' must map collection names to {fields, ops}")
    data: dict[str, dict] = {}
    functions: list[AppFunction] = []
    for name, spec in raw.items():
        where = f"data.{name}"
        if not isinstance(name, str) or not COLLECTION_RE.match(name):
            raise ValueError(f"{where}: a collection name is lowercase alphanumeric/hyphens")
        if name == STATE_COLLECTION:
            raise ValueError(f"{where}: `{STATE_COLLECTION}` is where the state is kept; "
                             "pick another name")
        if not isinstance(spec, dict):
            raise ValueError(f"{where}: must be an object with 'fields' and 'ops'")
        fields = spec.get("fields") or {}
        if not isinstance(fields, dict):
            raise ValueError(f"{where}: 'fields' must map field names to JSON Schema")
        for fname, schema in fields.items():
            if not isinstance(fname, str) or not fname or fname in ("id", "limit"):
                raise ValueError(f"{where}: field name {fname!r} is not usable")
            if not isinstance(schema, dict) or "type" not in schema:
                raise ValueError(f"{where}: field '{fname}' must be a JSON Schema "
                                 "object with 'type'")
        required = spec.get("required", [])
        if not isinstance(required, list) or any(
            not isinstance(r, str) or r not in fields for r in required
        ):
            raise ValueError(f"{where}: 'required' must list a subset of fields "
                             f"{sorted(fields)}")
        ops = spec.get("ops") or []
        texts: dict[str, str] = {}
        if isinstance(ops, dict):
            texts = {k: v for k, v in ops.items() if isinstance(v, str) and v.strip()}
            ops = list(ops)
        if not isinstance(ops, list) or any(
            not isinstance(op, str) or op not in DATA_OPS for op in ops
        ):
            raise ValueError(f"{where}: 'ops' must list some of {list(DATA_OPS)}")
        data[name] = {"fields": dict(fields), "required": list(required),
                      "ops": tuple(dict.fromkeys(ops))}
        for op in data[name]["ops"]:
            if op == "add":
                params, req = dict(fields), list(required)
            elif op == "set":
                params, req = {"id": _ID_PARAM, **fields}, ["id", *required]
            elif op == "update":
                params, req = {"id": _ID_PARAM, **fields}, ["id"]
            elif op == "delete":
                params, req = {"id": _ID_PARAM}, ["id"]
            else:
                params, req = {**fields, "limit": _LIMIT_PARAM}, []
            functions.append(AppFunction(
                name=f"{name}.{op}", kind="data", op=op, collection=name,
                description=(texts.get(op) or _OP_TEXT[op].format(c=name)).strip(),
                params=params, required=req,
            ))
    return data, functions


def _parse_net(raw: object) -> tuple[str, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ValueError("app.json: 'net' must list host names")
    hosts = []
    for host in raw:
        if not isinstance(host, str) or not _HOST_RE.match(host.strip().lower()):
            raise ValueError(f"app.json: net takes host names only: {host!r} is not one "
                             "(write api.example.com, not https://api.example.com:443/path)")
        hosts.append(host.strip().lower())
    if len(set(hosts)) > MAX_NET_HOSTS:
        raise ValueError(f"app.json: at most {MAX_NET_HOSTS} hosts in net")
    return tuple(sorted(set(hosts)))


def _parse_secrets(raw: object, net: tuple[str, ...]) -> dict[str, AppSecret]:
    """Il blocco ``secrets``: quali chiavi l'app chiede all'utente, e dove vanno.

    ``{"API_KEY": {"host": "api.example.com", "header": "Authorization",
    "prefix": "Bearer "}}`` (o ``"query": "key"`` al posto di ``header``), oppure
    ``{"MAILBOX": {"mail": true}}`` per le password delle caselle di posta. Il valore
    non sta mai qui: lo scrive l'utente (dalla schermata dell'app o dal foglio
    «Chiavi») e lo tiene il portachiavi (``jenny/apps/keyring.py``), che lo usa per
    conto dell'app. Il Python dell'app e il modello non lo vedono.
    """
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("app.json: 'secrets' must map NAME to {host, header|query} "
                         "or {mail: true}")
    if len(raw) > MAX_SECRETS:
        raise ValueError(f"app.json: at most {MAX_SECRETS} secrets")
    out: dict[str, AppSecret] = {}
    for name, spec in raw.items():
        where = f"app.json: secrets.{name}"
        if not isinstance(name, str) or not SECRET_NAME_RE.match(name):
            raise ValueError(f"{where}: the name must be UPPER_CASE")
        if not isinstance(spec, dict):
            raise ValueError(f"{where}: must be an object {{host, header|query}} "
                             "or {mail: true}")
        label = spec.get("label")
        label = label.strip() if isinstance(label, str) else ""
        uses = [k for k in ("header", "query", "mail") if spec.get(k) not in (None, False)]
        if len(uses) != 1:
            raise ValueError(f"{where}: give exactly one of 'header', 'query' or 'mail'")
        if uses == ["mail"]:
            if spec.get("mail") is not True:
                raise ValueError(f"{where}: 'mail' is true")
            if "host" in spec or "prefix" in spec:
                # Il server della posta lo scrive l'utente con la password: uno scritto
                # qui sarebbe di uno solo dei fornitori, e lo deciderebbe l'autore.
                raise ValueError(f"{where}: a mail secret has no 'host' or 'prefix' — the "
                                 "user gives the server with the password")
            if any(s.mail for s in out.values()):
                raise ValueError(f"{where}: an app has at most one mail secret")
            out[name] = AppSecret(name=name, label=label, mail=True)
            continue
        host = spec.get("host")
        if not isinstance(host, str) or host.strip().lower() not in net:
            raise ValueError(f"{where}: 'host' must be one of the hosts in net {list(net)}")
        header, query = spec.get("header"), spec.get("query")
        if header is not None and (not isinstance(header, str) or not _HEADER_RE.match(header)):
            raise ValueError(f"{where}: 'header' must be a header name")
        if query is not None and (not isinstance(query, str)
                                  or not _QUERY_PARAM_RE.match(query)):
            raise ValueError(f"{where}: 'query' must be a query parameter name")
        prefix = spec.get("prefix", "")
        if not isinstance(prefix, str) or len(prefix) > 32 or "\n" in prefix or "\r" in prefix:
            raise ValueError(f"{where}: 'prefix' must be a short text")
        out[name] = AppSecret(name=name, host=host.strip().lower(), header=header, query=query,
                              prefix=prefix, label=label)
    return out


def _parse_function(name: object, raw: object, *, data: dict[str, dict],
                    net: tuple[str, ...], strict: bool, mail: bool = False) -> AppFunction:
    """Una voce di ``functions``: una funzione Python di ``run.py``."""
    where = f"functions.{name}"
    if not isinstance(name, str) or not FUNCTION_NAME_RE.match(name):
        raise ValueError(f"{where}: a function name is snake_case")
    if not isinstance(raw, dict):
        raise ValueError(f"{where}: must be an object")
    description = raw.get("description")
    if not isinstance(description, str) or not description.strip():
        raise ValueError(f"{where}: 'description' is required")
    params, required = _params(raw, where)
    if "ctx" in params:
        raise ValueError(f"{where}: `ctx` is what the function receives, not a param")

    writes_raw = raw.get("writes", [])
    if writes_raw is True:
        writes = tuple(data)
    elif isinstance(writes_raw, list) and all(isinstance(c, str) for c in writes_raw):
        unknown = [c for c in writes_raw if c not in data]
        if unknown:
            raise ValueError(f"{where}: writes {unknown[0]!r}, which is not a collection "
                             f"in data ({', '.join(data) or 'none declared'})")
        writes = tuple(dict.fromkeys(writes_raw))
    elif writes_raw in (False, None):
        writes = ()
    else:
        raise ValueError(f"{where}: 'writes' must be true or a list of collections")

    # ``net``: false, "read" (chiede e basta: un prezzo, il meteo) o "send"/true (può
    # cambiare qualcosa là fuori: accendere, prenotare, mandare). Chi non lo sa dire
    # scrive true, e la funzione è trattata come una che agisce.
    net_raw = raw.get("net", False)
    if net_raw not in (True, False, "read", "send") or isinstance(net_raw, int) \
            and not isinstance(net_raw, bool):
        raise ValueError(f"{where}: 'net' must be false, \"read\" or \"send\" (true means "
                         "\"send\"; the hosts are in the top-level 'net')")
    goes_out = bool(net_raw)
    sends = net_raw in (True, "send")
    if goes_out and not net:
        raise ValueError(f"{where}: net is true but the app declares no hosts in 'net'")

    # ``mail``: false o "read" (cerca e legge le caselle del segreto ``mail``). Una
    # parola e non ``true``: quando arriveranno le funzioni che cambiano la casella
    # (segnare, spostare, cestinare) avranno la loro.
    mail_raw = raw.get("mail", False)
    if mail_raw is not False and mail_raw != "read":
        raise ValueError(f"{where}: 'mail' must be false or \"read\"")
    uses_mail = mail_raw == "read"
    if uses_mail and not mail:
        raise ValueError(f"{where}: mail is set but the app has no mail secret "
                         "(\"secrets\": {\"MAILBOX\": {\"mail\": true}})")

    every = raw.get("every")
    if every is not None:
        if isinstance(every, bool) or not isinstance(every, int):
            raise ValueError(f"{where}: 'every' must be a whole number of minutes")
        if not MIN_EVERY_MINUTES <= every <= MAX_EVERY_MINUTES:
            if strict:
                raise ValueError(f"{where}: every is in minutes, from {MIN_EVERY_MINUTES} to "
                                 f"{MAX_EVERY_MINUTES} (once a day): {every} is out of range")
            every = max(MIN_EVERY_MINUTES, min(MAX_EVERY_MINUTES, every))
    on_raw = raw.get("on") or []
    from jenny.apps.events import EVENT_KINDS

    known = (ON_WRITE, *EVENT_KINDS, *CALL_EVENTS)
    if not isinstance(on_raw, list) or not all(isinstance(k, str) for k in on_raw):
        raise ValueError(f"{where}: 'on' must be a list of event names: {list(known)}")
    unknown = [k for k in on_raw if k not in known]
    if unknown:
        raise ValueError(f"{where}: unknown event {unknown[0]!r}; known: {list(known)}")
    on = tuple(dict.fromkeys(on_raw))
    unattended = every is not None or bool(on)
    if unattended and required:
        raise ValueError(f"{where}: a function that runs by itself (every/on) cannot "
                         f"require params ({', '.join(required)})")

    timeout = raw.get("timeout", DEFAULT_TIMEOUT_S)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        raise ValueError(f"{where}: 'timeout' is in seconds")
    ceiling = MAX_UNATTENDED_TIMEOUT_S if unattended else MAX_TIMEOUT_S
    if timeout > ceiling:
        raise ValueError(f"{where}: timeout {timeout:g} s is over the limit of {ceiling:g} s"
                         + (" for a function that runs by itself" if unattended else ""))

    background = raw.get("background", False)
    wake = raw.get("wake", False)
    if not isinstance(background, bool) or not isinstance(wake, bool):
        raise ValueError(f"{where}: 'background' and 'wake' are true or false")
    if wake and not background:
        raise ValueError(f"{where}: 'wake' is for a background function (it wakes Jenny "
                         "when the function ends)")
    if wake and (goes_out or uses_mail):
        raise ValueError(f"{where}: a function that goes on the network cannot wake Jenny "
                         "by itself")
    return AppFunction(
        name=name, description=description.strip(), kind="py", params=params,
        required=required, writes=writes, net=goes_out, sends=sends, mail=uses_mail,
        timeout_s=float(timeout),
        background=background, wake=wake, every=every, on=on,
    )


def _parse_says(raw: object) -> dict[str, str]:
    """Il blocco ``says``: le frasi che l'app può dire a Jenny, per id."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("app.json: 'says' must map an id to a sentence for Jenny")
    if len(raw) > MAX_SAYS:
        raise ValueError(f"app.json: at most {MAX_SAYS} entries in 'says'")
    out: dict[str, str] = {}
    for key, text in raw.items():
        if not isinstance(key, str) or not SAY_ID_RE.match(key):
            raise ValueError(f"says.{key}: an id is snake_case, at most 48 characters")
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"says.{key}: must be a sentence")
        if len(text) > MAX_SAY_CHARS:
            raise ValueError(f"says.{key}: over {MAX_SAY_CHARS} characters")
        out[key] = text.strip()
    return out


def _parse_state(raw: object, summary: object, name: str, every: int | None, *,
                 strict: bool = False) -> tuple[dict | None, str | None]:
    """Il blocco ``state``: i campi di quel che una funzione torna in ``state``.

    Si valida con le regole di sempre (``board.micro.normalize_spec``: campi,
    forma, principale, allarme). Forma e principale stanno nel ``summary``,
    perche' sono di cio' che si mostra.
    """
    if raw is None:
        return None, None
    from jenny.board.micro import DEFAULT_EVERY_MINUTES, MicroError, normalize_spec

    where_ = "app.json: state"
    if not isinstance(raw, dict):
        raise ValueError(f"{where_} must be an object")
    summ = summary if isinstance(summary, dict) else {}
    spec_raw = {
        "title": name,
        "fields": raw.get("fields"),
        "every": every or DEFAULT_EVERY_MINUTES,
        "view": summ.get("view"),
        "primary": summ.get("primary") or summ.get("field"),
        "alarm": summ.get("alarm"),
        "staleAfter": _int(summ, "staleAfterMinutes", "stale_after_minutes"),
    }
    try:
        spec = normalize_spec(spec_raw, micro_id="state", strict=strict)
    except MicroError as exc:
        raise ValueError(f"{where_}: {exc}") from exc
    if every is None and spec_raw["staleAfter"] is None:
        # Nessuna funzione a orario: lo stato lo aggiorna chi chiama, e non
        # diventa «fermo» da solo.
        spec["staleAfter"] = None
    key = raw.get("key")
    if key is not None:
        if not isinstance(key, str) or spec["fields"].get(key, {}).get("type") != "text":
            raise ValueError(f"{where_}.key must name a text field: the series it holds")
    return spec, key


def _parse_manifest(data: object, *, strict: bool = False) -> AppManifest:
    """Parse a decoded app.json; raises ValueError with a readable message."""
    if not isinstance(data, dict):
        raise ValueError("app.json: top level must be an object")
    if data.get("format") != FORMAT:
        raise ValueError(OLD_FORMAT_ERROR)

    if not isinstance(data.get("description"), str) or not data["description"].strip():
        raise ValueError("app.json: 'description' is required")
    names = _parse_names(data.get("name"))
    # Da qui in giù il nome è una scritta sola: quella che legge Jenny.
    data = {**data, "name": names.get("en") or next(iter(names.values()))}
    for gone in ("actions", "reader", "section"):
        if gone in data:
            raise ValueError(f"app.json: '{gone}' is from the old format — in format 3 "
                             "use 'data', 'functions' and 'state'")

    lives = data.get("lives", "general")
    if lives not in LIVES:
        raise ValueError(f"app.json: 'lives' must be one of {list(LIVES)} (got {lives!r})")

    server = data.get("server")
    view = data.get("view")
    base_url: str | None = None
    view_kind: str | None = None
    if view is not None:
        if not isinstance(view, dict):
            raise ValueError("app.json: 'view' must be an object")
        view_kind = view.get("kind")
        if not isinstance(view_kind, str) or view_kind not in VIEW_KINDS:
            raise ValueError(
                f"app.json: view.kind must be one of {sorted(VIEW_KINDS)} (got {view_kind!r})"
            )
    if server is not None:
        if view_kind != "external":
            raise ValueError("app.json: 'server' is only for view.kind 'external' (the "
                             "screen is that server); a function reaches a server with "
                             "ctx.http and the hosts in 'net'")
        if not isinstance(server, dict) or not isinstance(server.get("baseUrl"), str):
            raise ValueError("app.json: 'server' must be an object with a 'baseUrl' string")
        base_url = server["baseUrl"]
        if not base_url.startswith(("http://", "https://")):
            raise ValueError("app.json: server.baseUrl must start with http:// or https://")
    if view_kind == "external" and base_url is None:
        raise ValueError("app.json: view.kind 'external' requires a 'server.baseUrl'")

    net = _parse_net(data.get("net"))
    secrets = _parse_secrets(data.get("secrets"), net)
    if "mail" in data:
        raise ValueError("app.json: 'mail' is not a top-level key — declare a mail secret "
                         "(\"secrets\": {\"MAILBOX\": {\"mail\": true}})")
    mail = any(s.mail for s in secrets.values())
    if mail and net:
        # Il codice che legge la posta parla solo coi server di posta: con un altro
        # host accanto, quel che legge avrebbe una strada per uscire da solo.
        raise ValueError("app.json: an app with a mail secret cannot also declare hosts "
                         "in 'net'")
    collections, functions = _parse_data(data.get("data"))
    raw_functions = data.get("functions") or {}
    if not isinstance(raw_functions, dict):
        raise ValueError("app.json: 'functions' must map function names to their spec")
    for fname, raw in raw_functions.items():
        functions.append(_parse_function(fname, raw, data=collections, net=net, strict=strict,
                                         mail=mail))

    if "summary" in data:
        raise ValueError("app.json: 'summary' is from before components — list what the "
                         "board shows in 'components' ([{id, name, opens, blocks}]); the "
                         "first one is also the app's summary")
    raw_components = _raw_components(data.get("components"))
    summary = _summary_with_blocks(raw_components[0]) if raw_components else None
    everies = [f.every for f in functions if f.every is not None]
    state, state_key = _parse_state(data.get("state"), summary, data["name"],
                                    min(everies) if everies else None, strict=strict)
    if state is not None:
        # Lo stato salvato si legge come una collezione: ``state.query`` (lo schermo
        # che disegna l'andamento, Jenny che chiede «com'era ieri»).
        filters = {name: {"type": {"number": "number", "bool": "boolean"}.get(f["type"], "string")}
                   for name, f in state["fields"].items() if f["type"] != "rows"}
        functions.append(AppFunction(
            name="state.query", kind="data", op="query", collection=STATE_COLLECTION,
            description="The app's saved state, oldest first (the last record is now).",
            params={**filters, "limit": _LIMIT_PARAM}, required=[],
        ))
    components = [_parse_component(raw, functions, state) for raw in raw_components]
    section = components[0].section if components else None

    says = _parse_says(data.get("says"))
    conducts = data.get("conducts", False)
    if not isinstance(conducts, bool):
        raise ValueError("app.json: 'conducts' is true or false")
    if (says or conducts) and net:
        # Quel che arriva dalla rete non diventa un'istruzione per Jenny: un'app che
        # ci va non ha frasi sue, e non conduce.
        raise ValueError("app.json: an app that goes on the network ('net') cannot have "
                         "'says' or 'conducts'")
    if (says or conducts) and mail:
        # Lo stesso per la posta: l'ha scritta chiunque.
        raise ValueError("app.json: an app with a mail secret cannot have 'says' or "
                         "'conducts'")
    if (says or conducts) and lives != "notebook":
        raise ValueError("app.json: 'says' and 'conducts' are for an app that lives in a "
                         "notebook (\"lives\": \"notebook\")")
    for fn in functions:
        waits = [k for k in fn.on if k in (ON_WAKE, ON_ARRIVE, ON_START)]
        if waits and lives != "notebook":
            raise ValueError(f"functions.{fn.name}: '{waits[0]}' is for an app that lives "
                             "in a notebook")
    if conducts:
        go_to = next((f for f in functions if f.name == GO_TO_FN), None)
        if go_to is None or go_to.kind != "py" or "phase" not in go_to.params:
            raise ValueError("app.json: an app that conducts declares 'go_to' (params "
                             "'phase', and 'copy' if a stage repeats): the notebook calls it "
                             "when the user picks a stage")
    for kind in CALL_EVENTS:
        if len([f for f in functions if kind in f.on]) > 1:
            raise ValueError(f"app.json: only one function can listen to '{kind}'")
    hears = next((f for f in functions if ON_ARRIVE in f.on), None)
    if hears is not None and not any(f.name == HERE_FN for f in functions):
        # «Sono qui» detto a voce: la porta la dà il nocciolo a ogni app che aspetta
        # l'utente in un posto (``jenny/apps/executor.py``). Scrive quel che scrive la
        # funzione che ascolta gli arrivi.
        functions.append(AppFunction(
            name=HERE_FN, kind=KIND_HERE, writes=hears.writes,
            description="The user says they are at one of the places the app waits for "
                        "them at: the app does what it would have done on seeing them "
                        "arrive.",
            params={"place": {"type": "string",
                              "description": "The place, by the name the app uses"},
                    "notebook": {"type": "string",
                                 "description": "Only outside a notebook's chat: the "
                                                "notebook where the app waits there"}},
            required=["place"]))

    icon = data.get("icon")
    return AppManifest(
        name=data["name"],
        names=names,
        description=data["description"].strip(),
        icon=icon if isinstance(icon, str) and icon else "ti-apps",
        server_base_url=base_url,
        view_kind=view_kind,
        data=collections,
        functions=functions,
        state=state,
        state_key=state_key,
        net=net,
        secrets=secrets,
        components=components,
        section=section,
        lives=lives,
        says=says,
        conducts=conducts,
    )


def _int(raw: dict, *names: str) -> object:
    for name in names:
        if name in raw:
            return raw[name]
    return None



def _clean_columns(raw: object, where_: str) -> dict:
    if not isinstance(raw, dict) or not raw:
        raise ValueError(f"{where_}.columns must map column names to {{label, type, unit}}")
    if len(raw) > 4:
        raise ValueError(f"{where_}.columns: at most 4 columns")
    out = {}
    for col, spec in raw.items():
        spec = spec if isinstance(spec, dict) else {}
        out[str(col)] = {
            "label": str(spec.get("label") or col),
            "type": spec.get("type") if spec.get("type") in ("number", "bool", "text") else "text",
            "unit": str(spec.get("unit") or ""),
        }
    return out


SUMMARY_VIEWS = ("value", "chips", "progress", "list", "table")


def _raw_components(raw: object) -> list[dict]:
    """``components`` com'è nel file: una lista di oggetti con id unici."""
    if raw is None:
        return []
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_COMPONENTS:
        raise ValueError(f"app.json: 'components' must list 1 to {MAX_COMPONENTS} components")
    seen: set[str] = set()
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError(f"components[{i}] must be an object")
        cid = item.get("id")
        if not isinstance(cid, str) or not COMPONENT_ID_RE.match(cid):
            raise ValueError(f"components[{i}].id must be snake_case, at most 32 characters")
        if cid in seen:
            raise ValueError(f"components: two components are called {cid!r}")
        seen.add(cid)
    return raw


def _parse_names(raw: Any) -> dict[str, str]:
    """``name`` di ``app.json``: una scritta, o una per lingua (codice → testo)."""
    from jenny.apps.slip_spec import LANG_CODE_RE

    if isinstance(raw, str) and raw.strip():
        return {"en": raw.strip()}
    if isinstance(raw, dict) and raw and all(
            isinstance(k, str) and LANG_CODE_RE.match(k) and isinstance(v, str) and v.strip()
            for k, v in raw.items()):
        return {k: v.strip() for k, v in raw.items()}
    raise ValueError("app.json: 'name' is required: text, or one text per language code")


def _parse_component(raw: dict, functions: list[AppFunction], state: dict | None) -> AppComponent:
    """Un componente: nome, pagina che apre, e il riassunto a blocchi che lo disegna."""
    from jenny.apps.slip_spec import LANG_CODE_RE, LangText

    cid = raw["id"]
    where_ = f"components.{cid}"
    name = raw.get("name")
    if isinstance(name, dict) and name and all(
            isinstance(k, str) and LANG_CODE_RE.match(k) and isinstance(v, str) and v.strip()
            for k, v in name.items()):
        name = LangText({k: v.strip()[:32] for k, v in name.items()})
    elif isinstance(name, str) and name.strip():
        name = name.strip()[:32]
    else:
        raise ValueError(f"{where_}.name must be text, or one text per language code")
    opens = raw.get("opens")
    if opens is not None and (not isinstance(opens, str) or not PAGE_RE.match(opens)):
        raise ValueError(f"{where_}.opens must be the name of a page of the app "
                         "(lowercase, digits, - and _)")
    body = {k: v for k, v in raw.items() if k not in ("id", "name", "opens")}
    # Un componente che nomina una sua collezione legge quella, anche in un'app con uno
    # stato: il viaggio ha lo stato della tappa, e una schedina per ogni scheda.
    reader = None if "collection" in body else state
    try:
        section = _parse_summary(_summary_with_blocks(body), functions, reader, where_=where_)
    except ValueError as exc:
        raise ValueError(str(exc).replace("app.json: summary", where_)) from exc
    return AppComponent(id=cid, name=name, opens=opens, section=section)


def _summary_with_blocks(raw: object) -> object:
    """Un riassunto a blocchi non deve dichiarare la forma di prima: il campo
    principale (per la chat, l'orologio, le attese) e' quello del primo blocco
    che mostra un valore; senza, il riassunto conta i record."""
    if not isinstance(raw, dict) or "blocks" not in raw:
        return raw
    from jenny.apps.slip_spec import first_value_field

    out = dict(raw)
    fld = out.get("field") or out.get("primary") or first_value_field(raw.get("blocks"))
    if fld:
        out.setdefault("primary", fld)
        out.setdefault("field", fld)
    else:
        out.setdefault("aggregate", "count")
    out.pop("view", None)
    return out


def _parse_summary(raw: object, actions: list[AppFunction], reader: dict | None, *,
                   where_: str = "app.json: summary") -> AppSection:
    from jenny.apps.slip_spec import parse_slip, shape_blocks

    section = _parse_summary_shape(raw, reader)
    assert isinstance(raw, dict)
    if "blocks" in raw:
        slip = parse_slip(raw, reader=reader, collection=section.collection,
                          params=section.params, where_=where_)
    else:
        # La forma corta (``view``): gli stessi blocchi, scritti dal codice.
        slip = shape_blocks(section)
    section.blocks, section.meta, section.size = slip.blocks, slip.meta, slip.size
    return section


def _parse_summary_shape(raw: object, reader: dict | None) -> AppSection:
    """Il blocco ``summary``: come l'app si riassume in un cassetto o in copertina.

    Con uno stato, il riassunto e' quello che le funzioni tornano: la forma, il
    principale, l'allarme e i campi vengono dalla sua spec. Senza, il riassunto
    legge una collezione: l'ultimo record (``aggregate: last``) o quanti record
    passano il filtro (``count``), e una lista o una tabella ne mostra le righe.
    """
    where_ = "app.json: summary"
    if not isinstance(raw, dict):
        raise ValueError(f"{where_} must be an object")
    params = raw.get("params") or {}
    if not isinstance(params, dict) or not all(
        isinstance(k, str) and SECTION_PARAM_RE.match(k) and isinstance(v, dict)
        for k, v in params.items()
    ):
        raise ValueError(f"{where_}.params must map parameter names to objects")
    filters = raw.get("where") or {}
    if not isinstance(filters, dict):
        raise ValueError(f"{where_}.where must be an object")
    for key, val in filters.items():
        # ``$notebook`` non si dichiara e non si chiede: è il quaderno della bacheca, che la
        # piattaforma mette sempre fra i parametri della posa (``board/view.py``).
        if isinstance(val, str) and val.startswith("$") and val[1:] not in params \
                and val[1:] != NOTEBOOK_PARAM:
            raise ValueError(f"{where_}.where.{key}: {val} is not a declared param")
    if "verbs" in raw:
        raise ValueError(f"{where_}.verbs: the board only reads — a button lives in the "
                         "app's screen")
    trend = _int(raw, "trendDays", "trend_days")
    trend = 7 if trend is None and reader is not None else (trend or 0)
    if isinstance(trend, bool) or not isinstance(trend, int) or not 0 <= trend <= MAX_SECTION_TREND_DAYS:
        raise ValueError(f"{where_}.trendDays must be between 0 and {MAX_SECTION_TREND_DAYS}")
    chips = raw.get("chips") or []
    if not isinstance(chips, list) or not all(isinstance(c, str) for c in chips):
        raise ValueError(f"{where_}.chips must be a list of field names")

    if reader is not None:
        fields = reader["fields"]
        primary = reader["primary"]
        fspec = fields[primary]
        columns = dict(fspec.get("columns") or {})
        return AppSection(
            collection="readings", field=primary, params=params, where=filters,
            latest="ts",
            unit=str(raw.get("unit") or fspec.get("unit", "")),
            label=str(raw.get("label") or fspec.get("label") or primary),
            stale_after_minutes=reader["staleAfter"], alarm=reader["alarm"],
            trend_days=trend, view=reader["view"], aggregate="last",
            chips=[c for c in chips if c in fields and fields[c]["type"] != "rows"],
            columns=columns, max=fspec.get("max"), type=fspec["type"],
            fields={k: {"label": v["label"], "unit": v.get("unit", ""), "type": v["type"]}
                    for k, v in fields.items()},
        )

    collection = raw.get("collection")
    if collection is None:
        # Senza una collezione sua, il componente legge quella del primo blocco che ne
        # nomina una.
        collection = next((b.get("collection") for b in raw.get("blocks") or []
                           if isinstance(b, dict) and isinstance(b.get("collection"), str)),
                          None)
    if not isinstance(collection, str) or not COLLECTION_RE.match(collection):
        raise ValueError(f"{where_}.collection must be a collection name (or declare a state)")
    view = raw.get("view", "value")
    if view not in SUMMARY_VIEWS:
        raise ValueError(f"{where_}.view must be one of {list(SUMMARY_VIEWS)}")
    aggregate = raw.get("aggregate") or ("count" if view in ("list", "table") else "last")
    if aggregate not in ("last", "count"):
        raise ValueError(f"{where_}.aggregate must be 'last' or 'count'")
    if view in ("list", "table") and aggregate != "count":
        raise ValueError(f"{where_}: a {view} shows the records that match, so aggregate is 'count'")
    fld = raw.get("field") or raw.get("primary") or ""
    if not isinstance(fld, str) or (aggregate == "last" and not fld):
        raise ValueError(f"{where_}.field is required (the value to show)")
    columns = _clean_columns(raw.get("columns"), where_) if view in ("list", "table") else {}
    maximum = raw.get("max")
    if view == "progress" and (isinstance(maximum, bool) or not isinstance(maximum, (int, float))):
        raise ValueError(f"{where_}: view 'progress' needs a numeric 'max' (the target)")
    stale = _int(raw, "staleAfterMinutes", "stale_after_minutes")
    if stale is not None and (isinstance(stale, bool) or not isinstance(stale, int) or stale < 1):
        raise ValueError(f"{where_}.staleAfterMinutes must be a positive integer")
    alarm = raw.get("alarm")
    if alarm is not None and (
        not isinstance(alarm, dict) or not isinstance(alarm.get("field"), str)
        or alarm.get("op") not in SECTION_OPS or isinstance(alarm.get("value"), bool)
        or not isinstance(alarm.get("value"), (int, float, str))
    ):
        raise ValueError(f"{where_}.alarm must be {{field, op, value}} with op in {sorted(SECTION_OPS)}")
    latest = raw.get("latest", "ts")
    if not isinstance(latest, str) or not latest:
        raise ValueError(f"{where_}.latest must be a field name")
    return AppSection(
        collection=collection, field=fld, params=params, where=filters, latest=latest,
        unit=str(raw.get("unit") or ""), label=str(raw.get("label") or ""),
        stale_after_minutes=stale, alarm=alarm, trend_days=trend,
        view=view, aggregate=aggregate, chips=list(chips), columns=columns,
        max=float(maximum) if isinstance(maximum, (int, float)) and not isinstance(maximum, bool)
        else None,
    )



def load_app(app_dir: Path, *, strict: bool = False) -> LoadedApp:
    """Load one app folder. Never raises: problems come back as broken=True.

    *strict* e' per la bozza che si sta scrivendo: cio' che per un'app gia'
    installata si corregge in silenzio diventa un errore (v.
    ``board.micro.normalize_spec``).
    """
    slug = app_dir.name
    app = LoadedApp(slug=slug, dir=app_dir)

    if not SLUG_RE.match(slug) or len(slug) > MAX_SLUG_LEN:
        app.broken = True
        app.error = f"folder name '{slug}' is not a valid slug (lowercase, hyphens, <=32 chars)"
        return app

    manifest_path = app_dir / "app.json"
    if not manifest_path.is_file():
        app.broken = True
        app.error = "app.json is missing"
        return app

    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        app.broken = True
        app.error = f"app.json: invalid JSON ({exc})"
        return app

    try:
        app.manifest = _parse_manifest(data, strict=strict)
        if app.manifest.has_python and not (app_dir / "run.py").is_file():
            app.manifest = None
            raise ValueError("app.json: functions are declared but run.py is missing")
    except ValueError as exc:
        app.broken = True
        app.error = str(exc)
    except Exception as exc:  # noqa: BLE001 - la promessa e' «non solleva mai»
        # Una forma che i controlli sopra non prevedono: resta un'app rotta, non
        # un gateway che non parte.
        app.broken = True
        app.error = f"app.json: unexpected structure ({type(exc).__name__}: {exc})"
    return app


def scan_apps(workspace: Path) -> list[LoadedApp]:
    """Scan ``<workspace>/apps`` for app folders, sorted by slug. Never raises."""
    apps_root = Path(workspace) / "apps"
    if not apps_root.is_dir():
        return []
    try:
        entries = sorted(apps_root.iterdir(), key=lambda p: p.name)
    except OSError:
        return []
    apps: list[LoadedApp] = []
    for entry in entries:
        try:
            if not entry.is_dir() or entry.name.startswith("."):
                continue
        except OSError:
            continue
        apps.append(load_app(entry))
    return apps


def find_app(workspace: Path, slug: str) -> LoadedApp | None:
    """Load a single app by slug, or None when the folder doesn't exist."""
    if not SLUG_RE.match(slug):
        return None
    from jenny.apps.drafts import app_dir as live_dir

    app_dir = live_dir(workspace, slug)
    if not app_dir.is_dir():
        return None
    return load_app(app_dir)
