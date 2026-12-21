"""Agent loop: the core processing engine."""

from __future__ import annotations

import asyncio
import dataclasses
import functools
import json
import time
import uuid
import weakref
from collections import Counter
from collections.abc import Mapping
from contextlib import nullcontext
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable, NamedTuple

from loguru import logger

from jenny.agent import turn_work
from jenny.agent.autocompact import AutoCompact
from jenny.agent.context import ContextBuilder
from jenny.agent.cron_turns import CronTurnCoordinator
from jenny.agent.hook import AgentHook, CompositeHook
from jenny.agent.loop_plan import PLAN_STALE_META, LoopPlanMixin, _is_step_work, is_plan_turn
from jenny.agent.loop_provider import ProviderPresetMixin
from jenny.agent.loop_tasks import LoopTasksMixin
from jenny.agent.memory import Consolidator
from jenny.agent.progress_hook import AgentProgressHook
from jenny.agent.runner import _MAX_INJECTIONS_PER_TURN, AgentRunner, AgentRunSpec
from jenny.agent.session_locks import SessionLocks
from jenny.agent.subagent import SubagentManager
from jenny.agent.tools.context import (
    RequestContext,
    bind_request_context,
    bind_turn_facts,
    bind_turn_id,
    current_turn_facts,
    current_turn_id,
    reset_request_context,
    reset_turn_facts,
    reset_turn_id,
    turn_facts_bound,
)
from jenny.agent.tools.file_state import FileStateStore, bind_file_states, reset_file_states
from jenny.agent.tools.message import MessageTool
from jenny.agent.tools.nothing_to_report import declared_marker_lines
from jenny.agent.tools.registry import ToolRegistry
from jenny.agent.tools.self import MyTool
from jenny.agent.turn_epochs import TurnEpochs, TurnToken
from jenny.agent.turn_origin import turn_facts_for
from jenny.agent.turn_persistence import (
    SKIP_USER_PERSIST_META,
    FollowupState,
    TurnPersistenceMixin,
    record_sent_content,
    should_persist_user_message,
)
from jenny.agent.turn_states import StateHandlersMixin
from jenny.agent.turn_types import (
    AgentLoopRun,
    TurnContext,
    TurnOutcome,
    TurnState,
    turn_max_iterations,
)
from jenny.agent.turn_types import (
    StateTraceEntry as StateTraceEntry,
)
from jenny.agent.write_journal import reset_journal, set_journal
from jenny.bus.events import (
    FLOATING_CHANNEL,
    INTERNAL_CHANNEL,
    NOTIFICATION_CHANNEL,
    OUTBOUND_META_AGENT_UI,
    WEAR_CHANNEL,
    WEBSOCKET_CHANNEL,
    WEBUI_MESSAGE_SOURCE_METADATA_KEY,
    WEBUI_TURN_METADATA_KEY,
    InboundMessage,
    OutboundMessage,
)
from jenny.bus.progress import build_bus_progress_callback
from jenny.bus.queue import MessageBus
from jenny.bus.runtime_events import (
    RuntimeEventBus,
    RuntimeEventPublisher,
)
from jenny.command import CommandContext, CommandRouter, register_builtin_commands
from jenny.config.paths import DEFAULT_WIKIS_DIR, wikis_dir_name
from jenny.config.schema import AgentDefaults
from jenny.cron.session_turns import (
    CRON_MIRROR_META,
    cron_history_overrides,
)
from jenny.peers.line import line_runtime_lines
from jenny.providers.base import LLMProvider, LLMRuntime
from jenny.runtime.context import get_android_context
from jenny.runtime.location import location_runtime_line
from jenny.runtime.power import keep_awake
from jenny.runtime.screen import screen_runtime_lines
from jenny.runtime.user_text import say
from jenny.security.subagent_policy import (
    bind_turn_taint,
    note_turn_taint,
    reset_turn_taint,
    turn_taint_for,
)
from jenny.security.workspace_access import (
    WorkspaceScopeResolver,
    bind_workspace_scope,
    reset_workspace_scope,
)
from jenny.session.history_meta import (
    APP_DONE_EVENT,
    INJECTED_EVENT_META,
    MID_TURN_META,
    PEER_ANSWER_EVENT,
    PLAN_DONE_EVENT,
    SUBAGENT_RESULT_EVENT,
    SUBAGENT_TAINT_META,
    TOOL_TAINT_META,
    TURN_ID_META,
)
from jenny.session.keys import (
    CRON_SESSION_PREFIX,
    DREAM_SESSION_PREFIX,
    NOTEBOOK_CRON_SESSION_PREFIX,
    is_project_session_key,
    is_valid_project_name,
    project_name,
    project_session_key,
    session_key_for_channel,
)
from jenny.session.manager import Session, SessionManager, scrub_lone_surrogates
from jenny.session.plan_probe import plan_wall_llm_timeout_s
from jenny.session.project_rename import (
    follow_renamed_project,
    pending_project_renames,
)
from jenny.session.project_traces import PROJECT_WIKI_ID_KEY
from jenny.session.turn_visibility import (
    TurnVisibility,
    mark_silent_turn,
    resolve_turn_visibility,
)
from jenny.utils.helpers import CONTEXT_BUDGET_SAFETY_BUFFER, clip, reserved_output_tokens
from jenny.utils.prompt_templates import render_template
from jenny.utils.wiki_migration import restore_wiki_id
from jenny.utils.wiki_paths import find_wiki_by_id, wiki_id, wiki_schema_file

if TYPE_CHECKING:
    from jenny.config.schema import (
        ToolsConfig,
    )
    from jenny.cron.monitor_followup import MonitorFollowup
    from jenny.cron.service import CronService


def _load_current_tools_config() -> "ToolsConfig":
    """Rilegge ``config.tools`` dal disco, per chi deve sapere com'e *ora*.

    Import ritardato: ``config.loader`` non e importabile a livello di modulo
    da qui senza chiudere un ciclo con lo startup.
    """
    from jenny.config.loader import load_config

    return load_config().tools


def _load_current_helper_settings() -> Any:
    """Rilegge ``agents.defaults.helpers`` dal disco, come le config dei tool."""
    from jenny.config.loader import load_config

    return load_config().agents.defaults.helpers


class ProjectFollowOutcome(NamedTuple):
    """L'esito dell'inseguimento di una cartella di progetto rinominata.

    ``moved_to`` valorizzato = spostato, e allora gli altri due sono ``None``.
    Altrimenti ``why_not`` dice il perche' in una forma da mostrare, e
    ``unopenable`` e' valorizzato **solo** nel caso in cui la cartella e' stata
    ritrovata ma il suo nome nuovo non puo' essere una conversazione.

    Quel caso ha un campo suo e non solo una frase perche' e' il solo rifiuto in
    cui si sa **esattamente** dove e' finita la cartella e cosa fare: infilarlo
    nel «I could not find where it went» degli altri quattro direbbe il falso
    proprio nella riga da cui l'utente capisce se il suo storico c'e' ancora.
    """

    moved_to: str | None = None
    why_not: str | None = None
    unopenable: str | None = None


def _shown_folder_name(name: str) -> str:
    """Un nome di cartella letto dal disco, reso mostrabile in una frase.

    Per definizione **non** passa ``is_valid_project_name`` — e' il nome che
    questo rifiuto esiste per raccontare — quindi puo' contenere qualunque cosa
    che un filesystem accetti: una riga nuova che spezza il paragrafo, un
    backtick che chiude il codice inline a meta', duecentocinquanta caratteri.
    Su una riga e con un tetto, come il ``chat_id`` che
    ``WebSocketChannel._refuse_invalid_project`` tronca per la stessa ragione.
    """
    flat = " ".join(name.split()).replace("`", "'")
    return clip(flat, 80)


def _new_turn_id(session_key: str) -> str:
    """Identita di un turno: session key + istante d'avvio in nanosecondi.

    Unico posto in cui si conia. La forma e quella che compare nei log
    (``unified:default:1785845855643649792``), cosi l'identita che i tool vedono
    in ``RequestContext.turn_id`` e letteralmente il turno tracciato nei log.
    """
    return f"{session_key}:{time.time_ns()}"


# Scadenza del wakelock per-turno. Non e' il timeout del turno: e' la rete di
# sicurezza che l'OS applica se il processo muore prima del `finally` che
# rilascia. Va tenuta abbondantemente sopra la durata di un turno lungo (catena
# di tool, subagent, retry del provider) perche' scadere a meta' turno
# rimetterebbe la CPU a dormire proprio dove serve; e comunque finita, perche'
# un wakelock eterno scarica la batteria senza dare spiegazioni.
_TURN_WAKELOCK_TIMEOUT_S = 1800.0

# I canali dove l'utente scrive: i cinque che alimentano la sessione unificata.
_CHAT_CHANNELS = frozenset(
    {WEBSOCKET_CHANNEL, "telegram", NOTIFICATION_CHANNEL, FLOATING_CHANNEL, WEAR_CHANNEL}
)

# I turni che il runner chiude con un avviso invece di una risposta
# (``AgentRunner._finish_on_blank``), e il ``kind`` d'errore che quell'avviso
# porta alla WebUI.
_BLANK_TURN_ERROR_KINDS = {
    "empty_final_response": "empty",
    "output_truncated": "truncated",
    "provider_refused": "refused",
}

# ``/init`` non e' nel router (v. ``_expand_project_init``): il letterale sta
# qui, e la voce che lo fa comparire in ``/help`` sta in
# ``command/specs.py::BUILTIN_COMMAND_SPECS``. Sono due posti, ma il secondo
# e' solo una riga di documentazione — l'unico che decide e' questo.
PROJECT_INIT_COMMAND = "/init"

# Stessa forma e stessa ragione: `/tidy` **espande**, non risponde. Il valore di
# questa operazione è tutto nel contesto del turno — le pagine iniettate, la
# giornata di conversazione, l'utente presente — quindi lanciarla come passata
# interna (la strada che era di `/gardener`) sarebbe buttare via esattamente quel che la
# rende migliore di una passata. V. ``_expand_project_tidy``.
PROJECT_TIDY_COMMAND = "/tidy"


class AgentLoop(
    StateHandlersMixin, ProviderPresetMixin, TurnPersistenceMixin, LoopTasksMixin, LoopPlanMixin,
):
    """
    The agent loop is the core processing engine.

    It:
    1. Receives messages from the bus
    2. Builds context with history, memory, skills
    3. Calls the LLM
    4. Executes tool calls
    5. Sends responses back
    """

    @property
    def tool_names(self) -> list[str]:
        return self.tools.tool_names

    async def llm_runtime(self) -> LLMRuntime:
        """Return the current provider/model pair owned by this loop."""
        return LLMRuntime(self.provider, self.model)

    _RUNTIME_CHECKPOINT_KEY = "runtime_checkpoint"
    _PENDING_USER_TURN_KEY = "pending_user_turn"
    # Session TTL sweeps scan every session file on disk; throttle them well
    # below the 1s bus-poll tick so idle Android battery isn't spent on I/O.
    _TTL_CHECK_INTERVAL_S = 60.0

    # Event-driven state transition table.
    # Handlers return an event string; the driver looks up the next state here.
    _TRANSITIONS: dict[tuple[TurnState, str], TurnState] = {
        (TurnState.RESTORE, "ok"): TurnState.COMPACT,
        (TurnState.COMPACT, "ok"): TurnState.COMMAND,
        (TurnState.COMMAND, "dispatch"): TurnState.BUILD,
        (TurnState.COMMAND, "shortcut"): TurnState.DONE,
        (TurnState.BUILD, "ok"): TurnState.RUN,
        (TurnState.RUN, "ok"): TurnState.SAVE,
        (TurnState.SAVE, "ok"): TurnState.RESPOND,
        (TurnState.RESPOND, "ok"): TurnState.DONE,
    }

    def __init__(
        self,
        bus: MessageBus,
        provider: LLMProvider,
        workspace: Path,
        model: str | None = None,
        max_iterations: int | None = None,
        max_concurrent_subagents: int | None = None,
        subagent_stall_threshold_seconds: float | None = None,
        subagent_tool_error_budget: int | None = None,
        context_window_tokens: int | None = None,
        context_block_limit: int | None = None,
        max_tool_result_chars: int | None = None,
        provider_retry_mode: str = "standard",
        tool_hint_max_length: int | None = None,
        cron_service: CronService | None = None,
        restrict_to_workspace: bool = False,
        extract_document_text: bool = False,
        session_manager: SessionManager | None = None,
        timezone: str | None = None,
        session_ttl_minutes: int = 0,
        consolidation_ratio: float = 0.5,
        max_messages: int = 120,
        hooks: list[AgentHook] | None = None,
        disabled_skills: list[str] | None = None,
        projects_subdir: str = DEFAULT_WIKIS_DIR,
        wikis_enabled: bool = True,
        tools_config: ToolsConfig | None = None,
        runtime_events: RuntimeEventBus | None = None,
        model_presets_config: dict[str, Any] | None = None,
        initial_model_preset: str | None = None,
        ui_query: Any | None = None,
        orchestrator_mode: bool | None = None,
        main_reasoning_effort: str | None = None,
    ):
        from jenny.config.schema import ToolsConfig

        _tc = tools_config or ToolsConfig()
        defaults = AgentDefaults()
        self.bus = bus
        self.runtime_events = runtime_events or RuntimeEventBus()
        self._ui_query = ui_query
        self.runtime_event_publisher = RuntimeEventPublisher(self.runtime_events)
        self.provider = provider
        self.workspace = workspace
        self.model = model or provider.get_default_model()
        self.max_iterations = (
            max_iterations if max_iterations is not None else defaults.max_tool_iterations
        )
        self.context_window_tokens = (
            context_window_tokens
            if context_window_tokens is not None
            else defaults.context_window_tokens
        )
        self.context_block_limit = context_block_limit
        self.max_tool_result_chars = (
            max_tool_result_chars
            if max_tool_result_chars is not None
            else defaults.max_tool_result_chars
        )
        self.provider_retry_mode = provider_retry_mode
        self.tool_hint_max_length = (
            tool_hint_max_length if tool_hint_max_length is not None
            else defaults.tool_hint_max_length
        )
        # ToolsConfig.restrict_to_workspace è l'unica fonte per il tool-layer
        # (incluso SubagentManager): allinealo al valore risolto dal loop.
        _tc.restrict_to_workspace = restrict_to_workspace
        self.tools_config = _tc
        self.android_web_config = _tc.android_web
        self.exec_config = _tc.python_exec
        self.tool_choice = defaults.tool_choice
        # Scope del registry principale: "orchestrator" (delega, nessun tool che
        # gonfia la sessione) oppure "core" (comportamento storico). Il default
        # viene da AgentDefaults, unica fonte del valore.
        self.orchestrator_mode = (
            orchestrator_mode if orchestrator_mode is not None
            else defaults.orchestrator_mode
        )
        # Il ragionamento dei turni di Jenny (``AgentDefaults.main_reasoning_effort``);
        # ``None`` lascia quello del provider, che vale per tutti. Il gateway lo
        # aggiorna a caldo (``GatewayContainer._on_settings_changed``).
        self.main_reasoning_effort = main_reasoning_effort
        self.cron_service = cron_service
        # Un messaggio costruito dal codice in una chat della casa, senza
        # notifica né copie (``ChannelDeliverer.say_in_chat``, collegato dal
        # container): è come un passaggio di Dream dice cosa ha fatto.
        self.say_in_chat: Callable[..., Awaitable[None]] | None = None
        # Le copie per i canali accoppiati (Telegram) di un messaggio già
        # consegnato nella sua chat: ``ChannelDeliverer.mirror``, collegato dal
        # container. Lo usa la risposta di un promemoria di quaderno
        # (``cron/bound_runner.py``); ``None`` fuori dal gateway.
        self.mirror_delivery: Callable[[OutboundMessage], Awaitable[None]] | None = None
        # Le domande alle altre Jenny (``jenny.peers.questions``): le lega il
        # composition root con ``attach_peer_questions``, quando il collegamento c'è.
        self.peer_questions: Any | None = None
        self.restrict_to_workspace = restrict_to_workspace
        self.extract_document_text = extract_document_text
        self.workspace_scopes = WorkspaceScopeResolver(
            default_workspace=workspace,
            default_restrict_to_workspace=restrict_to_workspace,
            # Deve essere la stessa cartella che il picker elenca
            # (``config.wiki.wikis_dir``): se le due divergono, il chip mostra i
            # progetti di un posto e lo scope li cerca in un altro — cioe' ogni
            # progetto legato punterebbe a una cartella che non c'e'.
            projects_subdir=projects_subdir,
        )
        self._start_time = time.time()
        self._last_usage: dict[str, int] = {}
        self._extra_hooks: list[AgentHook] = hooks or []

        self.context = ContextBuilder(
            workspace,
            timezone=timezone,
            disabled_skills=disabled_skills,
            orchestrator=self.orchestrator_mode,
            available_tools=lambda: self.tools.tool_names,
            # La stessa cartella dei progetti (v. sopra): il blocco ``## Wikis``
            # e il picker devono elencare le stesse cartelle.
            wikis_dir_name=projects_subdir,
            wikis_enabled=wikis_enabled,
            cron_service=self.cron_service,
        )
        self.sessions = session_manager or SessionManager(workspace)
        self.tools = ToolRegistry()
        # One file-read/write tracker per logical session. The tool registry is
        # shared by this loop, so tools resolve the active state via contextvars.
        self._file_state_store = FileStateStore()
        self.runner = AgentRunner(provider)
        self.subagents = SubagentManager(
            provider=provider,
            workspace=workspace,
            bus=bus,
            model=self.model,
            tools_config=_tc,
            # ``_tc`` e la copia presa all'avvio: basta a far partire il
            # manager, non a decidere quali tool esistono *adesso*. Un host SSH
            # aggiunto dalle impostazioni ad app accesa vive solo su disco —
            # ``store.mutate`` scrive il file, non questo oggetto — quindi il
            # prossimo subagent deve rileggerlo.
            tools_config_provider=_load_current_tools_config,
            helper_settings_provider=_load_current_helper_settings,
            max_tool_result_chars=self.max_tool_result_chars,
            disabled_skills=disabled_skills,
            max_iterations=self.max_iterations,
            max_concurrent_subagents=max_concurrent_subagents,
            stall_threshold_s=subagent_stall_threshold_seconds,
            tool_error_budget=subagent_tool_error_budget,
            llm_wall_timeout_for_session=plan_wall_llm_timeout_s,
            # LO STESSO SessionManager del loop, non uno nuovo: la storia Tier-2
            # dei subagent (``subagent:<lineage_id>``) vive nella stessa
            # directory delle sessioni, e due istanze avrebbero due cache
            # divergenti sugli stessi file.
            session_manager=self.sessions,
            usage_hooks=self._measuring_hooks(),
            cron_service=self.cron_service,
            timezone=self.context.timezone or "UTC",
        )
        self._max_messages = max_messages if max_messages > 0 else 120
        self._running = False
        self._last_ttl_check = 0.0
        self._active_tasks: dict[str, list[asyncio.Task]] = {}  # session_key -> tasks
        self._background_tasks: list[asyncio.Task] = []
        # Le sessioni che un lavoro staccato deve ancora salvare, e quanti sono
        # (v. ``_schedule_session_write``): le legge ``busy_session_keys``.
        self._detached_session_writes: Counter[str] = Counter()
        # Dominio di lock per-sessione UNICO, condiviso col Consolidator (sotto):
        # turno e consolidation acquisiscono lo stesso lock rientrante per key,
        # quindi non possono mutare session.messages in concorrenza.
        self._session_locks = SessionLocks()
        # Epoch di turno per-sessione: /stop e /new "ripudiano" i turni in volo
        # bumpando l'epoch; un turno abbandonato (task che non muore) scarta i
        # propri effetti ai punti di rientro (stream, checkpoint, save, outbound).
        self._turn_epochs = TurnEpochs()
        self._turn_tokens_by_task: dict[asyncio.Task, TurnToken] = {}
        # Per-session pending queues for mid-turn message injection.
        # When a session has an active task, new messages for that session
        # are routed here instead of creating a new task.
        self._pending_queues: dict[str, asyncio.Queue] = {}
        # Il canale di chi ha aperto il turno di ogni coda: il turno risponde lì
        # (``_from_another_chat_channel``). Per coda e non per sessione, così
        # sparisce con lei da qualunque parte la si tolga.
        self._queue_channels: weakref.WeakKeyDictionary[asyncio.Queue, str] = (
            weakref.WeakKeyDictionary()
        )
        self._cron_turns = CronTurnCoordinator(
            publish_inbound=self.bus.publish_inbound,
            dispatch=self._dispatch,
            is_running=lambda: self._running,
        )
        # <=0 means unlimited; default 3 (env: JENNY_MAX_CONCURRENT_REQUESTS).
        from jenny.config.runtime_env import max_concurrent_requests

        _max = max_concurrent_requests()
        self._concurrency_gate: asyncio.Semaphore | None = (
            asyncio.Semaphore(_max) if _max > 0 else None
        )
        self.consolidator = Consolidator(
            store=self.context.memory,
            provider=provider,
            model=self.model,
            sessions=self.sessions,
            context_window_tokens=self.context_window_tokens,
            build_messages=self.context.build_messages,
            get_tool_definitions=self.tools.get_definitions,
            max_completion_tokens=provider.generation.max_tokens,
            consolidation_ratio=consolidation_ratio,
            session_locks=self._session_locks,
            projects_subdir=projects_subdir,
            usage_hooks=self._measuring_hooks(),
        )
        self.auto_compact = AutoCompact(
            sessions=self.sessions,
            consolidator=self.consolidator,
            session_ttl_minutes=session_ttl_minutes,
            projects_subdir=projects_subdir,
            close=self._close_place,
        )
        self.model_presets: dict[str, Any] = dict(model_presets_config) if model_presets_config else {}
        self._active_preset: str | None = None
        if initial_model_preset:
            try:
                self._apply_model_preset(initial_model_preset, publish_update=False)
            except KeyError:
                logger.warning(
                    "Startup model preset {!r} is not defined in modelPresets; "
                    "using agents.defaults model settings",
                    initial_model_preset,
                )
        self._register_default_tools()
        self._runtime_vars: dict[str, Any] = {}
        self._current_iteration: int = 0
        self.commands = CommandRouter()
        register_builtin_commands(self.commands)

    @classmethod
    def from_config(
        cls,
        config: Any,
        bus: MessageBus | None = None,
        **extra: Any,
    ) -> AgentLoop:
        """Create an AgentLoop from config with the common parameter set.

        Extra keyword arguments are forwarded to ``AgentLoop.__init__``,
        allowing callers to override or extend the standard config-derived
        parameters (e.g. ``cron_service``, ``session_manager``).
        """
        from jenny.providers.factory import make_provider

        if bus is None:
            bus = MessageBus()
        defaults = config.agents.defaults
        from jenny.utils.helpers import set_honest_prompt_estimate

        set_honest_prompt_estimate(defaults.honest_context_estimate)
        provider = extra.pop("provider", None) or make_provider(config)
        model = extra.pop("model", None) or defaults.model
        context_window_tokens = extra.pop("context_window_tokens", None) or defaults.context_window_tokens
        initial_model_preset = extra.pop("initial_model_preset", None) or defaults.model_preset
        return cls(
            bus=bus,
            provider=provider,
            workspace=config.workspace_path,
            model=model,
            max_iterations=defaults.max_tool_iterations,
            max_concurrent_subagents=defaults.max_concurrent_subagents,
            subagent_stall_threshold_seconds=defaults.subagent_stall_threshold_seconds,
            subagent_tool_error_budget=defaults.subagent_tool_error_budget,
            context_window_tokens=context_window_tokens,
            context_block_limit=defaults.context_block_limit,
            max_tool_result_chars=defaults.max_tool_result_chars,
            provider_retry_mode=defaults.provider_retry_mode,
            tool_hint_max_length=defaults.tool_hint_max_length,
            restrict_to_workspace=config.security.restrict_to_workspace,
            extract_document_text=config.extract_document_text,
            timezone=defaults.timezone,
            disabled_skills=defaults.disabled_skills,
            projects_subdir=wikis_dir_name(config),
            wikis_enabled=config.wiki.enabled,
            session_ttl_minutes=defaults.session_ttl_minutes,
            consolidation_ratio=defaults.consolidation_ratio,
            max_messages=defaults.max_messages,
            tools_config=config.tools,
            model_presets_config=config.model_presets,
            initial_model_preset=initial_model_preset,
            orchestrator_mode=defaults.orchestrator_mode,
            main_reasoning_effort=defaults.main_reasoning_effort,
            **extra,
        )

    @property
    def tool_scope(self) -> str:
        """Scope con cui viene caricato il registry dell'agente principale."""
        return "orchestrator" if self.orchestrator_mode else "core"

    def _register_default_tools(self) -> None:
        """Register the default set of tools via plugin loader."""
        from jenny.agent.tools.context import ToolContext
        from jenny.agent.tools.loader import ToolLoader

        ctx = ToolContext(
            config=self.tools_config,
            workspace=str(self.workspace),
            bus=self.bus,
            subagent_manager=self.subagents,
            cron_service=self.cron_service,
            sessions=self.sessions,
            timezone=self.context.timezone or "UTC",
            runtime_events=self.runtime_events,
            android_context=get_android_context(),
            ui_query_service=self._ui_query,
            orchestrator=self.orchestrator_mode,
            memory_store=self.context.memory,
            skills=self.context.skills,
        )
        loader = ToolLoader()
        registered = loader.load(ctx, self.tools, scope=self.tool_scope)
        # I tool spenti all'avvio, per il rapporto di salute (``debug action=report``).
        self.tool_load_failures = list(loader.failures)

        # MyTool needs runtime state reference — manual registration
        if self.tools_config.my.enable:
            self.tools.register(
                MyTool(runtime_state=self, modify_allowed=self.tools_config.my.allow_set)
            )
            registered.append("my")

        # Jenny App actions — manifest-driven, kept in sync per turn
        from jenny.agent.tools.app_actions import AppToolsSyncer

        self._app_tools_syncer = AppToolsSyncer(Path(self.workspace))
        app_tools, _changed = self._app_tools_syncer.sync(self.tools)
        if app_tools:
            registered.append(f"apps:{len(app_tools)}")
        # Un'app pubblicata a meta' turno porta le sue azioni subito: senza, il
        # 07/10/2026 Jenny ha lanciato un subagent per provare la lista della
        # spesa appena nata (che i subagent non hanno) e l'ha provata da se' solo
        # al turno dopo.
        from jenny.agent.tools.app_tool import AppTool

        if isinstance(app_tool := self.tools.get("app"), AppTool):
            app_tool.on_apps_changed = self._sync_apps_and_notify

        logger.info("Registered {} tools: {}", len(registered), registered)

    def _line_reply_callback(
        self, channel: str, chat_id: str, metadata: dict[str, Any] | None,
    ) -> Callable[[str], Awaitable[None]] | None:
        """In un turno arrivato da una linea: la risposta che un messaggio a metà
        turno ha superato va comunque all'altra Jenny.

        Sui due emulatori (23/11) due messaggi di fila dalla linea diventavano un
        turno solo, e la risposta al primo — vista qui in streaming — all'altra
        non arrivava mai: sulla linea passa solo il testo finale.
        """
        from jenny.peers.line import line_mark, line_metadata

        mark = line_mark(metadata)
        lines = getattr(getattr(self, "peer_questions", None), "lines", None)
        if mark is None or lines is None:
            return None

        async def _send(text: str) -> None:
            await lines.on_outbound(OutboundMessage(
                channel=channel, chat_id=chat_id, content=text,
                metadata=line_metadata(mark),
            ))

        return _send

    def attach_peer_questions(self, questions: Any) -> None:
        """Lega il servizio delle domande fra Jenny (``jenny.peers.questions``).

        Lo chiama il composition root quando il collegamento esiste: il canale
        WebSocket, che lo possiede, nasce dopo l'agente al boot normale.
        """
        self.peer_questions = questions
        for tool_name in ("peer_ask", "peer_line", "line_move"):
            tool = self.tools.get(tool_name)
            if tool is not None and hasattr(tool, "bind_questions"):
                tool.bind_questions(questions)
        # Gli aiutanti di una richiesta di fare: il loro registro è della
        # richiesta, e lei sa di avere ancora qualcuno al lavoro.
        acts = getattr(questions, "acts", None)
        subagents = getattr(self, "subagents", None)
        if acts is not None and hasattr(subagents, "set_peer_act_listener"):
            subagents.set_peer_act_listener(acts.helper_started)

    def _peer_act_journal(self, act: dict[str, str]) -> Any:
        """Il registro dell'annulla di una richiesta di un'altra Jenny (``peer-<qid>``)."""
        from jenny.agent.write_journal import journal_for, journal_key

        try:
            return journal_for(Path(self.workspace), journal_key("peer", act["qid"]))
        except Exception:  # noqa: BLE001 — senza registro il turno lavora lo stesso
            logger.opt(exception=True).warning("Peer request {}: no undo journal", act["qid"])
            return None

    def _turn_work_begin(
        self, metadata: Mapping[str, Any] | None, session_key: str | None,
        channel: str, chat_id: str,
    ) -> tuple[Any, Any]:
        """Il turno ordinario che parte e il suo registro; ``(None, None)`` senza id.

        Un turno senza ``webui_turn_id`` (una notifica, la mascotte,
        l'orologio) non ha un posto nel verbale a cui la casa agganci «Ho
        fatto», e non lega niente (``agent.turn_work``).
        """
        from jenny.agent.write_journal import journal_for

        if not isinstance(self.workspace, (str, Path)):
            return None, None
        root = Path(self.workspace)
        ref = turn_work.begin(
            root, metadata, session=session_key or "", chat=f"{channel}:{chat_id}")
        if ref is None:
            return None, None
        try:
            return ref, journal_for(root, turn_work.turn_journal_key(ref.turn))
        except Exception:  # noqa: BLE001 — senza registro il turno lavora lo stesso
            logger.opt(exception=True).warning("Turn {}: no undo journal", ref.turn)
            return ref, None

    async def _peer_turn_ended(self, msg: InboundMessage, outcome: Any) -> None:
        """La fine di un turno di una richiesta di un'altra Jenny, detta a ``PeerActs``."""
        acts = getattr(getattr(self, "peer_questions", None), "acts", None)
        meta = msg.metadata if isinstance(msg.metadata, dict) else None
        if acts is None or meta is None:
            return
        from jenny.peers.gate import act_of

        if act_of(meta) is None:
            return
        try:
            await acts.turn_ended(meta, getattr(outcome, "final_text", "") or "")
        except Exception:  # noqa: BLE001 — il turno è comunque finito
            logger.opt(exception=True).warning("Peer request: end-of-turn hook failed")

    async def _routed_to_line(self, msg: InboundMessage) -> bool:
        """Vero se *msg* era per una linea aperta su quella chat, e ci è andato.

        Vale per Telegram. La WebUI lo fa prima, nel canale
        (``WebSocketChannel``), dove il messaggio non è ancora nel transcript;
        e qui non deve valere per il canale ``websocket``: un messaggio arrivato
        *da* una linea entra proprio da lì, e rimandarlo a una terza Jenny
        sarebbe il secondo salto (``jenny.peers.line``).
        """
        if msg.channel != "telegram":
            return False
        lines = getattr(getattr(self, "peer_questions", None), "lines", None)
        if lines is None:
            return False
        try:
            return bool(await lines.route(msg.channel, msg.chat_id, msg.content))
        except Exception:  # noqa: BLE001 — nel dubbio il messaggio resta a questa Jenny
            logger.opt(exception=True).warning("Line: could not route a message")
            return False

    def _peers_available(self) -> bool:
        questions = getattr(self, "peer_questions", None)
        return bool(questions is not None and questions.available())

    def _set_tool_context(
        self, channel: str, chat_id: str,
        message_id: str | None = None, metadata: dict | None = None,
        session_key: str | None = None,
    ) -> None:
        """Update context for all tools that need routing info."""
        from jenny.agent.tools.context import ContextAware

        effective_key = session_key or session_key_for_channel(channel, chat_id)
        request_ctx = RequestContext(
            channel=channel,
            chat_id=chat_id,
            message_id=message_id,
            session_key=effective_key,
            metadata=dict(metadata or {}),
            # Letta dal ContextVar e non dai parametri: questo metodo viene
            # richiamato anche dal progress hook a ogni iterazione, che non ha
            # (e non deve avere) l'identita del turno nella propria firma.
            turn_id=current_turn_id(),
        )

        for name in self.tools.tool_names:
            tool = self.tools.get(name)
            if tool and isinstance(tool, ContextAware):
                tool.set_context(request_ctx)

    @staticmethod
    def _runtime_chat_id(msg: InboundMessage) -> str:
        """Return the chat id shown in runtime metadata for the model."""
        return str(msg.metadata.get("context_chat_id") or msg.chat_id)

    @staticmethod
    def _is_silent_turn(msg: InboundMessage, session_key: str) -> bool:
        """True se questo turno non deve raggiungere l'utente da se'.

        Wrapper sul resolver unico (:mod:`jenny.session.turn_visibility`) per i
        punti del dispatch che hanno il messaggio e la session key sotto mano.
        """
        return resolve_turn_visibility(
            msg.metadata, channel=msg.channel, session_key=session_key
        ).silent

    async def _build_bus_progress_callback(
        self, msg: InboundMessage
    ) -> Callable[..., Awaitable[None]]:
        """Build a progress callback that publishes to the message bus."""
        return build_bus_progress_callback(self.bus, msg)

    async def _build_retry_wait_callback(
        self, msg: InboundMessage
    ) -> Callable[[str], Awaitable[None]]:
        """Build a retry-wait callback that publishes to the message bus."""

        async def _on_retry_wait(content: str) -> None:
            meta = dict(msg.metadata or {})
            meta["_retry_wait"] = True
            await self.bus.publish_outbound(
                OutboundMessage(
                    channel=msg.channel,
                    chat_id=msg.chat_id,
                    content=content,
                    metadata=meta,
                )
            )

        return _on_retry_wait

    def _runtime_events(self) -> RuntimeEventPublisher:
        # Costruito esplicitamente in __init__ (self.runtime_event_publisher).
        return self.runtime_event_publisher

    def _monitor_followup(self) -> "MonitorFollowup | None":
        """Il registratore dell'esito di un monitor che ha delegato il controllo.

        Registrato sul servizio cron dal ``CronDispatcher``; qui si legge
        soltanto. ``None`` per un ``AgentLoop`` senza servizio cron (test,
        comandi) e finché il dispatcher non è stato costruito — in entrambi i
        casi non c'è nessun monitor che possa avere delegato qualcosa.
        """
        return getattr(self.cron_service, "monitor_followup", None)

    async def submit_cron_turn(self, msg: InboundMessage) -> TurnOutcome:
        return await self._cron_turns.submit(msg)

    def _persist_user_message_early(
        self,
        msg: InboundMessage,
        session: Session,
        **kwargs: Any,
    ) -> bool:
        """Persist the triggering user message before the turn starts.

        Returns True if the message was persisted.
        """
        if not should_persist_user_message(msg.metadata):
            return False
        media_paths = [p for p in (msg.media or []) if isinstance(p, str) and p]
        has_text = isinstance(msg.content, str) and msg.content.strip()
        if has_text or media_paths:
            extra: dict[str, Any] = ({"media": list(media_paths)} if media_paths else {}) | {}
            extra.update(kwargs)
            text = msg.content if isinstance(msg.content, str) else ""
            text_override, cron_extra = cron_history_overrides(msg.metadata)
            if text_override is not None:
                text = text_override
            extra.update(cron_extra)
            if turn := turn_work.turn_id_of(msg.metadata):
                # «Torna a prima» ritrova la riga da qui (``TURN_ID_META``).
                extra.setdefault(TURN_ID_META, turn)
            session.add_message("user", text, **extra)
            self._mark_pending_user_turn(session)
            self.sessions.save(session)
            return True
        return False

    def _location_runtime_lines(self, channel: str | None, chat_id: str | None) -> list[str]:
        """Riga posizione (last-known GPS, o override Telegram) per il runtime
        context. Lista vuota se disattivata o senza fix — vedi runtime.location."""
        line = location_runtime_line(channel, chat_id, self.tools_config.location)
        return [line] if line else []

    def _turn_tool_view(
        self, msg: InboundMessage, session: Session, session_key: str, *, silent: bool
    ) -> ToolRegistry | None:
        """Il registro di questo turno, o ``None`` se e' quello del loop intero.

        **La lista non cambia dentro una chat** (dal 03/11/2026). Sta in testa a
        quel che il provider tiene in cache: un turno con un tool in piu' o in
        meno ripagava tutta la conversazione (entrando in pianificazione, 21,6k
        token su 29,8k sul telefono di prova; il tocco sulla mascotte o una
        risposta da Telegram, ~70%). Quindi:

        - fuori dalla lista resta solo quel che dipende dal **tipo di sessione**,
          mai dal posto (dal 26/11/2026: stessi strumenti nella chat principale
          e in un quaderno): i tool del piano dove non si pianifica,
          ``nothing_to_report`` fuori dai giri silenziosi, lo schermo, le altre
          Jenny e le mani sul telefono fuori da una conversazione dell'utente;
        - quel che dipende dal **turno** resta nella lista e risponde col motivo:
          ``screen`` senza un tocco sulla mascotte e ``suggest_notebook`` fuori
          dall'app lo fanno da se'; i tool del piano e quelli che la
          pianificazione chiude li rifiuta la vista (``loop_plan.py``), perche'
          da soli accetterebbero.

        Le azioni delle app passano tutte da ``use_app``: la posa e la sola
        lettura le controlla l'esecutore (``apps/permissions.py``).
        """
        from jenny.agent.tools.registry import ToolRegistryView
        from jenny.session.keys import is_peer_act_session_key, is_personal_session_key

        in_project = is_project_session_key(session_key)
        personal = is_personal_session_key(session_key)
        # Le richieste di fare di un'altra Jenny: tutto, tranne quel che non si
        # fa su richiesta di un altro telefono (sempre gli stessi, per la cache).
        peer_act_session = is_peer_act_session_key(session_key)
        # Il giro di un monitor personale (``cron:<job>``) può chiedere all'altra
        # Jenny come la chat da cui è nato: «ogni sera chiedi a Lavoro…» è un
        # promemoria come un altro. Quello di un quaderno no: ha il suo recinto.
        personal_cron = (
            session_key.startswith(CRON_SESSION_PREFIX)
            and not session_key.startswith(NOTEBOOK_CRON_SESSION_PREFIX)
        )
        # Una conversazione dell'utente: la chat principale o quella di un
        # quaderno. È il tipo di sessione, non il posto, a decidere cosa si elenca.
        user_chat = personal or in_project
        # I tool del piano a lista: il proprio filtro, che legge lo stato del
        # piano una volta per turno (``loop_plan.py``).
        plan_verdict = self._plan_tool_filter(msg, session_key)

        def hidden(name: str, _tool: Any) -> bool:
            verdict = plan_verdict(name)
            if verdict is not None:
                return verdict is True
            if name == "nothing_to_report":
                return not silent
            # Lo schermo si legge solo nel turno nato da un tocco sulla
            # mascotte (``runtime/screen.py``): negli altri turni il tool
            # risponde che non c'e' niente da leggere.
            if name == "screen":
                return not user_chat
            # «Ci spostiamo?» e' un tasto sotto la risposta: da Telegram o da
            # una notifica il tool risponde che non si puo'.
            if name == "suggest_notebook":
                return silent
            # Le altre Jenny: si chiede da una conversazione dell'utente (e dai
            # monitor personali), e solo quando ce n'e' una abbinata (cambia con
            # un abbinamento, come una config). ``peer_attach`` vive solo nel
            # turno di risposta, che ha la sua vista.
            if name == "peer_ask":
                return not (user_chat or personal_cron) or not self._peers_available()
            # Passare la linea: la linea appartiene alla chat principale
            # (``peers/line.py``), e la chiede l'utente, adesso. ``line_move``
            # serve a chi la linea la riceve; fuori da un turno arrivato da una
            # linea risponde col motivo.
            if name == "peer_line":
                return not personal or not self._peers_available()
            if name == "line_move":
                return not user_chat or not self._peers_available()
            if name == "peer_attach":
                return True
            if peer_act_session and name == "install_update":
                return True
            # Le mani sul telefono: da una conversazione dell'utente, dai suoi
            # promemoria e su richiesta di un'altra Jenny. Quel che toccano lo
            # guarda il moderatore (``security.moderator``) prima che parta.
            if name in ("phone_snapshot", "phone_do"):
                return not (user_chat or personal_cron or peer_act_session)
            return False

        def refused(name: str, _tool: Any) -> str | None:
            verdict = plan_verdict(name)
            return verdict if isinstance(verdict, str) else None

        names = self.tools.tool_names
        if not any(hidden(n, None) or refused(n, None) for n in names):
            return None
        return ToolRegistryView(self.tools, hidden, refused)

    def _build_initial_messages(
        self,
        msg: InboundMessage,
        session: Session,
        history: list[dict[str, Any]],
        pending_summary: str | None,
        include_memory_recent_history: bool = True,
        tools: ToolRegistry | None = None,
    ) -> list[dict[str, Any]]:
        """Build the initial message list for the LLM turn.

        ``tools`` e il registry *di questo turno*, che non sempre e quello del
        loop: Dream ne porta uno proprio. Va passato perche il prompt
        dichiari i tool che il modello ricevera davvero — sono la stessa cosa
        detta due volte, e devono venire dalla stessa fonte.
        """
        # La chiave della sessione, e non quella del messaggio, solo per un
        # passaggio di Dream: il suo posto sta lì (``agent/dream.py``), e senza
        # il prompt direbbe «nessun posto» a chi sta scrivendo in un quaderno.
        scope = self.workspace_scopes.for_message(
            msg, session.metadata,
            session_key=session.key if session.key.startswith(DREAM_SESSION_PREFIX) else None,
        )
        chat_id = self._runtime_chat_id(msg)
        turn_tools = tools or self.tools
        return self.context.build_messages(
            available_tools=turn_tools.tool_names,
            # Un registry sostituito non e l'orchestratore: e un altro agente
            # che passa da qui. Dire a Dream "non puoi scrivere file,
            # delega con `spawn`" e falso due volte — scrivere e il suo unico
            # mestiere, e `spawn` non ce l'ha.
            orchestrator=self.orchestrator_mode and (
                turn_tools is self.tools or getattr(turn_tools, "view_of", None) is self.tools),
            history=history,
            current_message=msg.content,
            media=msg.media if msg.media else None,
            channel=msg.channel,
            chat_id=chat_id,
            sender_id=msg.sender_id,
            session_summary=pending_summary,
            session_metadata=session.metadata,
            # L'ultimo messaggio salvato, prima di questo: quel che l'utente ha
            # appuntato sulla bacheca dopo, il turno lo dice.
            board_since=session.messages[-1].get("timestamp") if session.messages else None,
            workspace=scope.project_path,
            include_memory_recent_history=include_memory_recent_history,
            session_key=session.key,
            # Il richiamo per nome (``agent/facts.py``) è per il messaggio
            # dell'utente: non per un turno effimero (Dream), non per
            # quel che arriva da un'altra Jenny su una linea.
            recall_names=(
                include_memory_recent_history
                and msg.channel != "system"
                and not msg.metadata.get("_line_peer")
            ),
            current_runtime_lines=[
                *self._location_runtime_lines(msg.channel, chat_id),
                *screen_runtime_lines(msg.metadata),
                *line_runtime_lines(msg.metadata),
                *self._plan_runtime_lines(msg, session, session.key),
                *self._apps_runtime_lines(session.key),
            ],
        )

    def _apps_runtime_lines(self, session_key: str | None) -> list[str]:
        """Quel che le app del quaderno dicono a Jenny in questo turno (``reader.tell``,
        ``jenny/apps/turns.py``): la seduta a 15 scambi, per esempio."""
        from jenny.apps import turns as app_turns

        return app_turns.runtime_lines(Path(self.workspace), session_key)

    def _app_asides(self, session_key: str | None) -> frozenset[str]:
        from jenny.apps import turns as app_turns

        return app_turns.asides(Path(self.workspace), session_key)

    def _apps_turn_ended(self, msg: InboundMessage, session_key: str) -> None:
        from jenny.apps import turns as app_turns

        app_turns.turn_ended(Path(self.workspace), session_key, msg.metadata)

    async def _dispatch_command_inline(
        self,
        msg: InboundMessage,
        key: str,
        raw: str,
        dispatch_fn: Callable[[CommandContext], Awaitable[OutboundMessage | None]],
    ) -> None:
        """Dispatch a command directly from the run() loop and publish the result.

        Poi il turno si chiude, sempre e dopo la risposta: con cio' che il
        comando ha lasciato da fare (``after_reply``, la chiusura del turno che
        `/stop` e `/new` hanno fermato), o, a sessione ferma, con un
        ``turn_end`` suo (v. :meth:`_close_if_idle`).
        """
        ctx = CommandContext(msg=msg, session=None, key=key, raw=raw, loop=self)
        result = await dispatch_fn(ctx)
        if result:
            await self.bus.publish_outbound(result)
        else:
            logger.warning("Command '{}' matched but dispatch returned None", raw)
        if ctx.after_reply:
            for step in ctx.after_reply:
                await step()
        else:
            await self._close_if_idle(msg, key)

    async def _refuse_reincarnated_project(self, msg: InboundMessage, key: str) -> bool:
        """Rifiuta il turno se la cartella al nome di *key* non e' la sua cartella.

        ``True`` = gia' risposto, il turno non deve partire.

        **Il gemello di :meth:`_refuse_missing_project`, per il caso opposto.**
        Quello scopre che la cartella legata e' *sparita*; questo scopre che ce
        n'e' una, con il nome giusto, e un'anima diversa.

        L'indirizzo di una conversazione di progetto e' il nome della cartella;
        il legame vero e' l'id della wiki, che ogni sessione si annota al primo
        turno (:meth:`_remember_project_id`). Fino al 24/08/2026 quell'id si
        interrogava **solo quando la cartella mancava**: finche' al suo nome
        c'era *una* cartella, nessuno chiedeva se fosse *quella*. Cancellando la
        cartella dal file manager e ricreando un progetto con lo stesso nome, la
        conversazione vecchia riappariva intera nel progetto nuovo — i due id
        erano gia' su disco, diversi, e nessuno li confrontava.

        Le due porte da cui ci si arrivava sono chiuse (la delete generica
        rifiuta una radice di progetto, la creazione chiede cosa fare di una
        conversazione rimasta). Questo controllo resta perche' e' l'unico che
        copre le strade che non passano dalla UI — ``adb``, un ripristino, una
        sincronizzazione, un difetto futuro — e gli stati gia' su disco.

        **Non si indovina quale delle due storie l'utente voglia**, come non lo
        indovina ``find_wiki_by_id`` davanti a due cartelle con lo stesso id:
        si rifiuta, si dice cos'e' successo e si danno le due strade.

        Costa la lettura di una frontmatter, e solo per le chat di progetto la
        cui sessione ha gia' un id annotato. Una wiki **senza** id non fa
        scattare niente: un id assente non e' un errore (v. ``wiki_paths.wiki_id``),
        e trattarlo come discordanza rifiuterebbe ogni wiki fatta a mano. Una wiki
        che l'id l'aveva e l'ha **perso** se lo vede rimettere qui (v. sotto).
        """
        if not is_project_session_key(key):
            return False
        try:
            session = self.sessions.get_or_create(key)
            recorded = session.metadata.get(PROJECT_WIKI_ID_KEY)
            if not recorded:
                return False
            root = self.workspace_scopes.for_project(key).project_path
            if not root.is_dir():
                # Non e' il nostro caso: la cartella che manca ha gia' il suo
                # rifiuto, ed e' quello che sa anche inseguire un rinomino.
                return False
            current = wiki_id(root)
            if current is None:
                # L'id e' **sparito**, non cambiato: un aiutante, un
                # ``python_exec``, adb. Non e' un'altra cartella, e il turno
                # passa — ma prima l'id si rimette, o il prossimo avvio ne
                # conierebbe uno nuovo e chiuderebbe fuori questa chat (Piante,
                # Titan, 26/10). ``restore_wiki_id`` non lo rimette se un'altra
                # cartella lo dichiara: quella conversazione e' sua.
                restore_wiki_id(root, Path(self.workspace))
                return False
            if current == str(recorded):
                return False
        except Exception:
            # Un controllo che non si puo' fare non deve fermare una chat: il
            # difetto che copre e' raro, e bloccare tutto per non saper guardare
            # sarebbe peggio del difetto.
            logger.opt(exception=True).warning(
                "Controllo dell'identita' del progetto non riuscito per {}", key
            )
            return False

        name = project_name(key)
        logger.warning(
            "Reincarnated project: session {} belongs to wiki {}, the folder "
            "is now {}; turn refused", key, recorded, current,
        )
        await self.bus.publish_outbound(OutboundMessage(
            channel=msg.channel,
            chat_id=msg.chat_id,
            content=say("project.reincarnated", name=name),
            metadata={**dict(msg.metadata or {}), "render_as": "text"},
        ))
        return True

    async def _refuse_missing_project(self, msg: InboundMessage, key: str) -> bool:
        """Rifiuta il turno se la cartella del progetto non esiste piu'.

        ``True`` = gia' risposto, il turno non deve partire.

        Fino al passo 6 lo scope veniva costruito comunque e puntava al posto che
        manca: le scritture fallivano tutte, il che era scomodo ma onesto — e
        soprattutto **non era un fallback sulla radice personale**, che avrebbe
        messo il lavoro di un progetto fra i file personali. Qui quel
        comportamento diventa una frase: meglio dirlo prima che scoprirlo a meta'
        turno, dopo che il modello ha letto il contesto e pianificato.

        La causa piu' probabile e' un rinomino della cartella: fino al passo 7
        l'indirizzo di un progetto **e' il nome della sua cartella**, quindi
        rinominarla lascia la chat indietro. Il rifiuto lo dice, perche' e'
        anche il modo di recuperare — rimettere il nome di prima.

        Non tocca la conversazione personale ne' le sessioni interne: senza una
        chiave ``project:`` non c'e' niente da controllare, e la radice
        dell'installazione esiste per definizione (se non esistesse, non
        saremmo qui).
        """
        if not is_project_session_key(key):
            return False
        try:
            root = self.workspace_scopes.for_project(key).project_path
        except Exception:  # pragma: no cover - uno scope irrisolvibile e' gia' un rifiuto
            root = None
        if root is not None and root.is_dir():
            return False
        name = project_name(key)
        if key in self._pending_queues:
            # Un turno di questa chat e' **in volo**, e la riparazione gli
            # sposterebbe i file sotto le mani: quando quel turno finisce, il suo
            # ``sessions.save()`` ricrea il file col nome vecchio — la storia di
            # prima del rinomino piu' lo scambio appena concluso — e quello
            # scambio finisce **fuori** dal progetto rinominato. Cioe' la
            # riparazione, girando adesso, perderebbe esattamente quel che
            # esiste per non perdere.
            #
            # **Rinviata, non messa in coda.** Non c'e' un lavoro da ricordarsi:
            # il rinomino l'ha fatto l'utente fuori da Jenny, quindi non e' un
            # evento che passa da qui una volta sola, e' uno *stato* che si
            # riscontra guardando — il prossimo messaggio di questa chat lo
            # riscontra di nuovo, e il prossimo avvio lo riscontra dal giornale.
            # Una coda aggiungerebbe un compito differito da annullare se la
            # cartella torna al suo nome, e da rieseguire se il processo muore
            # prima di svuotarla: due strade in piu' per lo stesso esito.
            #
            # Il turno non parte comunque (``True``): la cartella manca, quindi
            # iniettare questo messaggio nel turno in volo vorrebbe dire darlo a
            # un turno che non puo' scrivere da nessuna parte.
            logger.info(
                "Rename repair deferred: {} has a turn in flight", key
            )
            await self.bus.publish_outbound(OutboundMessage(
                channel=msg.channel,
                chat_id=msg.chat_id,
                content=say("project.missing_busy", name=name),
                metadata={**dict(msg.metadata or {}), "render_as": "text"},
            ))
            return True
        # **Prima di dire di no, si prova a ritrovarla** (passo 7): se la
        # sessione si e' annotata l'id della sua wiki e quella wiki esiste sotto
        # un altro nome, le tracce della chat prendono il nome nuovo. Il rifiuto
        # del passo 6 era il solo punto che scopre che una cartella legata e'
        # sparita, ed e' quindi anche il posto giusto per la riparazione.
        outcome = self._follow_renamed_project(key)
        if outcome.moved_to is not None:
            await self.bus.publish_outbound(OutboundMessage(
                channel=msg.channel,
                chat_id=msg.chat_id,
                content=say("project.renamed", name=name, moved_to=outcome.moved_to),
                metadata={**dict(msg.metadata or {}), "render_as": "text"},
            ))
            return True
        detail = f" ({outcome.why_not})" if outcome.why_not else ""
        # «Nothing is lost» va detto solo quando e' vero. Dei motivi che
        # ``follow_renamed_project`` puo' dare, quattro descrivono un rifiuto a
        # cose ferme — non c'era niente sotto il nome vecchio, la destinazione ha
        # gia' una conversazione sua, il giornale non si scrive, lo spostamento
        # e' tornato indietro del tutto — e per quelli la frase e' esatta, come
        # per il nome impossibile che il ramo qui sotto racconta a parte. Il
        # quinto, «stopped halfway», dice il contrario: una parte delle tracce e'
        # sotto il nome nuovo. Prometterci sopra «nothing is lost» sarebbe la
        # bugia piu' costosa del passo 7, perche' arriva proprio nel momento in
        # cui l'utente decide se fidarsi o copiarsi la chat a mano.
        if outcome.unopenable is not None:
            # Il solo rifiuto che sa dove e' finita la cartella. Non passa da
            # ``detail``: la si nomina, e si dice la regola invece di rimandare
            # l'utente al chip, che quella cartella non la elenca (T4.1).
            content = say("project.unopenable", name=name, unopenable=outcome.unopenable)
        elif self._project_history_is_split(key):
            content = say("project.split", name=name, detail=detail)
        else:
            content = say("project.missing", name=name, detail=detail)
        await self.bus.publish_outbound(OutboundMessage(
            channel=msg.channel,
            chat_id=msg.chat_id,
            content=content,
            metadata={**dict(msg.metadata or {}), "render_as": "text"},
        ))
        return True

    def _project_history_is_split(self, key: str) -> bool:
        """La storia di *key* e' per meta' sotto un altro nome?

        Si guarda il **giornale**, non il testo del motivo: il motivo e' una
        frase da mostrare, e legarci una decisione vorrebbe dire che riscriverla
        cambia in silenzio quel che l'utente si sente promettere. Il giornale
        invece *e'* il fatto — una voce ancora aperta con questo nome a sinistra
        vuol dire tracce in due posti, e vale anche per una voce lasciata da un
        tentativo precedente, che descrive lo stesso stato.
        """
        try:
            return any(old == key for old, _ in pending_project_renames(self.workspace))
        except Exception:  # pragma: no cover - il giornale illeggibile lo logga da se'
            return False

    def _remember_project_id(self, key: str) -> None:
        """Annota nella sessione l'id della wiki a cui appartiene.

        Una volta sola: se il metadato c'e' gia' non si rilegge niente, quindi il
        costo e' una lettura di frontmatter al primo turno di ogni chat di
        progetto — e quel file il prompt lo legge comunque.

        Una wiki **senza** id non e' un errore: quella chat si comporta come
        prima del passo 7, cioe' un rinomino la lascia indietro. Le wiki create
        dallo scaffolder l'id ce l'hanno dalla nascita, le sette vere lo prendono
        dalla migrazione.
        """
        if not is_project_session_key(key):
            return
        try:
            session = self.sessions.get_or_create(key)
            if session.metadata.get(PROJECT_WIKI_ID_KEY):
                return
            root = self.workspace_scopes.for_project(key).project_path
            found = wiki_id(root)
            if not found:
                return
            session.metadata[PROJECT_WIKI_ID_KEY] = found
            self.sessions.save(session)
        except Exception:
            # WARNING e non DEBUG: senza questo metadato quella chat non sa a
            # quale wiki appartiene, quindi un rinomino della cartella la
            # lascera' indietro. Non e' fatale, ma e' una capacita' persa in
            # silenzio — ed e' esattamente il tipo di silenzio per cui il
            # 22/08 questa riga e' stata alzata di livello: a DEBUG non si
            # vedeva sul telefono, e il difetto e' stato cercato a mano.
            logger.opt(exception=True).warning(
                "Impossibile annotare l'id della wiki per {}: un rinomino della cartella "
                "lascera' indietro questa conversazione",
                key,
            )

    def _follow_renamed_project(self, key: str) -> ProjectFollowOutcome:
        """Cerca la wiki della sessione *key* col suo id e le porta dietro la chat.

        Vedi :class:`ProjectFollowOutcome` per la forma dell'esito.

        **Un nome che non puo' essere una conversazione ferma l'inseguimento**, e
        lo ferma *prima* di ``invalidate`` e prima del giornale. Il rinomino lo fa
        l'utente fuori da Jenny, quindi il nome nuovo non e' passato da nessun
        controllo: portare la chat su ``project:Ricerca ETNA`` la consegnerebbe a
        una chiave che il canale rifiuta (``session_key_for_channel``) e che il
        chip non elenca — cioe' uno spostamento riuscito verso il nulla, mentre
        sotto il nome vecchio la chat funziona ancora. Il rifiuto e' anche il modo
        di recuperare: si dice quale nome e' e quali caratteri servono.
        """
        try:
            session = self.sessions.get_or_create(key)
            recorded = session.metadata.get(PROJECT_WIKI_ID_KEY)
            if not recorded:
                return ProjectFollowOutcome(
                    why_not="this conversation never recorded which wiki it belongs to"
                )
            wikis_dir = self.workspace_scopes.for_project(key).project_path.parent
            target = find_wiki_by_id(wikis_dir, str(recorded))
            if target is None:
                return ProjectFollowOutcome(why_not="no folder here claims that wiki's id")
            if not is_valid_project_name(target.name):
                shown = _shown_folder_name(target.name)
                logger.warning(
                    "Rename not followed: {} is now {!r}, which cannot be a project "
                    "name; traces stay under the old name",
                    key, shown,
                )
                return ProjectFollowOutcome(
                    why_not=f"the folder is now called `{shown}`, which cannot be the "
                            "name of a conversation",
                    unopenable=shown,
                )
            new_key = project_session_key(target.name)
            # La sessione e' in cache e i suoi file stanno per cambiare nome:
            # tenerla vorrebbe dire riscriverla al vecchio nome al primo salvataggio.
            self.sessions.invalidate(key)
            moved, why_not = follow_renamed_project(self.workspace, key, new_key)
            if not moved:
                return ProjectFollowOutcome(why_not=why_not)
            # Dietro la chat vanno anche i cron del quaderno: senza, ogni giro
            # fallirebbe con «notebook gone» e consegnerebbe al nome vecchio.
            from jenny.board.cron_link import follow_renamed_notebook

            follow_renamed_notebook(self.cron_service, project_name(key),
                                    target.name)
            return ProjectFollowOutcome(moved_to=target.name)
        except Exception:
            logger.opt(exception=True).error("Inseguimento del rinomino fallito per {}", key)
            return ProjectFollowOutcome(why_not="looking for it failed")

    async def _refuse_out_of_scope(self, msg: InboundMessage, key: str, command: str) -> bool:
        """``True`` se *command* qui non ha un soggetto: risponde e ferma il turno.

        Il verdetto e la frase vengono da :mod:`jenny.command.scope`, come per i
        comandi del router. ``/init`` e ``/tidy`` continuano a **espandersi** qui
        — quella è una faccenda del turno — ma la loro *disponibilità* è la stessa
        regola di tutti gli altri: prima erano due rifiuti scritti a mano, e la
        tendina ne teneva una terza copia lato client.
        """
        from jenny.command.scope import refusal, spec_for_line

        spec = spec_for_line(command)
        if spec is None:
            return False
        from jenny.command.scope import available

        if available(spec, key):
            return False
        await self.bus.publish_outbound(OutboundMessage(
            channel=msg.channel,
            chat_id=msg.chat_id,
            content=refusal(spec),
            metadata={**dict(msg.metadata or {}), "render_as": "text"},
        ))
        return True

    async def _expand_project_init(
        self, msg: InboundMessage, key: str
    ) -> InboundMessage | None:
        """``/init`` diventa un turno normale, o un rifiuto. ``None`` = gia' risposto.

        **Espansione e non comando del router.** Un handler del router
        *risponde* e basta: non fa girare l'agente, che qui e' tutto il punto —
        leggere la wiki e scrivere il suo ``AGENTS.md``. Espandendo il messaggio
        prima del dispatch, il turno eredita dal passo 1 lo scope e il confine di
        scrittura e dal 2.1 il blocco, senza una seconda strada da tenere
        allineata.

        Quel che si *vede* in chat resta ``/init``: la trascrizione la scrive il
        canale (``channels/websocket.py``) prima del bus, e questa sostituzione
        avviene dopo. Nella sessione — quel che Jenny rilegge — resta invece
        l'espansione, che e' giusto: e' quello che ha davvero visto.
        """
        if await self._refuse_out_of_scope(msg, key, PROJECT_INIT_COMMAND):
            return None
        try:
            # Il nome del file **si calcola**, non si spera: su una wiki che ha
            # ancora `CLAUDE.md` il modello, lasciato a se stesso, constata che
            # `AGENTS.md` non c'e' e ne crea un secondo accanto — visto sul
            # telefono il 22/08, e con due file alla radice il lettore puo' solo
            # sceglierne uno e avvisare. Qui invece la destinazione arriva
            # decisa dallo stesso codice che poi la legge.
            root = self.workspace_scopes.for_project(key).project_path
            existing = wiki_schema_file(root)
            prompt = render_template(
                "agent/project_init.md",
                instructions_path=str(existing or root / "AGENTS.md"),
                orchestrator=self.orchestrator_mode,
            )
        except Exception as exc:
            # Workspace sincronizzato da una versione precedente, o template
            # illeggibile. Meglio dirlo che mandare "/init" al modello come
            # testo: lo interpreterebbe a caso, e scriverebbe comunque un file.
            logger.warning("could not render agent/project_init.md: {}", exc)
            await self.bus.publish_outbound(OutboundMessage(
                channel=msg.channel,
                chat_id=msg.chat_id,
                content=say("cmd.unavailable", command="/init"),
                metadata={**dict(msg.metadata or {}), "render_as": "text"},
            ))
            return None
        return dataclasses.replace(msg, content=prompt)

    async def _expand_project_tidy(
        self, msg: InboundMessage, key: str
    ) -> InboundMessage | None:
        """``/tidy`` diventa un turno normale, o un rifiuto. ``None`` = gia' risposto.

        **Espansione come ``/init``, e non un passaggio interno.** Quel che rende
        buono un riordino chiesto in conversazione è il contesto: la giornata di
        discussione, e l'utente presente a decidere una contraddizione.

        **Le misure le porta il codice.** L'unica cosa che il turno non ha già è
        *quanto* misurano mappa e pagine contro i tetti che le governano, e a occhio
        non si indovina: il 26/08 la passata a mano ha spezzato una pagina da 5.870
        caratteri — buon giudizio, e **sotto** il tetto. Le due misure sono quelle
        del controllo del quaderno (``board/notebook_ops.py``).
        """
        from jenny.board.notebook_ops import MAP_TARGET_CHARS, PAGE_CEILING_CHARS
        from jenny.utils.wiki_paths import iter_wiki_pages, page_chars_if_over, read_wiki_map

        if await self._refuse_out_of_scope(msg, key, PROJECT_TIDY_COMMAND):
            return None
        try:
            root = self.workspace_scopes.for_project(key).project_path
            ceiling = PAGE_CEILING_CHARS
            entries = iter_wiki_pages(root / "wiki")
            over = [
                (rel, chars)
                for rel, _title in entries
                if (chars := page_chars_if_over(root / "wiki" / rel, ceiling)) is not None
            ]
            map_chars = len(read_wiki_map(root))
            # Il layout **si legge dalle pagine**: un quaderno di ricerca le tiene
            # sotto ``concepts/``/``entities/``/``summaries/``, gli altri piatte.
            # Sono le pagine a dichiarare, non le cartelle: una cartella vuota non
            # fa di un quaderno una biblioteca.
            notebook = not any(
                (root / "wiki" / folder).is_dir()
                and any((root / "wiki" / folder).rglob("*.md"))
                for folder in ("concepts", "entities", "summaries")
            )
            prompt = render_template(
                "agent/tidy.md",
                project_path=str(root.relative_to(Path(self.workspace).resolve(strict=False))),
                map_chars=f"{map_chars:,}",
                map_target=f"{MAP_TARGET_CHARS:,}",
                map_over_budget=map_chars > MAP_TARGET_CHARS,
                page_count=len(entries),
                page_max=f"{ceiling:,}",
                notebook=notebook,
                # L'orchestratore non ha ``python_exec`` né un tool che scrive:
                # la ricetta gli dice chi scrive e con cosa si controlla.
                orchestrator=self.orchestrator_mode,
                pages_over="\n".join(
                    f"  - `{rel}` — **{chars:,} characters**"
                    for rel, chars in over
                ),
            )
        except Exception as exc:
            # Stessa scelta di ``/init``: dirlo, invece di mandare "/tidy" al
            # modello come testo — lo interpreterebbe a caso e ristrutturerebbe
            # comunque, senza nessuna delle misure che sono il senso del comando.
            logger.warning("could not render agent/tidy.md: {}", exc)
            await self.bus.publish_outbound(OutboundMessage(
                channel=msg.channel,
                chat_id=msg.chat_id,
                content=say("cmd.unavailable", command="/tidy"),
                metadata={**dict(msg.metadata or {}), "render_as": "text"},
            ))
            return None
        return dataclasses.replace(msg, content=prompt)

    def _effective_session_key(self, msg: InboundMessage) -> str:
        """Return the session key used for task routing and mid-turn injections.

        Delega a ``InboundMessage.session_key``, che e' l'unico posto dove la
        regola vive: override esplicito, altrimenti il canale e il ``chat_id``
        (``jenny.session.keys.session_key_for_channel``).

        **Qui c'era ``UNIFIED_SESSION_KEY`` cablato**, ed era il gemello del
        difetto della sessione fantasma chiuso il 21/08 — con il verso invertito.
        Il chiamante subito sotto confronta questo valore con ``msg.session_key``
        e, se differiscono, *riscrive il messaggio* con un override: una costante
        qui non ignorava la chiave del messaggio, la sovrascriveva. Un messaggio
        mandato a ``project:ricette`` finiva percio' nella conversazione
        personale, e sul telefono si vedeva solo guardando quale file di sessione
        cresceva. Nessun test lo prendeva, perche' tutti provavano gli anelli e
        non la catena.
        """
        return msg.session_key

    def _replay_token_budget(self) -> int:
        """Derive a token budget for session history replay from the context window."""
        if self.context_window_tokens <= 0:
            return 0
        reserved_output = reserved_output_tokens(self.provider)
        budget = (
            self.context_window_tokens
            - max(1, reserved_output)
            - CONTEXT_BUDGET_SAFETY_BUFFER
        )
        return budget if budget > 0 else max(128, self.context_window_tokens // 2)

    async def _run_agent_loop(
        self,
        initial_messages: list[dict],
        on_progress: Callable[..., Awaitable[None]] | None = None,
        on_stream: Callable[[str], Awaitable[None]] | None = None,
        on_stream_end: Callable[..., Awaitable[None]] | None = None,
        on_retry_wait: Callable[[str], Awaitable[None]] | None = None,
        *,
        session: Session | None = None,
        channel: str = INTERNAL_CHANNEL,
        chat_id: str = "direct",
        message_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        session_key: str | None = None,
        pending_queue: asyncio.Queue | None = None,
        ephemeral: bool = False,
        tools: ToolRegistry | None = None,
        turn_token: TurnToken | None = None,
    ) -> tuple[str | None, list[str], list[dict], str, bool]:
        """Run the agent iteration loop.

        *on_stream*: called with each content delta during streaming.
        *on_stream_end(resuming)*: called when a streaming session finishes.
        ``resuming=True`` means tool calls follow (spinner should restart);
        ``resuming=False`` means this is the final response.

        Returns (final_content, tools_used, messages, stop_reason, had_injections).
        """
        self._sync_subagent_runtime_limits()

        def _guarded(cb):
            """No-oppa la callback se il turno è stato ripudiato (epoch bumpato):
            uno zombie abbandonato non deve più emettere delta/progress verso
            l'utente né rientrare nello stato condiviso. ``functools.wraps``
            preserva la firma originale, sondata da ``_on_progress_accepts``
            per capire quali kwargs la callback supporta."""
            if cb is None:
                return None

            @functools.wraps(cb)
            async def _wrapper(*args, **kwargs):
                if not self._turn_epochs.is_current(turn_token):
                    return None
                return await cb(*args, **kwargs)

            return _wrapper

        on_progress = _guarded(on_progress)
        on_stream = _guarded(on_stream)
        on_stream_end = _guarded(on_stream_end)
        on_retry_wait = _guarded(on_retry_wait)

        loop_hook = AgentProgressHook(
            on_progress=on_progress,
            on_stream=on_stream,
            on_stream_end=on_stream_end,
            channel=channel,
            chat_id=chat_id,
            message_id=message_id,
            metadata=metadata,
            session_key=session_key,
            tool_hint_max_length=self.tool_hint_max_length,
            set_tool_context=self._set_tool_context,
            on_iteration=lambda iteration: setattr(self, "_current_iteration", iteration),
            hold_text_for=self._app_asides(session_key),
        )
        hook: AgentHook = loop_hook
        # **Su un turno effimero non cadono tutti gli hook extra: cadono quelli
        # che parlano.** La condizione era ``not ephemeral`` secca, e l'unico hook
        # extra che questa installazione monta e' la contabilita' dei token — cioe'
        # «effimero» voleva dire «non misurato». Misurato il 25/08 su
        # ``token-usage.json``: in 27 giorni il bucket ``dream`` non era comparso
        # **una volta**, mentre Dream girava ogni due ore e il giardiniere su otto
        # wiki. Non un errore di categoria: lavoro
        # non contato affatto, e proprio quello che l'utente non ha chiesto.
        #
        # Chi vuole restare dichiara ``runs_when_ephemeral()``; il default e' ``False``,
        # quindi un hook che parla continua a non essere montato senza fare niente.
        extra = [h for h in self._extra_hooks if not ephemeral or h.runs_when_ephemeral()]
        # Un turno di pianificazione conta le letture del quaderno: senza,
        # ``plan_propose`` rifiuta (``loop_plan.PlanReadHook``).
        plan_reads = self._plan_read_hook(metadata, session_key)
        if plan_reads is not None:
            extra.append(plan_reads)
        if extra:
            hook = CompositeHook([loop_hook] + extra)

        async def _checkpoint(payload: dict[str, Any]) -> None:
            if session is None:
                return
            # Uno zombie ripudiato non deve riscrivere il checkpoint che
            # /stop ha già materializzato e ripulito.
            if not self._turn_epochs.is_current(turn_token):
                return
            self._set_runtime_checkpoint(session, payload)

        # I resoconti di aiutanti consumati a meta turno: marcati ``handled`` a
        # fine turno riuscito (``SubagentManager.mark_handled``), non quando
        # entrano — Jenny li ha in mano solo quando il turno li ha visti tutti.
        drained_subagent_ids: list[str] = []

        async def _drain_pending(*, limit: int = _MAX_INJECTIONS_PER_TURN) -> list[dict[str, Any]]:
            """Drain follow-up messages already waiting in the pending queue.

            Never blocks. A message the user typed, or a subagent result that
            arrived while this turn was running, is injected here; a subagent
            still running when the turn ends is not waited for — its result
            opens a turn of its own (``_process_system_message``).
            """
            # Fino al 02/10/2026 qui il turno restava fermo fino a 300 secondi a
            # ogni chiamata (dopo gli strumenti E dopo la risposta) se un
            # subagent lanciato in questo turno era vivo: il riscontro all'utente
            # arrivava dopo cinque minuti, la chat restava occupata — lock di
            # sessione, slot di concorrenza, wakelock — e Ferma uccideva anche la
            # ricerca. Il prompt dell'orchestratore dice gia' «non aspettare»: il
            # risultato arriva da se', e il chip della casa dice che il lavoro va.
            if pending_queue is None:
                return []

            def _to_user_message(pending_msg: InboundMessage) -> dict[str, Any]:
                # La stessa pulizia di ``_process_message``: un messaggio iniettato
                # a meta' turno non passa di li'.
                content = pending_msg.content
                if isinstance(content, str):
                    content = scrub_lone_surrogates(content)
                media = pending_msg.media if pending_msg.media else None
                if media:
                    content, media = self._prepare_message_media(content, media)
                    media = media or None
                user_content = self.context._build_user_content(content, media)
                message: dict[str, Any] = {"role": "user", "content": user_content}
                # Il ruolo `user` qui è la forma che il modello deve vedere, non
                # un fatto sull'utente: un rientro di subagent entra da questa
                # coda esattamente come un messaggio digitato. La metadata è
                # l'unico posto in cui i due si distinguono ancora, e senza
                # riportarla il dict finisce in storia indistinguibile da una
                # riga scritta davvero (v. `jenny.session.history_meta`).
                injected_event = (
                    pending_msg.metadata.get(INJECTED_EVENT_META)
                    if isinstance(pending_msg.metadata, dict)
                    else None
                )
                if is_plan_turn(pending_msg.metadata):
                    # Un passo del piano arrivato a turno in volo (non dovrebbe:
                    # il driver apre i passi a sessione ferma): resta riconoscibile
                    # come riga sintetica, non diventa una bolla dell'utente.
                    message[INJECTED_EVENT_META] = injected_event
                elif injected_event == SUBAGENT_RESULT_EVENT:
                    message[INJECTED_EVENT_META] = SUBAGENT_RESULT_EVENT
                    task_id = pending_msg.metadata.get("subagent_task_id")
                    if task_id:
                        message["subagent_task_id"] = task_id
                        drained_subagent_ids.append(task_id)
                    if taint := pending_msg.metadata.get(SUBAGENT_TAINT_META):
                        message[SUBAGENT_TAINT_META] = list(taint)
                        # Arrivato a metà turno: da qui il turno lo eredita.
                        note_turn_taint(taint)
                else:
                    message[MID_TURN_META] = True
                    # Scritto dall'utente a turno in corso: sono parole sue.
                    if isinstance(content, str):
                        current_turn_facts().add_user_text(content)
                return message

            items: list[dict[str, Any]] = []
            deferred: list[InboundMessage] = []
            while len(items) < limit:
                try:
                    queued = pending_queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
                # Un turno del piano a meta' turno: vecchio si scarta, dentro un
                # cron aspetta la fine del cron (``LoopPlanMixin._plan_injection``).
                verdict = self._plan_injection(queued, metadata, session_key)
                if verdict == "drop":
                    logger.info("Stale plan turn dropped mid-turn for session {}", session_key)
                    continue
                # La risposta di un'altra Jenny ha sempre un turno suo: iniettata qui
                # passerebbe per parole dell'utente, e il lavoro da farne si
                # mescolerebbe a quello in corso.
                if verdict == "defer" or (
                    isinstance(queued.metadata, dict)
                    and queued.metadata.get(INJECTED_EVENT_META) == PEER_ANSWER_EVENT
                ):
                    deferred.append(queued)
                    continue
                items.append(_to_user_message(queued))
                # Il rientro di un aiutante della pianificazione, anche a meta'
                # turno, e' una lettura del quaderno (``loop_plan.py``).
                if session_key:
                    await self._plan_count_helper_result(queued, session_key)
                    await self._plan_note_step_report(queued, session_key)
            for queued in deferred:
                # Rimesso in coda: a fine turno si ripubblica e diventa un turno suo.
                try:
                    pending_queue.put_nowait(queued)
                except asyncio.QueueFull:
                    await self.bus.publish_inbound(queued)

            return items

        active_session_key = session.key if session else session_key
        effective_scope = self.workspace_scopes.for_turn(
            channel=channel,
            message_metadata=metadata,
            session_metadata=session.metadata if session is not None else None,
            session_key=active_session_key,
        )
        request_ctx = RequestContext(
            channel=channel,
            chat_id=chat_id,
            message_id=message_id,
            session_key=active_session_key,
            metadata=dict(metadata or {}),
            turn_id=current_turn_id(),
        )
        file_state_token = bind_file_states(self._file_state_store.for_session(active_session_key))
        request_token = bind_request_context(request_ctx)
        workspace_token = bind_workspace_scope(effective_scope)
        # Il taint del turno (``security.subagent_policy``): un risultato non
        # fidato ancora in vista fa nascere contaminati i lavori che Jenny avvia.
        in_view = getattr(session, "messages", None)
        if isinstance(in_view, list):
            in_view = in_view[getattr(session, "last_consolidated", 0) or 0:]
        turn_taint_token = bind_turn_taint(
            turn_taint_for(in_view, metadata, SUBAGENT_TAINT_META, TOOL_TAINT_META)
        )
        # Un turno di un passo di un piano scrive nel registro del piano
        # (``plan.work``), col passo: il ritorno toglie il suo lavoro. Gli
        # aiutanti che lancia scrivono nei loro (``_run_subagent`` li lega).
        plan_journal, plan_step = self._plan_journal_of(metadata)
        # Un turno che lavora per la richiesta di un'altra Jenny (``jenny.peers``):
        # le sue scritture nel registro della richiesta, e il cancello sulle
        # uscite legato per tutto il turno (anche gli aiutanti che lancia).
        from jenny.peers import gate as peer_gate

        peer_act = peer_gate.act_of(metadata)
        if plan_journal is None and peer_act is not None:
            plan_journal = self._peer_act_journal(peer_act)
        # Ogni altro turno con un id del filo scrive nel registro suo
        # (``turn-<id>``, ``agent.turn_work``): «Ho fatto» e «Torna a prima».
        turn_ref = None
        if peer_act is None and not _is_step_work(metadata):
            turn_ref, plan_journal = self._turn_work_begin(
                metadata, active_session_key, channel, chat_id)
        journal_token = set_journal(plan_journal, step=plan_step)
        turn_work_token = turn_work.bind(turn_ref)
        peer_gate_token = peer_gate.bind(peer_act)
        # I fatti del turno (``agent.turn_origin``): un turno dell'utente li ha
        # già, legati dalla sua strada; ogni altro — un annuncio, un passo —
        # riceve qui quelli di un turno del sistema, col piano se ne fa parte.
        turn_facts_token = None if turn_facts_bound() else bind_turn_facts(turn_facts_for(
            user_text=None, channel=channel, session_key=active_session_key,
            metadata=metadata,
        ))
        async def _on_context_overflow(new_window: int) -> None:
            """Called by the runner when a context_length error occurs.

            Triggers compaction with the reduced window so the next retry has
            a chance of fitting within the model's limit.

            La finestra ridotta vale **per questo turno**: la porta lo ``spec``
            del runner, e la compattazione qui la vede con
            ``Consolidator.reduced_window``, legata al task del turno. Prima
            finiva in ``self.context_window_tokens`` e nel Consolidator, cioe' in
            ogni turno successivo di ogni sessione fino al riavvio:
            un solo overflow — anche il falso allarme di un
            provider che non dice il limite — dimezzava per sempre la storia
            rimandata al modello. Un modello con una finestra davvero piu' piccola
            si configura (``contextWindowTokens``), non si indovina qui.
            """
            logger.info(
                "Context window reduced {} -> {} for this turn, triggering compaction",
                self.context_window_tokens, new_window,
            )
            if session is not None:
                try:
                    with self.consolidator.reduced_window(new_window):
                        await self.consolidator.maybe_consolidate_by_tokens(
                            session,
                            replay_max_messages=self._max_messages,
                        )
                except Exception:
                    logger.opt(exception=True).debug("Post-overflow compaction failed")

        try:
            result = await self.runner.run(AgentRunSpec(
                initial_messages=initial_messages,
                # ``tools`` arriva gia risolto da ``_process_message``; il
                # fallback resta per i chiamanti diretti (test) che entrano qui
                # senza passare dalla FSM.
                tools=tools or self.tools,
                model=self.model,
                reasoning_effort=self._turn_reasoning_effort((tools or self.tools).tool_names),
                max_iterations=turn_max_iterations(metadata, self.max_iterations),
                max_tool_result_chars=self.max_tool_result_chars,
                hook=hook,
                concurrent_tools=True,
                workspace=effective_scope.project_path,
                session_key=session.key if session else None,
                context_window_tokens=self.context_window_tokens,
                context_block_limit=self.context_block_limit,
                provider_retry_mode=self.provider_retry_mode,
                progress_callback=on_progress,
                stream_progress_deltas=on_stream is not None,
                retry_wait_callback=on_retry_wait,
                checkpoint_callback=_checkpoint,
                injection_callback=_drain_pending,
                superseded_reply_callback=self._line_reply_callback(channel, chat_id, metadata),
                # Il passo di un piano può superare JENNY_LLM_TIMEOUT_S; lo stallo resta
                # coperto da JENNY_STREAM_IDLE_TIMEOUT_S nei provider in streaming.
                llm_timeout_s=plan_wall_llm_timeout_s(
                    session.key if session is not None else session_key,
                ),
                tool_choice=self.tool_choice if self.tool_choice != "auto" else None,
                on_context_overflow=_on_context_overflow,
                closed_reasoning_flagged=session is not None,
            ))
        finally:
            # Se il turno ha usato il telefono, si smette di mostrarlo
            # (``jenny.phone.drive``): pillola, notifica, ritorno alla chat.
            from jenny.agent.tools.context import current_request_context
            from jenny.phone import drive as phone_drive

            await phone_drive.end_turn(current_request_context())
            reset_journal(journal_token)
            turn_work.reset(turn_work_token)
            if turn_ref is not None:
                turn_work.end(turn_ref, plan_journal)
            peer_gate.reset(peer_gate_token)
            if turn_facts_token is not None:
                reset_turn_facts(turn_facts_token)
            reset_turn_taint(turn_taint_token)
            reset_workspace_scope(workspace_token)
            reset_request_context(request_token)
            reset_file_states(file_state_token)
        for drained_id in drained_subagent_ids:
            self._mark_subagent_handled(drained_id)
        # E i resoconti scritti in storia senza turno (risveglio unico per
        # passo): questo turno li ha avuti davanti.
        self._release_held_subagent_results(active_session_key, session)
        self._last_usage = result.usage
        if result.images_stripped and result.final_content:
            # Il fallback in providers/base.py ha tolto le immagini in silenzio
            # dopo un rifiuto non transitorio del provider (modello senza
            # supporto vision) e ha ritentato solo testo: avvisa in chat invece
            # di lasciare che sembri che l'allegato sia stato ignorato.
            notice = "\n\n" + say("turn.images_dropped")
            result.final_content += notice
            if result.messages and result.messages[-1].get("role") == "assistant":
                last = result.messages[-1]
                if isinstance(last.get("content"), str):
                    last["content"] = (last["content"] or "") + notice
            if on_stream:
                await on_stream(notice)
        if result.stop_reason == "max_iterations":
            logger.warning("Max iterations ({}) reached", self.max_iterations)
            # Push final content through stream so streaming channels
            # update the card instead of leaving it empty.
            if on_stream and on_stream_end:
                await on_stream(result.final_content or "")
                await on_stream_end(resuming=False)
        # ``getattr``: i runner finti dei test tornano oggetti senza questi campi.
        error_kind = getattr(result, "error_kind", None)
        if result.stop_reason == "error":
            logger.error(
                "LLM returned error ({}): {}",
                error_kind, (getattr(result, "error", None) or "")[:200],
            )
        return AgentLoopRun(
            (
                result.final_content, result.tools_used, result.messages,
                result.stop_reason, result.had_injections,
            ),
            error_kind=error_kind,
        )

    async def run(self) -> None:
        """Run the agent loop, dispatching messages as tasks to stay responsive to /stop."""
        self._running = True
        logger.info("Agent loop started")

        while self._running:
            try:
                msg = await asyncio.wait_for(self.bus.consume_inbound(), timeout=1.0)
            except asyncio.TimeoutError:
                now = time.monotonic()
                if now - self._last_ttl_check >= self._TTL_CHECK_INTERVAL_S:
                    self._last_ttl_check = now
                    # Siamo dentro un gestore ``except``: un'eccezione qui non
                    # e' ripresa dall'``except Exception`` gemello e uscirebbe
                    # da ``run()`` — cioe' il gateway giu' per un file di
                    # sessione rovinato, e giu' di nuovo a ogni riavvio finche'
                    # il file resta. Il giro TTL non deve poter spegnere il loop.
                    try:
                        self.auto_compact.check_expired(
                            self._schedule_background,
                            active_session_keys=self._pending_queues.keys(),
                        )
                    except Exception:
                        logger.exception("Auto-compact TTL check failed; continuing")
                continue
            except asyncio.CancelledError:
                # Preserve real task cancellation so shutdown can complete cleanly.
                # Only ignore non-task CancelledError signals that may leak from integrations.
                if not self._running or asyncio.current_task().cancelling():
                    raise
                continue
            except Exception as e:
                logger.warning("Error consuming inbound message: {}, continuing...", e)
                continue

            # Una chat passata a un'altra Jenny: il messaggio va a lei e qui non
            # diventa un turno, nemmeno un comando.
            if await self._routed_to_line(msg):
                continue
            raw = msg.content.strip()
            effective_key = self._effective_session_key(msg)
            # Prima di tutto il resto, ``/init`` compreso: se la cartella legata
            # non c'e' piu', il turno non parte.
            # Un rifiuto e' una risposta: il turno si chiude dopo, come quello
            # di un comando (v. `_close_if_idle`).
            if await self._refuse_missing_project(msg, effective_key):
                await self._close_if_idle(msg, effective_key)
                continue
            # La cartella c'e' — ma e' **quella**? Il nome non basta a dirlo.
            if await self._refuse_reincarnated_project(msg, effective_key):
                await self._close_if_idle(msg, effective_key)
                continue
            # La cartella c'e': la sessione si annota di chi e', cosi' il giorno
            # che la cartella cambia nome c'e' da dove ripartire (passo 7).
            self._remember_project_id(effective_key)
            if raw == PROJECT_INIT_COMMAND or raw.startswith(f"{PROJECT_INIT_COMMAND} "):
                expanded = await self._expand_project_init(msg, effective_key)
                if expanded is None:
                    await self._close_if_idle(msg, effective_key)
                    continue
                msg = expanded
                raw = msg.content.strip()
            if raw == PROJECT_TIDY_COMMAND or raw.startswith(f"{PROJECT_TIDY_COMMAND} "):
                expanded = await self._expand_project_tidy(msg, effective_key)
                if expanded is None:
                    await self._close_if_idle(msg, effective_key)
                    continue
                msg = expanded
                raw = msg.content.strip()
            if self.commands.is_priority(raw):
                await self._dispatch_command_inline(
                    msg, effective_key, raw,
                    self.commands.dispatch_priority,
                )
                continue
            if self._cron_turns.defer_if_active(
                msg,
                session_key=effective_key,
                active_session_keys=self._pending_queues.keys(),
            ):
                logger.info(
                    "Deferred cron turn for active session {}",
                    effective_key,
                )
                continue
            # If this session already has an active pending queue (i.e. a task
            # is processing this session), route the message there for mid-turn
            # injection instead of creating a competing task.
            if effective_key in self._pending_queues:
                # Non-priority commands must not be queued for injection;
                # dispatch them directly (same pattern as priority commands).
                if self.commands.is_dispatchable_command(raw):
                    await self._dispatch_command_inline(
                        msg, effective_key, raw,
                        self.commands.dispatch,
                    )
                    continue
                pending_msg = msg
                if effective_key != msg.session_key:
                    pending_msg = dataclasses.replace(
                        msg,
                        session_key_override=effective_key,
                    )
                try:
                    if self._from_another_chat_channel(effective_key, msg):
                        # Il turno in volo risponde sul canale di chi l'ha
                        # aperto: un messaggio scritto da un altro canale, messo
                        # lì dentro, avrebbe la risposta dove chi l'ha scritto
                        # non guarda. Aspetta il suo turno, che risponde a lui.
                        logger.info(
                            "Message from {} waits for its own turn in session {}",
                            msg.channel, effective_key,
                        )
                        raise asyncio.QueueFull
                    self._pending_queues[effective_key].put_nowait(pending_msg)
                except asyncio.QueueFull:
                    logger.warning(
                        "Pending queue full for session {}, falling back to queued task",
                        effective_key,
                    )
                else:
                    logger.info(
                        "Routed follow-up message to pending queue for session {}",
                        effective_key,
                    )
                    continue
            # Compute the effective session key before dispatching
            # This ensures /stop command can find tasks correctly when unified session is enabled
            # Registra la pending-queue di injection PRIMA di create_task (fix
            # race di injection): run() è l'unico consumer, quindi il check
            # "effective_key in self._pending_queues" (sopra) e questa
            # registrazione sono atomici (nessun await in mezzo) → un follow-up
            # viene iniettato nel turno invece di generare un task competitivo.
            # Nel fallback QueueFull (già presente) passiamo None e lascia che
            # _dispatch gestisca come prima.
            injection_queue: asyncio.Queue | None = None
            if effective_key not in self._pending_queues:
                injection_queue = asyncio.Queue(maxsize=20)
                self._pending_queues[effective_key] = injection_queue
                self._queue_channels[injection_queue] = msg.channel
            task = asyncio.create_task(self._dispatch(msg, injection_queue))
            self._active_tasks.setdefault(effective_key, []).append(task)
            task.add_done_callback(
                lambda t, k=effective_key: self._active_tasks.get(k, [])
                and self._active_tasks[k].remove(t)
                if t in self._active_tasks.get(k, [])
                else None
            )

    def _from_another_chat_channel(self, session_key: str, msg: InboundMessage) -> bool:
        """*msg* è scritto dall'utente su un canale diverso da quello del turno in volo.

        La sessione unificata la alimentano quattro canali, e un turno risponde
        su quello che l'ha aperto (più la copia nella vista della WebUI). Vale
        solo fra canali dove l'utente scrive: il rientro di un aiutante o un
        passo del piano (``system``) entrano nel turno in volo come prima.
        """
        queue = self._pending_queues.get(session_key)
        origin = self._queue_channels.get(queue) if queue is not None else None
        return (
            origin in _CHAT_CHANNELS
            and msg.channel in _CHAT_CHANNELS
            and msg.channel != origin
        )

    async def _dispatch(
        self, msg: InboundMessage, pending: "asyncio.Queue | None" = None
    ) -> None:
        """Process a message: per-session serial, cross-session concurrent.

        ``pending`` è la coda di injection mid-turn. Il consumer (``run()``) la
        crea e registra PRIMA di ``create_task`` per chiudere la race di
        injection; i chiamanti legacy (es. cron) passano ``None`` e la coda
        viene creata e registrata qui, sotto il lock, come in origine."""
        session_key = self._effective_session_key(msg)
        if session_key != msg.session_key:
            msg = dataclasses.replace(msg, session_key_override=session_key)
        # Token di epoch del turno: se /stop o /new bumpano l'epoch mentre
        # questo turno è in volo, il turno è "ripudiato" e i suoi effetti
        # vengono scartati ai punti di rientro qui sotto.
        turn_token = self._turn_epochs.issue(session_key)
        current_task = asyncio.current_task()
        if current_task is not None:
            self._turn_tokens_by_task[current_task] = turn_token
        lock = self._session_locks.get(session_key)
        gate = self._concurrency_gate or nullcontext()
        # Identita del turno visibile ai tool (``RequestContext.turn_id``).
        # Legata qui perche _dispatch e il punto da cui passa *ogni* turno che
        # arriva dal bus — WebUI, Telegram, cron, annunci di subagent — mentre
        # ``process_direct`` e l'altro ingresso e la lega per conto suo. Le
        # guardie per-turno dei tool non possono dipendere dal ``message_id``:
        # il canale WebSocket non lo manda (vedi bind_turn_id).
        turn_id_token = bind_turn_id(_new_turn_id(session_key))

        try:
            # `keep_awake` DOPO lock e gate, non prima: l'attesa in coda dietro
            # un altro turno puo' durare minuti, e tenere sveglia la CPU per
            # aspettare sarebbe esattamente lo spreco che la modalita' "turns"
            # esiste per evitare. Da qui in giu' invece si lavora davvero — LLM,
            # tool, persistenza, pubblicazione dell'outbound — e se la CPU si
            # sospende il turno resta congelato a meta'. Il tag e' refcontato:
            # un turno annidato (subagent, tool che rientra) non prende un
            # secondo lock e non lo rilascia sotto il turno esterno.
            async with lock, gate, keep_awake("turn", timeout_s=_TURN_WAKELOCK_TIMEOUT_S):
                # Only the task that owns the session lock may publish the
                # active mid-turn injection queue for this session.
                if pending is None:
                    pending = asyncio.Queue(maxsize=20)
                    self._pending_queues[session_key] = pending
                    self._queue_channels[pending] = msg.channel
                try:
                    on_stream = on_stream_end = None
                    # Un turno silenzioso non streamma: i delta sono pubblicati
                    # sul canale d'origine e comparirebbero in chat per un turno
                    # che poi non consegna nulla — il silenzio promesso, rotto a
                    # metà. Il gate sta qui, all'unico posto che costruisce i
                    # callback di stream, e non nei call site che li ereditano.
                    if msg.metadata.get("_wants_stream") and not self._is_silent_turn(
                        msg, session_key
                    ):
                        # Split one answer into distinct stream segments.
                        stream_base_id = f"{msg.session_key}:{time.time_ns()}"
                        stream_segment = 0

                        def _current_stream_id() -> str:
                            return f"{stream_base_id}:{stream_segment}"

                        async def on_stream(delta: str) -> None:
                            # Secondo gate, sullo stesso asse del primo: là si
                            # decideva se streammare un turno, qui se streammare
                            # ancora. Da quando il tool ``message`` ha consegnato
                            # nella conversazione corrente, il testo finale del
                            # turno viene soppresso (v. ``_assemble_outbound``) —
                            # e ciò che il modello scrive dopo è una nota di
                            # servizio rivolta a se stesso, non all'utente.
                            # Streammarla comunque rendeva la WebUI l'unica
                            # superficie che la vedeva, e — finché
                            # ``_handleMessage`` riusava la bolla — la vedeva *al
                            # posto* dell'avviso. Misurato il 27/08/2026 sul cron
                            # delle 20:00: in chat "L'ho chiamato, aspetto la sua
                            # risposta", su notifica e transcript l'avviso vero.
                            if self._message_tool_spoke():
                                return
                            meta = dict(msg.metadata or {})
                            meta["_stream_delta"] = True
                            meta["_stream_id"] = _current_stream_id()
                            # Transient live-preview: non bloccante, scartabile
                            # sotto backpressure. Il finale del turno è
                            # ``_streamed`` e alla WebUI non si rispedisce: a
                            # recuperare un delta perso è il bus, che mette il
                            # testo intero sullo ``stream_end`` di quello stream
                            # (v. ``MessageBus.try_publish_outbound``).
                            self.bus.try_publish_outbound(OutboundMessage(
                                channel=msg.channel, chat_id=msg.chat_id,
                                content=delta,
                                metadata=meta,
                            ))

                        async def on_stream_end(*, resuming: bool = False) -> None:
                            nonlocal stream_segment
                            meta = dict(msg.metadata or {})
                            meta["_stream_end"] = True
                            meta["_resuming"] = resuming
                            meta["_stream_id"] = _current_stream_id()
                            self.bus.try_publish_outbound(OutboundMessage(
                                channel=msg.channel, chat_id=msg.chat_id,
                                content="",
                                metadata=meta,
                            ))
                            stream_segment += 1

                    # Un piano in pausa fa il turno in sola lettura; da bloccato,
                    # il messaggio e' la risposta (``loop_plan.py``).
                    await self._plan_before_turn(msg, session_key)
                    outcome = await self._process_message(
                        msg, on_stream=on_stream, on_stream_end=on_stream_end,
                        pending_queue=pending, turn_token=turn_token,
                    )
                    if self._turn_epochs.is_current(turn_token):
                        completed_channel = msg.channel
                        completed_chat_id = msg.chat_id
                        # UNICO punto di consegna implicita di un turno. La
                        # decisione e' una funzione dell'ESITO, non della
                        # provenienza del messaggio: un turno silenzioso non
                        # produce ``DELIVERED``, quindi qui non c'e' nulla da
                        # pubblicare e non serve un secondo controllo.
                        if outcome.message is not None:
                            await self.bus.publish_outbound(outcome.message)
                            completed_channel = outcome.message.channel
                            completed_chat_id = outcome.message.chat_id
                        elif msg.channel == INTERNAL_CHANNEL:
                            await self.bus.publish_outbound(OutboundMessage(
                                channel=msg.channel, chat_id=msg.chat_id,
                                content="", metadata=msg.metadata or {},
                            ))
                        elif msg.channel == "system" and ":" in msg.chat_id:
                            # Un turno di sistema che ha parlato solo con ``message``
                            # (il rientro di un aiutante) chiude nella chat d'origine,
                            # come quando consegna. Con ``system`` la WebUI proietta
                            # solo la chat personale: in un quaderno il ``turn_end``
                            # non arrivava e la mascotte restava a pensare.
                            completed_channel, completed_chat_id = msg.chat_id.split(":", 1)
                        await self._deliver_moderator_card(
                            msg, session_key, completed_channel, completed_chat_id,
                        )
                        await self._runtime_events().turn_completed(
                            channel=completed_channel,
                            chat_id=completed_chat_id,
                            session_key=session_key,
                            metadata=msg.metadata,
                        )
                        # Il piano a lista guarda il turno appena chiuso: passo
                        # chiuso → il seguente; aperto senza aiutanti → il
                        # promemoria, poi il blocco. Dopo la consegna, cosi'
                        # la risposta del passo arriva prima del passo dopo.
                        # ``getattr``: un ``_process_message`` finto nei test
                        # torna esiti senza il campo.
                        await self._plan_turn_ended(
                            msg, session_key,
                            stop_reason=getattr(outcome, "stop_reason", ""),
                        )
                        # Un turno dell'utente in un quaderno è un evento per le app
                        # che lo sentono (``jenny/apps/turns.py``): il conto della
                        # seduta lo fa il loro codice, non il modello.
                        self._apps_turn_ended(msg, session_key)
                        # Il rientro di un aiutante di una richiesta di un'altra
                        # Jenny: se era l'ultimo, l'aggiornamento parte.
                        await self._peer_turn_ended(msg, outcome)
                    self._cron_turns.complete(msg, outcome=outcome)
                except asyncio.CancelledError:
                    self._cron_turns.complete(
                        msg,
                        error=asyncio.CancelledError(),
                    )
                    logger.info("Task cancelled for session {}", session_key)
                    # Il contesto parziale del turno interrotto non va perso.
                    # Il checkpoint e' gia' nei metadata della sessione
                    # (``AgentRunner._emit_checkpoint``, a ogni fase del turno),
                    # e porta il turno *intero*: le
                    # iterazioni chiuse in ``prior_messages``, i messaggi
                    # iniettati, e l'iterazione in volo con le sue tool call.
                    # Materializzarlo ora lo rende visibile al turno dopo; prima
                    # portava solo l'ultima iterazione, e le tool call di quelle
                    # precedenti — che avevano girato — sparivano dalla storia.
                    # Un turno RIPUDIATO (epoch bumpato da /stop o /new) salta
                    # il ripristino: lo ha già fatto il comando in modo
                    # sincrono, e questo handler può girare molto più tardi
                    # (task abbandonato) sovrascrivendo stato più recente.
                    if self._turn_epochs.is_current(turn_token):
                        try:
                            key = self._effective_session_key(msg)
                            session = self.sessions.get_or_create(key)
                            if self._restore_runtime_checkpoint(session):
                                self._clear_pending_user_turn(session)
                                self.sessions.save(session)
                                logger.info(
                                    "Restored partial context for cancelled session {}",
                                    key,
                                )
                        except Exception:
                            logger.opt(exception=True).debug(
                                "Could not restore checkpoint for cancelled session {}",
                                session_key,
                            )
                    raise
                except Exception as exc:
                    logger.exception("Error processing message for session {}", session_key)
                    if self._turn_epochs.is_current(turn_token):
                        # Un turno silenzioso non consegna nemmeno i propri
                        # errori: l'utente non ha chiesto questo lavoro e una
                        # bolla d'errore (``error.internal``) in chat sarebbe
                        # rumore per un fallimento che appartiene alla run record
                        # del job. L'eccezione risale comunque al chiamante.
                        if not self._is_silent_turn(msg, session_key):
                            await self.bus.publish_outbound(OutboundMessage(
                                channel=msg.channel, chat_id=msg.chat_id,
                                content=say("error.internal"),
                                metadata={"error": {"kind": "generic"}},
                            ))
                        await self._runtime_events().turn_completed(
                            channel=msg.channel,
                            chat_id=msg.chat_id,
                            session_key=session_key,
                            metadata=msg.metadata,
                        )
                        # Un turno caduto lascia il passo aperto come uno
                        # finito senza chiuderlo: stesso giudizio.
                        await self._plan_turn_ended(msg, session_key)
                    self._cron_turns.complete(msg, error=exc)
                finally:
                    # Drain any messages still in the pending queue and re-publish
                    # them to the bus so they are processed as fresh inbound messages
                    # rather than silently lost.  Only remove our own queue; a
                    # later task waiting on the lock must not be able to steal
                    # cleanup ownership.
                    queue = None
                    if self._pending_queues.get(session_key) is pending:
                        queue = self._pending_queues.pop(session_key, None)
                    else:
                        queue = pending
                    if queue is not None:
                        leftover = 0
                        while True:
                            try:
                                item = queue.get_nowait()
                            except asyncio.QueueEmpty:
                                break
                            await self.bus.publish_inbound(item)
                            leftover += 1
                        if leftover:
                            logger.info(
                                "Re-published {} leftover message(s) to bus for session {}",
                                leftover, session_key,
                            )
                    # Un turno ripudiato non deve segnalare "idle" né toccare lo
                    # stato del turno corrente: un turno più nuovo potrebbe già
                    # essere in esecuzione (/stop compensa via _emit_stop_turn_end).
                    if self._turn_epochs.is_current(turn_token):
                        await self._runtime_events().run_status_changed(
                            msg, session_key, "idle"
                        )
                        self._runtime_events().clear_turn(session_key)
                        await self._cron_turns.publish_next_deferred(session_key)
        finally:
            reset_turn_id(turn_id_token)
            self._release_job_python_globals(session_key)
            if current_task is not None:
                self._turn_tokens_by_task.pop(current_task, None)
            if pending is None and self._turn_epochs.is_current(turn_token):
                await self._runtime_events().run_status_changed(
                    msg, session_key, "idle"
                )
                self._runtime_events().clear_turn(session_key)
                await self._cron_turns.publish_next_deferred(session_key)

    async def _process_system_message(
        self,
        msg: InboundMessage,
        pending_queue: asyncio.Queue | None = None,
        turn_token: TurnToken | None = None,
    ) -> TurnOutcome:
        """Process a system inbound message (e.g. subagent announce)."""
        channel, chat_id = (
            msg.chat_id.split(":", 1) if ":" in msg.chat_id else (INTERNAL_CHANNEL, msg.chat_id)
        )
        logger.info("Processing system message from {}", msg.sender_id)
        key = msg.session_key_override or f"{channel}:{chat_id}"
        # Il turno di annuncio EREDITA la visibilita dell'origine. E' il punto in
        # cui il difetto si manifestava: un subagent lanciato dentro l'heartbeat
        # termina molto dopo la fine del turno che lo ha lanciato, e il suo
        # annuncio apriva un turno nuovo che consegnava in chat senza passare da
        # nessun gate. Qui la ``session_key`` d'origine e' quella interna, quindi
        # il resolver dice SILENT senza bisogno di un caso speciale.
        silent = self._is_silent_turn(msg, key)
        if silent:
            mark_silent_turn(msg.metadata)
        elif channel == WEBSOCKET_CHANNEL:
            # Un turno della WebUI ha l'id che il client manda col messaggio; un
            # turno di sistema non ha un messaggio del client, e senza id la
            # rilettura non accorpa (``home-chat.js``): la frase e il file del
            # rientro di un aiutante, una bolla dal vivo, ricaricando erano due.
            # Nei metadata del messaggio lo ereditano i passi, il tool
            # ``message`` e il ``turn_end``; la risposta finale lo prende qui sotto.
            msg.metadata.setdefault(WEBUI_TURN_METADATA_KEY, f"system:{uuid.uuid4().hex}")
        # Un turno di passo del piano parla del passo aperto *adesso*: uno
        # rimasto sul bus dopo un Ferma o una Pausa non deve fare un passo che
        # l'utente ha fermato (``PlanDriver.step_message_current``).
        is_plan = is_plan_turn(msg.metadata)
        if is_plan and (
            self.plan_driver is None or not self.plan_driver.step_message_current(msg.metadata)
        ):
            logger.info("Stale plan turn dropped for session {}", key)
            # Non e' un turno: il gancio di fine turno non deve giudicarlo.
            msg.metadata[PLAN_STALE_META] = True
            return TurnOutcome.silent()
        # Il turno che chiude un piano finito (``PlanDriver._done_message``) non è
        # un passo, ma il suo testo lo scrive il codice: in storia va come quello
        # di un passo, riga sintetica e non bolla dell'utente.
        driver_row = is_plan or msg.metadata.get(INJECTED_EVENT_META) in (
            PLAN_DONE_EVENT, APP_DONE_EVENT, PEER_ANSWER_EVENT)
        # Il rientro di un aiutante durante una pianificazione e' ancora
        # pianificazione: sola lettura e ``plan_propose`` (``loop_plan.py``).
        await self._plan_system_turn(msg, key)
        session = self.sessions.get_or_create(key)
        if self._restore_runtime_checkpoint(session):
            self.sessions.save(session)
        if self._restore_pending_user_turn(session):
            self.sessions.save(session)

        session, pending = self.auto_compact.prepare_session(session, key)
        if pending:
            # Non e' una compattazione: e' il riassunto archiviato che torna nel
            # prompt, cioe' quasi ogni turno. Il vecchio «Memory compact
            # triggered» a INFO faceva credere a una compattazione continua.
            logger.debug("Archived summary attached to the prompt for {}", key)

        await self.consolidator.maybe_consolidate_by_tokens(
            session,
            replay_max_messages=self._max_messages,
            max_rounds=self.consolidator.INLINE_ROUNDS,
        )
        pending = self.auto_compact.summary_for(session, key)
        is_subagent = msg.sender_id == "subagent"
        followup_state = self._subagent_followup_state(session, msg) if is_subagent else None
        if followup_state in (FollowupState.DELIVERED, FollowupState.EMPTY):
            # Gia' risposto (un annuncio consegnato due volte) o vuoto: un turno
            # qui farebbe solo ripetere la sintesi, o parlare di niente.
            logger.debug(
                "Subagent announce skipped for session {}: {}", key, followup_state.value,
            )
            if followup_state is FollowupState.DELIVERED:
                # Jenny l'ha gia avuto e ci ha risposto: la casa puo togliere
                # la scheda anche se la prima consegna non l'aveva marcato.
                self._mark_subagent_handled(msg.metadata.get("subagent_task_id"))
            return TurnOutcome.silent()
        # Un rientro nuovo di un aiutante della pianificazione e' una lettura del
        # quaderno; uno gia' consegnato o vuoto, scartato qui sopra, no.
        if is_subagent:
            await self._plan_count_helper_result(msg, key)
            # I buchi «To research» di un aiutante del passo aperto, prima di
            # decidere se tenerlo: anche un resoconto tenuto senza turno conta.
            await self._plan_note_step_report(msg, key)
        if is_subagent and not silent and self._hold_subagent_result(
            msg, key, session, followup_state,
        ):
            # In storia senza turno: Jenny si sveglia con l'ultimo del passo.
            return TurnOutcome.silent()
        # Prelude di tooling condiviso con lo stato BUILD della FSM: sincronizza i
        # tool delle app, imposta il contesto tool e azzera lo stato per-turno del
        # MessageTool. Prima veniva fatto solo _set_tool_context, divergendo dalla
        # FSM (nessun sync app, nessun start_turn).
        await self._begin_turn_tooling(
            channel, chat_id, msg.metadata.get("message_id"), msg.metadata, key,
        )
        _hist_kwargs: dict[str, Any] = {
            "max_messages": self._max_messages,
            "max_tokens": self._replay_token_budget(),
            "include_timestamps": True,
            "extend_to_user": is_subagent or driver_row,
            "replay_sent": True,
        }
        # La storia si legge PRIMA di scrivere il rientro, come fa la FSM con un
        # messaggio dell'utente (``_state_build``): la finestra resta ancorata
        # alla domanda vera che ha messo al lavoro il subagent. Letta dopo, la
        # riga sintetica sarebbe la prima ``user`` della coda e la finestra si
        # fermerebbe su di lei, perdendo il turno che l'ha generata.
        history = session.get_history(**_hist_kwargs)
        if followup_state is FollowupState.NEW:
            self._persist_subagent_followup(session, msg)
            logger.debug("Subagent result persisted for session {}", key)
            self.sessions.save(session)
        elif followup_state is FollowupState.PENDING:
            # Scritto da un turno d'annuncio interrotto: e' gia' in ``history``,
            # come ultima riga ``user``, e il contesto runtime ci si unisce sopra.
            self.sessions.save(session)
        plan_row: dict[str, Any] | None = None
        if driver_row:
            # Come il rientro di un aiutante: in storia prima del turno, marcato
            # come riga sintetica, cosi' in chat non diventa una bolla
            # dell'utente e il turno dopo lo rimanda com'e' partito.
            plan_row = self._persist_plan_turn(session, msg)
            self.sessions.save(session)
        # Lo scope dal canale d'origine e dalla chiave, non da ``msg``: il canale
        # di un turno di sistema e' ``system``, e ``for_message`` ci vedeva la
        # radice del workspace — il prompt di un passo del piano, o del rientro
        # di un aiutante nella chat di un quaderno, si costruiva con le
        # istruzioni del workspace invece che con quelle del quaderno. E' lo
        # stesso scope con cui ``_run_agent_loop`` fa girare i tool del turno.
        workspace_scope = self.workspace_scopes.for_turn(
            channel=channel,
            message_metadata=msg.metadata,
            session_metadata=session.metadata,
            session_key=key,
        )

        # Il rientro arriva al modello come messaggio ``user``, la stessa forma
        # dell'iniezione a meta' turno: e' una notizia, non una cosa che ha detto
        # lui. Come ``assistant`` in coda al prompt lo toglievano i provider
        # (``enforce_role_alternation``) e il modello rispondeva alla domanda
        # precedente con i dati vecchi — il 02/10/2026 «ancora in corso» due
        # volte, e la sintesi mai consegnata.
        # Un registro solo per la richiesta e per l'inventario del prompt, come
        # nel turno dell'utente (``_build_initial_messages``): dicono la stessa
        # cosa due volte, e devono venire dalla stessa fonte.
        turn_tools = self._system_turn_tools(msg, key, session, silent=silent)
        # Le funzioni partite dal turno prima (un evento) hanno finito: quel che le app
        # dicono a Jenny (``_apps_runtime_lines``) lo conta già.
        from jenny.apps import turns as app_turns

        await app_turns.settle(Path(self.workspace), key)
        messages = self.context.build_messages(
            available_tools=(turn_tools or self.tools).tool_names,
            history=history,
            current_message=(
                msg.content if followup_state in (None, FollowupState.NEW) else ""
            ),
            channel=channel,
            chat_id=chat_id,
            current_role="user",
            sender_id=msg.sender_id,
            session_summary=pending,
            session_metadata=session.metadata,
            workspace=workspace_scope.project_path,
            session_key=key,
            current_runtime_lines=[
                *self._location_runtime_lines(channel, chat_id),
                *self._plan_runtime_lines(msg, session, key),
                *self._apps_runtime_lines(key),
            ],
        )
        # Il rientro si rimandera' com'e' partito (``SENT_CONTENT_META``): scritto
        # qui sopra, il messaggio costruito e' lui solo se in coda non c'era gia'
        # una riga ``user``; scritto da un turno interrotto, e' lui la coda su cui
        # il contesto runtime si e' unito. Prima del blocco del monitor, che
        # non si salva.
        announce_row = self._subagent_followup_row(session, msg) if is_subagent else None
        if announce_row is not None and (
            followup_state is FollowupState.PENDING
            or not (history and history[-1].get("role") == "user")
        ):
            record_sent_content(announce_row, messages)
        if plan_row is not None and not (history and history[-1].get("role") == "user"):
            record_sent_content(plan_row, messages)
        if (
            followup_state in (FollowupState.NEW, FollowupState.PENDING)
            and messages[-1].get("role") == "user"
        ):
            # Il rientro arriva al runner riconoscibile come quello iniettato a
            # meta' turno: se il provider rifiuta di rispondere, e' la riga che
            # il recovery toglie dalla richiesta (``_recover_provider_refusal``).
            # Un dict nuovo, e fuori dal salvataggio (``save_skip``): la storia
            # non cambia, e il provider il marcatore non lo vede.
            messages[-1] = {**messages[-1], INJECTED_EVENT_META: SUBAGENT_RESULT_EVENT}
        self._settle_closed_reasoning(session, messages)
        # Un monitor che delega il controllo con ``spawn`` non ha un esito nel
        # turno che lo delega: `spawn` ritorna subito. QUESTO turno è l'unico che
        # il risultato ce l'ha, ed è già quello a cui il prompt del monitor
        # affida la decisione di parlare; qui riceve anche il modo di registrare
        # l'esito. Il blocco è vuoto per ogni altra sessione e per un monitor
        # che non ha delegato niente, quindi nessun altro annuncio cambia di un
        # byte. Aggiunto DOPO ``build_messages`` e fuori dal salvataggio
        # (``save_skip``): è un'istruzione per questo turno, non un messaggio
        # della conversazione.
        followup = self._monitor_followup() if is_subagent else None
        followup_block = ""
        if followup is not None:
            try:
                followup_block = followup.prompt_block(key)
            except Exception:
                logger.exception("Monitor follow-up: could not build the prompt block")
        if followup_block:
            messages.append({"role": "user", "content": followup_block})
        # Il rientro di un subagent e' gia' in storia (scritto qui sopra, o dal
        # turno interrotto): si salta tutto il prompt, che sia finito in un
        # messaggio suo o unito a una coda ``user``. Un altro messaggio di
        # sistema invece va salvato, e salta solo cio' che lo precede.
        save_skip = len(messages) if is_subagent or driver_row else 1 + len(history)
        t_wall = time.time()
        # Un turno d'annuncio che parlera' nella chat si fa vedere come un turno
        # dell'utente: ``running`` e i passi dei tool sulla chat d'origine, poi
        # ``idle``. Fino al 07/10/2026 non emetteva niente, per non accendere la
        # bolla per un lavoro di sottofondo; ma un annuncio visibile finisce
        # comunque in chat, e l'utente che ci scrive dentro viene iniettato qui.
        # Sul Titan: 453 s di lavoro su un «metti il tasto», e a schermo niente.
        # Il turno silenzioso (monitor, lavori interni) resta invisibile.
        origin = None if silent else InboundMessage(
            channel=channel, sender_id=msg.sender_id, chat_id=chat_id, content="",
            metadata=dict(msg.metadata or {}),
        )
        on_progress = None
        if origin is not None:
            on_progress = await self._build_bus_progress_callback(origin)
            await self._runtime_events().run_status_changed(
                origin, key, "running", started_at=t_wall,
            )
        try:
            run = await self._run_agent_loop(
                messages, on_progress=on_progress,
                session=session, channel=channel, chat_id=chat_id,
                message_id=msg.metadata.get("message_id"),
                metadata=msg.metadata,
                session_key=key,
                pending_queue=pending_queue,
                turn_token=turn_token,
                # Il registro del loop meno i tool del piano che questo turno
                # non puo' usare: un passo aperto li mostra, il resto no.
                tools=turn_tools,
            )
            final_content, tools_used, all_msgs, stop_reason, had_injections = run
        finally:
            if origin is not None:
                await self._runtime_events().run_status_changed(origin, key, "idle")
        # Re-sync dei tool delle app dopo l'esecuzione (mirror dello stato RUN):
        # il turno può aver creato/eliminato app durante il run.
        await self._sync_apps_and_notify()
        wall_done = time.time()
        latency_ms = max(0, int((wall_done - t_wall) * 1000))
        # I turni di sistema non passano dalla FSM: guardia di ripudio
        # esplicita prima di scrivere la history.
        if not self._turn_epochs.is_current(turn_token):
            raise asyncio.CancelledError()
        # Persistenza di fine turno condivisa con lo stato SAVE della FSM.
        # ``clear_pending=False`` è una differenza deliberata: il path di sistema
        # non azzera il pending user turn (a differenza del path utente), per non
        # scartare un messaggio utente arrivato durante un turno di background.
        self._finalize_turn_save(
            session,
            all_msgs,
            save_skip,
            turn_latency_ms=latency_ms,
            session_key=key,
            ephemeral=False,
            clear_pending=False,
            turn=turn_work.turn_id_of(msg.metadata),
        )
        if is_subagent:
            # Il resoconto e in storia e il turno che lo presenta e finito.
            self._mark_subagent_handled(msg.metadata.get("subagent_task_id"))
        spoke_via_tool = self._message_tool_spoke()
        if silent:
            # Un turno di sistema silenzioso non ha un outbound: ne il contenuto
            # ne il fallback. Il vecchio contratto ("restituisce SEMPRE una
            # risposta") e' esattamente cio che consegnava all'utente il
            # riempitivo di un lavoro che non aveva chiesto; l'unico modo di
            # parlare resta il tool ``message``.
            # ``final_text`` viaggia anche qui: un turno silenzioso non consegna
            # nulla, ma la sua risposta finale resta l'unico posto in cui il
            # modello puo' dichiarare un esito su di se' senza parlare.
            # Un'astensione dichiarata col tool ``nothing_to_report`` vale come la
            # riga che il modello avrebbe dovuto scrivere: la si trascrive qui,
            # dopo ``_finalize_turn_save``, cosi' il verdetto arriva al
            # registratore senza entrare nella history.
            text = (final_content or "") + self._nothing_to_report_lines()
            if followup is not None:
                # L'esito di un controllo delegato si scrive qui e in nessun
                # altro posto: questo turno non torna al dispatcher cron — è
                # nato dal bus — e con lui finirebbe l'unica occasione di
                # registrarlo. Isolato: un registratore rotto non deve poter
                # far fallire un turno di background.
                try:
                    followup.record(key, final_text=text, spoke=spoke_via_tool)
                except Exception:
                    logger.exception("Monitor follow-up: could not record the outcome")
            return (
                TurnOutcome.spoke_via_tool(final_text=text, stop_reason=stop_reason)
                if spoke_via_tool
                else TurnOutcome.silent(final_text=text, stop_reason=stop_reason)
            )
        subagent_status = msg.metadata.get("subagent_status")
        if (is_subagent and subagent_status not in (None, "ok")
                and ("subagent_restart" in tools_used
                     # Un aiutante fermato al budget, o da un provider che non
                     # rispondeva, si fa continuare con ``subagent_send``
                     # (``subagent_announce.md``): come un rilancio, in chat parla
                     # solo il lavoro ripreso. Solo se l'invio a QUESTO aiutante
                     # e' andato: un invio rifiutato, o a un altro aiutante,
                     # lascia l'utente senza notizie. Sul telefono, il 25/10/2026,
                     # l'interrotto mancava: in chat era arrivato «si è arenato su
                     # un errore di rete, l'ho ripreso».
                     or ((subagent_status == "budget"
                          or msg.metadata.get("subagent_interrupted") is True)
                         and self._sent_to_announced_helper(
                             all_msgs[save_skip:], msg.metadata)))):
            # Un subagent caduto e rilanciato: in chat parla solo l'esito del
            # rilancio. Il 07/10/2026 l'utente si e' visto arrivare «piccolo
            # intoppo, l'ho rilanciato» e poi il risultato vero, e ha chiesto che
            # resti solo il secondo. La risposta resta nella storia, cosi' Jenny
            # sa di averlo rilanciato.
            logger.info("Subagent relaunched after a failure; no message to {}", key)
            return TurnOutcome.silent(final_text=final_content or "", stop_reason=stop_reason)
        if is_plan and not (final_content or "").strip():
            # Un passo chiuso coi soli tool non ha niente da dire: il riempitivo
            # «Background task completed.» sarebbe una bolla vuota di senso, e la
            # scheda del piano mostra gia' l'avanzamento.
            return TurnOutcome.silent(final_text="", stop_reason=stop_reason)
        if spoke_via_tool and not had_injections:
            # Come nel path utente (``_assemble_outbound``): se ``message`` ha gia'
            # parlato nella chat d'origine, la risposta finale e' un doppione.
            # L'annuncio di un aiutante le chiede di mettere il riassunto nel
            # messaggio col file (``subagent_announce.md``); e il 28/10/2026 sul
            # s22 la chat mostrava due volte la stessa frase. Un utente che ha
            # scritto a meta' turno aspetta invece la risposta: quella resta.
            return TurnOutcome.spoke_via_tool(
                final_text=final_content or "", stop_reason=stop_reason,
            )
        # Altrimenti un turno di sistema VISIBILE restituisce sempre una risposta
        # (contenuto o fallback).
        content = final_content or "Background task completed."
        outbound_metadata: dict[str, Any] = {}
        if blank_kind := _BLANK_TURN_ERROR_KINDS.get(stop_reason):
            # Come nel turno dell'utente (``_assemble_outbound``).
            outbound_metadata["error"] = {"kind": blank_kind}
        if origin_message_id := msg.metadata.get("origin_message_id"):
            outbound_metadata["origin_message_id"] = origin_message_id
        if turn_id := msg.metadata.get(WEBUI_TURN_METADATA_KEY):
            outbound_metadata[WEBUI_TURN_METADATA_KEY] = turn_id
        # Il rientro di un aiutante lanciato da un turno della linea: la
        # risposta torna all'altra Jenny (``PeerLines.on_outbound``). Senza,
        # sui due emulatori (23/11) restava su questo telefono.
        from jenny.peers.line import line_mark, line_metadata

        outbound_metadata.update(line_metadata(line_mark(msg.metadata)))
        return TurnOutcome.delivered(
            OutboundMessage(
                channel=channel,
                chat_id=chat_id,
                content=content,
                metadata=outbound_metadata,
            ),
            stop_reason=stop_reason,
        )

    async def shutdown(self, *, timeout_s: float = 10.0) -> None:
        """Il drain di :class:`LoopTasksMixin`, preceduto dai timer del risveglio unico.

        Prima di tutto il resto: un risveglio che scatta mentre i turni si
        drenano pubblicherebbe un turno che nessuno prenderà più
        (``PlanDriver.close_held_timers``).
        """
        close: Any = getattr(self.plan_driver, "close_held_timers", None)
        if close is not None:
            try:
                await close()
            except Exception:  # noqa: BLE001 — lo shutdown va avanti comunque
                logger.opt(exception=True).warning("Plan wake-up timers not closed")
        await super().shutdown(timeout_s=timeout_s)

    def _system_turn_tools(
        self, msg: InboundMessage, key: str, session: Session, *, silent: bool,
    ) -> ToolRegistry | None:
        """Il registro di un turno di sistema: lo stesso del turno dell'utente in quella chat.

        Lo calcola :meth:`_turn_tool_view` col canale e la chat d'origine (un
        turno di sistema arriva su ``system``, con l'origine nel ``chat_id``).
        Non e' solo pulizia: il rientro di un aiutante che portava tool diversi
        dal turno prima non ritrovava niente nella cache del provider (0 token
        su ~21,7k sul s22 il 28/10/2026). Una copia delle sue regole ne
        perdeva alcune (``suggest_notebook``, ``recall_history`` e le azioni
        delle app non posate nei quaderni, ``notebook`` in un progetto che non
        e' un quaderno): un filtro solo, e le due liste non possono divergere.
        """
        channel, chat_id = (
            msg.chat_id.split(":", 1) if ":" in msg.chat_id else (INTERNAL_CHANNEL, msg.chat_id)
        )
        origin = dataclasses.replace(msg, channel=channel, chat_id=chat_id)
        return self._turn_tool_view(origin, session, key, silent=silent)

    def _hold_subagent_result(
        self,
        msg: InboundMessage,
        key: str,
        session: Session,
        followup_state: FollowupState | None,
    ) -> bool:
        """Scrive in storia il resoconto di un aiutante **senza turno**, se va tenuto.

        Il risveglio unico per passo (``PlanDriver.hold_helper_result``): con un
        piano in corsa, il resoconto riuscito di un aiutante il cui fratello
        dello stesso passo lavora ancora non apre un turno — niente chiamata al
        modello, niente messaggio in uscita. La riga si scrive come per un turno
        d'annuncio, così il turno dell'ultimo resoconto le vede tutte, e i
        controlli che contano una riga per id (doppioni, letture del piano)
        restano com'erano. ``handled`` arriva solo al risveglio
        (:meth:`_release_held_subagent_results`).

        Solo un esito ``ok``: un errore, un budget o uno stop svegliano subito,
        perché Jenny deve poter far continuare o rilanciare l'aiutante. A metà
        turno non si tiene niente: Jenny è sveglia comunque, e il resoconto
        entra nel turno in volo (``_drain_pending``).
        """
        if followup_state not in (FollowupState.NEW, FollowupState.PENDING):
            return False
        meta = msg.metadata if isinstance(msg.metadata, dict) else {}
        if meta.get("subagent_status") != "ok":
            return False
        driver = self.plan_driver
        hold: Any = getattr(driver, "hold_helper_result", None)
        if hold is None:
            return False
        try:
            held = hold(key, meta.get("subagent_task_id")) is True
        except Exception:  # noqa: BLE001 — nel dubbio il turno parte, come prima
            logger.opt(exception=True).warning("Helper result hold failed for {}", key)
            return False
        if not held:
            return False
        if followup_state is FollowupState.NEW:
            self._persist_subagent_followup(session, msg)
        # PENDING: la riga c'e' gia' (``_subagent_followup_state`` l'ha riportata
        # a ``user``), e si salva com'e'.
        self.sessions.save(session)
        # Non e' un turno: il gancio di fine turno del piano non lo giudica (lo
        # stesso marcatore di un turno di passo vecchio, ``_plan_turn_ended``).
        msg.metadata[PLAN_STALE_META] = True
        logger.info(
            "Subagent result {} recorded without a turn for session {}: {}",
            meta.get("subagent_task_id"), key, FollowupState.HELD.value,
        )
        return True

    def _release_held_subagent_results(
        self, session_key: str | None, session: Session | None = None,
    ) -> None:
        """Marca ``handled`` i resoconti tenuti di *session_key*: un turno li ha visti.

        Lo chiama :meth:`_run_agent_loop` alla fine di ogni turno riuscito: le
        righe tenute stanno in storia, quindi qualunque turno della sessione —
        quello dell'ultimo resoconto, il risveglio del driver, o un messaggio
        dell'utente arrivato nel mezzo — le ha avute davanti. Il driver spegne
        il suo timer nello stesso momento.

        Solo quelli la cui riga c'e' ancora: un ``/new`` nel frattempo ha
        buttato la conversazione, e Jenny quei resoconti non li ha mai visti —
        si lasciano cadere, senza ``handled``.
        """
        driver = self.plan_driver
        take: Any = getattr(driver, "take_held_results", None)
        if not session_key or take is None:
            return
        try:
            held = list(take(session_key) or ())
        except Exception:  # noqa: BLE001 — contabilita della casa, come mark_handled
            logger.opt(exception=True).debug("Held helper results not released for {}", session_key)
            return
        if not held:
            return
        if session is not None:
            in_history = {
                row.get("subagent_task_id")
                for row in session.messages
                if row.get(INJECTED_EVENT_META) == SUBAGENT_RESULT_EVENT
            }
            gone = [task_id for task_id in held if task_id not in in_history]
            if gone:
                logger.info("Held helper results dropped, no longer in history: {}", gone)
            held = [task_id for task_id in held if task_id in in_history]
        for task_id in held:
            self._mark_subagent_handled(task_id)

    #: L'inizio dei risultati di ``subagent_send`` che non hanno mandato niente
    #: (``SubagentSendTool.execute``: target sconosciuto, doppione, pool pieno),
    #: e quello di un'eccezione del tool (``ToolRegistry``).
    _SEND_REFUSED_PREFIXES = ("Cannot send", "Refused", "Error")

    def _sent_to_announced_helper(
        self, turn_messages: list[dict[str, Any]], metadata: Mapping[str, Any] | None,
    ) -> bool:
        """Questo turno ha mandato davvero un ``subagent_send`` all'aiutante annunciato.

        Il bersaglio e' il ``task_id`` dell'annuncio o il suo lineage (``send``
        accetta entrambi); riuscito = il risultato del tool non e' un rifiuto.
        Senza questo, un invio fallito o diretto a un altro aiutante zittiva il
        turno d'annuncio, e l'utente non sapeva che l'aiutante si era fermato.
        """
        meta = metadata if isinstance(metadata, Mapping) else {}
        targets = {
            value for value in (meta.get("subagent_task_id"), meta.get("subagent_lineage_id"))
            if isinstance(value, str) and value
        }
        if not targets:
            return False
        aimed: set[str] = set()
        for message in turn_messages:
            role = message.get("role")
            if role == "assistant":
                for call in message.get("tool_calls") or ():
                    if not isinstance(call, Mapping):
                        continue
                    function = call.get("function")
                    function = function if isinstance(function, Mapping) else call
                    if function.get("name") != "subagent_send":
                        continue
                    arguments = function.get("arguments")
                    if isinstance(arguments, str):
                        try:
                            arguments = json.loads(arguments)
                        except ValueError:
                            continue
                    if (isinstance(arguments, Mapping)
                            and arguments.get("task_id") in targets and call.get("id")):
                        aimed.add(str(call["id"]))
            elif role == "tool" and message.get("tool_call_id") in aimed:
                content = message.get("content")
                if isinstance(content, list):
                    content = "".join(
                        part.get("text", "") for part in content if isinstance(part, Mapping)
                    )
                if isinstance(content, str) and not content.lstrip().startswith(
                    self._SEND_REFUSED_PREFIXES
                ):
                    return True
        return False

    def _mark_subagent_handled(self, task_id: Any) -> None:
        """``SubagentManager.mark_handled`` per un resoconto che Jenny ha avuto.

        Non solleva: e contabilita della casa, e un turno finito non deve
        fallire per lei. ``getattr``: nei test il manager e spesso un finto.
        """
        if not isinstance(task_id, str) or not task_id:
            return
        mark = getattr(self.subagents, "mark_handled", None)
        if not callable(mark):
            return
        try:
            mark(task_id)
        except Exception:  # noqa: BLE001 — vedi docstring
            logger.opt(exception=True).debug("Subagent handled mark failed for {}", task_id)

    async def _process_message(
        self,
        msg: InboundMessage,
        session_key: str | None = None,
        on_progress: Callable[..., Awaitable[None]] | None = None,
        on_stream: Callable[[str], Awaitable[None]] | None = None,
        on_stream_end: Callable[..., Awaitable[None]] | None = None,
        pending_queue: asyncio.Queue | None = None,
        ephemeral: bool = False,
        tools: ToolRegistry | None = None,
        turn_token: TurnToken | None = None,
        on_retry_wait: Callable[[str], Awaitable[None]] | None = None,
    ) -> TurnOutcome:
        """Process a single inbound message and return its outcome."""
        # Un surrogato UTF-16 isolato (un frame tagliato dentro un'emoji) diventa
        # U+FFFD qui, al confine del turno: arrivato in sessione, faceva fallire
        # ogni salvataggio fino al riavvio.
        if isinstance(msg.content, str):
            clean = scrub_lone_surrogates(msg.content)
            if clean != msg.content:
                msg = dataclasses.replace(msg, content=clean)
        if msg.channel == "system":
            return await self._process_system_message(
                msg,
                pending_queue=pending_queue,
                turn_token=turn_token,
            )

        key = session_key or msg.session_key
        t0 = time.time()
        # Visibilita risolta QUI, una volta, al confine del turno; se e' SILENT
        # il fatto viene marchiato nei metadata cosi i consumatori a valle che
        # hanno solo il messaggio (tool ``message``, ramo d'errore, annuncio di
        # un subagent) non devono ridedurlo dalla session key. Marchio solo il
        # caso SILENT: i metadata inbound finiscono nell'outbound, e un turno
        # visibile non deve trascinare un flag fino al client.
        silent = resolve_turn_visibility(
            msg.metadata, channel=msg.channel, session_key=key
        ).silent
        if silent:
            mark_silent_turn(msg.metadata)
        ctx = TurnContext(
            msg=msg,
            session=None,
            session_key=key,
            state=TurnState.RESTORE,
            # Stessa identita che i tool vedono in ``RequestContext.turn_id``:
            # il turno nei log e il turno su cui si delimitano le guardie sono
            # la stessa cosa, non due numerazioni parallele. Il fallback copre i
            # chiamanti diretti (test), che non passano da _dispatch.
            turn_id=current_turn_id() or _new_turn_id(key),
            turn_wall_started_at=t0,
            on_progress=on_progress,
            on_retry_wait=on_retry_wait,
            on_stream=on_stream,
            on_stream_end=on_stream_end,
            pending_queue=pending_queue,
            ephemeral=ephemeral,
            # Un turno silenzioso (cron monitor, annuncio nato da
            # lavoro interno) ha l'outbound finale soppresso SEMPRE, e l'unico
            # modo che il modello ha di parlare e chiamare il tool ``message``
            # durante il turno. Non c'e un token sentinella da parsare ne una
            # chiamata LLM in piu.
            silent=silent,
            # Risolto QUI, una volta, non piu in basso: il registry di questo
            # turno decide due cose che devono coincidere — cosa il modello puo
            # chiamare e cosa il prompt gli dichiara di avere. Finche la
            # risoluzione stava solo davanti al runner, chi costruiva il prompt
            # rispondeva da solo alla stessa domanda, e con un registry
            # sostituito (Dream) rispondeva diverso.
            tools=tools or self.tools,
            turn_token=turn_token,
        )

        while ctx.state is not TurnState.DONE:
            # Guardia unica di ripudio per la FSM: uno zombie che si risveglia
            # da un RUN bloccato la incontra prima di SAVE/RESPOND e confluisce
            # nel path CancelledError di _dispatch (già guardato dall'epoch).
            if not self._turn_epochs.is_current(ctx.turn_token):
                raise asyncio.CancelledError()
            handler_name = f"_state_{ctx.state.name.lower()}"
            handler = getattr(self, handler_name, None)
            if handler is None:
                raise RuntimeError(f"Missing state handler for {ctx.state}")

            t0 = time.perf_counter()
            try:
                event = await handler(ctx)
            except Exception:
                duration = (time.perf_counter() - t0) * 1000
                ctx.trace.append(
                    StateTraceEntry(
                        state=ctx.state,
                        started_at=t0,
                        duration_ms=duration,
                        event="",
                        error="exception",
                    )
                )
                raise

            duration = (time.perf_counter() - t0) * 1000
            ctx.trace.append(
                StateTraceEntry(
                    state=ctx.state,
                    started_at=t0,
                    duration_ms=duration,
                    event=event,
                )
            )
            logger.debug(
                "[turn {}] State {} took {:.1f}ms -> event {}",
                ctx.turn_id,
                ctx.state.name,
                duration,
                event,
            )

            next_state = self._TRANSITIONS.get((ctx.state, event))
            if next_state is None:
                raise RuntimeError(
                    f"[turn {ctx.turn_id}] No transition from {ctx.state} "
                    f"on event {event!r}"
                )
            ctx.state = next_state

        logger.debug(
            "[turn {}] Turn completed after {} states",
            ctx.turn_id,
            len(ctx.trace),
        )
        return TurnOutcome.of(
            ctx.outbound,
            spoke_via_tool=ctx.spoke_via_tool,
            # Il gate e' ``ctx.silent`` e non "il tool ha rifiutato":
            # ``TurnOutcome.delivered`` fa ``final_text or message.content``,
            # quindi una riga sintetica su un turno consegnato sostituirebbe il
            # testo consegnato come esito registrato. ``ctx.final_content`` resta
            # intatto — la history della sessione e' gia' stata scritta da SAVE.
            final_text=(ctx.final_content or "")
            + (self._nothing_to_report_lines(ctx.tools) if ctx.silent else ""),
            stop_reason=ctx.stop_reason,
        )

    def _nothing_to_report_lines(self, tools: ToolRegistry | None = None) -> str:
        """Le righe di marcatore che il turno ha dichiarato astenendosi.

        Vuota quasi sempre, e vuota per costruzione fuori da un turno silenzioso.
        *tools* esiste per la stessa ragione per cui esiste in
        :meth:`_message_tool_spoke`: lo stato vive in una ContextVar **per
        istanza**, e con un registry sostituito leggere l'istanza di default
        darebbe sempre la risposta sbagliata.
        """
        return declared_marker_lines((tools or self.tools).get("nothing_to_report"))

    def _message_tool_spoke(self, tools: ToolRegistry | None = None) -> bool:
        """Il tool ``message`` ha già consegnato verso il target d'origine in questo turno.

        Lettore unico del flag, e non è un accorpamento estetico: da questo booleano
        pendono tre decisioni che devono restare la stessa decisione — il gate dello
        stream in :meth:`_dispatch`, la soppressione della risposta finale qui sotto e
        il ``_streamed`` con cui il dispatcher decide se ri-consegnarla. Se divergessero
        di un caso, la WebUI mostrerebbe di nuovo qualcosa che gli altri canali non
        hanno (o, nel verso opposto, non mostrerebbe niente).

        *tools* esiste perché il flag vive in una ContextVar **per istanza**: con un
        registry sostituito (l'idioma di Dream) leggere l'istanza di default
        darebbe sempre ``False``. Chi ha il registry del turno lo passa.
        """
        mt = (tools or self.tools).get("message")
        return isinstance(mt, MessageTool) and mt._sent_in_turn

    async def _deliver_moderator_card(
        self, msg: InboundMessage, session_key: str, channel: str, chat_id: str,
    ) -> None:
        """Quel che il moderatore ha fermato nel turno, come messaggio a sé col tasto.

        Dopo la risposta e prima del ``turn_end``: la casa lo disegna come scheda
        (``agent_ui.moderator_stop``, ``shared/unlock-card.js``), Telegram gli mette
        sotto il tasto in linea, gli altri canali ne leggono il testo. È del codice,
        non di Jenny: per questo non sta nella sua risposta.
        """
        from jenny.security import moderator

        card = moderator.take_card(session_key)
        if not card:
            return
        text = str(card.pop("text", ""))
        if card.get("reminder") and self._is_silent_turn(msg, session_key):
            await self._deliver_reminder_card_alone(msg, card, text, channel, chat_id)
            return
        meta = {
            k: v for k, v in dict(msg.metadata or {}).items()
            if k not in ("_wants_stream", "_stream_delta", "_stream_end", "_streamed")
        }
        meta[OUTBOUND_META_AGENT_UI] = {"moderator_stop": card}
        outbound = OutboundMessage(channel=channel, chat_id=chat_id, content=text, metadata=meta)
        await self.bus.publish_outbound(outbound)
        if card.get("reminder") and meta.get(CRON_MIRROR_META) and self.mirror_delivery:
            # Il promemoria di un quaderno arriva anche su Telegram: la sua scheda
            # pure, coi tasti (``ChannelDeliverer.mirror``).
            try:
                await self.mirror_delivery(outbound)
            except Exception:  # noqa: BLE001 — la scheda nella chat è già partita
                logger.exception("moderator: Telegram copy of a reminder card failed")

    async def _deliver_reminder_card_alone(
        self, msg: InboundMessage, card: dict[str, Any], text: str, channel: str, chat_id: str,
    ) -> None:
        """La scheda di un promemoria fermato il cui turno è muto (un controllo).

        Il turno non ha una vista nella casa: la scheda è un turno a sé, col suo id
        e il suo ``turn_end``, come un avviso proattivo; arriva nella chat da cui il
        promemoria è nato (``bound_runner.origin_delivery_context``). Senza, il
        promemoria si fermava ogni giorno senza che l'utente vedesse niente.
        """
        meta: dict[str, Any] = {
            OUTBOUND_META_AGENT_UI: {"moderator_stop": card},
            WEBUI_TURN_METADATA_KEY: f"proactive:{uuid.uuid4().hex}",
        }
        source = (msg.metadata or {}).get(WEBUI_MESSAGE_SOURCE_METADATA_KEY)
        if channel == WEBSOCKET_CHANNEL and isinstance(source, dict):
            meta[WEBUI_MESSAGE_SOURCE_METADATA_KEY] = dict(source)
        outbound = OutboundMessage(channel=channel, chat_id=chat_id, content=text, metadata=meta)
        await self.bus.publish_outbound(outbound)
        if channel == WEBSOCKET_CHANNEL:
            await self.bus.publish_outbound(OutboundMessage(
                channel=channel, chat_id=chat_id, content="",
                metadata={WEBUI_TURN_METADATA_KEY: meta[WEBUI_TURN_METADATA_KEY],
                          "_turn_end": True},
            ))
        # Come gli avvisi di un controllo (il tool ``message`` su un turno muto), la
        # scheda arriva anche su Telegram, coi tasti.
        if self.mirror_delivery is not None:
            try:
                await self.mirror_delivery(outbound)
            except Exception:  # noqa: BLE001 — la scheda nella chat è già partita
                logger.exception("moderator: Telegram copy of a reminder card failed")

    def _assemble_outbound(
        self,
        msg: InboundMessage,
        final_content: str,
        all_msgs: list[dict[str, Any]],
        stop_reason: str,
        had_injections: bool,
        on_stream: Callable[[str], Awaitable[None]] | None,
        *,
        turn_latency_ms: int | None = None,
        error_kind: str | None = None,
    ) -> OutboundMessage | None:
        """Assemble the final outbound message from turn results.

        *error_kind* (un turno finito in errore del provider) diventa
        ``metadata["error"] = {"kind": ...}``: il canale WebSocket lo porta nel
        payload e nel transcript, e la WebUI ne fa una bolla d'errore invece di
        una risposta qualunque.
        """
        # MessageTool suppression
        tool_spoke = self._message_tool_spoke()
        if tool_spoke:
            if not had_injections or stop_reason == "empty_final_response":
                return None

        logger.info(
            "Response to {}:{}: {}", msg.channel, msg.sender_id, clip(final_content, 120)
        )

        meta = dict(msg.metadata or {})
        # ``_streamed`` dice al dispatcher "i client l'hanno già visto arrivare a
        # pezzi, non ri-spedirlo" (``dispatcher.py``). Non basta che un canale di
        # stream *esistesse*: se il tool ha parlato, il gate in ``_dispatch`` ha
        # scartato i delta, e siamo qui solo nell'unico caso in cui la soppressione
        # non scatta — tool + injection utente a metà turno. Segnarlo streammato
        # farebbe scartare al dispatcher un testo che nessuno ha mai visto.
        # Un turno finito vuoto, troncato o rifiutato ha come risposta l'avviso
        # del runner (``_finish_on_blank``), che nessuno ha streammato: segnato
        # ``_streamed``, il dispatcher lo scartava e dal vivo non si vedeva
        # niente. Porta invece il suo ``error``: la casa ne fa una bolla con
        # «Riprova» e lascia a schermo il testo scritto prima dello strumento.
        blank_kind = _BLANK_TURN_ERROR_KINDS.get(stop_reason)
        if (
            on_stream is not None and not tool_spoke
            and stop_reason not in {"error", "tool_error"} and blank_kind is None
        ):
            meta["_streamed"] = True
        if turn_latency_ms is not None:
            meta["latency_ms"] = int(turn_latency_ms)
        if stop_reason == "error" and error_kind:
            meta["error"] = {"kind": error_kind}
        elif blank_kind is not None:
            meta["error"] = {"kind": blank_kind}

        return OutboundMessage(
            channel=msg.channel,
            chat_id=msg.chat_id,
            content=final_content,
            metadata=meta,
        )

    def _append_channel_delivery(
        self, session_key: str, content: str, media: list[str] | None,
        taint: list[str] | None = None,
    ) -> None:
        """Append the proactive delivery to *session_key* (caller holds the lock)."""
        session = self.sessions.get_or_create(session_key)
        extra: dict[str, Any] = {"_channel_delivery": True}
        if media:
            extra["media"] = list(media)
        if taint:
            # Un testo che non viene da Jenny (la risposta di un'altra Jenny):
            # la riga porta le sue fonti come un risultato di ``web_fetch``,
            # così finché resta in vista i lavori che Jenny avvia nascono
            # contaminati (``turn_taint_for``).
            extra[TOOL_TAINT_META] = list(taint)
        session.add_message("assistant", content, **extra)
        self.sessions.save(session)

    async def _record_channel_delivery_locked(
        self, session_key: str, content: str, media: list[str] | None,
        taint: list[str] | None = None,
    ) -> None:
        async with self._session_locks.get(session_key):
            self._append_channel_delivery(session_key, content, media, taint)

    async def record_channel_delivery(
        self,
        *,
        session_key: str,
        content: str,
        media: list[str] | None = None,
        taint: list[str] | None = None,
    ) -> None:
        """Register a proactive delivery as an ``assistant`` message in the session.

        Chiamato dal ``ChannelDeliverer`` quando il tool ``message`` consegna un
        avviso proattivo: gira su una sessione interna (cron, Dream)
        ma l'utente lo legge nella conversazione unificata, quindi la riga deve
        finire *lì* o il turno successivo non ne ha traccia.

        La scrittura passa dal lock di sessione condiviso (``_session_locks``),
        che è l'invariante per mutare ``session.messages``: un turno lo tiene per
        tutta la sua durata e ``_save_turn`` appende il proprio blocco in coda,
        quindi un append concorrente da un altro task infilerebbe un messaggio
        assistant tra lo user persistito early e la coppia
        ``assistant``/``tool_calls`` + ``tool`` del turno — richiesta illegale al
        provider — oltre a correre col ``sessions.save``. Anche una
        consolidation detached muta la stessa lista sotto lo stesso lock.

        Due percorsi, per non bloccare mai il tool che sta consegnando:

        - lock libero (il caso normale: l'avviso arriva a sessione utente ferma)
          → scrittura inline, così l'avviso è durabile quando il tool ritorna;
        - lock occupato (turno utente in volo, o consolidation) → task in
          background che attende il lock. ``asyncio.Lock`` è FIFO, quindi la
          riga atterra dopo il blocco del turno in corso e prima che il turno
          successivo acquisisca il lock per costruire il proprio contesto.

        Compromesso accettato: un avviso consegnato *durante* un turno utente si
        colloca dopo il blocco di quel turno, non nell'istante esatto della
        consegna. È l'unica posizione legale senza rimaneggiare i messaggi, e
        l'ordine resta monotono.
        """
        if not content.strip():
            return
        lock = self._session_locks.get(session_key)
        if not lock.locked():
            # ``Lock.acquire()`` su un lock libero non cede il controllo, quindi
            # qui non c'è finestra in cui un turno possa infilarsi: e anche se
            # cedesse, l'append avverrebbe comunque sotto lock.
            await self._record_channel_delivery_locked(session_key, content, media, taint)
            return
        logger.debug(
            "Channel delivery for session {} deferred: session busy",
            session_key,
        )
        # Scrive e salva la sessione quando il lock si libera, cioe' dopo la fine
        # di chi lo tiene: per ``busy_session_keys`` la sessione resta occupata.
        self._schedule_session_write(
            session_key,
            functools.partial(
                self._record_channel_delivery_locked, session_key, content, media, taint
            ),
        )

    def _release_job_python_globals(self, session_key: str) -> None:
        """Libera i globali ``python_exec`` di un job a fine turno.

        La sessione di un monitor (``cron:<id>``) è una per job, e un run non
        deve ritrovare le variabili del run prima: il job ricorda i propri run
        dalla storia, non da uno stato nascosto in memoria. Senza, i globali di
        ogni job mai girato restavano fino al riavvio. Sincrona di proposito: si
        chiama prima di ogni ``await`` del ``finally``, così il turno dopo della
        stessa sessione, in coda sul lock, non è ancora partito.
        """
        if not session_key.startswith(CRON_SESSION_PREFIX):
            return
        tool = self.tools.get("python_exec") if self.tools is not None else None
        forget = getattr(tool, "forget_session", None)
        if callable(forget):
            try:
                forget(session_key)
            except Exception:  # noqa: BLE001 — la pulizia non deve rompere la chiusura del turno
                logger.opt(exception=True).debug("python_exec globals of {} not released", session_key)

    def forget_file_reads(self, session_key: str) -> None:
        """Dichiara che *session_key* non contiene piu' il contenuto di nessun file.

        La chiama chi svuota una conversazione (``/new``). Senza, la prima
        lettura della conversazione nuova torna come stub «invariato dall'ultima
        lettura» — vero per il file, falso per chi legge: quella conversazione non
        l'ha mai visto.
        """
        self._file_state_store.drop(session_key)

    def _measuring_hooks(self) -> list[AgentHook]:
        """Gli hook di misura, da montare anche fuori dai turni del loop.

        Sono quelli che dichiarano ``runs_when_ephemeral`` — misurare non è
        parlare, e oggi è solo ``TokenUsageHook``. Vanno ai subagent e al
        Consolidator, che chiamano il provider fuori da un turno di questo loop
        e la cui spesa altrimenti non si contava.
        """
        return [hook for hook in self._extra_hooks if hook.runs_when_ephemeral()]

    async def _close_place(self, session_key: str) -> bool:
        """La chiusura di una conversazione: Dream mette in ordine quel posto.

        Il gancio di ``AutoCompact``: vero se la conversazione si può compattare
        — Dream ha finito, non c'era niente da fare, o è spento.
        """
        from jenny.agent import dream
        from jenny.session.places import place_of_session

        place = place_of_session(
            self.workspace, session_key, wikis_dir=self.workspace_scopes.projects_subdir)
        if place is None or not dream.enabled():
            return True
        outcome = await dream.run_dream(self, place, say=self._say_dream)
        return outcome.closed

    def dream_material(self, session_key: str) -> Any:
        """Quel che Dream leggerebbe adesso nel posto di *session_key*, o ``None``.

        Per chi sta per buttare la conversazione (``/new``): lo raccoglie prima,
        e lo passa a :meth:`close_with` dopo.
        """
        from jenny.agent import dream
        from jenny.session.places import place_of_session

        try:
            place = place_of_session(
                self.workspace, session_key, wikis_dir=self.workspace_scopes.projects_subdir)
            if place is None or not place.exists or not dream.enabled():
                return None
            material = dream.gather(self, place)
        except Exception:  # noqa: BLE001 — ``/new`` non fallisce per questo
            logger.opt(exception=True).warning("dream: nothing gathered before /new")
            return None
        return material if material.has_work else None

    async def close_with(self, material: Any) -> None:
        """Il passaggio di Dream su un materiale già raccolto (v. :meth:`dream_material`)."""
        from jenny.agent import dream

        await dream.run_dream(self, material.place, say=self._say_dream, material=material)

    async def _say_dream(self, place: Any, outcome: Any) -> None:
        """Dice nella chat di *place* quel per cui serve l'utente, col «Torna a prima».

        Solo questo: un passaggio partito da solo non racconta il riordino. Se ha
        tolto qualcosa, la casa lo disegna come una scheda (``dream_card``): il
        testo resta per chi non la disegna, e per la cronologia di Jenny.
        """
        from jenny.agent import dream, dream_card

        if self.say_in_chat is None:
            return
        found = dream_card.card(place.id, outcome.turn, outcome.lost, outcome.parts,
                                outcome.tell)
        await self.say_in_chat(place.chat_id, dream.describe(outcome, asked=False),
                               turn_id=outcome.turn or None,
                               agent_ui={dream_card.CARD_KEY: found} if found else None)

    def active_session_keys(self) -> tuple[str, ...]:
        """Le sessioni con un turno in volo **adesso**.

        Lo stesso segnale che l'autocompact riceve per non archiviare una
        sessione mentre lavora (v. ``run``), esposto perche' serve a un secondo
        lettore: un passaggio di Dream gira su una chiave sua e non condivide il
        lock della conversazione del posto, quindi l'unico modo che ha di non
        scrivere una pagina sotto le mani di chi la sta usando e' chiedere se
        quella conversazione e' in volo.
        """
        return tuple(self._pending_queues)

    def busy_session_keys(self) -> tuple[str, ...]:
        """Le sessioni sotto cui qualcosa sta scrivendo **adesso**, non solo i turni.

        Piu' largo di :meth:`active_session_keys`, che resta com'e' perche'
        l'autocompact e Dream la leggono con quel significato. Qui si
        aggiungono gli altri scrittori che portano il nome di una
        conversazione di progetto: un subagent lanciato da li', che sopravvive al
        turno e a fine lavoro scrive record e annuncio sotto la chiave d'origine;
        la chiusura di una conversazione (``AutoCompact``), in cui Dream scrive
        nelle pagine di quel posto e la compattazione rilegge e salva la sessione
        dopo una chiamata LLM; e i lavori staccati che un turno lascia
        dietro di se' (``_schedule_session_write``): la consolidazione di fine
        turno, che salva la sessione secondi dopo che il turno e' finito, e
        l'avviso consegnato a sessione occupata. Lo chiedono ``project.rename`` e
        ``project.delete``: spostare o cancellare una sessione mentre uno di
        questi ci scrive lascia una chat sotto il nome vecchio, senza cartella.

        In coda, chi tiene o aspetta il **lock di sessione**
        (``SessionLocks.busy_keys``): e' la regola per scrivere una sessione,
        quindi copre anche lo scrittore che nessuno ha messo in questo elenco —
        un turno entrato da ``process_direct``, che non passa da
        ``_pending_queues``. Non sostituisce le voci sopra: un subagent e una
        passata non tengono quel lock mentre lavorano, e un lavoro staccato e'
        gia' uno scrittore prima di averlo chiesto.
        """
        keys = dict.fromkeys(self._pending_queues)
        keys.update(dict.fromkeys(self.subagents.active_origin_session_keys()))
        keys.update(dict.fromkeys(self.auto_compact.busy_session_keys()))
        keys.update(dict.fromkeys(self._detached_session_writes))
        keys.update(dict.fromkeys(self._session_locks.busy_keys()))
        return tuple(keys)

    async def process_direct(
        self,
        content: str,
        session_key: str = "internal:direct",
        channel: str = INTERNAL_CHANNEL,
        chat_id: str = "direct",
        media: list[str] | None = None,
        on_progress: Callable[..., Awaitable[None]] | None = None,
        on_stream: Callable[[str], Awaitable[None]] | None = None,
        on_stream_end: Callable[..., Awaitable[None]] | None = None,
        ephemeral: bool = False,
        tools: ToolRegistry | None = None,
        persist_user_message: bool = True,
        visibility: TurnVisibility | None = None,
        metadata: dict[str, Any] | None = None,
        on_retry_wait: Callable[[str], Awaitable[None]] | None = None,
    ) -> OutboundMessage | None:
        """Process a message directly and return the outbound payload.

        Il valore di ritorno resta il *payload*, non il ``TurnOutcome``: qui
        dentro passa Dream, che legge l'outbound come risultato
        interno del proprio run e non come consegna all'utente. Il tipo di esito
        vive dove si prende la decisione di consegna, cioe' in ``_dispatch``.

        Chi l'esito lo vuole davvero chiama :meth:`process_direct_outcome`, che
        e' lo stesso turno senza la perdita di informazione: lo usa
        ``runtime/cron_dispatch.py`` per gli annunci silenziosi, a cui serve
        sapere se il turno ha parlato.

        ``visibility`` dichiara esplicitamente se il turno puo' raggiungere
        l'utente: serve a chi gira lavoro interno su un canale *utente* (il
        controllo aggiornamenti, che tiene ``websocket:default`` come target cosi
        il tool ``message`` ha dove consegnare).
        """
        outcome = await self.process_direct_outcome(
            content,
            session_key=session_key,
            channel=channel,
            chat_id=chat_id,
            media=media,
            on_progress=on_progress,
            on_stream=on_stream,
            on_stream_end=on_stream_end,
            ephemeral=ephemeral,
            tools=tools,
            persist_user_message=persist_user_message,
            visibility=visibility,
            metadata=metadata,
            on_retry_wait=on_retry_wait,
        )
        return outcome.message

    async def process_direct_outcome(
        self,
        content: str,
        session_key: str = "internal:direct",
        channel: str = INTERNAL_CHANNEL,
        chat_id: str = "direct",
        media: list[str] | None = None,
        on_progress: Callable[..., Awaitable[None]] | None = None,
        on_stream: Callable[[str], Awaitable[None]] | None = None,
        on_stream_end: Callable[..., Awaitable[None]] | None = None,
        ephemeral: bool = False,
        tools: ToolRegistry | None = None,
        persist_user_message: bool = True,
        visibility: TurnVisibility | None = None,
        metadata: dict[str, Any] | None = None,
        on_retry_wait: Callable[[str], Awaitable[None]] | None = None,
    ) -> TurnOutcome:
        """Come :meth:`process_direct`, ma restituisce l'esito intero del turno.

        Serve a un solo tipo di chiamante: quello che gira un turno *silenzioso*
        e ha comunque bisogno di sapere cosa e' successo dentro. Su un turno
        silenzioso il payload e' ``None`` per costruzione, quindi
        ``process_direct`` non puo' dire ne se l'agente ha parlato col tool
        ``message`` ne cosa ha scritto come risposta finale.

        ``on_retry_wait`` riceve le righe d'attesa del retry del provider (v.
        ``providers/retry_notice.py``). Senza, un turno interno le pubblica sul
        canale interno, dove nessuno le legge; con, chi aspetta il lavoro — la
        bolla di lavoro della home — sa che il modello sta riprovando.
        """
        metadata = dict(metadata or {})
        if not persist_user_message:
            metadata[SKIP_USER_PERSIST_META] = True
        if visibility is TurnVisibility.SILENT:
            mark_silent_turn(metadata)
        msg = InboundMessage(
            channel=channel, sender_id="user", chat_id=chat_id,
            content=content, media=media or [], metadata=metadata,
        )
        # Share the dispatch lock so direct calls serialize with bus turns.
        lock = self._session_locks.get(session_key)
        # Secondo (e ultimo) ingresso di turno: cron e i comandi che rilanciano
        # l'agente passano da qui, non dal bus. Anche questi turni devono avere
        # un'identita, altrimenti le guardie per-turno dei tool si troverebbero
        # disarmate proprio nei turni interni.
        turn_id_token = bind_turn_id(_new_turn_id(session_key))
        try:
            async with lock:
                kwargs: dict[str, Any] = {
                    "session_key": session_key,
                    "on_progress": on_progress,
                    "on_stream": on_stream,
                    "on_stream_end": on_stream_end,
                    "ephemeral": ephemeral,
                }
                if tools is not None:
                    kwargs["tools"] = tools
                if on_retry_wait is not None:
                    kwargs["on_retry_wait"] = on_retry_wait
                return await self._process_message(
                    msg,
                    **kwargs,
                )
        finally:
            reset_turn_id(turn_id_token)
            self._release_job_python_globals(session_key)
            await self._runtime_events().run_status_changed(msg, session_key, "idle")
            self._runtime_events().clear_turn(session_key)
