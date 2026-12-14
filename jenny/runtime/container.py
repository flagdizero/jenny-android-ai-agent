"""Composition root esplicito del gateway (estratto da ``gateway_runtime._run_gateway``).

`GatewayContainer` costruisce l'intero grafo di oggetti del gateway in un unico
posto auditabile e ne possiede lo stato di runtime. Sostituisce le closure e le
variabili ``nonlocal`` (``agent``/``message_tool``) della vecchia god-function con
attributi d'istanza e metodi; i getter late-binding usati da ``CronDispatcher``
diventano ``lambda: self._agent`` — stesso contratto onboarding→cron di prima.

`DeferredAgentActivator` (l'attesa dell'onboarding + creazione differita
dell'agent) vive qui come metodo `_wait_and_create_agent`, così il contratto
nonlocal è incapsulato invece che sparso in closure.

Comportamento invariato rispetto a ``_run_gateway``: stessi oggetti, stesso
ordine di costruzione, stesso drain ordinato allo shutdown.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from loguru import logger

from jenny import __logo__, __version__
from jenny.bus.events import WEBSOCKET_CHANNEL
from jenny.config.schema import Config


class GatewayContainer:
    """Costruisce e avvia il grafo del gateway; possiede lo stato di runtime."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.port = config.gateway.port

        # Stato di runtime (ex-nonlocal). `agent` è riassegnato dall'onboarding
        # tramite set_agent.
        self._agent: Any = None
        # Le domande fra Jenny (``jenny.peers.questions``): nascono col
        # collegamento, cioè col canale WebSocket, e si legano all'agente.
        self._peer_questions: Any = None
        # Le domande in attesa delle mani di Jenny (``jenny.phone.consent``).
        self._phone_asks: Any = None
        self._phone_tasks: set[asyncio.Task[Any]] = set()
        self.onboarding_event = asyncio.Event()

        # Collaboratori popolati da build().
        self.bus: Any = None
        self.runtime_events: Any = None
        self.provider: Any = None
        # Riassunto del config da cui ``self.provider`` e' stato costruito, per
        # decidere in ``_on_settings_changed`` se ricostruirlo. ``None`` = non
        # ne esiste uno (provider mai costruito, o costruzione fallita), e in
        # quel caso il primo cambio di impostazioni si applica sempre.
        self._provider_fingerprint: str | None = None
        self.session_manager: Any = None
        self.cron: Any = None
        self.zone_watch: Any = None
        # Gli avvisi alle bacheche quando la sentinella delle zone cambia stato.
        self._zone_notices: set[asyncio.Task] = set()
        # I rinomini di quaderno ripresi all'avvio, ``(vecchio, nuovo)``: la
        # ripresa arriva prima dello scheduler, e i cron li seguono appena c'è.
        self._resumed_renames: list[tuple[str, str]] = []
        self.snapshot: Any = None
        self.channels: Any = None
        self._deliverer: Any = None
        self._deliver_to_channel: Any = None

    # -- accessor late-binding (usati dai getter di CronDispatcher) ----------

    def _busy_session_keys(self) -> tuple[str, ...]:
        """Le sessioni sotto cui qualcosa scrive adesso (``AgentLoop.busy_session_keys``).

        Un metodo e non un lambda nel costruttore del dispatcher perche' si possa
        provare: l'agente nasce dopo il gateway (onboarding) e ``set_agent`` lo
        sostituisce, e senza agente non scrive nessuno.
        """
        if self._agent is None:
            return ()
        return self._agent.busy_session_keys()

    def set_agent(self, new_agent: Any) -> None:
        self._agent = new_agent

    def _webui_runtime_model_name(self) -> str | None:
        if not self._agent:
            return None
        model = getattr(self._agent, "model", None)
        if isinstance(model, str):
            stripped = model.strip()
            return stripped or None
        return None

    def follow_timezone(self, tz_id: str | None = None) -> None:
        """Il telefono ha cambiato fuso: chi ne tiene uno prende quello nuovo.

        La chiama ``timezone_follow.on_timezone_changed`` (Kotlin, su
        ``ACTION_TIMEZONE_CHANGED``), sul loop. *tz_id* è il fuso dell'intent;
        senza, o se non è un nome che si legge, si richiede al telefono.

        Il fuso dell'utente resta ``agents.defaults.timezone``: se è «auto» segue
        il telefono, se nel file ne è scritto uno a mano resta quello, e qui non
        cambia niente. Chi lo rilegge a ogni uso (``user_timezone``, il pannello)
        vede quello nuovo da sé; qui si aggiornano le copie prese all'avvio — il
        prompt, gli aiutanti, gli strumenti che ne tengono una (il giornale di un
        quaderno), lo scheduler — e lo scheduler sposta i job.
        """
        try:
            from jenny.config.loader import load_config
            from jenny.runtime.context import get_runtime_context
            from jenny.utils.device_timezone import detect_device_timezone
            from jenny.utils.helpers import validate_timezone_name

            named = tz_id if tz_id and not validate_timezone_name(tz_id) else None
            detected = named or detect_device_timezone()
            if detected:
                get_runtime_context().device_timezone = detected
            name = load_config().agents.defaults.timezone
            agent = self._agent
            if agent is not None:
                agent.context.timezone = name
                subagents = getattr(agent, "subagents", None)
                if subagents is not None:
                    subagents.timezone = name
                tools = getattr(agent, "tools", None)
                if tools is not None:
                    for tool_name in tools.tool_names:
                        tool = tools.get(tool_name)
                        if tool is not None:
                            tool.follow_timezone(name)
            moved = self.cron.follow_timezone(name) if self.cron is not None else 0
            logger.info("Timezone is now {} ({} job(s) moved)", name, moved)
        except Exception:
            logger.exception("Failed to follow the timezone change")

    def _zones_state_changed(self, state: str) -> None:
        """La sentinella delle zone è diventata cieca (o ci vede di nuovo).

        Le bacheche che hanno zone lo mostrano sulla loro riga
        (``cron_link.job_snapshot``): si ridisegnano.
        """
        from jenny.board.notify import board_changed

        notebooks = {job.notebook for job in self.cron.zone_jobs() if job.notebook}
        for notebook in notebooks:
            try:
                task = asyncio.get_running_loop().create_task(board_changed(notebook))
            except RuntimeError:
                return
            self._zone_notices.add(task)
            task.add_done_callback(self._zone_notices.discard)

    def _on_settings_changed(self) -> None:
        """Hot-reload model/provider when WebUI settings change."""
        if not self._agent:
            return
        try:
            from jenny.config.loader import load_config as _reload_config
            from jenny.config.loader import resolve_config_env_vars
            from jenny.providers.factory import make_provider as _make_provider
            from jenny.providers.factory import provider_fingerprint

            # Risolti come all'avvio (``gateway_runtime._load_runtime_config``):
            # senza, il provider nuovo riceveva ``${VAR}`` alla lettera, e
            # l'impronta — presa all'avvio sul config risolto — non coincideva
            # mai, quindi ogni salvataggio lo ricostruiva rotto.
            new_config = resolve_config_env_vars(_reload_config())
            self._apply_web_limits(new_config)
            # La guardia confronta *il config*, non l'oggetto provider gia'
            # costruito. Guardare l'oggetto significa scegliere a mano quali
            # attributi contano — ed era il difetto: modello, api_base e
            # generation non dicono niente di ``caBundle``, ``apiKey``,
            # ``extraHeaders``, ``apiType`` o della finestra di contesto, quindi
            # salvarne uno solo lasciava vivo il provider di prima. Per la CA
            # (issue #12) l'effetto era una chat che continuava a non fidarsi
            # del certificato mentre la sonda del catalogo modelli, ricostruita
            # a ogni richiesta, lo accettava.
            new_fingerprint = provider_fingerprint(new_config)
            if (
                self._provider_fingerprint is not None
                and new_fingerprint == self._provider_fingerprint
            ):
                # Niente e' cambiato di cio' che il provider legge: si esce
                # *prima* di costruirlo, cosi' un salvataggio di impostazioni
                # estranee non rilegge nemmeno il PEM della CA.
                return
            new_provider = _make_provider(new_config)
            new_model = new_config.agents.defaults.model
            new_ctx = new_config.agents.defaults.context_window_tokens
            old_model = getattr(self._agent, "model", None)
            self._agent.main_reasoning_effort = new_config.agents.defaults.main_reasoning_effort
            # I due numeri che la stanza «Motore» e quella degli aiutanti
            # cambiano: valgono dal prossimo turno e dal prossimo aiutante.
            self._agent.max_iterations = new_config.agents.defaults.max_tool_iterations
            self._agent._sync_subagent_runtime_limits()
            self._agent.subagents.max_concurrent_subagents = (
                new_config.agents.defaults.max_concurrent_subagents
            )
            self._agent._apply_provider_switch(
                new_provider, new_model, new_ctx,
                # Un cambio dei soli parametri di generazione non è un cambio di
                # modello: pubblicarlo come tale farebbe annunciare alla UI uno
                # switch verso il modello che era già attivo.
                publish_update=new_model != old_model,
            )
            # Solo dopo lo switch riuscito: se ``make_provider`` solleva (una CA
            # sparita, una chiave tolta) l'impronta resta quella vecchia e il
            # prossimo salvataggio ritenta invece di credersi allineato.
            self._provider_fingerprint = new_fingerprint
            old_provider = self.provider
            self.provider = new_provider
            # Il provider sostituito teneva aperto il suo client httpx: si chiude
            # in background, e ``aclose`` aspetta un turno ancora in volo con lui.
            if old_provider is not None and old_provider is not new_provider:
                aclose = getattr(old_provider, "aclose", None)
                if aclose is not None:
                    self._agent._schedule_background(aclose())
            logger.info(
                "Hot-reloaded after settings change: model={!r} provider={!r}",
                new_model,
                type(new_provider).__name__,
            )
        except Exception:
            logger.exception("Failed to hot-reload after settings change")

    def _apply_web_limits(self, config: Any) -> None:
        """I due numeri del web sugli strumenti vivi di Jenny.

        ``web_search`` e ``web_fetch`` li leggono quando nascono, all'avvio: una
        scelta fatta a schermo valeva dal riavvio. Qui arrivano subito, prima
        della guardia del provider, che con questo non c'entra. La lista degli
        strumenti non cambia: sono due attributi, non una descrizione. Gli
        aiutanti rileggono la config viva per conto loro.
        """
        tools = getattr(self._agent, "tools", None)
        if tools is None:
            return
        web = config.tools.android_web
        search, fetch = tools.get("web_search"), tools.get("web_fetch")
        if search is not None:
            search.max_results = web.search.max_results
        if fetch is not None:
            fetch.max_chars = web.fetch.max_chars

    def _telegram_targets(self) -> list[tuple[str, str]]:
        """Target extra per il fan-out proattivo: la chat Telegram accoppiata.

        Legge lo stato vivo del canale (aggiornato al pairing a caldo), non la
        config in memoria che potrebbe essere stantia.
        """
        dispatcher = self.channels
        if dispatcher is None:
            return []
        channel = dispatcher.channels.get("telegram")
        chat_id = getattr(channel, "paired_chat_id", None)
        if isinstance(chat_id, str) and chat_id:
            return [("telegram", chat_id)]
        return []

    def _delivery_record_hook(self) -> Any:
        """Hook di registrazione in sessione per il ``ChannelDeliverer``.

        Late-binding sull'agente vivo (l'onboarding lo crea dopo il gateway e
        ``set_agent`` lo rimpiazza): è lui a possedere il lock di sessione che
        serializza la scrittura con un turno in corso. Prima dell'agente non c'è
        nulla da serializzare e il deliverer scrive per conto proprio.
        """
        agent = self._agent
        return getattr(agent, "record_channel_delivery", None) if agent is not None else None

    def _extension_job_runners(self) -> dict[str, Callable[[], Awaitable[str | None]]]:
        """``id → giro`` per i job di sistema delle estensioni (``jenny/extensions.py``)."""
        from jenny import extensions

        def runner(job: extensions.SystemJob) -> Callable[[], Awaitable[str | None]]:
            async def run() -> str | None:
                # Lo snapshot si legge a ogni giro, non alla costruzione: il
                # servizio può nascere dopo, e l'agente cambia con l'onboarding.
                return await job.run(
                    extensions.ExtensionHost(snapshot=self.snapshot, get_agent=lambda: self._agent)
                )

            return run

        return {job_id: runner(job) for job_id, job in extensions.system_jobs().items()}

    def _peer_link(self) -> Any | None:
        """Il collegamento con le altre Jenny, se il canale WebSocket c'è."""
        from jenny.bus.events import WEBSOCKET_CHANNEL

        channels = getattr(self.channels, "channels", None) or {}
        ws = channels.get(WEBSOCKET_CHANNEL)
        return getattr(ws, "peer_link", None)

    def _wake_peers(self) -> None:
        link = self._peer_link()
        if link is None:
            return
        link.wake()
        # Il giro passa anche da telefono addormentato: è qui che una conferma
        # scaduta nel sonno diventa un no (``Confirmations.expire_due``).
        acts = getattr(link, "acts", None)
        if acts is not None:
            acts.confirmations.expire_due()

    def _register_peers_job(self, config: Config) -> None:
        from jenny.cron.types import CronJob, CronPayload, CronSchedule
        from jenny.runtime.cron_dispatch import PEERS_EVERY_MS

        # L'id scritto per esteso, come gli altri: è ``PEERS_JOB_ID`` del
        # dispatcher, e ``tests/cron/test_system_job_purposes.py`` legge i letterali.
        self.cron.register_system_job(CronJob(
            id="peers",
            name="peers",
            schedule=CronSchedule(
                kind="every",
                every_ms=PEERS_EVERY_MS,
                tz=config.agents.defaults.timezone,
            ),
            payload=CronPayload(kind="system_event"),
        ))

    def _retire_orphan_system_jobs(self) -> None:
        """Ritira i job di sistema che nessuno, in questa build, sa eseguire.

        Ci arrivano con lo store del cron, che sta nel workspace: un backup o una
        copia fatti da una build con un'estensione, ripristinati su una build
        senza. Senza questo, quel job cadrebbe su «unbound» a ogni scadenza, per
        sempre. Si guarda all'elenco dei job **noti** (core ed estensioni), non a
        quelli registrati in questo avvio: un lavoratore del core spento resta
        nello store di proposito, e il suo cancello è nel dispatcher.
        """
        from jenny import extensions
        from jenny.cron.purposes import SYSTEM_JOB_PURPOSES
        from jenny.runtime import changed_notice

        known = set(SYSTEM_JOB_PURPOSES) | set(extensions.system_jobs())
        for job in self.cron.list_jobs(include_disabled=True):
            if job.payload.kind == "system_event" and job.id not in known:
                if self.cron.retire_system_job(job.id):
                    logger.info("Cron: retired system job '{}' (nothing runs it here)", job.id)
                    # Il Dream a orario e il giardiniere: chi li aveva viene da
                    # prima, e gli si dice cosa è cambiato (``changed_notice``).
                    changed_notice.note_retired(self.cron, job.id)

    # -- costruzione del grafo ----------------------------------------------

    def _sync_templates(self) -> None:
        """Estrae template, prompt di sistema, skill e UI nel workspace.

        L'estrazione dei prompt ``agent/**`` **non è opzionale**: sono codice, e
        riscriverli a ogni avvio è l'unico modo in cui una loro correzione arriva
        su un telefono già installato. Sembrerebbe quindi il posto sbagliato per
        un ``except``. Ma il ramo che si sta scegliendo qui non è "prompt freschi
        contro prompt stantii": è "prompt stantii contro **nessun gateway**", e un
        processo che muore non aggiorna niente. Fallire chiuso non protegge la
        politica, la sospende insieme a tutto il resto — e siccome il servizio
        viene riavviato dal watchdog, la sospende in loop.

        L'altro entry point (``android_entry``) faceva già questa scelta; qui non
        era stata fatta, e la stessa identica rottura aveva due esiti diversi a
        seconda di come Jenny era stata avviata. Un'asimmetria che nessuno aveva
        deciso.

        Il prezzo è che un refresh fallito diventa invisibile, quindi si paga con
        un log a ERROR (non warning: non è un dettaglio) che nomina la conseguenza
        vera — i prompt possono essere quelli della versione precedente. (Fino al
        24/09/2026 l'errore restava anche in un campo per una UI che non l'ha mai
        letto.) Il fallimento *noto* di questo passo (la cartella dei risultati
        occupata da un file) è già gestito alla fonte in ``config/paths.py``:
        questo è la rete, non il rimedio.
        """
        from jenny.utils.helpers import sync_workspace_templates

        try:
            sync_workspace_templates(self.config.workspace_path)
            self._migrate_wikis()
            # Stessa promessa e stesso ``except`` della migrazione qui sopra: i
            # file di un lavoratore ritirato vanno via al primo avvio della
            # versione che l'ha tolto, o restano sul telefono per sempre.
            from jenny.runtime.retired_artifacts import sweep_retired_artifacts

            sweep_retired_artifacts(self.config.workspace_path)
        except Exception:
            logger.opt(exception=True).error(
                "Estrazione degli asset di pacchetto in {} fallita — i prompt di sistema "
                "potrebbero essere quelli della versione precedente e la WebUI potrebbe "
                "essere incompleta; il gateway parte comunque",
                self.config.workspace_path,
            )

    def _migrate_wikis(self) -> None:
        """Porta le wiki esistenti alla forma del passo 7: ``AGENTS.md`` e un id.

        Sta dentro ``_sync_templates`` e non accanto, perche' e' la stessa
        promessa: quel che una versione nuova cambia nel workspace arriva a ogni
        avvio, o non arriva mai su un telefono installato da mesi. Ed eredita
        quindi anche il suo ``except``, che e' la scelta giusta per la stessa
        ragione — il ramo non e' "wiki migrate contro wiki vecchie", e' "wiki
        vecchie contro **nessun gateway**".

        A regime costa zero scritture: la migrazione e' idempotente e a wiki
        gia' a posto non tocca niente. V. ``utils/wiki_migration.py``.
        """
        from jenny.config.paths import get_wikis_path
        from jenny.utils.wiki_migration import migrate_wikis

        workspace = self.config.workspace_path
        migrate_wikis(get_wikis_path(workspace, config=self.config), workspace)

    def _repair_pending_renames(self) -> None:
        """Finisce i rinomini di progetto interrotti a metà.

        Sta **dopo** ``SessionManager`` e **prima** che agente e canali possano
        aprire una sessione di progetto, perché è l'unica finestra in cui i file
        di traccia non li sta guardando nessuno.

        Perché all'avvio e non altrove: il caso che il giornale esiste per
        rimediare è il processo ucciso fra due ``rename``, e un processo ucciso
        **riparte**. Su Android quello non è un incidente raro, è il modo normale
        in cui il processo finisce. A regime costa una ``read_text`` che solleva
        ``FileNotFoundError``.

        L'``except`` è largo per la stessa ragione dell'``except`` di
        ``_migrate_wikis``: il ramo non è "rinomini finiti contro rinomini a
        metà", è "un rinomino a metà contro **nessun gateway**". Un rinomino
        lasciato aperto lo riprova l'avvio dopo; un gateway che non parte no.
        """
        from jenny.session.keys import is_project_session_key, project_name
        from jenny.session.project_rename import repair_pending_project_renames

        self._resumed_renames = []
        try:
            for old_key, new_key in repair_pending_project_renames(
                self.config.workspace_path
            ):
                logger.warning(
                    "Project rename resumed and completed: {} -> {}",
                    old_key, new_key,
                )
                if is_project_session_key(old_key) and is_project_session_key(new_key):
                    self._resumed_renames.append((project_name(old_key),
                                                  project_name(new_key)))
        except Exception:
            logger.opt(exception=True).error(
                "Ripresa dei rinomini di progetto in sospeso fallita; il gateway "
                "parte comunque e il prossimo avvio riprova"
            )

    def _wire_ui_events(self) -> None:
        """Gli avvisi «la casa è cambiata» vanno sulla WebUI (``runtime/ui_events``).

        Una scrittura che non viene dalla bacheca o dallo schermo stesso — l'editore,
        un'app posata, una passata di Dream, una funzione che ricalcola, le
        bozze di un subagent — ridisegna quel che è aperto. L'avviso delle bozze
        può arrivare da un thread (le RPC fanno il disco fuori dal loop), quindi
        rientra nel loop con ``call_soon_threadsafe``.
        """
        import asyncio

        from jenny.agent.staged_writes import StagedChange, add_change_listener
        from jenny.bus.events import OutboundMessage
        from jenny.runtime import ui_events

        bus = self.bus

        async def publish(event: dict[str, Any]) -> None:
            await bus.publish_outbound(OutboundMessage(
                channel=WEBSOCKET_CHANNEL, chat_id="webui", content="", metadata=event,
            ))

        ui_events.set_publisher(publish)
        try:
            gateway_loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:  # ``build()`` chiamata fuori dal loop (i test)
            gateway_loop = None

        def staged(change: StagedChange) -> None:
            event = {"_staged_changed": True, "count": change.count}
            try:
                asyncio.get_running_loop().create_task(ui_events.emit(event))
            except RuntimeError:
                if (target := gateway_loop) is not None:
                    target.call_soon_threadsafe(
                        lambda: target.create_task(ui_events.emit(event))
                    )

        add_change_listener(staged)

    def _prepare_apps(self) -> None:
        """Le app prima dell'agente: le schede-app prendono la taglia della loro striscia.

        Idempotente, e prima che i tool delle app si registrino. Lo stesso ``except``
        largo di ``_repair_pending_renames``: un'app da sistemare non deve valere un
        gateway che non parte.
        """
        try:
            # Le schede-app prendono la taglia della loro striscia (la prima volta
            # dopo l'aggiornamento: prima erano tutte polaroid).
            from jenny.board.place import refresh_app_cards

            resized = refresh_app_cards(self.config.workspace_path)
            if resized:
                logger.info("Apps: {} app cards took the size of their strip", resized)
        except Exception:
            logger.opt(exception=True).error(
                "Preparazione delle app fallita; il gateway parte comunque")

    def _open_databases(self) -> None:
        """Apre lo stato in SQLite (``jenny/db``) prima di chiunque lo usi.

        Prima dell'agente di proposito: con l'onboarding non finito l'agente
        nasce dopo (``_wait_and_create_agent``), quando il cron gira già, e
        quel che va ripreso al boot non deve aspettarlo. Un database che non si
        apre non ferma il gateway: lo dice il log, e l'archivio che lo usa
        fallisce lui.
        """
        from jenny import db
        from jenny.utils.locations import runtime_root_for

        try:
            db.open_all(runtime_root_for(self.config.workspace_path))
        except Exception:
            logger.opt(exception=True).error("Could not open the state databases")

    def _finish_interrupted_undos(self) -> None:
        """Un annulla che un kill ha lasciato a metà si finisce adesso.

        Qui e non nel manager degli aiutanti: con l'onboarding non finito
        l'agente nasce più tardi, e file mezzi rimessi non devono aspettarlo.
        """
        from jenny.agent.write_journal import finish_interrupted_undos

        try:
            finished = finish_interrupted_undos(self.config.workspace_path)
        except Exception:
            logger.opt(exception=True).warning("Could not finish interrupted undos")
            return
        if finished:
            logger.info("Finished {} interrupted undo(s)", finished)

    # Dopo quante righe tolte vale un ``VACUUM`` dello stato: la prima passata sui
    # verbali di prima della fusione (287 mila righe sul telefono di prova) sì, i
    # turni rimasti di un giorno no.
    _VACUUM_AFTER_ROWS = 50_000
    # Quanto aspetta la manutenzione dopo l'avvio. Partita insieme all'avvio, la
    # prima passata sui verbali (16 s sul telefono di prova) faceva aspettare
    # 4,5 s la chat e i progetti che la casa carica per primi (misurato il
    # 03/11/2026); un minuto dopo la casa ha già caricato.
    _MAINTENANCE_DELAY_S = 60.0

    async def _database_maintenance(self) -> None:
        """Dopo l'avvio, in un thread e senza fermarlo: i verbali compatti, lo
        spazio che torna, l'indice delle chat in pari. Non solleva."""
        workspace = self.config.workspace_path
        await asyncio.sleep(self._MAINTENANCE_DELAY_S)

        def run() -> None:
            import shutil

            from jenny import db
            from jenny.webui import chat_index
            from jenny.webui.transcript_store import compact_closed_turns

            try:
                removed = compact_closed_turns()
            except Exception:
                logger.opt(exception=True).warning("Could not compact the transcripts")
                removed = 0
            if removed >= self._VACUUM_AFTER_ROWS:
                state = db.database_for_workspace(workspace, db.STATE)
                try:
                    size = state.path.stat().st_size
                    free = shutil.disk_usage(state.path.parent).free
                    if free > size * 2:
                        state.vacuum()
                        logger.info("State database vacuumed: {} -> {} bytes",
                                    size, state.path.stat().st_size)
                    else:
                        logger.warning("State database not vacuumed: {} bytes free, {} needed",
                                       free, size * 2)
                except Exception:
                    logger.opt(exception=True).warning("Could not vacuum the state database")
            try:
                chat_index.reconcile(workspace)
            except Exception:
                logger.opt(exception=True).warning("Could not bring the chat index up to date")

        await asyncio.to_thread(run)

    def build(self) -> None:
        """Costruisce l'intero grafo di oggetti (composition point)."""
        from jenny.bus.queue import MessageBus
        from jenny.bus.runtime_events import RuntimeEventBus
        from jenny.channels.dispatcher import WebSocketDispatcher
        from jenny.channels.ui_query import UiQueryCoordinator
        from jenny.cron.service import CronService
        from jenny.cron.types import CronJob, CronPayload, CronSchedule
        from jenny.providers.factory import make_provider, provider_fingerprint
        from jenny.runtime.cron_dispatch import CronDispatcher
        from jenny.runtime.delivery import ChannelDeliverer
        from jenny.session.manager import SessionManager

        config = self.config
        logger.info(
            "{} Starting jenny gateway version {} on port {}...",
            __logo__, __version__, self.port,
        )
        self._sync_templates()
        self._open_databases()
        # L'unica porta dello strumento di migrazione (``jenny/db_migration``,
        # da cancellare fra qualche versione): dopo i database, prima di chiunque
        # li usi. Non solleva.
        from jenny.db_migration import run_pending

        run_pending(self.config.workspace_path)
        self._finish_interrupted_undos()
        # Un quaderno cancellato a mano lascia la macchina dei suoi pezzi (il
        # codice del corso, un'app di quaderno): va via qui. Non solleva.
        from jenny.store.homes import remove_homeless

        remove_homeless(self.config.workspace_path)

        # Backpressure su dispositivi memory-constrained (Android): code limitate.
        # I delta di streaming/progress usano try_publish_outbound (scartabili),
        # i messaggi finali usano publish_outbound (bloccante).
        self.bus = MessageBus(inbound_maxsize=256, outbound_maxsize=512)
        self.runtime_events = RuntimeEventBus()
        # RPC vista corrente (tool ui_view): condiviso tra agente e canale WS,
        # che girano nello stesso event loop.
        self.ui_query = UiQueryCoordinator()
        try:
            self.provider = make_provider(config)
            self._provider_fingerprint = provider_fingerprint(config)
        except (ValueError, RuntimeError) as exc:
            # Allow gateway to start without provider for onboarding.
            logger.warning("{}", exc)
            logger.info("Gateway starting without provider - complete onboarding to configure.")
            self.provider = None
        self.session_manager = SessionManager(config.workspace_path)
        self._repair_pending_renames()
        self._prepare_apps()
        self._wire_ui_events()

        self.cron = CronService(config.workspace_path)
        # Il fuso dell'utente: lo scheduler lo confronta all'avvio con quello in
        # cui i job sono scritti, e lo segue quando cambia (``follow_timezone``).
        self.cron.timezone = config.agents.defaults.timezone
        # La sentinella delle zone («quando arrivi lì»): legge la posizione solo
        # se ci sono zone accese, e a un arrivo rende dovuto il job. Parte dopo
        # lo scheduler (``run``), che è quello che poi esegue gli arrivi.
        from jenny.cron.zone_watch import build_watcher

        self.zone_watch = build_watcher(self.cron, on_state_change=self._zones_state_changed)
        self.cron.on_zones_changed = self.zone_watch.poke
        # Il seguito dei rinomini ripresi qui sopra: lo scheduler non gira ancora,
        # ma salva lo stesso, e ``start`` lo ritrova.
        from jenny.board.cron_link import follow_renamed_notebook

        for old_name, new_name in self._resumed_renames:
            follow_renamed_notebook(self.cron, old_name, new_name)

        # Una funzione in background di un'app che chiede di svegliare Jenny.
        from jenny.apps.wake import set_bus as set_app_wake_bus

        set_app_wake_bus(self.bus)
        # Quel che le app dei quaderni aspettano (``jenny/apps/wants.py``) e la loro
        # voce (``jenny/apps/voice.py``): lo scheduler e il bus; la consegna in chat
        # arriva quando nasce l'agente.
        from jenny.apps import voice as app_voice
        from jenny.apps import wants as app_wants

        app_wants.bind(lambda: self.cron)
        app_voice.bind(bus=self.bus)

        # Versioning locale del workspace: snapshot automatici di sistema.
        # Lo store vive FUORI dal workspace (sibling), così lo swap atomico
        # del ripristino non porta via la storia insieme al workspace.
        from jenny import db
        from jenny.config.paths import get_data_dir
        from jenny.db import shards
        from jenny.snapshot.engine import SnapshotEngine
        from jenny.snapshot.service import SnapshotService
        from jenny.utils.locations import snapshots_dir_for

        self.snapshot = SnapshotService(
            SnapshotEngine(
                config.workspace_path,
                snapshots_dir_for(config.workspace_path),
                exclude_globs=config.snapshots.exclude_globs,
                # Esclusione per path reale: vale anche quando il runtime dir
                # ha ancora il nome legacy (.minijenny).
                exclude_dirs=(get_data_dir() / "logs",),
                # Lo stato in SQLite viaggia con ogni snapshot, a pezzi: così la
                # storia locale e Drive lo riportano insieme ai file.
                extra_entries=lambda: shards.export(
                    db.database_for_workspace(config.workspace_path, db.STATE)
                ),
            ),
            config.snapshots,
        )

        # Il ChannelDeliverer va costruito prima dell'agente: fornisce la
        # callback ``_deliver_to_channel`` che ``_instantiate_agent`` collega al
        # tool ``message``. Non dipende dall'agente (``_telegram_targets`` e
        # ``_delivery_record_hook`` sono valutati a posteriori), quindi l'ordine
        # è sicuro.
        self._deliverer = ChannelDeliverer(
            bus=self.bus,
            session_manager=self.session_manager,
            extra_targets=self._telegram_targets,
            record_hook=self._delivery_record_hook,
        )
        self._deliver_to_channel = self._deliverer.deliver
        self._wire_wear_note(config)

        if self.provider:
            self._agent = self._instantiate_agent(config, self.provider)

        self.channels = WebSocketDispatcher(
            config,
            self.bus,
            session_manager=self.session_manager,
            snapshot_service=self.snapshot,
            ui_query=self.ui_query,
            webui_runtime_model_name=self._webui_runtime_model_name,
            onboarding_event=self.onboarding_event,
            on_settings_changed=self._on_settings_changed,
            # Late-binding come ``get_agent`` per il cron: l'agente può essere
            # creato dopo il gateway (onboarding) e riassegnato da set_agent.
            get_subagent_manager=lambda: getattr(self._agent, "subagents", None),
            # Il servizio cron esiste gia' quando il gateway parte (lo costruisce
            # ``build`` piu' sopra), ma resta un getter e non l'oggetto: la WebUI
            # e' servita anche prima che ``build`` arrivi in fondo, e ``self.cron``
            # nasce ``None``.
            get_cron_service=lambda: self.cron,
            # Chi scrive adesso sotto quale sessione, per i comandi della WebUI che
            # non devono spostarla sotto le sue mani (``project.rename``).
            get_busy_session_keys=self._busy_session_keys,
            # Il modello che saluta in un quaderno appena creato
            # (``project.greet``): quello dell'agente, letto a ogni chiamata
            # perche' l'agente puo' nascere dopo e cambiare provider a caldo.
            get_llm=lambda: (
                (self._agent.provider, self._agent.model) if self._agent is not None else None
            ),
            # Il driver dei piani a lista nasce con l'agente: le RPC ``plan.*``
            # lo chiedono a ogni chiamata.
            get_plan_driver=lambda: getattr(self._agent, "plan_driver", None),
            # Telegram ci legge lo stato del turno: e' l'unico segnale di
            # inizio/fine che arriva a un canale che non riceve ne' progress
            # ne' turn_end.
            runtime_events=self.runtime_events,
        )

        if self.channels.enabled:
            logger.info("WebSocket channel enabled")
        else:
            logger.warning("WebSocket channel not enabled")

        cron_status = self.cron.status()
        if cron_status["jobs"] > 0:
            logger.info("Cron: {} scheduled jobs", cron_status["jobs"])

        # Cron dispatch: getter late-binding per l'agent (riassegnato
        # dall'onboarding), stesso contratto del vecchio closure on_cron_job.
        # Non riceve più il ``message_tool`` né ``deliver_to_channel``: nessun job
        # consegna più da fuori il turno — chi deve parlare all'utente chiama il
        # tool ``message`` dentro il turno (vedi turn_visibility).
        self.cron.on_job = CronDispatcher(
            get_agent=lambda: self._agent,
            config=config,
            cron=self.cron,
            extension_jobs=self._extension_job_runners(),
            wake_peers=self._wake_peers,
        ).dispatch

        # I lavoratori periodici che questa versione **non esegue piu'** (``atlas``,
        # ``heartbeat``) e quelli di un'estensione che questa build non ha: il loro
        # job e' ancora scritto nello store, e senza un ramo nel dispatcher
        # scatterebbe nel vuoto a ogni scadenza, per sempre. Si ritirano prima di
        # registrare i vivi.
        self._retire_orphan_system_jobs()

        # L'orologio dei quaderni (``jenny/board/clock.py``): le funzioni a orario delle app,
        # gli eventi delle sezioni mini app e le schede tolte, un giro ogni quarto
        # d'ora su tutti i quaderni (il passo e' anche l'intervallo minimo di una
        # funzione a orario, ``board.micro.MIN_EVERY_MINUTES``). Registrato con
        # la wiki accesa; a farlo tacere quando la wiki si spegne e' il cancello
        # in ``CronDispatcher._run_reminders``, letto da disco.
        if config.wiki.enabled:
            from jenny.board.clock import CLOCK_EVERY_MS

            self.cron.register_system_job(CronJob(
                id="reminders",
                name="reminders",
                schedule=CronSchedule(
                    kind="every",
                    every_ms=CLOCK_EVERY_MS,
                    tz=config.agents.defaults.timezone,
                ),
                payload=CronPayload(kind="system_event"),
            ))

        # Register the update-check system job (idempotent on restart). È l'unico
        # percorso periodico che tocca la rete senza che l'utente abbia chiesto
        # niente, quindi con la sezione spenta il job non viene registrato — ma
        # questo da solo non lo spegne: un job già registrato da un avvio
        # precedente resta nello store del cron, perché ``register_system_job``
        # non ha una controparte che deregistri e ``remove_job`` protegge i
        # ``system_event``. A far valere il flag a ogni esecuzione è
        # ``CronDispatcher._run_update_check``, che esce prima della rete.
        updates_cfg = config.updates
        if updates_cfg.enabled:
            self.cron.register_system_job(CronJob(
                id="update_check",
                name="update_check",
                schedule=CronSchedule(
                    kind="every",
                    every_ms=updates_cfg.check_interval_h * 3600 * 1000,
                    tz=config.agents.defaults.timezone,
                ),
                payload=CronPayload(kind="system_event"),
            ))
            logger.info("Update check: every {}h", updates_cfg.check_interval_h)
        else:
            logger.info("Update check: disabled")

        # La bottega: un giro al giorno, sempre registrato. Decide da sé, a ogni giro,
        # se andare in rete (bottega accesa e almeno un pezzo preso: ``remote.daily_check``).
        from jenny.runtime.cron_dispatch import SHOP_EVERY_MS

        self.cron.register_system_job(CronJob(
            id="shop",
            name="shop",
            schedule=CronSchedule(
                kind="every",
                every_ms=SHOP_EVERY_MS,
                tz=config.agents.defaults.timezone,
            ),
            payload=CronPayload(kind="system_event"),
        ))

        # La coda delle altre Jenny: il giro si registra solo a collegamento
        # acceso (un risveglio ogni quarto d'ora per chi non l'usa sarebbe
        # batteria buttata), e si aggiunge da sé quando lo si accende a caldo.
        if config.peers.enabled:
            self._register_peers_job(config)
        link = self._peer_link()
        if link is not None:
            on_change = link.on_change

            async def peers_changed() -> None:
                if on_change is not None:
                    await on_change()
                from jenny.config.loader import load_config

                fresh = await asyncio.to_thread(load_config)
                if fresh.peers.enabled and self.cron is not None:
                    self._register_peers_job(fresh)
                if self._peer_questions is not None:
                    await self._peer_questions.refresh()
                # La casa rilegge chi è collegato: uno scollegamento fatto
                # dall'altro telefono lasciava il tasto ⇄ e la riga «Altre Jenny»
                # col nome di prima (sui due emulatori, 23/11).
                if link.lines is not None:
                    await link.lines.peers_changed()

            link.on_change = peers_changed
            self._wire_peer_questions(link, config)
        self._wire_phone()

        # I giri delle estensioni impacchettate in questa build. Registrati
        # **sempre**: il loro interruttore si gira dalla WebUI a gateway acceso,
        # e il cancello «acceso o spento» vive nel giro stesso, letto da disco.
        from jenny import extensions

        for job in extensions.system_jobs().values():
            self.cron.register_system_job(CronJob(
                id=job.id,
                name=job.id,
                schedule=CronSchedule(
                    kind="every",
                    every_ms=job.every_ms,
                    tz=config.agents.defaults.timezone,
                ),
                payload=CronPayload(kind="system_event"),
            ))
        self._register_health_checks(config)

    def _register_health_checks(self, config: Config) -> None:
        """I controlli di ``debug action=report`` (``diagnostics/health.py``).

        Ognuno legge l'oggetto vivo al momento del rapporto (con un getter): l'agente
        nasce dopo l'onboarding, il collegamento con le altre Jenny con il canale.
        """
        from jenny import extensions
        from jenny.diagnostics import health
        from jenny.diagnostics.logfiles import installed_dir
        from jenny.utils.locations import logs_dir_for

        logs_dir = installed_dir() or logs_dir_for(config.workspace_path)
        agent = lambda: self._agent  # noqa: E731

        def plans() -> Any:
            return getattr(getattr(self._agent, "plan_driver", None), "store", None)

        health.clear()
        health.register("life", health.life_check(logs_dir))
        health.register("model", health.provider_check())
        health.register("tools", health.tools_check(agent))
        health.register("reminders", health.reminders_check(lambda: self.cron))
        health.register("helpers", health.helpers_check(agent))
        health.register("plans", health.plans_check(plans))
        health.register("other Jennys", health.peers_check(self._peer_link))
        health.register("dream", health.dream_check())
        health.register("storage", health.storage_check(config.workspace_path))
        health.register("phone", health.phone_check())
        health.register("errors", health.errors_check(logs_dir))
        for hook in extensions.health_hooks():
            def run(hook: Any = hook) -> Any:
                return hook.run(
                    extensions.ExtensionHost(snapshot=self.snapshot, get_agent=lambda: self._agent)
                )

            health.register(hook.name, run)

    def _instantiate_agent(self, config: Config, provider: Any) -> Any:
        """Costruisce e cabla un ``AgentLoop`` (wiring condiviso build/onboarding).

        Crea l'agente via ``AgentLoop.from_config``, iscrive il
        ``WebuiTurnCoordinator``, collega la callback di consegna al tool
        ``message`` e il checkpoint pre-Dream al loop. Non registra l'agente: i chiamanti restano responsabili di
        pubblicarlo (assegnazione diretta in ``build`` vs ``set_agent`` nel ramo
        onboarding) e di avviarne il run loop. Richiede che
        ``self._deliver_to_channel`` sia già impostato.
        """
        from jenny.agent.loop import AgentLoop
        from jenny.agent.token_usage import TokenUsageHook
        from jenny.agent.tools.message import MessageTool
        from jenny.session.webui_turns import WebuiTurnCoordinator

        agent = AgentLoop.from_config(
            config, self.bus,
            provider=provider,
            cron_service=self.cron,
            session_manager=self.session_manager,
            runtime_events=self.runtime_events,
            ui_query=self.ui_query,
            hooks=[TokenUsageHook(timezone_name=config.agents.defaults.timezone)],
        )
        WebuiTurnCoordinator(
            bus=self.bus,
            sessions=self.session_manager,
            schedule_background=lambda coro: agent._schedule_background(coro),
        ).subscribe(self.runtime_events)
        message_tool = agent.tools.get("message")
        if isinstance(message_tool, MessageTool):
            message_tool.set_send_callback(self._deliver_to_channel)
        agent.mirror_delivery = self._deliverer.mirror
        agent.say_in_chat = self._deliverer.say_in_chat
        from jenny.apps import voice as app_voice

        app_voice.bind(bus=self.bus, say_in_chat=self._deliverer.say_in_chat)
        self._wire_plan_driver(agent, config)
        # Dopo l'onboarding il canale c'è già: le domande fra Jenny si legano
        # subito. Al boot normale le lega ``_wire_peer_questions``, più avanti.
        if (questions := getattr(self, "_peer_questions", None)) is not None:
            agent.attach_peer_questions(questions)
        return agent

    def _wire_peer_questions(self, link: Any, config: Config) -> None:
        """Il servizio delle domande fra Jenny, sopra il collegamento del canale."""
        from pathlib import Path

        from jenny.peers import gate
        from jenny.peers.acting import PeerActs
        from jenny.peers.confirm import Confirmations
        from jenny.peers.questions import PeerQuestions
        from jenny.runtime import native_input, notifier, ui_events
        from jenny.runtime.user_text import say

        questions = PeerQuestions(
            link,
            Path(config.workspace_path),
            get_agent=lambda: self._agent,
            deliver=self._deliver_to_channel,
        )

        def confirmations_changed() -> None:
            # La stanza «Altre Jenny» si ridisegna: una conferma è arrivata o è finita.
            try:
                asyncio.get_running_loop().create_task(ui_events.emit({"_peer_changed": True}))
            except RuntimeError:
                pass

        confirmations = Confirmations(
            post=lambda cid, name, what: notifier.post_peer_confirm(
                cid, say("peer.confirm_title", peer=name, what=what),
                # Cosa e dove anche nel corpo, che va a capo: nel titolo un nome
                # lungo si taglia, e resta in vista solo il suo inizio.
                say("peer.confirm_body", peer=name, what=what),
            ),
            clear=lambda cid: notifier.clear_peer_notice("confirm", cid),
            on_change=confirmations_changed,
        )
        acts = PeerActs(
            link,
            Path(config.workspace_path),
            get_agent=lambda: self._agent,
            get_cron=lambda: self.cron,
            notify_done=notifier.post_peer_done,
            clear_done=lambda qid: notifier.clear_peer_notice("done", qid),
            notify_undone=notifier.post_peer_undone,
            confirmations=confirmations,
        )
        acts.deliver_card = questions._deliver_card
        questions.acts = acts
        link.acts = acts
        # Il cancello sulle uscite chiede a loro: livelli, conferme, cosa è uscito.
        gate.install(acts, root=Path(config.workspace_path))

        def on_peer_action(action: str, ident: str) -> None:
            # Un tasto di una notifica (``PeerActionReceiver``), già sul loop.
            if action in ("allow", "deny"):
                confirmations.resolve(ident, action == "allow")
            elif action == "undo":
                acts.undo_from_notice(ident)

        native_input.set_peer_action_handler(on_peer_action)
        self._peer_questions = questions
        questions.lines = self._wire_peer_lines(link, config)
        if self._agent is not None:
            self._agent.attach_peer_questions(questions)

    def _wire_peer_lines(self, link: Any, config: Config) -> Any:
        """Le linee passate fra Jenny (``jenny.peers.line``), sopra lo stesso collegamento."""
        from pathlib import Path

        from jenny.bus.events import WEBSOCKET_CHANNEL
        from jenny.config.paths import get_wikis_path
        from jenny.peers.line import PeerLines

        workspace = Path(config.workspace_path)
        channels = getattr(self.channels, "channels", None) or {}
        ws = channels.get(WEBSOCKET_CHANNEL)

        async def emit(channel: str, chat_id: str, frame: dict[str, Any]) -> None:
            if channel == WEBSOCKET_CHANNEL:
                if ws is not None:
                    await ws.send_line_event(chat_id, frame)
                return
            await self._line_frame_as_text(channel, chat_id, frame)

        def places() -> list[str]:
            # I quaderni apribili come chat: la stessa regola dell'elenco della casa.
            from jenny.webui.wiki_routes import _collect_projects

            openable, _ = _collect_projects(get_wikis_path(workspace))
            return [str(p["name"]) for p in openable]

        return PeerLines(
            link,
            workspace,
            get_agent=lambda: self._agent,
            deliver=self._deliver_to_channel,
            emit=emit,
            inject=getattr(ws, "inject_user_message", None),
            places=places,
        )

    async def _line_frame_as_text(self, channel: str, chat_id: str, frame: dict[str, Any]) -> None:
        """Un fatto di una linea per un canale di solo testo (Telegram).

        La risposta dell'altra Jenny arriva col suo nome davanti; il resto
        (aperta, chiusa, spostata) in una riga. Va dritta sul bus, marcata
        ``_mirror``: il dispatcher non la copia nella chat della WebUI, perché
        di una linea su questo telefono non resta il testo.
        """
        from jenny.bus.events import OutboundMessage
        from jenny.runtime.user_text import say

        line = frame.get("line") or {}
        kind = frame.get("kind")
        text = ""
        if kind == "item":
            item = frame.get("item") or {}
            if item.get("role") == "peer":
                text = f"{frame.get('name') or '⇄'}: {item.get('text') or ''}"
            elif item.get("role") == "place":
                text = say("peer.line_moved", place=item.get("text") or "—")
        elif kind == "state" and line.get("state") == "opening":
            text = say("peer.line_opened", peer=line.get("name") or "")
        elif kind == "closed":
            text = say("peer.line_closed", peer=frame.get("name") or "")
        if not text.strip() or self.bus is None:
            return
        await self.bus.publish_outbound(OutboundMessage(
            channel=channel, chat_id=chat_id, content=text, metadata={"_mirror": True},
        ))

    def _wire_wear_note(self, config: Config) -> None:
        """La nota rapida dal polso: la tiene ``runtime/wear_note.py``, senza agente.

        Qui, subito dopo il ``ChannelDeliverer``, perché non le serve altro: la
        nota va nell'app Note o, senza, nella chat personale. Anche prima che
        l'agente esista (onboarding) una nota dal polso non si perde.
        """
        from pathlib import Path

        from jenny.runtime import native_input, wear_note

        workspace = Path(config.workspace_path)
        say_in_chat = self._deliverer.say_in_chat

        async def on_wear_note(text: str, address: str | None) -> None:
            await wear_note.take_note(workspace, text, address, say_in_chat=say_in_chat)

        native_input.set_wear_note_handler(on_wear_note)

    def _wire_phone(self) -> None:
        """Le mani di Jenny: lega il consenso (``jenny.phone.consent``) alle
        scelte dell'utente in ``config.json`` e ai posti in cui la domanda
        compare. Sempre, anche senza altre Jenny: il cancello legge la
        modalità a ogni azione, e con ``off`` risponde col motivo."""
        from jenny.phone import consent, drive
        from jenny.runtime import native_input, notifier
        from jenny.runtime import phone as phone_runtime
        from jenny.runtime.user_text import current_bot_name, say

        settings = consent.ConfigSettings()
        asks = consent.PhoneAsks(ttl_s=settings.ask_timeout_s)

        def notice(ask: consent.Ask) -> None:
            name = current_bot_name()
            if ask.kind == "costly":
                title = say("phone.costly_title", name=name, what=ask.what, app=ask.app)
                body = say("phone.costly_body", goal=ask.goal)
            else:
                title = say("phone.ask_title", name=name, app=ask.app)
                body = say("phone.ask_body", goal=ask.goal)
            notifier.post_phone_ask(ask.cid, title, body, always="always" in ask.options)

        def spawn(coro: Any) -> None:
            task = asyncio.get_running_loop().create_task(coro)
            self._phone_tasks.add(task)
            task.add_done_callback(self._phone_tasks.discard)

        def pill(ask: consent.Ask) -> None:
            # Sopra l'app, per chi è davanti al telefono. La notifica resta
            # comunque: la pillola non c'è a schermo spento.
            name = current_bot_name()
            if ask.kind == "costly":
                title = say("phone.costly_title", name=name, what=ask.what, app=ask.app)
            else:
                title = say("phone.ask_title", name=name, app=ask.app)
            spawn(phone_runtime.pill_ask(
                ask.cid, title, f"«{ask.goal}»" if ask.goal else "",
                always="always" in ask.options, where=ask.where,
            ))

        telegram_messages: dict[str, int] = {}

        def telegram_channel() -> Any:
            return (getattr(self.channels, "channels", None) or {}).get("telegram")

        def telegram(ask: consent.Ask) -> None:
            # Chi ha chiesto da Telegram non è davanti al telefono: la domanda
            # gli arriva lì, con gli stessi tasti.
            channel = telegram_channel()
            if ask.origin != "telegram" or channel is None:
                return
            name = current_bot_name()
            if ask.kind == "costly":
                text = say("phone.costly_title", name=name, what=ask.what, app=ask.app)
                text += "\n" + say("phone.costly_body", goal=ask.goal)
            else:
                text = say("phone.ask_title", name=name, app=ask.app)
                text += "\n" + say("phone.ask_body", goal=ask.goal)
            labels = {"no": say("phone.no"), "always": say("phone.always"), "ok": say("phone.ok")}
            buttons = [
                (labels[c], f"ph:{ask.cid}:{c}") for c in ("no", "always", "ok")
                if c in ask.options
            ]

            async def send() -> None:
                message_id = await channel.send_buttons(text, buttons)
                if message_id is not None:
                    telegram_messages[ask.cid] = message_id

            spawn(send())

        def telegram_clear(ask: consent.Ask) -> None:
            channel = telegram_channel()
            message_id = telegram_messages.pop(ask.cid, None)
            if channel is not None and message_id is not None:
                spawn(channel.clear_buttons(message_id))

        async def telegram_button(data: str) -> str | None:
            kind, _, rest = data.partition(":")
            cid, _, choice = rest.partition(":")
            if kind != "ph" or not asks.resolve(cid, choice):
                return say("phone.too_late")
            return None

        if self.channels is not None:
            self.channels.telegram_on_button = telegram_button
        channel = telegram_channel()
        if channel is not None:
            channel.on_button = telegram_button

        asks.posters.extend([notice, pill, telegram])
        asks.clearers.append(telegram_clear)
        asks.clearers.append(lambda ask: notifier.clear_peer_notice("confirm", ask.cid))
        asks.clearers.append(lambda ask: spawn(phone_runtime.pill_ask_done()))
        consent.install(settings, asks)

        async def stop_turn(driving: drive.Drive) -> None:
            # La stessa strada di chi scrive «/stop» in quella chat.
            from jenny.bus.events import InboundMessage

            await self.bus.publish_inbound(InboundMessage(
                channel=driving.channel, sender_id="user", chat_id=driving.chat_id,
                content="/stop",
            ))

        drive.install(
            stopper=stop_turn,
            notice=lambda ident, text: notifier.post_phone_driving(
                ident, say("phone.driving_title", name=current_bot_name()), text,
            ),
            clear=lambda ident: notifier.clear_peer_notice("done", ident),
        )

        # Le domande che attraversano il collegamento con un'altra Jenny: chi
        # ha chiesto da lontano risponde dal suo telefono, se qui gli è concesso.
        peer_phone: Any = None
        link = self._peer_link()
        if link is not None:
            from jenny.peers.phone_consent import PeerPhoneConsent

            def show_remote(cid: str, peer_name: str, ask: dict[str, Any]) -> None:
                name = current_bot_name()
                title = say("phone.peer_ask_title", peer=peer_name or "Jenny", name=name,
                            app=ask["app"])
                if ask["kind"] == "costly":
                    body = say("phone.costly_title", name=name, what=ask["what"], app=ask["app"])
                    body += "\n" + say("phone.costly_body", goal=ask["goal"])
                else:
                    body = say("phone.ask_body", goal=ask["goal"])
                always = "always" in ask["options"]
                notifier.post_phone_ask(cid, title, body, always=always)
                spawn(phone_runtime.pill_ask(cid, title, f"«{ask['goal']}»", always=always))

            def hide_remote(cid: str) -> None:
                notifier.clear_peer_notice("confirm", cid)
                spawn(phone_runtime.pill_ask_done())

            peer_phone = PeerPhoneConsent(
                link, asks, show=show_remote, hide=hide_remote, spawn=spawn,
            )
            # La stessa domanda anche nel filo della linea, se è da lì che
            # l'utente sta scrivendo a quella Jenny.
            lines = getattr(link, "lines", None)
            if lines is not None:
                peer_phone.line_show = lines.show_ask
                peer_phone.line_hide = lines.hide_ask

        def on_phone_action(action: str, ident: str) -> bool:
            # Un tasto della pillola o di una notifica, già sul loop. Vero se era nostro.
            if action == "stop":
                if not any(d.ident == ident for d in drive.active()):
                    return False
                spawn(drive.stop(ident))
                return True
            choice = {"allow": "ok", "always": "always", "deny": "no"}.get(action)
            if choice is None:
                return False
            if asks.resolve(ident, choice):
                return True
            return peer_phone is not None and peer_phone.answer(ident, choice)

        native_input.set_phone_action_handler(on_phone_action)
        self._phone_asks = asks

    def _wire_plan_driver(self, agent: Any, config: Config) -> None:
        """Il driver dei piani a lista: nasce con l'agente, perché lo guida.

        Qui e non in ``build``: l'agente può nascere dopo il gateway
        (onboarding), e questo è il punto che entrambe le nascite attraversano.
        Al boot fa il giro di recupero (un piano trovato a metà va in pausa, un
        ritorno rimasto a metà si riapplica) prima che il loop prenda il primo
        messaggio. Un recupero fallito non vale un gateway che non parte: il
        driver c'è comunque, e i piani restano come li ha lasciati il crollo.
        """
        from jenny.agent.plan_host import LoopPlanHost
        from jenny.plan.driver import PlanDriver
        from jenny.plan.store import PlanStore
        from jenny.security.workspace_access import set_held_notebook_probe
        from jenny.session.plan_probe import set_plan_probe

        driver = PlanDriver(
            PlanStore.for_workspace(config.workspace_path), self.bus, LoopPlanHost(agent),
            # Il piano nella chat principale c'è solo quando scrivono gli aiutanti.
            personal_plans=bool(getattr(agent, "orchestrator_mode", False)),
        )
        try:
            paused = driver.recover()
            if paused:
                logger.info("Plans paused at boot: {}", paused)
        except Exception:
            logger.opt(exception=True).error("Plan recovery at boot failed")
            driver.refresh_index()
        agent.attach_plan_driver(driver)
        set_plan_probe(driver)
        # Le bozze di un passo fermo: decise sulla scheda, il passo si chiude da
        # solo (``PlanDriver.watch_drafts``).
        driver.watch_drafts()
        # Il cancello di scrittura dei tool: un quaderno tenuto da un piano si
        # scrive solo dalla sua conversazione (``workspace_access``).
        set_held_notebook_probe(driver.held_notebook_roots)
        # Gli aiutanti di un piano che gira: piu slot per la sua sessione
        # (``PLAN_HELPER_SLOTS`` normali, piu uno breve). Il manager non sa cosa
        # sia un piano: chiede al driver, attraverso questa funzione.
        from jenny.agent.subagent import PLAN_HELPER_SLOTS

        set_limit = getattr(getattr(agent, "subagents", None), "set_limit_provider", None)
        if callable(set_limit):
            set_limit(lambda key: PLAN_HELPER_SLOTS if key and driver.plan_running(key) else None)

    # -- onboarding: creazione differita dell'agent (DeferredAgentActivator) --

    async def _wait_and_create_agent(self) -> None:
        """Wait for onboarding to complete, then create and start the agent."""
        logger.info("Waiting for onboarding to complete...")
        await self.onboarding_event.wait()
        logger.info("Onboarding signal received, creating agent...")

        try:
            from jenny.config.loader import load_config as _reload_config
            from jenny.config.loader import resolve_config_env_vars
            from jenny.providers.factory import make_provider as _make_provider
            from jenny.providers.factory import provider_fingerprint

            # Come all'avvio e nel hot reload: i ``${VAR}`` si risolvono qui.
            new_config = resolve_config_env_vars(_reload_config())
            provider = _make_provider(new_config)
            # Da qui in poi c'e' un provider vivo: l'impronta e' quella del
            # config che l'ha prodotto, non piu' ``None``.
            self.provider = provider
            self._provider_fingerprint = provider_fingerprint(new_config)
        except Exception:
            logger.exception("Failed to create provider after onboarding")
            return

        new_agent = self._instantiate_agent(new_config, provider)
        self.set_agent(new_agent)

        logger.info("Agent created, starting run loop...")
        await new_agent.run()

    # -- orchestrazione dei task + shutdown ordinato -------------------------

    async def _collect_exits(self) -> None:
        from jenny.diagnostics.logfiles import installed_dir
        from jenny.runtime.exits import collect_exits

        try:
            await collect_exits(installed_dir())
        except Exception:
            logger.opt(exception=True).warning("Could not read how the previous runs ended")

    async def run(self) -> None:
        try:
            # Prima ancora del config: aggancia l'ingresso nativo al bus. È la
            # porta da cui Kotlin consegna il testo scritto nella tendina, e il
            # riferimento al loop si può prendere solo da dentro il loop
            # (``get_running_loop``) — il chiamante vero entrerà da un thread
            # JNI, dove non esiste. Sta in cima perché la risposta a un alert
            # vecchio arriva mentre il gateway sta ancora partendo: ogni riga
            # che precede questa è una finestra in cui quel testo verrebbe
            # rifiutato e Kotlin dovrebbe ritentare.
            from jenny.runtime.native_input import bind_native_input
            bind_native_input(self.bus)
            # Poi il config: fissa su disco lo stamp di
            # ``configVersion``. Le migrazioni di schema valgono già in memoria,
            # ma senza questa scrittura ripartirebbero a ogni parse — e il
            # config viene letto più volte per boot.
            from jenny.config.store import persist_schema_migrations
            try:
                await persist_schema_migrations()
            except Exception:
                # Un config non scrivibile non deve impedire l'avvio: la
                # migrazione in memoria è già applicata, si riproverà al
                # prossimo boot.
                logger.opt(exception=True).warning("Could not persist config schema version")
            # Wakelock di servizio (solo con power.keepAwake = "always"): va
            # chiesto qui, a config caricato e prima che i job del cron comincino
            # a contare sui propri timer. Fuori da Android è un no-op silenzioso.
            from jenny.runtime.power import (
                apply_alarm_clock_config,
                apply_service_lock,
                apply_watchdog_config,
            )
            await apply_service_lock()
            # Watchdog: stessa logica e stesso momento del wakelock di servizio
            # (config già caricato, timer non ancora armati). Va spinto anche
            # quando è disattivato, per smontare una catena rimasta armata da un
            # avvio precedente — vedi apply_watchdog_config.
            await apply_watchdog_config()
            # Ultima rete sotto il watchdog (sveglia da 8 ore a priorità
            # massima). Anche questa va spinta a flag spento: solo un False
            # esplicito cancella una sveglia già in coda, che altrimenti
            # continuerebbe a mostrare l'icona nella barra di stato — vedi
            # apply_alarm_clock_config.
            await apply_alarm_clock_config()
            # Mascotte flottante, e per la stessa ragione delle due righe sopra:
            # va spinta anche a flag spento, perché la finestra vive nel processo
            # del service e sopravvive a un riavvio del gateway. Un False
            # esplicito è l'unica cosa che smonta una mascotte rimasta a schermo
            # da un giro in cui il flag era acceso.
            from jenny.runtime.floating import apply_floating_config
            await apply_floating_config()
            # Buco di attività attraversato prima di questo avvio. Va misurato
            # adesso e non più tardi: la fotografia lasciata da GatewayService è
            # l'unico posto in cui il "prima" sopravvive alla morte del
            # processo, e nessun altro la consuma.
            from jenny.runtime.gap_history import record_startup_gap
            await record_startup_gap()
            # Come sono finiti gli avvii di prima (``runtime/exits.py``): adesso,
            # perché il logcat attorno a un crash è ancora nel buffer del telefono e
            # il buffer è piccolo. Fuori da Android è un no-op.
            await self._collect_exits()
            # Prima dello scheduler: da qui un cambio di fuso del telefono
            # trova chi lo ascolta (v. ``runtime/timezone_follow.py``).
            from jenny.runtime import timezone_follow
            timezone_follow.bind(self.follow_timezone)
            await self.cron.start()
            # I job delle app come li vogliono i loro elenchi: un ripristino, un'app
            # tolta a gateway spento, un job perso. Un errore qui non ferma l'avvio.
            try:
                # Da qui un annulla che rimette i dati di un'app la rimette anche in
                # pari (job, stato calcolato): ``jenny/apps/undone.py``.
                from jenny.apps import undone as app_undone
                from jenny.apps import wants as app_wants

                app_undone.bind(self.config.workspace_path, asyncio.get_running_loop())
                await app_wants.reconcile_all(self.config.workspace_path)
            except Exception:  # noqa: BLE001
                logger.exception("apps: wants not reconciled at start")
            if self.zone_watch is not None:
                await self.zone_watch.start()
            await self.snapshot.start()
            self._maintenance = asyncio.create_task(self._database_maintenance())
            # Il catalogo del richiamo per nome, in un thread: pronto prima del
            # primo messaggio invece che dal secondo (``agent/facts.py``). Un di
            # più: se manca o fallisce, il primo turno lo fa partire da sé.
            facts = getattr(getattr(self._agent, "context", None), "facts", None)
            if facts is not None:
                try:
                    facts.refresh_async()
                except Exception:
                    logger.opt(exception=True).warning("Could not start the fact catalogue")
            if (questions := getattr(self, "_peer_questions", None)) is not None:
                await questions.refresh()
                questions.start()
            tasks = [self.channels.start()]
            if self._agent:
                tasks.append(self._agent.run())
            else:
                tasks.append(self._wait_and_create_agent())
            await asyncio.gather(*tasks)
        except KeyboardInterrupt:
            logger.info("Shutting down...")
        except Exception:
            logger.opt(exception=True).error("Gateway crashed unexpectedly")
            raise
        finally:
            from jenny.runtime import timezone_follow
            timezone_follow.reset_timezone_follow()
            if self.zone_watch is not None:
                await self.zone_watch.stop()
            self.cron.stop()
            self.snapshot.stop()
            if self._agent:
                # Drain ordinato: attende turni/subagent/consolidation in volo
                # PRIMA del flush_all(), così nessun writer di session.messages
                # è attivo durante il flush.
                await self._agent.shutdown()
            if (questions := getattr(self, "_peer_questions", None)) is not None:
                await questions.stop()
            await self.channels.stop()
            from jenny.agent.tools.exec_session import DEFAULT_EXEC_SESSION_MANAGER

            DEFAULT_EXEC_SESSION_MANAGER.shutdown()
            # Pool SSH: le sessioni sono socket verso una macchina di qualcun
            # altro, e lasciarle cadere senza disconnettere significa lasciare
            # processi ssh appesi *sul server* fino al suo timeout. Costa nulla
            # quando SSH non è mai stato usato (il pool è vuoto), e non deve mai
            # impedire il resto dello shutdown.
            try:
                from jenny.agent.tools.ssh_transport import get_ssh_backend

                await get_ssh_backend().close_all()
            except Exception:
                logger.opt(exception=True).debug("Could not close ssh connections")
            if self._agent:
                flushed = self._agent.sessions.flush_all()
                if flushed:
                    logger.info("Shutdown: flushed {} session(s) to disk", flushed)
            # Snapshot finale DOPO il flush: cattura le sessioni già scritte.
            try:
                await self.snapshot.snapshot_now("shutdown")
            except Exception:
                logger.exception("Shutdown snapshot failed")
            # Per ultimi: fino a qui chiunque sopra può ancora scrivere lo stato.
            from jenny import db

            db.close_all()
