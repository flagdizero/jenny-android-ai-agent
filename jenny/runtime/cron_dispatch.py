"""Dispatch dei cron job (estratto dalla god-function ``on_cron_job`` in
``gateway_runtime._run_gateway``).

``on_cron_job`` era una closure di ~135 righe con rami inline. Qui diventa una classe con le dipendenze INIETTATE.
L'``agent`` arriva come *getter* (``get_agent``) e non come valore catturato: nel
gateway è un nonlocal riassegnato dall'onboarding (creazione differita
dell'agente quando manca il provider), quindi catturarne il valore romperebbe il
flusso onboarding→cron. Il getter preserva esattamente il late-binding originale.

Nessun ramo consegna più all'utente da fuori il turno: un job schedulato è
lavoro interno e silenzioso (:mod:`jenny.session.turn_visibility`), e l'unico
modo di parlare è il tool ``message`` chiamato dentro il turno.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any, Protocol

from loguru import logger

from jenny.bus.events import WEBSOCKET_CHANNEL, OutboundMessage
from jenny.config.paths import wikis_dir_name
from jenny.cron.bound_runner import (
    CRON_WAKELOCK_TIMEOUT_S,
    BoundCronAgent,
    run_bound_cron_job,
)
from jenny.cron.monitor_followup import MonitorFollowup
from jenny.cron.service import CronJobSkippedError
from jenny.cron.session_turns import is_bound_cron_job
from jenny.runtime.power import keep_awake
from jenny.session.turn_visibility import TurnVisibility, silent_progress
from jenny.utils import clock

if TYPE_CHECKING:
    from jenny.agent.context import ContextBuilder
    from jenny.agent.tools.registry import ToolRegistry
    from jenny.agent.turn_types import TurnOutcome
    from jenny.config.schema import Config
    from jenny.cron.service import CronService
    from jenny.cron.types import CronJob
    from jenny.session.manager import SessionManager


class CronCapableAgent(BoundCronAgent, Protocol):
    """Contratto strutturale dei membri dell'agente usati dal ``CronDispatcher``.

    ``AgentLoop`` lo soddisfa per costruzione. Usare un ``Protocol`` (structural
    typing) evita di importare ``AgentLoop`` a runtime da questo modulo, e con
    esso i cicli di import; i tipi delle annotazioni interne vivono sotto
    ``TYPE_CHECKING``. Estende ``BoundCronAgent`` (``tools`` + ``submit_cron_turn``),
    già usato dal ramo bound in ``run_bound_cron_job``.
    """

    context: "ContextBuilder"  # con ``.memory`` (MemoryStore)
    sessions: "SessionManager"  # con get_or_create / save / list_keys / delete

    def active_session_keys(self) -> tuple[str, ...]:
        """Le sessioni con un turno in volo: una passata di Dream non entra li'."""
        ...

    async def process_direct(
        self,
        content: str,
        session_key: str = ...,
        channel: str = ...,
        chat_id: str = ...,
        media: list[str] | None = ...,
        on_progress: Callable[..., Awaitable[None]] | None = ...,
        on_stream: Callable[[str], Awaitable[None]] | None = ...,
        on_stream_end: Callable[..., Awaitable[None]] | None = ...,
        ephemeral: bool = ...,
        tools: "ToolRegistry | None" = ...,
        persist_user_message: bool = ...,
        visibility: "TurnVisibility | None" = ...,
        metadata: dict[str, Any] | None = ...,
    ) -> OutboundMessage | None: ...

    async def process_direct_outcome(
        self,
        content: str,
        session_key: str = ...,
        channel: str = ...,
        chat_id: str = ...,
        on_progress: Callable[..., Awaitable[None]] | None = ...,
        visibility: "TurnVisibility | None" = ...,
        metadata: dict[str, Any] | None = ...,
    ) -> "TurnOutcome": ...

    def evict_pruned_sessions(self, keys: list[str]) -> None: ...


# Sessione del controllo aggiornamenti. Il prefisso ``cron:`` non è estetico:
# rende la sessione interna per ``is_internal_session_key`` (quindi invisibile
# negli elenchi user-facing) e attribuisce i token del turno alla voce "cron"
# invece che all'utente (``agent/token_usage.py``).
UPDATE_SESSION_KEY = "cron:update_check"

# Il giro che sveglia la coda delle altre Jenny (``jenny.peers``). Un quarto
# d'ora: l'asyncio del gateway non gira durante il Doze, il cron sì.
PEERS_JOB_ID = "peers"
PEERS_EVERY_MS = 15 * 60 * 1000

# Il controllo della bottega (``jenny/store/remote.py::daily_check``): una
# richiesta al giorno all'indice, solo per chi ha preso almeno un pezzo e con la
# bottega accesa, per il pallino «Aggiorna». Nessun turno, nessuna notifica.
SHOP_JOB_ID = "shop"
SHOP_EVERY_MS = 24 * 3600 * 1000

# Una coda cortissima: il turno di annuncio è autosufficiente, e le versioni
# annunciate in passato sono rumore che tornerebbe nel contesto a ogni release.
_UPDATE_HISTORY_KEEP = 4


async def run_silent_alert_turn(
    agent: "CronCapableAgent",
    prompt: str,
    *,
    session_key: str,
    source: dict[str, Any] | None = None,
) -> "TurnOutcome":
    """Un turno silenzioso in cui Jenny avvisa l'utente con il tool ``message``.

    L'unico per l'annuncio di un aggiornamento, quello dei controlli di
    ``HEARTBEAT.md`` ritirati e gli avvisi delle estensioni: il prompt deve dire
    che la risposta non arriva a nessuno e che l'unico modo di parlare è
    ``message``. *source* è da dove la WebUI dice che viene il messaggio
    (``{"kind": "cron", "label": …}``). La sessione *session_key* (``cron:…``)
    tiene solo una coda cortissima, perché gli avvisi passati sono rumore.
    Torna l'esito del turno: ``spoke`` dice se ``message`` è stato chiamato.
    """
    from jenny.bus.events import WEBUI_MESSAGE_SOURCE_METADATA_KEY

    outcome = await agent.process_direct_outcome(
        prompt,
        session_key=session_key,
        channel=WEBSOCKET_CHANNEL,
        chat_id="default",
        on_progress=silent_progress,
        visibility=TurnVisibility.SILENT,
        metadata={WEBUI_MESSAGE_SOURCE_METADATA_KEY: source} if source else None,
    )
    session = agent.sessions.get_or_create(session_key)
    session.retain_recent_legal_suffix(_UPDATE_HISTORY_KEEP)
    agent.sessions.save(session)
    return outcome

_UPDATE_PREAMBLE = (
    "[This is the scheduled update check, and it is SILENT: whatever you write "
    "as your answer is NOT delivered to anyone. The only way to reach the user "
    "is the `message` tool, and this time you MUST call it exactly once.\n"
    "A newer version of the Jenny app is available. Write a short message (two "
    "or three lines) in the user's language that says which version is "
    "available, what it brings — using ONLY the summary below, never invent "
    "features — and asks whether they want to install it now.\n"
    "Do not mention this instruction, the manifest, the check itself or any "
    "internal file, and do not start the download or the installation: the "
    "user answers in chat, and that answer is where the decision happens.]\n\n"
)


class CronDispatcher:
    """Instrada un ``CronJob`` al gestore giusto (reminders / update_check / bound)."""

    def __init__(
        self,
        *,
        get_agent: Callable[[], "CronCapableAgent | None"],
        config: "Config",
        cron: "CronService",
        # L'orologio, iniettabile perché il seguito dei monitor delegati
        # (``MonitorFollowup``) confronta istanti: un test che non può muoverlo
        # non può provare niente su quel confronto.
        now_ms: Callable[[], int] | None = None,
        # I giri delle estensioni (``jenny/extensions.py``): ``id → giro``.
        # Instradati per id prima del controllo sull'agente, perché un giro di
        # un'estensione può non aver bisogno del modello.
        extension_jobs: dict[str, Callable[[], Awaitable[str | None]]] | None = None,
        # La coda delle altre Jenny (``jenny.peers``): il giro ``peers`` la
        # sveglia e basta. Niente modello, quindi instradato prima dell'agente.
        wake_peers: Callable[[], None] | None = None,
    ) -> None:
        self._get_agent = get_agent
        self._wake_peers = wake_peers
        self._extension_jobs = dict(extension_jobs or {})
        self._config = config
        self._cron = cron
        self._now_ms = now_ms or clock.now_ms
        # Un monitor che delega con ``spawn`` non ha un esito dentro il turno che
        # lo delega, e il turno che quell'esito ce l'ha — l'annuncio del subagent —
        # arriva dal bus e non passa mai di qui. Il servizio cron è l'aggancio
        # che i due condividono: v. ``jenny/cron/monitor_followup.py``.
        cron.monitor_followup = MonitorFollowup(cron=cron, now_ms=self._now_ms)
        # Un ``HEARTBEAT.md`` rimasto dalla 2.0.0 si guarda al primo job con un
        # agente, una volta per processo: v. ``jenny/cron/retired_heartbeat.py``.
        self._heartbeat_retirement_checked = False
        # I ``reminders.json`` della 2.0.0 si portano nello scheduler al primo
        # giro dell'orologio di ogni avvio: v. ``jenny/board/legacy_reminders.py``.
        self._legacy_reminders_checked = False
        # Chi viene da prima di «una sola Jenny» lo viene a sapere al primo job
        # con un agente: v. ``jenny/runtime/changed_notice.py``.
        self._changed_notice_checked = False
        self._drafts_gone_checked = False
        # Le app nel formato di prima, dette una volta: v. ``runtime/old_apps_notice.py``.
        self._old_apps_checked = False
        self._crash_notice_checked = False

    async def dispatch(self, job: "CronJob") -> str | None:
        """Execute a cron job through the agent.

        Il wakelock sta **qui** e non solo in ``run_bound_cron_job`` perché Dream
        e il controllo aggiornamenti non passano affatto da quel modulo: entrano da
        ``process_direct``, che non è il percorso di turno coperto da
        ``AgentLoop._dispatch``. Questo è l'unico punto attraversato da tutti
        i tipi di job. Sul ramo bound i due blocchi si annidano sullo
        stesso tag, che per costruzione acquisisce una volta sola.
        """
        async with keep_awake("cron", timeout_s=CRON_WAKELOCK_TIMEOUT_S):
            return await self._dispatch(job)

    async def _dispatch(self, job: "CronJob") -> str | None:
        """Instrada il job al suo gestore.

        **Chi aggiunge un lavoratore periodico qui sotto gli deve anche un
        cancello su ``enabled`` dentro il gestore, letto da disco.**
        ``GatewayContainer.build`` registra ogni job **solo se acceso**, ma
        ``register_system_job`` non ha una controparte che deregistri e
        ``remove_job`` protegge i ``system_event``: il job scritto da un avvio in
        cui il lavoratore era acceso resta nello store del cron e scatta per
        sempre, riavvii compresi. È il difetto che Dream ha avuto fino al
        09/09/2026 — un interruttore girato per **fermare** riscritture di
        memoria, e che non le fermava.

        Da disco e non da ``self._config``, perché quel ``Config`` è catturato
        quando il container si costruisce e niente lo aggiorna. Per i giri delle
        estensioni il cancello sta nel giro stesso.
        """
        if job.payload.kind == "system_event" and job.id in self._extension_jobs:
            return await self._extension_jobs[job.id]()
        if job.payload.kind == "system_event" and job.id == PEERS_JOB_ID:
            # Il cancello «acceso o spento» è nella coda stessa: a collegamento
            # spento ``PeerLink`` non chiama nessuno.
            if self._wake_peers is not None:
                self._wake_peers()
            return None

        agent = self._get_agent()
        if not agent:
            logger.warning("Cron: skipped job '{}' - no provider configured", job.name)
            raise CronJobSkippedError("no provider configured")

        if not self._heartbeat_retirement_checked:
            self._heartbeat_retirement_checked = True
            await self._announce_retired_heartbeat(agent)
        if not self._changed_notice_checked:
            self._changed_notice_checked = True
            await self._announce_what_changed(agent)
        if not self._drafts_gone_checked:
            self._drafts_gone_checked = True
            await self._announce_drafts_gone(agent)
        if not self._old_apps_checked:
            self._old_apps_checked = True
            await self._announce_old_apps(agent)
        if not self._crash_notice_checked:
            self._crash_notice_checked = True
            await self._announce_crashes(agent)

        # Per id e solo sui ``system_event``, mai per nome: il nome di un job
        # dell'utente lo sceglie lui (o il modello), e un promemoria chiamato
        # «dream» faceva partire un ciclo di Dream al posto del promemoria. I job
        # di sistema nascono con l'id del lavoratore (``GatewayContainer.build``);
        # quelli dell'utente hanno un uuid troncato e
        # sono ``agent_turn``.
        if job.payload.kind == "system_event":
            if job.id == "update_check":
                return await self._run_update_check(agent)
            if job.id == "reminders":
                return await self._run_reminders(agent)
            if job.id == SHOP_JOB_ID:
                return await self._run_shop_check()
        elif is_bound_cron_job(job):
            return await run_bound_cron_job(job, agent=agent, cron=self._cron)

        reason = "unbound agent cron job must be recreated from a chat session"
        logger.warning(
            "Cron: skipped unbound agent job '{}' ({}): {}", job.name, job.id, reason
        )
        raise CronJobSkippedError(reason)

    async def _announce_retired_heartbeat(self, agent: "CronCapableAgent") -> None:
        """L'avviso una tantum sui controlli di ``HEARTBEAT.md`` che non girano più.

        Prima del job e non al suo posto: il job che l'ha fatto partire gira lo
        stesso. Un guasto qui non deve fermarlo, quindi si logga e si va avanti;
        il file resta e si riprova al prossimo avvio.
        """
        from pathlib import Path

        from jenny.cron.retired_heartbeat import announce_retired_heartbeat

        workspace = getattr(self._config, "workspace_path", None)
        if not isinstance(workspace, Path):
            return
        try:
            await announce_retired_heartbeat(agent, workspace)
        except Exception:
            logger.exception("heartbeat: retirement notice failed, retried at the next start")

    async def _announce_what_changed(self, agent: "CronCapableAgent") -> None:
        """L'avviso una tantum sul passaggio a «una sola Jenny». Non ferma il job."""
        from pathlib import Path

        from jenny.runtime.changed_notice import announce_what_changed

        workspace = getattr(self._config, "workspace_path", None)
        if not isinstance(workspace, Path):
            return
        try:
            await announce_what_changed(agent, workspace, self._cron)
        except Exception:
            logger.exception("one-jenny: change notice failed, retried at the next start")

    async def _announce_drafts_gone(self, agent: "CronCapableAgent") -> None:
        """L'avviso una tantum sulle bozze scartate (``runtime/drafts_gone``). Non ferma il job."""
        from pathlib import Path

        from jenny.runtime.drafts_gone import announce_drafts_gone

        workspace = getattr(self._config, "workspace_path", None)
        if not isinstance(workspace, Path):
            return
        try:
            await announce_drafts_gone(agent, workspace)
        except Exception:
            logger.exception("drafts: discard notice failed, retried at the next start")

    async def _announce_old_apps(self, agent: "CronCapableAgent") -> None:
        """L'avviso sulle app nel formato di prima. Non ferma il job."""
        from pathlib import Path

        from jenny.runtime.old_apps_notice import announce_old_apps

        workspace = getattr(self._config, "workspace_path", None)
        if not isinstance(workspace, Path):
            return
        try:
            await announce_old_apps(agent, workspace, self._cron)
        except Exception:
            logger.exception("old apps: notice failed, retried at the next start")

    async def _announce_crashes(self, agent: "CronCapableAgent") -> None:
        """La riga dopo un crash (``runtime/crash_notice.py``). Non ferma il job."""
        from pathlib import Path

        from jenny.diagnostics.logfiles import installed_dir
        from jenny.runtime.crash_notice import announce_crashes
        from jenny.utils.locations import logs_dir_for

        workspace = getattr(self._config, "workspace_path", None)
        if not isinstance(workspace, Path):
            return
        try:
            await announce_crashes(
                agent, workspace, self._cron, installed_dir() or logs_dir_for(workspace)
            )
        except Exception:
            logger.exception("crash notice failed, retried at the next start")

    async def _run_reminders(self, agent: "CronCapableAgent") -> str | None:
        """L'orologio dei quaderni: le attese delle bacheche, e gli eventi delle app.

        Il cancello e' ``wiki.enabled``, letto da disco come gli altri: il job
        registrato da un avvio con la wiki accesa resta nello store del cron
        anche dopo che e' stata spenta. Il lavoro sta in ``jenny/board/clock.py``.
        """
        from jenny.board.clock import run_reminders
        from jenny.config.loader import load_config

        config = load_config()
        if not config.wiki.enabled:
            logger.debug("Reminders: wiki disabled")
            return None
        migrate_legacy = not self._legacy_reminders_checked
        self._legacy_reminders_checked = True
        return await run_reminders(
            agent,
            self._config.workspace_path,
            wikis_dir_name=wikis_dir_name(self._config),
            timezone_name=config.agents.defaults.timezone or None,
            cron=self._cron,
            migrate_legacy=migrate_legacy,
        )

    async def _run_shop_check(self) -> str | None:
        """Il giro giornaliero della bottega: aggiorna la copia dell'indice, niente altro."""
        from pathlib import Path

        workspace = getattr(self._config, "workspace_path", None)
        if not isinstance(workspace, Path):
            return None
        from jenny.store.remote import daily_check

        try:
            result = await daily_check(workspace)
        except Exception:  # noqa: BLE001 — un giro della bottega non ferma il cron
            logger.exception("Cron: shop check failed")
            return None
        logger.info("Cron: shop check {}", result.get("status"))
        return None

    async def _run_update_check(self, agent: "CronCapableAgent") -> str | None:
        """Update check: annuncia una versione nuova UNA volta sola, poi tace.

        La regola centrale è la seconda esecuzione: un utente che ha già visto
        (e magari rimandato) l'annuncio di 0.7.0 non deve ritrovarselo ogni
        giorno. Chi decide è ``notified_code`` nello stato dell'updater, non il
        modello.

        Il turno segue il contratto dei monitor: silenzioso, con la chat
        WebUI come indirizzo, e l'unica consegna possibile è il tool ``message``
        chiamato dentro il turno.
        """
        from jenny.config.loader import load_config

        # Da disco come gli altri tre lavoratori periodici, e non da
        # ``self._config``: quel ``Config`` è catturato quando il container si
        # costruisce e niente lo aggiorna. Oggi ``updates.enabled`` non ha una
        # superficie di scrittura a runtime, quindi la lettura stantia non si
        # vedrebbe — ma il giorno che nasce quell'interruttore il difetto sarebbe
        # identico a quello che Dream ha avuto fino al 09/09/2026, con
        # l'aggravante di una guardia che *sembra* già esserci.
        #
        # La stessa lettura serve tutto il ramo — il cancello, il manifest e la
        # notifica — altrimenti sarebbero due sorgenti di verità nella stessa
        # funzione.
        config = load_config()

        if not config.updates.enabled:
            # Lo spegnimento va fatto valere **qui**, non solo alla
            # registrazione. Il job sopravvive alla configurazione che lo ha
            # creato: ``register_system_job`` non ha una controparte che
            # deregistri e ``remove_job`` protegge i ``system_event``, quindi il
            # job registrato al primo avvio (il default è acceso) resta nello
            # store del cron anche dopo che l'utente ha spento la sezione.
            # Senza questa uscita l'unico percorso periodico che tocca la rete
            # senza che nessuno l'abbia chiesto continuerebbe a girare — e con
            # esso il turno LLM e i token che costa.
            logger.debug("Update check: disabled in config, nothing to do")
            return None

        from jenny.runtime.update_check import (
            check_for_update,
            mark_notified,
            notified_version_code,
        )

        info = await check_for_update(config)
        if info is None:
            logger.debug("Update check: nothing to propose")
            return None
        if not config.updates.notify_in_chat:
            # Niente ``mark_notified``: l'annuncio non è avvenuto, e se l'utente
            # riaccende la notifica deve ancora poterlo ricevere.
            logger.info(
                "Update check: {} available, chat notification disabled", info.version_name
            )
            return None
        if notified_version_code() == info.version_code:
            logger.debug("Update check: {} was already announced", info.version_name)
            return None

        size_mb = info.size / (1024 * 1024)
        prompt = (
            _UPDATE_PREAMBLE
            + f"New version: {info.version_name}\n"
            + f"Summary: {info.summary or '(no summary provided)'}\n"
            + f"Download size: {size_mb:.1f} MB\n"
            + (f"Release notes: {info.notes_url}\n" if info.notes_url else "")
            + (
                "This is a critical security update: say so plainly.\n"
                if info.critical
                else ""
            )
        )

        outcome = await run_silent_alert_turn(
            agent, prompt, session_key=UPDATE_SESSION_KEY, source={"kind": "update"},
        )

        # Marcato **incondizionatamente**, anche se il modello non ha chiamato
        # ``message`` (``outcome.spoke``). È un compromesso, non una svista:
        # legandolo a ``spoke``, un modello che sistematicamente non chiama
        # ``message`` farebbe ripartire un turno LLM a ogni controllo, per sempre.
        # Così si perde al più *una* spinta in chat — e la versione resta visibile
        # altrove, nel badge delle impostazioni (``webui/settings_api.py``) e nel
        # tool ``update_status``, che leggono lo stesso ``cached_update()``.
        if not outcome.spoke:
            logger.warning("Update check: {} announced without a message", info.version_name)
        mark_notified(info.version_code)

        if info.critical:
            # Una fix di sicurezza deve squillare anche se l'utente non aveva la
            # chat aperta: l'alert implicito della consegna parte solo se il
            # turno ha davvero prodotto un messaggio. Stesso tag, quindi le due
            # notifiche si sostituiscono invece di sommarsi.
            from jenny.bus.events import WEBUI_MESSAGE_SOURCE_METADATA_KEY
            from jenny.runtime.notifier import post_alert
            from jenny.runtime.user_text import say

            await post_alert(
                say("alarm.update_critical", version=info.version_name),
                {WEBUI_MESSAGE_SOURCE_METADATA_KEY: {"kind": "update"}},
            )

        logger.info(
            "Update check: announced {} (versionCode {})",
            info.version_name, info.version_code,
        )
        return None
