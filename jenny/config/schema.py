"""Configuration schema using Pydantic."""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any, Literal

from loguru import logger

from jenny.config.tool_schemas import (
    AndroidWebSearchConfig,
    AndroidWebToolsConfig,
    DiagnosticsToolConfig,
    FileToolsConfig,
    IntrospectToolConfig,
    LocationConfig,
    MyToolConfig,
    PhoneConfig,
    PythonExecConfig,
    SshConfig,
)
from jenny.config_base import Base
from jenny.pydantic_compat import (
    AliasChoices,
    BaseSettings,
    Field,
    model_validator,
)
from jenny.runtime.update_manifest import DEFAULT_MANIFEST_URL
from jenny.snapshot.engine import DEFAULT_EXCLUDE_GLOBS


class DreamConfig(Base):
    """Dream: il passaggio che mette in ordine un posto quando la conversazione tace.

    Fino al 27/11/2026 qui stavano l'intervallo del job a orario, i tetti dei
    file di memoria e la cadenza della revisione: quelle chiavi, se un
    ``config.json`` le ha ancora, si leggono e si ignorano.
    """

    enabled: bool = True
    # Quanti passaggi al giorno per posto. Non è una cadenza: una chiusura è un
    # quarto d'ora di silenzio. Ferma un difetto che ripartisse a ogni giro.
    max_passes_per_day: int = Field(
        default=12,
        ge=1,
        validation_alias=AliasChoices("maxPassesPerDay", "max_passes_per_day"),
        serialization_alias="maxPassesPerDay",
    )
    # Quanto di quel che Jenny sa di te sta in mano a ogni turno, in caratteri
    # di frasi. Sopra, una nota riesce lo stesso; alla chiusura di una
    # conversazione le frasi in più diventano «solo nel registro»
    # (``memory_service.shelve_over_budget``). Zero spegne il tetto. Un nome
    # nuovo, e non ``userBudgetChars`` di prima: quello era il tetto oltre cui
    # una scrittura veniva rifiutata, e un telefono che l'aveva stretto non
    # deve ritrovarsi le frasi spostate per un numero scelto per altro.
    user_in_hand_chars: int = Field(
        default=4000,
        ge=0,
        validation_alias=AliasChoices("userInHandChars", "user_in_hand_chars"),
        serialization_alias="userInHandChars",
    )


class HelperChoicesConfig(Base):
    """Le scelte dell'utente per gli aiutanti: «per tutti», o per un mestiere.

    Ogni campo vuoto vuol dire «non ho scelto»: per un mestiere vale allora la
    scelta di tutti, e per tutti il comportamento di prima che queste scelte
    esistessero. Chi risolve è ``agent_types.helper_choices``.
    """

    # Un modello della stessa marca di Jenny: il provider degli aiutanti è il suo.
    model: str | None = None
    # La finestra oltre cui la cronologia di un aiutante viene tagliata. Vuota,
    # un aiutante non ne ha una: accumula quel che legge finché il provider
    # rifiuta la richiesta, e solo allora il runner ne deduce una dall'errore.
    context_window_tokens: int | None = Field(default=None, ge=1)
    # I passi di un lavoro quando chi lancia non ne chiede; il tetto scritto nel
    # tipo (``AgentType.max_iterations``) resta la cintura.
    max_iterations: int | None = Field(default=None, ge=1)
    # Solo per un mestiere: il ragionamento di tutti è ``reasoning_effort``.
    reasoning_effort: str | None = None


class HelpersConfig(HelperChoicesConfig):
    """«Per tutti», più una scelta per mestiere (``researcher``, ``coder``, …).

    Un nome di mestiere che questa build non conosce resta nel file e non fa
    niente: lo può aver scritto una build più nuova, e rifiutarlo qui vorrebbe
    dire non caricare la configurazione. Lo rifiuta la rotta che scrive.
    """

    types: dict[str, HelperChoicesConfig] = Field(default_factory=dict)


class AgentDefaults(Base):
    """Default agent configuration."""

    model: str = ""
    # Tetto per singola risposta. Sui reasoning model il thinking pesa su questo
    # stesso budget (DeepSeek via OpenAI-compatibile non ne ha uno separato):
    # con 8192 un turno che pianificava a lungo lo consumava tutto prima di dire
    # qualcosa, e l'08/10/2026 sul s22 un app-builder ha bruciato tutti i 16384 in
    # ragionamento, perdendo un giro. 32000 come ``OUTPUT_TOKEN_MAX`` di OpenCode.
    # Non prende mai piu' di un quarto della finestra
    # (``helpers.output_tokens_for_window``), cosi' un modello locale con una
    # finestra piccola non resta senza spazio per il prompt. Chi aggiorna lo
    # sposta la migrazione v5 di ``Config._migrate_by_version``.
    max_tokens: int = 32000
    # 128K dal 05/10/2026, prima 65536. Tolti i 16384 riservati alla risposta,
    # 64K lasciavano ~48k di prompt, e un lavoro che legge molte pagine — la
    # passata della bacheca su un quaderno di 33 — perdeva le prime mentre
    # leggeva le ultime e ricominciava. Su un modello con una finestra più
    # piccola non rompe niente: l'overflow si recupera da sé
    # (``runner``: riprova con la finestra letta dall'errore del provider).
    #
    # Come ``max_concurrent_subagents``: alzare il default non raggiunge chi
    # aggiorna, e lo sposta la migrazione v4 di ``Config._migrate_by_version``.
    context_window_tokens: int = 131072
    context_block_limit: int | None = None
    # Vuota = non si manda: decide il provider. Dal 30/11/2026, prima 0.1. I
    # modelli che ragionano la ignorano o la rifiutano (Claude con il thinking,
    # gpt-5, o-series), e su quelli che la usano 0.1 rendeva le risposte piu
    # piatte senza renderle piu giuste: i fornitori consigliano il loro default
    # per l'uso agentico. Chi la vuole la mette qui o in un preset; la sposta
    # dal vecchio 0.1 la migrazione v7 di ``Config._migrate_by_version``.
    temperature: float | None = None
    # Esplicito invece di lasciare il default del provider: un reasoning model a
    # briglia sciolta consuma tutto il budget di output in ragionamento su un
    # compito aperto. "medium" limita il thinking senza appiattirlo.
    reasoning_effort: str | None = "medium"
    # Il ragionamento della sola Jenny, l'agente principale; ``None`` vuol dire
    # «come ``reasoning_effort``». Gli aiutanti e Dream restano
    # su quello. Basso perche' delega: il lavoro che vuole pensiero lo fa
    # l'aiutante, e lei sceglie a chi darlo e riassume. Misurato il 28/10/2026
    # sul s22 (stesse tre richieste di app): da 16/10/12 s a 9/8/6 s prima che
    # l'aiutante parta. Vale solo nei turni in cui puo' delegare e non scrive un
    # piano, e mai col ragionamento di tutti spento; un preset che sceglie il
    # suo ``reasoning_effort`` vale anche per lei (tutto in
    # ``AgentLoop._turn_reasoning_effort``). Campo nuovo: chi aggiorna lo
    # riceve dal default, senza migrazione.
    main_reasoning_effort: str | None = "low"
    max_tool_iterations: int = 200
    # L'agente principale delega: tre slot reggono due lavori lunghi piu il
    # lavoro breve. Uno slot resta sempre riservato ai job quick (vedi
    # ``SubagentManager._check_capacity``), altrimenti i long-running saturano il
    # pool e non c'e piu modo di rispondere all'utente. Tre e non cinque perche
    # ogni slot e una richiesta LLM in volo da un telefono: oltre non e la CPU a
    # cedere ma il rate limit del provider e la batteria.
    #
    # Alzare questo default NON basta per chi aggiorna: ``loader.py`` serializza
    # il config *includendo i default*, quindi ogni installazione esistente porta
    # il vecchio valore scritto nel file. Se lo cambi, aggiungi una migrazione in
    # ``Config._migrate_by_version`` e alza ``CURRENT_CONFIG_VERSION``.
    max_concurrent_subagents: int = Field(default=3, ge=1)
    # Modello, finestra e passi degli aiutanti, per tutti e per mestiere. Vuoto
    # di default: chi aggiorna non vede cambiare niente finché non sceglie.
    helpers: HelpersConfig = Field(default_factory=HelpersConfig)
    # Modalita orchestratore: l'agente principale carica il registry con lo scope
    # "orchestrator" invece di "core" — delega il lavoro pesante ai subagent e
    # perde i tool che gonfiano la sessione dell'utente (python_exec, scrittura,
    # patch, download, web, exec_session, search), tenendo solo lettura e
    # controllo. Acceso di default perche e il comportamento voluto; resta un
    # flag perche cambia in modo sostanziale cio che Jenny puo fare da sola e
    # l'utente gira su un solo telefono, senza altro modo per tornare indietro.
    orchestrator_mode: bool = Field(
        default=True,
        validation_alias=AliasChoices("orchestratorMode", "orchestrator_mode"),
        serialization_alias="orchestratorMode",
    )
    # Watchdog di stallo: oltre questa soglia senza progresso il subagent viene
    # marcato ``stalled``. Marcatura sola, mai cancellazione: rilanciare e una
    # decisione dell'utente o dell'orchestratore.
    subagent_stall_threshold_seconds: int = Field(default=180, ge=10)
    # Errori tool recuperabili che un subagent puo commettere prima di arrendersi.
    # Zero = il vecchio comportamento, in cui il primo risultato che iniziava per
    # "Error" uccideva il subagent: un ``offset`` indovinato male buttava via un
    # lavoro finito. La contabilita (consecutivi, totali, boundary di sicurezza)
    # sta in ``jenny/agent/tool_execution.py::ToolErrorBudget``.
    subagent_tool_error_budget: int = Field(default=3, ge=0)
    max_tool_result_chars: int = 16000
    provider_retry_mode: Literal["standard", "persistent"] = "standard"
    tool_hint_max_length: int = Field(default=40, ge=20, le=500)
    # Stringa vuota = auto: timezone del dispositivo su Android, altrimenti
    # UTC. Risolta una volta per load in ``loader._resolve_default_timezone``.
    timezone: str = ""
    bot_name: str = "Jenny"
    bot_icon: str = "✿"
    # Il modello del moderatore (``jenny/security/moderator.py``): vuoto = quello
    # della chat. Uno più economico dello stesso fornitore basta: risponde una riga.
    moderator_model: str = ""
    language: str = "it"
    tool_choice: Literal["auto", "any", "none", "required"] = Field(
        default="auto",
        validation_alias=AliasChoices("toolChoice", "tool_choice"),
    )
    disabled_skills: list[str] = Field(default_factory=list)
    session_ttl_minutes: int = Field(
        default=15,
        ge=0,
        validation_alias=AliasChoices("idleCompactAfterMinutes"),
        serialization_alias="idleCompactAfterMinutes",
    )
    max_messages: int = Field(default=120, ge=0)
    consolidation_ratio: float = Field(default=0.5, ge=0.1, le=0.95)
    # La stima dei token che conta ogni campo dei messaggi (ragionamenti,
    # chiamate ai tool), non solo il testo: v. ``utils/helpers.py``. Spenta,
    # torna la stima di prima del 07/10/2026, che non faceva mai scattare la
    # compattazione. Esiste per tornare indietro sul telefono senza una release.
    honest_context_estimate: bool = Field(
        default=True,
        validation_alias=AliasChoices("honestContextEstimate", "honest_context_estimate"),
        serialization_alias="honestContextEstimate",
    )
    dream: DreamConfig = Field(default_factory=DreamConfig)
    model_preset: str | None = Field(
        default=None,
        validation_alias=AliasChoices("modelPreset", "model_preset"),
    )
    # L'umore della mascotte: dopo ogni turno WebUI la faccia si legge dagli
    # emoji della risposta (``jenny/session/mascot_mood.py``), senza nessuna
    # richiesta al modello. Letto al momento della chiamata, quindi un cambio
    # vale dal turno dopo senza riavvio.
    # ``mascotMoodModelPreset`` non c'e' piu' dal 24/09/2026, con la richiesta
    # che serviva: un config che lo porta ancora non si rompe — qui si ignora, e
    # sta in ``loader.RETIRED_KEY_PATHS``, quindi la prossima scrittura di
    # ``store.mutate`` lo toglie dal file invece di conservarlo.
    mascot_mood: bool = Field(
        default=True,
        validation_alias=AliasChoices("mascotMood", "mascot_mood"),
        serialization_alias="mascotMood",
    )


class AgentsConfig(Base):
    """Agent configuration."""

    defaults: AgentDefaults = Field(default_factory=AgentDefaults)


class ProviderConfig(Base):
    """LLM provider configured by the user."""

    name: str
    format: Literal["openai_compat", "anthropic"]
    api_key: str | None = Field(default=None, repr=False)
    api_base: str | None = None
    # Percorso di un PEM di cui fidarsi *in piu'* del bundle di default, per chi
    # ha un server con certificato firmato da una CA propria (lo store dei
    # certificati di Android non c'entra: il runtime Python nell'APK ha il suo).
    # Relativo = dentro il workspace. Non e' un segreto, a differenza di
    # ``api_key``, quindi niente ``repr=False``: e' un percorso a un certificato
    # pubblico. Semantica e casi d'errore: ``jenny/providers/tls.py``.
    ca_bundle: str | None = None
    extra_headers: dict[str, str] | None = None
    extra_body: dict[str, Any] | None = None
    extra_query: dict[str, str] | None = None
    api_type: Literal["auto", "chat_completions", "responses"] = "auto"


class ProvidersConfig(Base):
    """User-defined LLM providers."""

    providers: list[ProviderConfig] = Field(default_factory=list)
    default: str | None = None


# ── Le pagine della casa ────────────────────────────────────────────────────

#: Di che specie puo' essere una pagina: **un posto dove si sta**.
#:
#: * ``app`` — una Jenny App, ``ref`` e' il suo slug;
#: * ``conversation`` — un quaderno, ``ref`` e' ``project:<nome>``. E' una
#:   **scorciatoia**, non una seconda chat: arrivarci cambia la conversazione
#:   dell'unica chat che c'e', e lo scorrimento lo traveste da pagina.
#:
#: Le assenze sono decise, non dimenticate:
#:
#: * **il cassetto delle app** come pagina *appendibile* — dal 23/09/2026 e'
#:   una delle :data:`FIXED_PAGES`, che ci sono sempre e non si appendono;
#: * **le stanze** — backup, aggiornamenti, modello: posti dove si *va* a
#:   sbrigare una cosa e si esce. Ci sono state dal 22 al 23/09/2026 e sono
#:   uscite per decisione dell'utente — «mettere per esteso le impostazioni
#:   non ha alcun senso» — portandosi via il pezzo piu' fragile della casa, il
#:   prestito di un elemento del guscio a una pagina. Un ``config.json`` che ne
#:   ha ancora una non si rompe: v. ``HomeConfig._drawable_pages``.
#:
#: Stanno qui e non solo nel client perche' cosi' la regola vale anche per un
#: `config.json` scritto a mano: una pagina che il prodotto non sa disegnare
#: non deve poter esistere nel file.
PAGE_KINDS = ("app", "conversation")

#: Quante se ne possono aggiungere, oltre alle :data:`FIXED_PAGES`. Non e'
#: una limitazione tecnica: oltre questa soglia i nomi della fila in alto non
#: ci stanno piu' nemmeno scorrendo, e attraversarle diventa un viaggio.
MAX_PAGES = 8

#: Le pagine che ci sono sempre, nell'ordine in cui le trova chi non ha mai
#: spostato niente: il cassetto, la chat, i quaderni, le impostazioni.
#: **Si spostano, non si tolgono**: una
#: casa senza la pagina Impostazioni non avrebbe piu' una strada per tornarci.
#: Sono id riservati in :attr:`HomeConfig.order`, e nessuna schermata puo'
#: portarne uno.
FIXED_PAGES = ("app", "chat", "notebooks", "settings")


def normalize_order(order: Any, page_ids: list[str]) -> list[str]:
    """L'ordine delle pagine reso coerente con quel che c'e', **senza rifiutare**.

    Toglie gli id che non sono ne' fissi ne' di una schermata, e i doppioni;
    rimette in fondo le fisse che mancano; mette le schermate che mancano
    **subito dopo la chat**, che e' dove stavano prima che l'ordine esistesse.
    Un ordine vuoto e' l'ordine di chi non ha mai spostato niente.

    Tollerante di proposito: qui un errore costa l'intero file (v.
    :meth:`HomeConfig._drawable_pages`), e un ordine con un id orfano — una
    pagina appena staccata — e' uno stato normale, non un file rotto. La
    severita' sta nella rotta, che un ordine storto lo rifiuta con un 400.
    """
    valid = set(FIXED_PAGES) | set(page_ids)
    seen: list[str] = []
    for entry in order if isinstance(order, list) else []:
        if isinstance(entry, str) and entry in valid and entry not in seen:
            seen.append(entry)
    if not seen:
        return ["app", "chat", *page_ids, "notebooks", "settings"]
    seen.extend(f for f in FIXED_PAGES if f not in seen)
    missing = [i for i in page_ids if i not in seen]
    after_chat = seen.index("chat") + 1
    return seen[:after_chat] + missing + seen[after_chat:]


def _valid_notebook(ref: Any) -> None:
    """Una pagina conversazione punta a un **quaderno**, e a uno che si apre.

    Solo quaderni: la conversazione personale ha gia' la sua pagina, la chat, e l'utente
    ha chiesto «le chat quaderni». La regola sul nome e' quella di
    ``session/keys.py``, che e' chi la applica a ogni messaggio in arrivo:
    una seconda copia qui divergerebbe in silenzio.

    Qui nello schema e non nella rotta, come la regola sulle specie: cosi' un
    ``config.json`` scritto a mano non mette in casa una chiave che il gateway
    rifiuterebbe al primo messaggio. L'import e' pigro perche' il pacchetto
    ``jenny.session`` tira dentro il gestore delle sessioni, che legge la
    configurazione.
    """
    from jenny.session.keys import PROJECT_SESSION_PREFIX, is_valid_project_name, project_name

    if not isinstance(ref, str) or not ref.startswith(PROJECT_SESSION_PREFIX):
        raise ValueError(
            f"a conversation page needs a notebook ({PROJECT_SESSION_PREFIX}<name>), "
            f"not {ref!r}"
        )
    name = project_name(ref)
    if not is_valid_project_name(name):
        raise ValueError(f"invalid notebook name: {name!r}")


#: Com'e' fatto l'id di una pagina: il client lo genera come ``p`` piu' l'ora in
#: base 36, quindi lettere, cifre, ``-`` e ``_`` bastano e avanzano. Il tetto
#: tiene fuori un id che nel file e nella fila non avrebbe senso.
_PAGE_ID_RE = re.compile(r"\A[A-Za-z0-9_-]{1,64}\Z")


def _valid_app_slug(ref: Any) -> None:
    """Una pagina app punta a uno slug che una Jenny App potrebbe avere.

    Le regole sono quelle di :mod:`jenny.apps.manifest`, chi decide cos'e' uno
    slug: una seconda copia qui divergerebbe in silenzio. L'app puo' non
    esistere (la pagina si disegna «non c'e' piu'»); lo slug deve essere uno slug.
    """
    from jenny.apps.manifest import MAX_SLUG_LEN, SLUG_RE

    if not isinstance(ref, str) or len(ref) > MAX_SLUG_LEN or not SLUG_RE.match(ref):
        raise ValueError(f"an app page needs an app slug, not {ref!r}")


class HomePageConfig(Base):
    """Una pagina di casa: di che specie e', e cosa ci sta dentro.

    Si chiama ``HomePageConfig``, e non solo «page», perche' nella casa le pagine
    sono due cose diverse: queste sono le pagine **della casa** (il JS le tiene in
    ``HomePages``, `home-pages.js`), quelle di un *quaderno* sono le pagine della sua
    wiki. Fino al 25/09/2026 si chiamavano «schermata» e
    «pagina», e le due parole in due lingue non bastavano a tenerle distinte.
    """

    id: str
    kind: str
    #: Lo slug dell'app, o la chiave di sessione del quaderno.
    ref: str

    @model_validator(mode="before")
    @classmethod
    def _known_kind(cls, data: Any) -> Any:
        if isinstance(data, dict):
            kind = data.get("kind")
            if kind is not None and kind not in PAGE_KINDS:
                raise ValueError(
                    f"unknown page kind: {kind!r} "
                    f"(the only ones are {', '.join(PAGE_KINDS)})"
                )
            if kind == "conversation":
                _valid_notebook(data.get("ref"))
            if kind == "app":
                _valid_app_slug(data.get("ref"))
            ident = data.get("id")
            if ident is not None and (
                not isinstance(ident, str) or not _PAGE_ID_RE.match(ident)
            ):
                raise ValueError(f"invalid page id: {ident!r}")
        return data


# Le righe di ``home.pages`` gia' segnalate in questo processo. Il validatore
# le scarta dal modello ma non dal file — il loader legge e basta, ogni scrittura
# passa da ``store.mutate`` — e ``load_config()`` non ha cache: senza questo la
# stessa riga storta tornava nel log a ogni lettura, piu' volte per turno, finche'
# qualcos'altro non riscriveva la config.
_DROPPED_PAGES_WARNED: set[str] = set()


def _warn_dropped_page(reason: str, row: Any) -> None:
    """Un avviso per riga scartata per avvio, poi silenzio."""
    key = f"{reason}|{row!r}"
    if key in _DROPPED_PAGES_WARNED:
        return
    _DROPPED_PAGES_WARNED.add(key)
    logger.warning("home page dropped ({}): {!r}", reason, row)


#: Quante app si possono nascondere: un tetto largo, che tiene piccolo il file.
MAX_HIDDEN_APPS = 500
_PACKAGE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$")


def clean_hidden_apps(raw: Any) -> list[str]:
    """I pacchetti validi di *raw*, senza doppioni e nell'ordine dato."""
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        if isinstance(item, str) and is_package_name(item) and item not in out:
            out.append(item)
        if len(out) >= MAX_HIDDEN_APPS:
            break
    return out


def is_package_name(value: str) -> bool:
    """Ha la forma di un nome di pacchetto Android (``com.esempio.app``)?"""
    return len(value) <= 255 and _PACKAGE_RE.match(value) is not None


class HomeConfig(Base):
    """Quel che la casa ricorda fra un avvio e l'altro.

    **Perche' qui e non in `localStorage`.** Sono la schermata iniziale del
    telefono: perderle a un ripristino o a una reinstallazione sarebbe la
    sorpresa peggiore, e `localStorage` non entra nel backup cifrato. Il prezzo
    e' una rotta in piu'; il guadagno e' che le pagine seguono l'utente come
    tutto il resto.

    **Due elenchi, non uno.** ``pages`` sono le pagine *aggiunte* — cosa
    c'e' dentro ciascuna. ``order`` e' **dove sta ogni pagina**, le fisse
    comprese: la chat non e' piu' la pagina 0 e si sposta come le altre (dal
    23/09/2026). Le fisse non stanno in
    ``pages`` perche' non hanno niente da ricordare oltre al posto, e un
    file che le potesse elencare le potrebbe anche togliere.
    """

    pages: list[HomePageConfig] = Field(default_factory=list)
    #: Gli id delle pagine nell'ordine in cui si vedono: :data:`FIXED_PAGES`
    #: e gli ``id`` delle schermate. Normalizzato a ogni lettura
    #: (:func:`normalize_order`), quindi vuoto vuol dire «mai spostato niente».
    order: list[str] = Field(default_factory=list)
    #: I pacchetti Android nascosti dal cassetto (``hiddenApps``): non compaiono
    #: nella lista ne' fra le suggerite, e tornano solo a chi ne scrive il nome
    #: per intero. Si scrive col comando ``home.apps.hide``. Riguardano solo il
    #: cassetto: l'elenco delle app per l'uso del telefono le mostra tutte.
    hidden_apps: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _drawable_pages(cls, data: Any) -> Any:
        """Una pagina che non si puo' disegnare esce dal file, non se lo porta via.

        **Qui un errore costa l'intero file.** Il loader davanti a un
        ``config.json`` che non valida prova il ``.bak`` — che ha la stessa
        pagina — e poi **parte dai default** (``loader.py::_load_with_recovery``):
        chi aveva una pagina storta si ritroverebbe senza provider e senza chiavi,
        per una pagina. E una pagina storta non richiede un file scritto a mano:
        basta un backup di una versione piu' nuova, con una specie che questa non
        conosce, ripristinato su questa.

        Quindi le righe si vagliano **prima** della validazione, una per una, con
        le regole della rotta: esce una specie sconosciuta, un quaderno che non si
        aprirebbe, una riga a cui manca un campo, un id doppio o riservato, e
        quel che supera :data:`MAX_PAGES` — e, dal 25/09/2026, uno slug d'app o
        un id che non hanno la forma giusta. La regola che conta resta vera —
        in casa non entra una pagina che il prodotto non sa disegnare — ma costa
        la pagina e non il resto. Le stanze del 22-23/09/2026 escono in silenzio
        (erano pagine vere, e l'uscita e' decisa); tutto il resto con un avviso.

        Chi *scrive* non passa di qui: il comando ``home.pages.set`` valida
        ogni riga come :class:`HomePageConfig` e rifiuta con ``bad_request``.
        """
        if not isinstance(data, dict) or "pages" not in data:
            return data
        raw = data["pages"]
        if not isinstance(raw, list):
            _warn_dropped_page("home.pages is not a list", raw)
            return {**data, "pages": []}
        remaining: list[Any] = []
        seen: set[str] = set()
        for row in raw:
            # ``room``, la specie ritirata il 23/09/2026: esce in silenzio come prima.
            if isinstance(row, dict) and row.get("kind") == "room":
                continue
            try:
                page = (
                    row if isinstance(row, HomePageConfig)
                    else HomePageConfig.model_validate(row)
                )
            except Exception as exc:  # noqa: BLE001 — qualunque rifiuto costa solo la riga
                _warn_dropped_page(str(exc), row)
                continue
            if page.id in seen or page.id in FIXED_PAGES:
                _warn_dropped_page("duplicate or reserved id", row)
                continue
            if len(remaining) >= MAX_PAGES:
                _warn_dropped_page(f"more than {MAX_PAGES} pages", row)
                continue
            seen.add(page.id)
            # La pagina gia' validata, non la riga grezza: il campo accetta
            # un'istanza cosi' com'e', e la riga non si rivalida una seconda volta.
            remaining.append(page)
        return {**data, "pages": remaining}

    @model_validator(mode="before")
    @classmethod
    def _raw_order(cls, data: Any) -> Any:
        """Un ``order`` che non e' un elenco di stringhe si pulisce, non si rifiuta.

        Il tipo del campo lo rifiuterebbe prima di :func:`normalize_order`, e un
        rifiuto qui costa l'intero file come per le stanze (v. sopra).
        """
        if not isinstance(data, dict) or "order" not in data:
            return data
        raw = data["order"]
        clean = [v for v in raw if isinstance(v, str)] if isinstance(raw, list) else []
        if clean == raw:
            return data
        return {**data, "order": clean}

    @model_validator(mode="before")
    @classmethod
    def _clean_hidden_apps(cls, data: Any) -> Any:
        """Le app nascoste si puliscono, non si rifiutano: come per le pagine,
        un rifiuto qui costerebbe l'intero file. Esce cio' che non ha la forma
        di un pacchetto, i doppioni e cio' che supera :data:`MAX_HIDDEN_APPS`."""
        if not isinstance(data, dict):
            return data
        key = "hiddenApps" if "hiddenApps" in data else "hidden_apps"
        if key not in data:
            return data
        raw = data[key]
        clean = clean_hidden_apps(raw)
        if clean == raw:
            return data
        return {**data, key: clean}

    @model_validator(mode="after")
    def _consistent_order(self) -> "HomeConfig":
        # Tetto, id doppi e riservati li ha gia' tolti ``_drawable_pages``:
        # qui resta da mettere d'accordo l'ordine con le pagine rimaste.
        self.order = normalize_order(self.order, [s.id for s in self.pages])
        return self


class RemoteAccessConfig(Base):
    """Jenny raggiungibile dagli altri dispositivi del tailnet (``gateway.remoteAccess``).

    Spento di default. ``key`` è la chiave del link che si apre da fuori, ed è
    **un'altra** rispetto a ``websocket.token_issue_secret``: vale solo sul
    secondo ascoltatore (``channels.ws_remote``), quindi cambiarla scollega gli
    altri dispositivi senza toccare la WebView del telefono, che continua con la
    sua. Vuota finché l'utente non accende l'opzione la prima volta.
    """

    enabled: bool = False
    key: str = ""


class PeerConfig(Base):
    """Un'altra Jenny dell'utente, abbinata a questa (``peers.peers``).

    Qui sta solo quello che non è segreto: il segreto condiviso vive fuori dal
    workspace (``jenny.peers.store``), quindi non viaggia negli snapshot e un
    telefono ripristinato trova l'abbinamento «da rifare» invece di un segreto
    copiato su due telefoni.

    ``host`` è il nome MagicDNS dell'altro telefono e ``ip`` il suo ``100.x``:
    si prova il nome e, se non risolve, l'indirizzo.
    """

    id: str
    name: str
    host: str = ""
    ip: str = ""
    port: int = Field(default=18790, ge=1, le=65535)
    # Cosa può fare *l'altra* su questa Jenny: lo decide chi riceve.
    # ``can_ask``: domande, a cui si risponde con un turno in sola lettura.
    can_ask: bool = True
    # ``send_files``: le risposte a quella Jenny possono portare file. Spento
    # di default: è il punto in cui un documento lascia questo telefono.
    send_files: bool = False
    # ``act``: le richieste di *fare* di quella Jenny (``jenny.peers.acting``).
    # ``off`` le rifiuta; ``confirm`` le fa, ma ciò che manderebbe fuori dal
    # telefono (una pagina da aprire, la rete dal codice) aspetta un «Consenti»
    # dell'utente di qui; ``free`` fa tutto senza chiedere. Spento di default.
    act: Literal["off", "confirm", "free"] = "off"
    # ``phone_confirm``: quando quella Jenny chiede di usare questo telefono
    # (le mani, ``jenny.phone``), la domanda «sto per usare Gmail, ok?» può
    # avere risposta dal *suo* telefono, dove sta l'utente
    # (``jenny.peers.phone_consent``). Spento di default: senza, risponde solo
    # chi ha in mano questo telefono.
    phone_confirm: bool = False
    # ``line``: quella Jenny può **passare la linea** qui (``jenny.peers.line``):
    # l'utente, dal suo telefono, scrive direttamente a questa Jenny, con i
    # poteri che avrebbe scrivendole da qui. Spento di default: chi ha in mano
    # l'altro telefono comanda anche questo.
    line: bool = False
    # ``line_trace``: alla chiusura di una linea questa Jenny manda all'altra
    # due righe su cosa si è detto e fatto. È l'unica cosa della conversazione
    # che esce da questo telefono; spento, di là resta solo «hai parlato con…».
    line_trace: bool = True
    # ``kind``: che cosa c'è dall'altra parte, come l'ha detto lei abbinandosi
    # (il campo ``agent`` del protocollo): ``jenny`` o ``opencode`` (le mani sul
    # Mac, il plugin ``opencode-jenny``). Testo libero e non ``Literal``: un
    # valore che questa versione non conosce non deve rendere illeggibile la
    # config, e chi lo legge lo riconduce a ``jenny`` (``jenny.peers.model.peer_kind``).
    kind: str = "jenny"


class PeerPermissionsUpdate(Base):
    """Il cambio di un permesso dalla stanza «Altre Jenny» (``peer.permissions``)."""

    can_ask: bool | None = None
    send_files: bool | None = None
    phone_confirm: bool | None = None
    line: bool | None = None
    line_trace: bool | None = None
    act: Literal["off", "confirm", "free"] | None = None


class PeersConfig(Base):
    """Le altre Jenny dell'utente, raggiunte direttamente sulla tailnet.

    Spento di default. Acceso, il secondo ascoltatore (``channels.ws_remote``)
    resta su anche con l'accesso remoto della WebView spento, ma risponde solo
    sul percorso ``/peer``, e lì solo a una Jenny abbinata.
    """

    enabled: bool = False
    peers: list[PeerConfig] = Field(default_factory=list)
    # Una domanda senza risposta dopo tante ore si dà per persa, e chi l'ha
    # fatta lo dice all'utente invece di aspettare per sempre.
    ask_ttl_hours: int = Field(default=24, ge=1, le=24 * 7)
    # Quante domande per ora una Jenny accetta da ciascuna altra: un tetto ai
    # giri e al costo, non una misura di cortesia.
    max_asks_per_hour: int = Field(default=30, ge=1, le=600)


class GatewayConfig(Base):
    """Gateway/server configuration."""

    host: str = "127.0.0.1"  # Safer default: local-only bind.
    port: int = 18790
    remote_access: RemoteAccessConfig = Field(default_factory=RemoteAccessConfig)


class ToolsConfig(Base):
    """Tools configuration.

    I tipi dei sub-config dei tool sono importati direttamente da
    ``config.tool_schemas`` (modulo leggero, nessun ciclo): niente più
    forward-ref / ``model_rebuild`` / risoluzione lazy.
    """

    android_web: AndroidWebToolsConfig = Field(
        default_factory=AndroidWebToolsConfig,
        validation_alias=AliasChoices("androidWeb", "android_web"),
    )
    phone: PhoneConfig = Field(default_factory=PhoneConfig)
    python_exec: PythonExecConfig = Field(
        default_factory=PythonExecConfig,
        validation_alias=AliasChoices("pythonExec", "python_exec"),
    )
    file: FileToolsConfig = Field(default_factory=FileToolsConfig)
    location: LocationConfig = Field(default_factory=LocationConfig)
    my: MyToolConfig = Field(default_factory=MyToolConfig)
    introspect: IntrospectToolConfig = Field(default_factory=IntrospectToolConfig)
    diagnostics: DiagnosticsToolConfig = Field(default_factory=DiagnosticsToolConfig)
    ssh: SshConfig = Field(default_factory=SshConfig)
    # NB: canonical home = ``Config.security`` (SecurityConfig). Questo campo
    # resta su ToolsConfig come **mirror** sincronizzato (il tool-layer lo legge
    # via ``ctx.config.restrict_to_workspace``); il validator di ``Config`` lo
    # tiene allineato a ``security``. Non impostarlo a mano: usare ``security``.
    restrict_to_workspace: bool = True


class SecurityConfig(Base):
    """Policy di sicurezza a livello top-level (fonte canonica).

    ``restrict_to_workspace``: mantiene l'accesso dei tool dentro il workspace.
    ``ssrf_whitelist``: CIDR esentati dal blocco SSRF (es. ``["100.64.0.0/10"]``
    per Tailscale). Retro-compat: se un vecchio ``config.json`` porta questi campi
    sotto ``tools`` e non c'è ``security``, il validator di ``Config`` li migra qui.
    """

    restrict_to_workspace: bool = True
    ssrf_whitelist: list[str] = Field(default_factory=list)
    # Il nome che l'utente ha dato a un indirizzo di ``ssrf_whitelist`` («NAS»,
    # «Home Assistant»), per l'officina. Solo da mostrare: a decidere cosa si
    # raggiunge resta l'elenco qui sopra.
    ssrf_names: dict[str, str] = Field(default_factory=dict)


# Modalità ammesse per ``PowerConfig.keep_awake``. Fuori da queste tre si
# ricade su ``DEFAULT_KEEP_AWAKE``: un valore scritto male non deve impedire
# l'avvio del gateway.
KEEP_AWAKE_MODES = ("off", "turns", "always")
DEFAULT_KEEP_AWAKE = "turns"


class PowerConfig(Base):
    """Gestione dell'alimentazione: wakelock e risvegli programmati (anti-doze).

    Perché esiste: un foreground service **non** tiene un wakelock sulla CPU.
    Tiene vivo il processo, non il processore. A schermo spento il device entra
    in suspend e i timer asyncio non scattano: il loop del gateway resta fermo
    ovunque si trovi, i cron slittano di minuti o ore e da fuori sembra che
    Jenny si sia piantata. Solo un ``PARTIAL_WAKE_LOCK`` impedisce la sospensione
    della CPU, e i risvegli puntuali richiedono un alarm dell'OS.

    ``keep_awake`` sceglie quanto in là spingersi:

    * ``"turns"`` (default) — il wakelock viene preso **solo** attorno al lavoro
      vero (un turno dell'agente, un job cron, una sessione SSH) e rilasciato
      subito dopo. È il compromesso: la CPU resta sveglia quando serve, il
      telefono dorme il resto del tempo.
    * ``"always"`` — wakelock tenuto per tutta la vita del servizio. Da usare a
      telefono in carica: la batteria non regge un lock permanente.
    * ``"off"`` — comportamento pre-0.6.6, nessun wakelock. Resta disponibile
      come via di fuga se il lock dovesse creare problemi su un device.

    ``wakelock_rotate_min`` ruota il lock (release + acquire) per non farlo
    invecchiare indefinitamente; 0 disattiva la rotazione. Il watchdog misura il
    ritardo reale del loop e ``gap_warning_min`` è la soglia oltre la quale un
    buco di attività va segnalato invece di passare inosservato.
    """

    keep_awake: str = Field(
        default=DEFAULT_KEEP_AWAKE,
        validation_alias=AliasChoices("keepAwake", "keep_awake"),
        serialization_alias="keepAwake",
    )
    # 0 = nessuna rotazione. Il tetto a 4 ore evita che una config assurda
    # trasformi la "rotazione" in "mai".
    wakelock_rotate_min: int = Field(
        default=50,
        ge=0,
        le=240,
        validation_alias=AliasChoices("wakelockRotateMin", "wakelock_rotate_min"),
        serialization_alias="wakelockRotateMin",
    )
    watchdog_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices("watchdogEnabled", "watchdog_enabled"),
        serialization_alias="watchdogEnabled",
    )
    watchdog_interval_min: int = Field(
        default=15,
        ge=5,
        le=120,
        validation_alias=AliasChoices("watchdogIntervalMin", "watchdog_interval_min"),
        serialization_alias="watchdogIntervalMin",
    )
    alarm_driven_cron: bool = Field(
        default=True,
        validation_alias=AliasChoices("alarmDrivenCron", "alarm_driven_cron"),
        serialization_alias="alarmDrivenCron",
    )
    alarm_clock_fallback: bool = Field(
        default=True,
        validation_alias=AliasChoices("alarmClockFallback", "alarm_clock_fallback"),
        serialization_alias="alarmClockFallback",
    )
    gap_warning_min: int = Field(
        default=60,
        ge=5,
        validation_alias=AliasChoices("gapWarningMin", "gap_warning_min"),
        serialization_alias="gapWarningMin",
    )

    @model_validator(mode="before")
    @classmethod
    def _coerce_keep_awake(cls, data: Any) -> Any:
        """Normalizza ``keep_awake`` e ricade su ``"turns"`` se non riconosciuto.

        Deliberatamente in ``mode="before"`` e non un ``field_validator``: qui il
        valore è ancora quello grezzo del file, quindi si intercetta anche un
        tipo sbagliato (``true``, ``null``, un numero) che la validazione del
        campo boccerebbe con un'eccezione. Un ``keep_awake`` scritto male è un
        refuso, non un motivo per non far partire il gateway.
        """
        if not isinstance(data, dict):
            return data
        for key in ("keepAwake", "keep_awake"):
            if key not in data:
                continue
            raw = data[key]
            mode = raw.strip().lower() if isinstance(raw, str) else ""
            if mode not in KEEP_AWAKE_MODES:
                logger.warning(
                    "Invalid power.keepAwake value {!r}; falling back to {!r}",
                    raw,
                    DEFAULT_KEEP_AWAKE,
                )
                mode = DEFAULT_KEEP_AWAKE
            if mode != raw:
                data = {**data, key: mode}
            break
        return data


class WikiConfig(Base):
    """Wiki configuration."""

    enabled: bool = True
    wikis_dir: str = "wikis"  # Relativo a workspace


class WorkspaceConfig(Base):
    """Workspace file management configuration."""

    enabled: bool = True
    max_file_size: int = 1_000_000  # 1MB
    allow_delete: bool = True
    allow_write: bool = True


class AppsConfig(Base):
    """Jenny Apps configuration (workspace apps with typed actions)."""

    enabled: bool = True
    http_timeout_s: float = Field(default=20.0, ge=1.0, le=120.0)
    max_collection_bytes: int = 5_000_000


class SnapshotConfig(Base):
    """Configurazione del versioning locale del workspace (snapshot + backup).

    Gli snapshot sono creati automaticamente dal runtime (debounce su quiete,
    checkpoint pre-Dream, shutdown, safety giornaliero) senza coinvolgere
    l'LLM. ``pbkdf2_iterations`` governa la derivazione chiave del backup
    cifrato esportato.
    """

    enabled: bool = True
    scan_interval_minutes: int = Field(default=5, ge=1)
    quiet_minutes: int = Field(default=10, ge=1)
    daily_safety_snapshot: bool = True
    retention_recent: int = Field(default=20, ge=1)
    retention_thin_after_days: int = Field(default=30, ge=1)
    # Orizzonte massimo della storia in giorni (0 = per sempre). Gli ultimi
    # ``retention_recent`` snapshot restano comunque protetti dall'orizzonte.
    retention_max_age_days: int = Field(default=0, ge=0)
    # Il tetto rispecchia MAX_KDF_ITERATIONS del formato container (crypto.py).
    pbkdf2_iterations: int = Field(default=600_000, ge=100_000, le=10_000_000)
    # Quando un backup cifrato è stato **salvato davvero**, in secondi epoch;
    # 0 = mai. Non lo sa il gateway: lui prepara il file cifrato in staging, e
    # se quel file finisca su disco lo decide il picker SAF, che risponde solo
    # al client (``window.jennyBackup.onExportDone``). Per questo lo scrive una
    # rotta che il client chiama a cose fatte, e per questo il campo si chiama
    # «esportato» e non «preparato»: sono due momenti diversi, e quello che
    # conta per chi legge «ultimo backup» è il secondo.
    last_export_at: float = Field(default=0.0, ge=0)
    # Unica fonte di verità: la costante del motore di snapshot (engine.py).
    exclude_globs: list[str] = Field(
        default_factory=lambda: list(DEFAULT_EXCLUDE_GLOBS)
    )


class UpdatesConfig(Base):
    """Controllo degli aggiornamenti in-app (manifest remoto + notifica in chat).

    ``enabled`` decide se il job periodico ``update_check`` viene registrato
    all'avvio **e** se ogni sua esecuzione fa qualcosa: il job registrato da un
    avvio precedente resta nello store del cron, quindi a spegnere davvero la
    rete è il controllo in ``CronDispatcher._run_update_check``.
    ``notify_in_chat`` decide invece se una versione nuova apre un messaggio in
    chat oppure resta solo visibile dove l'utente va a cercarla.

    Le ventiquattro ore di default non sono un compromesso di rete: sono la
    cadenza con cui ha senso *disturbare*. Il controllo costa una richiesta HTTP
    da qualche centinaio di byte, ma ogni suo esito positivo è un'interruzione.
    """

    enabled: bool = True
    # Unica fonte di verità: la costante di ``runtime/update_manifest.py``, un
    # modulo senza dipendenze proprio perché questo schema viene caricato da
    # ``config/bootstrap.py`` prima dell'event loop.
    manifest_url: str = DEFAULT_MANIFEST_URL
    check_interval_h: int = Field(default=24, ge=1, le=168)
    notify_in_chat: bool = True


class ShopConfig(Base):
    """La bottega in rete: da dove arriva la vetrina, e se ci si collega.

    ``enabled`` spento vuol dire **nessuna richiesta**, di nessun tipo, e la porta
    della pagina App sparisce. Nella casa non c'e' un interruttore: si cambia a
    mano, in ``config.json`` o dall'officina. Acceso, Jenny va in rete solo
    quando apri la bottega, quando installi o aggiorni, e una volta al giorno se
    hai preso almeno un pezzo (``jenny/store/remote.py``). ``url`` vuoto è la
    vetrina su GitHub Pages (``remote.DEFAULT_SHOP_URL``); si cambia solo per le prove.
    """

    enabled: bool = True
    url: str = ""


class FloatingConfig(Base):
    """Mascotte flottante: la finestra che sta sopra le altre app.

    ``enabled`` decide se la finestra esiste. Sta in config e non in
    ``localStorage`` come le altre preferenze della mascotte (visibilità,
    taglia, lato) per una ragione meccanica: a montarla è il
    ``GatewayService`` all'avvio, e un service non ha una WebView da cui leggere
    il ``localStorage``. Di riflesso si guadagna anche la datazione — lo store
    versiona ``config.json``, quindi *da quando* è accesa si misura invece di
    ricordarlo.

    Default spento, e non per prudenza generica: accenderla richiede
    ``SYSTEM_ALERT_WINDOW``, che l'utente concede da una schermata di sistema.
    Un default acceso sarebbe un interruttore che dichiara una finestra che il
    permesso non lascia aprire.

    ``reply_hold_s`` è quanto il fumetto resta a schermo dopo una risposta. Non
    è un tempo di lettura — chi ha appena scritto la domanda sta guardando — ma
    il tempo dopo il quale una risposta dimenticata a schermo diventa un
    ingombro sopra l'app di qualcun altro.
    """

    enabled: bool = False
    reply_hold_s: int = Field(default=20, ge=5, le=120)


class TelegramConfig(Base):
    """Configurazione del canale Telegram (bot personale).

    Stato derivato, nessuna enum persistita:
    disabled → token presente ma unpaired (``pairing_code`` attivo) → paired.
    Il ``pairing_code`` è persistito così il pairing sopravvive ai riavvii del
    processo (frequenti su Android) e viene azzerato al pairing riuscito.
    """

    enabled: bool = False
    bot_token: str | None = Field(default=None, repr=False)
    bot_username: str | None = None
    paired_chat_id: str | None = None
    paired_username: str | None = None
    pairing_code: str | None = Field(default=None, repr=False)
    poll_timeout_s: int = Field(default=50, ge=1, le=300)


class ModelPresetConfig(Base):
    """Named model preset configuration."""
    label: str | None = None
    provider: str | None = Field(default=None, validation_alias=AliasChoices("provider"))
    model: str | None = None
    max_tokens: int | None = None
    context_window_tokens: int | None = None
    temperature: float | None = None
    reasoning_effort: str | None = None


# Versione corrente dello schema del config. Alzala di uno ogni volta che
# aggiungi un ramo a ``Config._migrate_by_version``, mai altrimenti.
CURRENT_CONFIG_VERSION = 7

# Migrazioni gia annunciate in questo processo. Solo per il log: la migrazione
# resta idempotente e rigira a ogni parse finche il file non viene riscritto (lo
# fa ``store.persist_schema_migrations`` all'avvio), ma il config viene letto piu
# volte per boot e una riga per lettura e rumore, non informazione.
_ANNOUNCED_MIGRATIONS: set[int] = set()


def _whole_config_version(raw: Any) -> int | None:
    """*raw* come versione dello schema: un intero non negativo, o ``None``.

    Oltre all'intero vero, le sue forme innocue: ``3.0`` (un float intero) e
    ``"3"`` (cifre in una stringa, spazi attorno ammessi). Non ``true``, che per
    Python e' un 1 ma nel file e' un'altra cosa, non ``2.5`` ne' un infinito
    (``1e400``), e non una stringa di cifre lunga oltre ogni versione possibile:
    ``int()`` su migliaia di cifre solleva, fuori dal recupero del loader.
    """
    if type(raw) is int:
        return raw if raw >= 0 else None
    if type(raw) is float:
        return int(raw) if math.isfinite(raw) and raw >= 0 and raw.is_integer() else None
    if isinstance(raw, str):
        text = raw.strip()
        if text.isascii() and text.isdigit() and len(text) <= 9:
            return int(text)
    return None


class Config(BaseSettings):
    """Root configuration for jenny."""

    # Versione dello *schema* del file, non della app. Serve a una sola cosa:
    # distinguere "questo valore e una scelta dell'utente" da "questo valore e un
    # vecchio default rimasto scritto nel file". Senza il contatore la differenza
    # e indecidibile, perche ``loader.py`` serializza includendo i default: un
    # config scritto quando il default era X porta X per sempre, e alzare il
    # default nello schema non raggiunge nessuno di quelli che aggiornano.
    #
    # Assente (installazioni pre-versioning) => 0, cosi le migrazioni girano.
    # Dopo il parse viene sempre riportata a ``CURRENT_CONFIG_VERSION``, e la
    # prima scrittura ordinaria del config la persiste: da quel momento i valori
    # nel file *sono* scelte, e nessuna migrazione li tocca piu.
    config_version: int = Field(
        default=0,
        ge=0,
        validation_alias=AliasChoices("configVersion", "config_version"),
        serialization_alias="configVersion",
    )
    agents: AgentsConfig = Field(default_factory=AgentsConfig)
    # Allegati non-immagine: di default vengono solo referenziati per path
    # (salvati in ``uploads/``) e letti on-demand dall'agente coi suoi tool,
    # senza iniettarne il testo nel contesto a ogni turno. Impostare a ``True``
    # per estrarre e inlinare subito il testo di PDF/documenti.
    extract_document_text: bool = Field(
        default=False,
        # La grafia della documentazione. Senza l'alias ``extractDocumentText``
        # finiva tra le chiavi ignote e l'impostazione non aveva effetto.
        validation_alias=AliasChoices("extractDocumentText", "extract_document_text"),
        serialization_alias="extractDocumentText",
    )
    websocket: dict[str, Any] = Field(default_factory=dict)
    telegram: TelegramConfig = Field(default_factory=TelegramConfig)
    providers: ProvidersConfig = Field(default_factory=ProvidersConfig)
    gateway: GatewayConfig = Field(default_factory=GatewayConfig)
    peers: PeersConfig = Field(default_factory=PeersConfig)
    tools: ToolsConfig = Field(default_factory=ToolsConfig)
    security: SecurityConfig = Field(default_factory=SecurityConfig)
    power: PowerConfig = Field(default_factory=PowerConfig)
    wiki: WikiConfig = Field(default_factory=WikiConfig)
    workspace: WorkspaceConfig = Field(default_factory=WorkspaceConfig)
    apps: AppsConfig = Field(default_factory=AppsConfig)
    snapshots: SnapshotConfig = Field(default_factory=SnapshotConfig)
    updates: UpdatesConfig = Field(default_factory=UpdatesConfig)
    shop: ShopConfig = Field(default_factory=ShopConfig)
    floating: FloatingConfig = Field(default_factory=FloatingConfig)
    home: HomeConfig = Field(default_factory=HomeConfig)
    model_presets: dict[str, ModelPresetConfig] = Field(
        default_factory=dict,
        validation_alias=AliasChoices("modelPresets", "model_presets"),
        # La grafia che documentazione e utenti scrivono. Senza, il dump usava
        # ``model_presets`` e un ``modelPresets`` scritto a mano restava accanto
        # come chiave «ignota», vincendo a ogni lettura sulle modifiche dalla UI.
        serialization_alias="modelPresets",
    )
    # Le impostazioni delle estensioni impacchettate solo in alcune build
    # (``jenny/extensions.py``): una sezione per nome, che il core non legge.
    # Sta qui e non in un file loro perché così passa da ``mutate`` e viaggia
    # negli snapshot come il resto. Le chiavi interne restano come le scrive
    # l'estensione: un dict senza modelli dentro non viene camelizzato.
    extensions: dict[str, dict[str, Any]] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _migrate_by_version(cls, data: Any) -> Any:
        """Migrazioni una-tantum sui valori, guidate da ``config_version``.

        Ogni migrazione e condizionata *anche* sul valore vecchio esatto: chi ha
        gia il valore nuovo non viene toccato, e la migrazione resta idempotente
        se il file non fa in tempo a essere riscritto prima del boot successivo.

        Costo accettato consapevolmente: un utente che avesse scelto a mano
        esattamente il vecchio default viene comunque spostato, una volta sola e
        con un log a WARNING. Il contrario — lasciare spenta la concorrenza a
        tutti quelli che aggiornano — e peggio e silenzioso.
        """
        if not isinstance(data, dict):
            return data
        raw_version = data.get("configVersion", data.get("config_version", 0))
        version = _whole_config_version(raw_version)
        if version is not None:
            if type(raw_version) is not int:
                # ``"3"`` o ``3.0`` sono la versione 3 scritta in un'altra forma:
                # valevano 0, e la migrazione v1 riportava a 3 un
                # ``maxConcurrentSubagents: 1`` scelto dopo lo stamp. Si passa al
                # campo l'intero, che il campo accetta.
                data = {k: v for k, v in data.items() if k != "config_version"}
                data["configVersion"] = version
        else:
            # Versione illeggibile (file toccato a mano): la trattiamo come 0 e la
            # riscriviamo sanificata, invece di far fallire la validazione del
            # campo e mandare in quarantena un config per il resto valido. Solo un
            # intero vero: ``int()`` accettava ``2.5``, ``"3"`` e ``true`` e poi il
            # campo li rifiutava (il file intero ai default), e su ``1e400`` — che
            # per ``json`` e' infinito — sollevava ``OverflowError`` fuori dal
            # recupero del loader: un gateway che non ripartiva piu'.
            logger.warning(
                "Config version {!r} is not a non-negative integer; treating it as 0",
                raw_version,
            )
            version = 0
            data = {k: v for k, v in data.items() if k != "config_version"}
            data["configVersion"] = 0
        if version >= CURRENT_CONFIG_VERSION:
            return data

        # v1: ``maxConcurrentSubagents`` passa da 1 a 3. L'1 era il default di
        # quando i subagent erano fire-and-forget uno alla volta; con
        # l'orchestratore che delega tutto, un solo slot serializza il fan-out e
        # un job lungo blocca ogni altra richiesta dell'utente.
        if version < 1:
            agents = data.get("agents")
            if isinstance(agents, dict):
                defaults = agents.get("defaults")
                if isinstance(defaults, dict):
                    for key in ("maxConcurrentSubagents", "max_concurrent_subagents"):
                        if defaults.get(key) == 1:
                            new_value = AgentDefaults.model_fields[
                                "max_concurrent_subagents"
                            ].default
                            if 1 not in _ANNOUNCED_MIGRATIONS:
                                _ANNOUNCED_MIGRATIONS.add(1)
                                logger.warning(
                                    "Config migration v1: maxConcurrentSubagents 1 -> {} "
                                    "(the old default blocked subagent fan-out; set it back "
                                    "explicitly if you really want one at a time)",
                                    new_value,
                                )
                            defaults = {**defaults, key: new_value}
                            agents = {**agents, "defaults": defaults}
                            data = {**data, "agents": agents}
                            break

        # v2: nessun valore cambia. Il passo esiste perche' ``agents.defaults.atlas``
        # e ``wiki.defaultWiki`` sono **chiavi ritirate** (``loader.RETIRED_KEY_PATHS``):
        # il loader smette di conservarle, e alzare la versione fa riscrivere il
        # file una volta all'avvio (``store.persist_schema_migrations``), cosi'
        # cadono al primo boot e non alla prima impostazione che l'utente cambia.
        if version < 2 and 2 not in _ANNOUNCED_MIGRATIONS:
            _ANNOUNCED_MIGRATIONS.add(2)
            logger.info(
                "Config migration v2: retired keys are dropped on the next write "
                "(agents.defaults.atlas, wiki.defaultWiki)"
            )

        # v3: nessun valore cambia. Ritirava il blocco ``casa``, che nessuna
        # release ha mai scritto; la chiave resta in ``loader.RETIRED_KEY_PATHS``.

        # v4: ``contextWindowTokens`` passa da 65536 a 131072 (v. il commento sul
        # campo). Solo il default di ``agents.defaults``: un preset in
        # ``modelPresets`` e' scritto per un modello preciso, ed e' una scelta.
        if version < 4:
            agents = data.get("agents")
            if isinstance(agents, dict):
                defaults = agents.get("defaults")
                if isinstance(defaults, dict):
                    for key in ("contextWindowTokens", "context_window_tokens"):
                        if defaults.get(key) == 65536:
                            new_value = AgentDefaults.model_fields[
                                "context_window_tokens"
                            ].default
                            if 4 not in _ANNOUNCED_MIGRATIONS:
                                _ANNOUNCED_MIGRATIONS.add(4)
                                logger.warning(
                                    "Config migration v4: contextWindowTokens 65536 -> {} "
                                    "(the old default made long reading jobs drop the "
                                    "pages they had read; set it back explicitly to keep 64K)",
                                    new_value,
                                )
                            defaults = {**defaults, key: new_value}
                            agents = {**agents, "defaults": defaults}
                            data = {**data, "agents": agents}
                            break

        # v5: ``maxTokens`` passa da 16384 a 32000 (v. il commento sul campo). Come
        # la v4, solo il default di ``agents.defaults``, non i preset.
        if version < 5:
            agents = data.get("agents")
            if isinstance(agents, dict):
                defaults = agents.get("defaults")
                if isinstance(defaults, dict):
                    for key in ("maxTokens", "max_tokens"):
                        if defaults.get(key) == 16384:
                            new_value = AgentDefaults.model_fields["max_tokens"].default
                            if 5 not in _ANNOUNCED_MIGRATIONS:
                                _ANNOUNCED_MIGRATIONS.add(5)
                                logger.warning(
                                    "Config migration v5: maxTokens 16384 -> {} (a reasoning "
                                    "model could spend the whole reply thinking; set it back "
                                    "explicitly to keep 16384)",
                                    new_value,
                                )
                            defaults = {**defaults, key: new_value}
                            agents = {**agents, "defaults": defaults}
                            data = {**data, "agents": agents}
                            break

        # v6: il tetto di ``web_search`` passa da 30 a 15 s (v. la docstring di
        # ``AndroidWebSearchConfig``).
        if version < 6:
            tools = data.get("tools")
            if isinstance(tools, dict):
                for web_key in ("androidWeb", "android_web"):
                    web = tools.get(web_key)
                    search = web.get("search") if isinstance(web, dict) else None
                    if not isinstance(search, dict) or search.get("timeout") != 30:
                        continue
                    new_value = AndroidWebSearchConfig.model_fields["timeout"].default
                    if 6 not in _ANNOUNCED_MIGRATIONS:
                        _ANNOUNCED_MIGRATIONS.add(6)
                        logger.warning(
                            "Config migration v6: androidWeb.search.timeout 30 -> {} "
                            "(working searches answer within a few seconds; set it back "
                            "explicitly to keep 30)",
                            new_value,
                        )
                    web = {**web, "search": {**search, "timeout": new_value}}
                    data = {**data, "tools": {**tools, web_key: web}}
                    break

        # v7: la temperatura di ``agents.defaults`` passa da 0.1 a vuota (v. il
        # commento sul campo). Solo il vecchio default: un valore scelto resta.
        if version < 7:
            agents = data.get("agents")
            if isinstance(agents, dict):
                defaults = agents.get("defaults")
                if isinstance(defaults, dict) and defaults.get("temperature") == 0.1:
                    if 7 not in _ANNOUNCED_MIGRATIONS:
                        _ANNOUNCED_MIGRATIONS.add(7)
                        logger.warning(
                            "Config migration v7: temperature 0.1 -> unset (the provider's "
                            "default; set it back explicitly to keep 0.1)"
                        )
                    defaults = {**defaults, "temperature": None}
                    data = {**data, "agents": {**agents, "defaults": defaults}}
        return data

    @model_validator(mode="after")
    def _stamp_config_version(self) -> "Config":
        """Porta la versione a quella corrente: le migrazioni sono state applicate.

        Non scrive nulla — la prima ``store.mutate()`` ordinaria persiste lo
        stamp insieme al resto, perche il dump include tutti i campi.
        """
        if self.config_version != CURRENT_CONFIG_VERSION:
            self.config_version = CURRENT_CONFIG_VERSION
        return self

    @model_validator(mode="before")
    @classmethod
    def _migrate_legacy_security_fields(cls, data: Any) -> Any:
        """Retro-compat: sposta ``tools.{restrict_to_workspace,ssrf_whitelist}``
        legacy sotto ``security`` quando ``security`` non è dato esplicitamente."""
        if not isinstance(data, dict):
            return data
        tools = data.get("tools")
        if not isinstance(tools, dict):
            return data
        if "security" not in data:
            # Accetta sia snake_case sia l'alias camelCase (Base) presenti nei
            # config legacy: es. ``ssrf_whitelist`` o ``ssrfWhitelist``.
            aliases = {
                "restrict_to_workspace": ("restrict_to_workspace", "restrictToWorkspace"),
                "ssrf_whitelist": ("ssrf_whitelist", "ssrfWhitelist"),
            }
            migrated: dict[str, Any] = {}
            for field, keys in aliases.items():
                for key in keys:
                    if key in tools:
                        migrated[field] = tools[key]
                        break
            if migrated:
                data = {**data, "security": migrated}
        return data

    @model_validator(mode="after")
    def _sync_security_mirror(self) -> Config:
        """``security`` è canonico; ``tools`` ne è il mirror letto dal tool-layer."""
        self.tools.restrict_to_workspace = self.security.restrict_to_workspace
        return self

    @property
    def workspace_path(self) -> Path:
        """Get the fixed workspace path."""
        from jenny.config.paths import get_workspace_path
        return get_workspace_path()

    def get_active_provider(self) -> ProviderConfig:
        """Return the active provider config.

        Uses ``providers.default`` if set, otherwise the first provider in
        the list.  Raises ValueError if no provider is configured.
        """
        if self.providers.default:
            for p in self.providers.providers:
                if p.name == self.providers.default:
                    return p
        if self.providers.providers:
            return self.providers.providers[0]
        raise ValueError("No provider configured. Add one in settings or config.json.")
