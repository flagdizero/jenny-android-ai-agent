"""Execution helpers for session-bound cron jobs."""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from typing import Any, Protocol

from loguru import logger

from jenny.agent.tools.cron import CronTool
from jenny.agent.turn_types import TurnOutcome
from jenny.board.cron_link import last_message_text, link_alive, record_result, scope_of
from jenny.bus.events import (
    FLOATING_CHANNEL,
    WEAR_CHANNEL,
    WEBSOCKET_CHANNEL,
    WEBUI_DEFAULT_CHAT_ID,
    WEBUI_MESSAGE_SOURCE_METADATA_KEY,
    WEBUI_TURN_METADATA_KEY,
    InboundMessage,
    OutboundMessage,
)
from jenny.cron.condition import describe as describe_condition
from jenny.cron.condition import read_condition
from jenny.cron.could_not_check import (
    DELEGATED_MARKER,
    ESCALATE_AFTER_FAILURES,
    ESCALATION_ASK_LIMIT,
    WARNED_MARKER,
    could_not_check_reason,
    has_mark,
)
from jenny.cron.monitor_followup import resolve_pending_delegation
from jenny.cron.service import CronJobSkippedError
from jenny.cron.session_turns import (
    CRON_DEFER_UNTIL_IDLE_META,
    CRON_FRESH_START_META,
    CRON_MIRROR_META,
    CRON_MONITOR_META,
    CRON_TRIGGER_META,
    monitor_session_key,
)
from jenny.cron.types import (
    CronJob,
    CronJobSilencedError,
    CronJobState,
    CronMonitorCouldNotCheckError,
    CronMonitorDelegatedError,
    job_display_name,
    job_user_label,
)
from jenny.runtime.power import keep_awake
from jenny.session.keys import notebook_cron_session_key
from jenny.session.turn_visibility import mark_silent_turn
from jenny.utils.clock import now_ms as _now_ms
from jenny.utils.prompt_templates import render_template

# Coda di storico tenuta nella sessione isolata di un monitor: un monitor gira
# all'infinito e senza potatura la sua sessione cresce senza limite.
MONITOR_KEEP_RECENT_MESSAGES = 8

# Quanto della pagina del perché entra nel prompt di un job.
WHY_PAGE_CHARS = 1500

# Scadenza del wakelock che copre l'esecuzione di un job cron. Tag distinto da
# quello del turno perché il job può essere DIFFERITO (``CRON_DEFER_UNTIL_IDLE``)
# e restare in attesa che la sessione si liberi: il lavoro vero è tutto dentro
# questo blocco, e senza CPU un job che scade a schermo spento resta appeso
# invece di girare — è la causa misurata degli scarti fra 30 e 83 minuti su un
# cron da mezz'ora.
CRON_WAKELOCK_TIMEOUT_S = 1800.0

# Marcatore, soglia e parser vivono in :mod:`jenny.cron.could_not_check`: i
# lettori sono due (il run del monitor e l'annuncio dell'aiutante a cui l'ha
# delegato) e la forma che il modello scrive deve restare una sola. Ri-esportati
# qui coi nomi con cui il monitor li conosce.
MONITOR_ESCALATE_AFTER_FAILURES = ESCALATE_AFTER_FAILURES


def has_already_warned_could_not_check(state: CronJobState) -> bool:
    """L'utente sa già che questo controllo non funziona, e nulla è cambiato.

    Serve a *chiedere di tacere*, non solo a smettere di chiedere di parlare:
    finché c'era il solo ramo di escalation, un monitor già annunciato tornava
    a ricevere il prompt di sempre con il proprio avviso di due ore prima ancora
    in coda alla sessione e il guasto ancora davanti — ed è la situazione in cui
    il modello, misurato sul device, ha richiamato ``message`` di testa sua.

    Unica lettura di ``could_not_check_escalated``, e :func:`should_escalate_could_not_check`
    la nega: i due rami finiscono nello stesso prompt e se divergessero di un
    caso quel prompt chiederebbe insieme di parlare e di tacere dello stesso
    controllo. Nel template sono comunque ``if``/``elif``, che è la seconda
    metà della stessa garanzia.
    """
    return state.could_not_check_escalated


def should_escalate_could_not_check(state: CronJobState) -> bool:
    """True quando è QUESTO run a dover avvisare, se anche lui non controlla.

    Il conteggio nello stato riguarda i run già conclusi, quindi la soglia si
    confronta con ``K - 1``: con K=3 l'istruzione entra nel prompt del terzo
    tentativo, ed è quel turno — l'unico che sappia se il controllo è riuscito
    adesso — a decidere se chiamare ``message``. Nessun turno in più, e nessuna
    consegna generata da fuori il turno: il dispatcher cron non ne ha una, per
    scelta (v. la docstring di ``jenny/runtime/cron_dispatch.py``).

    E una finestra, non una semiretta: si chiede per ``ESCALATION_ASK_LIMIT`` run
    e poi si smette. Il timbro che chiuderebbe la richiesta è una riga che il
    modello deve scrivere (``CHECK_WARNED``), e un modello che non la scrive mai
    si vedrebbe altrimenti chiedere l'avviso ogni mezz'ora per sempre. Dove
    finisce la finestra comincia ``silence_watchdog``, che non passa dal modello.
    """
    streak = state.consecutive_could_not_check
    return (
        not has_already_warned_could_not_check(state)
        and MONITOR_ESCALATE_AFTER_FAILURES - 1
        <= streak
        < MONITOR_ESCALATE_AFTER_FAILURES - 1 + ESCALATION_ASK_LIMIT
    )


class BoundCronAgent(Protocol):
    tools: Any
    sessions: Any

    async def submit_cron_turn(self, msg: InboundMessage) -> TurnOutcome:
        ...


class CronRunRecorder(Protocol):
    def write_run_record(self, run_id: str, record: dict[str, Any]) -> None:
        ...


def _cron_prompt_ref(prompt: str, *, monitor: bool = False) -> dict[str, Any]:
    return {
        "id": "cron.agent_turn.monitor" if monitor else "cron.agent_turn.reminder",
        "version": 1,
        "sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
    }


def origin_delivery_context(job: CronJob) -> tuple[str, str, dict[str, Any]]:
    """Return ``(channel, chat_id, metadata)`` for a session-bound cron job."""
    payload = job.payload
    if not payload.origin_channel or not payload.origin_chat_id:
        raise ValueError(f"cron job {job.id} is missing origin delivery context")
    if payload.origin_channel in (FLOATING_CHANNEL, WEAR_CHANNEL):
        # Chiesto alla mascotte flottante. Il suo fumetto si disegna solo nella
        # finestra aperta, e quando il job scatta è chiusa da un pezzo: la
        # consegna cadeva nel vuoto, e la copia nella chat non suonava perché
        # marcata come eco di un altro canale. Il fumetto è una vista della chat
        # personale: il promemoria arriva lì, come uno chiesto dall'app. Deciso
        # alla consegna e non alla creazione, così vale anche per i job già
        # nello store. Vale uguale per l'orologio: quando il job scatta l'app sul
        # polso è chiusa, e la risposta aspetterebbe un indirizzo che non c'è più.
        return WEBSOCKET_CHANNEL, WEBUI_DEFAULT_CHAT_ID, {}
    return payload.origin_channel, payload.origin_chat_id, dict(payload.origin_metadata or {})


def cron_proactive_delivery_metadata(
    channel: str,
    metadata: dict[str, Any] | None,
    *,
    turn_seed: str,
    source_label: str | None = None,
) -> dict[str, Any]:
    """Return channel metadata for a fresh proactive cron delivery turn."""
    out = dict(metadata or {})
    # Un id nuovo per ogni giro, su qualunque canale: è ciò che lega il registro
    # dell'annulla del turno (``agent.turn_work``). Fino al 26/11/2026 lo aveva
    # solo un promemoria consegnato alla WebUI.
    out[WEBUI_TURN_METADATA_KEY] = f"{turn_seed}:{uuid.uuid4().hex}"
    if channel == WEBSOCKET_CHANNEL:
        source: dict[str, str] = {"kind": "cron"}
        if source_label:
            source["label"] = source_label
        out[WEBUI_MESSAGE_SOURCE_METADATA_KEY] = source
    return out


def _bound_session_delivery_context(
    job: CronJob,
    *,
    turn_seed: str,
    source_label: str | None,
    monitor: bool = False,
) -> tuple[str, str, dict[str, Any]]:
    channel, chat_id, metadata = origin_delivery_context(job)
    # ``webui`` dice che l'utente ha scritto *questo* messaggio nella WebUI, e
    # la sua risposta tace con l'app davanti (``runtime.notifier.is_app_reply``).
    # Un job lo eredita dal turno che l'ha creato (``origin_metadata``), e fino
    # al 28/10/2026 lo si rimetteva anche qui, per il titolo della sessione che
    # non c'e' piu': con Jenny launcher, sempre davanti, un promemoria creato
    # dalla chat non suonava mai a schermo acceso. Tolto alla consegna, non alla
    # creazione: i job gia' nello store ce l'hanno.
    metadata.pop("webui", None)

    if monitor:
        # Un monitor è lavoro interno: dichiararlo esplicitamente qui è ciò che
        # rende muto tutto il turno (risposta finale, progress, reasoning,
        # spinner, marcatore di fine turno) — vedi
        # :mod:`jenny.session.turn_visibility`.
        mark_silent_turn(metadata)
        # ``origin_metadata`` è stato catturato quando l'utente ha creato il job,
        # quindi può contenere ``_wants_stream`` della sua sessione WebUI. Il gate
        # di ``AgentLoop._dispatch`` non streamma comunque un turno silenzioso;
        # il flag va rimosso perché portarselo dietro sarebbe uno stato ereditato
        # e falso, non perché serva come difesa.
        metadata.pop("_wants_stream", None)

    if channel == WEBSOCKET_CHANNEL:
        metadata.update(
            cron_proactive_delivery_metadata(
                WEBSOCKET_CHANNEL,
                metadata,
                turn_seed=turn_seed,
                source_label=source_label,
            )
        )

    return channel, chat_id, metadata


async def _mirror_reply(agent: BoundCronAgent, message: OutboundMessage) -> None:
    """La copia per Telegram della risposta finale di un promemoria di quaderno.

    Il loop l'ha già consegnata nella chat del quaderno, col suo ``turn_end``, e
    il turno l'ha registrata nella sessione del quaderno: qui partono solo le
    copie ``_mirror`` (``ChannelDeliverer.mirror``). Se il tool ``message`` ha
    parlato, quella consegna ha già fatto le sue e ``message`` qui è ``None``.
    ``getattr``: un agente senza gateway (i test, la fase pre-onboarding) non ha
    il gancio, e il promemoria resta nella sua chat.
    """
    mirror = getattr(agent, "mirror_delivery", None)
    if mirror is None:
        return
    try:
        await mirror(message)
    except Exception:  # noqa: BLE001 — la consegna principale è già avvenuta
        logger.exception("cron: Telegram copy of a notebook reminder failed")


def _why_page(job: CronJob) -> str:
    """La pagina del perché (``payload.why``) dalla wiki del quaderno del job, o ``""``."""
    from jenny.board.cron_link import notebook_root

    if not job.payload.why or not job.payload.board:
        return ""
    root = notebook_root(job.notebook)
    if root is None:
        return ""
    from jenny.security.workspace_policy import is_path_within

    wiki = root / "wiki"
    page = wiki / job.payload.why
    # Risolto, e un loop di symlink è un «fuori», non un'eccezione.
    if not is_path_within(page, wiki):
        return ""
    try:
        return page.read_text(encoding="utf-8")[:WHY_PAGE_CHARS]
    except (OSError, UnicodeDecodeError):
        return ""


def _prune_monitor_session(agent: BoundCronAgent, session_key: str) -> None:
    """Tiene limitata la sessione isolata di un monitor, che gira all'infinito."""
    session = agent.sessions.get_or_create(session_key)
    session.retain_recent_legal_suffix(MONITOR_KEEP_RECENT_MESSAGES)
    agent.sessions.save(session)


def _fresh_start(job: CronJob) -> bool:
    """Il promemoria di un quaderno si scrive senza la chat recente (``CRON_FRESH_START_META``).

    Uno della chat personale no: può riprendere il discorso da cui è nato. Un
    monitor ha già una sessione sua. Un job di un'app nemmeno: il suo messaggio
    lo compone l'app (``apps.hooks.before_turn``) e può contare su quel che
    l'utente ha appena detto nella chat.
    """
    board = job.payload.board
    return (job.payload.mode != "monitor" and board is not None
            and not board.get("app"))


def _timed_prompt(job: CronJob, *, message: str, monitor: bool, escalate: bool,
                  observed: Any) -> str:
    """Il prompt di un job a orario: promemoria o controllo.

    *message* è il ``payload.message`` del job, o quello composto adesso per una
    attesa di un'app (``apps.hooks.before_turn``).
    """
    return render_template(
        "agent/cron_monitor.md" if monitor else "agent/cron_reminder.md",
        strip=True,
        message=message,
        fresh_start=_fresh_start(job),
        # Assenti per un job senza filtro e senza perché: il prompt resta quello.
        condition=describe_condition(job.payload.condition) if job.payload.condition else "",
        observed=observed,
        why_page=_why_page(job),
        # Assenti dal template del reminder e falsi sul monitor normale: il
        # prompt reso resta byte-identico a prima finché non c'è un guasto.
        escalate=escalate,
        failed_runs=job.state.consecutive_could_not_check if escalate else 0,
        # Mutuamente esclusivo con ``escalate`` per costruzione, e nel template
        # è l'``elif`` dello stesso ``if``.
        already_warned=monitor and has_already_warned_could_not_check(job.state),
    )


def _zone_vars(job: CronJob) -> dict[str, Any]:
    """Cosa sa il turno di un arrivo: dove, a che distanza, con che precisione, quanto fa.

    Mai le coordinate: il modello non ne ha bisogno, e finirebbero nel messaggio.
    """
    from jenny.runtime.location import distance_m

    s, state = job.schedule, job.state
    fix = state.zone_fix or {}
    distance = "close"
    # Una via o un contorno: il centro è un punto qualunque del posto, e la distanza da
    # lì («a 2 km») direbbe al modello che l'utente non è ancora arrivato.
    on_it = bool(s.street or s.shape)
    if not on_it and s.lat is not None and s.lng is not None and "lat" in fix and "lng" in fix:
        metres = distance_m(float(fix["lat"]), float(fix["lng"]), s.lat, s.lng)
        distance = f"about {int(round(metres, -1))} m"
    accuracy = fix.get("accuracy")
    late_ms = _now_ms() - state.zone_entered_at_ms if state.zone_entered_at_ms else 0
    return {
        "place": s.zone_name or "the place",
        "distance": distance,
        "on_it": on_it,
        "accuracy": f"{int(accuracy)} m" if isinstance(accuracy, (int, float)) else "",
        # Sotto i 5 minuti è il giro normale del timer, non un ritardo da dire.
        "minutes_late": late_ms // 60_000 if late_ms >= 5 * 60_000 else 0,
        "message": job.payload.message,
    }


async def run_bound_cron_job(
    job: CronJob,
    *,
    agent: BoundCronAgent,
    cron: CronRunRecorder,
) -> str | None:
    """Execute a session-bound cron job as a normal agent session turn.

    Guscio sottile attorno a :func:`_run_bound_cron_job`: tiene la CPU sveglia
    per tutta la durata del job. Il turno che ne nasce prenderà anche il proprio
    lock ``"turn"`` — sono tag diversi e indipendenti, e il conteggio di ciascuno
    torna a zero per conto suo; qui serve comunque, perché la parte del job
    fuori dal turno (attesa della sessione libera, scrittura delle run record,
    potatura della sessione monitor) resta scoperta.
    """
    async with keep_awake("cron", timeout_s=CRON_WAKELOCK_TIMEOUT_S):
        return await _run_bound_cron_job(job, agent=agent, cron=cron)


async def _run_bound_cron_job(
    job: CronJob,
    *,
    agent: BoundCronAgent,
    cron: CronRunRecorder,
) -> str | None:
    """Corpo del job: identico a prima, senza la gestione del wakelock."""
    session_key = job.payload.session_key
    if not session_key:
        raise ValueError(f"cron job {job.id} is missing payload.session_key")

    monitor = job.payload.mode == "monitor"
    board_link = job.payload.board
    app_turn = None
    if board_link is not None and board_link.get("app"):
        # Quel che un'app del quaderno aspettava (``jenny/apps/wants.py``): gira il suo
        # codice, e il turno nasce solo se lo chiede (altrimenti il job tace qui):
        # messaggio, nome per l'utente, metadati.
        from jenny.apps.hooks import before_turn as app_before_turn

        app_turn = await app_before_turn(job)
    message = app_turn.message if app_turn is not None else job.payload.message
    # La casa di un job di un'app la controlla l'app (``before_turn`` tace se il
    # quaderno non c'è più): un quaderno appena nato non ha ancora una bacheca, e
    # ``link_alive`` lo darebbe per sparito (visto su jenny_s22 il 02/11/2026).
    if board_link is not None and app_turn is None and not link_alive(board_link):
        # Il quaderno o la sua scheda non ci sono piu': il cron non ha piu' casa.
        where = scope_of(board_link) or "whole notebook"
        raise ValueError(f"notebook gone: {board_link.get('notebook')}/{where}")
    # Un monitor gira in una sessione tutta sua: ``payload.session_key`` resta il
    # target di consegna e il valore registrato nella run record, ma non è più la
    # sessione in cui il turno viene eseguito. Quella di un cron del quaderno
    # porta il nome del quaderno, da cui il turno ricava il recinto.
    if monitor and board_link is not None:
        turn_session_key = notebook_cron_session_key(str(board_link["notebook"]), job.id)
    else:
        turn_session_key = monitor_session_key(job.id) if monitor else session_key

    # Una delega del run prima di cui non è tornato nessun verdetto: si chiude
    # adesso, PRIMA di decidere l'escalation (v. ``resolve_pending_delegation``).
    if monitor and resolve_pending_delegation(job.state):
        logger.debug("cron: job {} delegated last time and never heard back", job.id)

    # Il filtro, nel codice e prima del modello: falsa, il giro finisce qui senza
    # spendere un token (v. :mod:`jenny.cron.condition`).
    observed: Any = None
    if job.payload.condition:
        reading = await read_condition(job.payload.condition)
        if reading.error is not None:
            raise CronJobSkippedError(reading.error)
        if not reading.holds:
            job.state.condition_notified = False
            raise CronJobSilencedError(f"cron job {job.id}: condition is false")
        if job.state.condition_notified:
            raise CronJobSilencedError(f"cron job {job.id}: condition still true, already told")
        observed = reading.value

    # L'escalation si decide PRIMA del turno, perché è una riga di prompt: solo
    # il modello, dentro il turno, sa se il controllo è riuscito adesso, ed è
    # anche l'unico che possa consegnare (tool ``message``).
    escalate = monitor and should_escalate_could_not_check(job.state)
    if job.schedule.kind == "zone" and app_turn is None:
        # Non è un'ora che arriva, è un posto: il turno lo deve sapere, e deve
        # sapere se la consegna è in ritardo (rete assente all'arrivo). Una zona
        # di un'app porta il suo messaggio, che lo dice già.
        prompt = render_template(
            "agent/cron_zone.md", strip=True, why_page=_why_page(job),
            fresh_start=_fresh_start(job), **_zone_vars(job),
        )
    else:
        prompt = _timed_prompt(job, message=message, monitor=monitor, escalate=escalate,
                               observed=observed)
    prompt_ref = _cron_prompt_ref(prompt, monitor=monitor)
    run_id = f"{job.id}:{_now_ms()}:{uuid.uuid4().hex[:8]}"
    channel, chat_id, metadata = _bound_session_delivery_context(
        job,
        turn_seed=f"cron:{job.id}",
        # Il titolo della notifica: solo un nome vero, mai l'istruzione del job. Il nome
        # per l'utente di un job di un'app lo dà l'app.
        source_label=(app_turn.label if app_turn is not None and app_turn.label
                      else job_user_label(job)),
        monitor=monitor,
    )
    if app_turn is not None:
        metadata.update(app_turn.metadata)
    # Una frase di notte non suona (``apps/voice.py``): neanche su Telegram.
    quiet = app_turn is not None and bool(app_turn.metadata.get("_no_alert"))
    if monitor:
        metadata[CRON_MONITOR_META] = True
    elif board_link is not None and not quiet:
        # Il promemoria di un quaderno arriva anche su Telegram, col nome del
        # quaderno davanti: ci pensa il ``ChannelDeliverer`` (v. ``_mirror_reply``).
        # Uno personale no: suona nella chat da cui è stato chiesto, e basta.
        metadata[CRON_MIRROR_META] = True
    if _fresh_start(job):
        metadata[CRON_FRESH_START_META] = True
    metadata[CRON_TRIGGER_META] = {
        "job_id": job.id,
        "job_name": job_display_name(job),
        "run_id": run_id,
        "prompt_ref": prompt_ref,
        "persist_content": (
            f"Scheduled cron job triggered: {job_display_name(job)}\n\n{message}"
        ),
    }
    metadata[CRON_DEFER_UNTIL_IDLE_META] = True
    run_record_base: dict[str, Any] = {
        "job_id": job.id,
        "job_name": job_display_name(job),
        "session_key": session_key,
        "prompt_ref": prompt_ref,
        "prompt_vars": {"message": message},
        "rendered_prompt": prompt,
    }

    cron.write_run_record(
        run_id,
        {
            **run_record_base,
            "status": "queued",
        },
    )

    cron_tool = agent.tools.get("cron")
    cron_token = None
    if isinstance(cron_tool, CronTool):
        cron_token = cron_tool.set_cron_context(True)
    # Da qui parte un turno del modello: è un risveglio, e si conta.
    cron.note_wake(job)
    try:
        outcome = await agent.submit_cron_turn(
            InboundMessage(
                channel=channel,
                sender_id="cron",
                chat_id=chat_id,
                content=prompt,
                metadata=metadata,
                session_key_override=turn_session_key,
            )
        )
    except (Exception, asyncio.CancelledError) as exc:
        error_text = str(exc) or exc.__class__.__name__
        cron.write_run_record(
            run_id,
            {
                **run_record_base,
                "status": "error",
                "error": error_text,
            },
        )
        raise
    finally:
        if isinstance(cron_tool, CronTool) and cron_token is not None:
            cron_tool.reset_cron_context(cron_token)

    if metadata.get(CRON_MIRROR_META) and outcome.message is not None:
        await _mirror_reply(agent, outcome.message)

    if job.payload.condition:
        # Il turno è partito per questa condizione: non riparte finché non torna falsa.
        job.state.condition_notified = True
    response = outcome.text

    if board_link is not None:
        said = response or ""
        # Un promemoria che ha parlato col tool ``message`` non ha un testo finale:
        # quel che ha detto è nel tool, come per un monitor.
        if (monitor or not said) and outcome.spoke:
            try:
                said = last_message_text(agent.sessions.get_or_create(turn_session_key))
            except Exception:  # noqa: BLE001 — l'esito nel cassetto e' una cortesia
                said = ""
            said = said or outcome.final_text
        record_result(board_link, job_id=job.id,
                      status="ok" if (outcome.spoke or not monitor) else "silent",
                      text=said if (outcome.spoke or not monitor) else "",
                      job_name=job_display_name(job))
        # L'etichetta mostra l'ultimo giro: la bacheca aperta lo deve vedere subito.
        from jenny.board.notify import board_changed

        await board_changed(str(board_link.get("notebook")))

    if monitor:
        _prune_monitor_session(agent, turn_session_key)
        # Il controllo è nelle mani di un aiutante: il silenzio non prova niente,
        # il verdetto arriva col suo annuncio (:mod:`jenny.cron.monitor_followup`).
        # PRIMA di ``CHECK_FAILED``: un turno che delega e poi chiama
        # ``nothing_to_report(checked=false)`` ha delegato — leggere prima il
        # guasto chiudeva il giro come «non controllato» e il verdetto
        # dell'aiutante, quando arrivava, non trovava nessuno in attesa (è
        # l'ordine che il cappello di ``tools/nothing_to_report.py`` promette).
        if has_mark(outcome.final_text, DELEGATED_MARKER) and not outcome.spoke:
            cron.write_run_record(
                run_id,
                {**run_record_base, "status": "delegated", "delivery": "suppressed"},
            )
            raise CronMonitorDelegatedError(f"cron monitor job {job.id} delegated its check")
        # Terzo stato, e va guardato PRIMA di ``spoke``: un monitor che non ha
        # potuto controllare resta un monitor che non ha controllato anche
        # quando ha parlato per dirlo. Legarlo a ``spoke`` azzererebbe la
        # sequenza proprio sul run dell'escalation, e l'avviso ripartirebbe ogni
        # tre cicli per sempre.
        reason = could_not_check_reason(outcome.final_text)
        if reason is not None:
            cron.write_run_record(
                run_id,
                {
                    **run_record_base,
                    "status": "could_not_check",
                    "reason": reason or None,
                    "delivery": "agent_message" if outcome.spoke else "suppressed",
                },
            )
            raise CronMonitorCouldNotCheckError(
                f"cron monitor job {job.id} could not run its check",
                reason=reason or None,
                # Il timbro viene da ciò che il turno **dichiara**, non da un suo
                # effetto collaterale. Storia breve di come si è arrivati qui,
                # perché è il genere di riga che qualcuno riscriverà.
                #
                # Con ``outcome.spoke`` da solo: ``spoke`` è di turno e non ha
                # soggetto — è vero per QUALUNQUE ``message`` riuscito. Ma
                # ``cron_monitor.md:11`` autorizza esplicitamente il monitor a
                # segnalare "una soglia superata, una scadenza in arrivo", e
                # ``message.py:251`` ne lascia passare uno solo per run
                # silenzioso. Un turno che riporta un risultato legittimo e poi
                # non riesce a completare il controllo si timbrava ``escalated``
                # allo streak 1 per un messaggio che del guasto non parlava. Da
                # lì ``cron_monitor.md`` dice "non dirglielo di nuovo, qualunque
                # cosa tu trovi" — per sempre, perché il re-arm su messaggio
                # utente itera ``state.task_checks``, che per un monitor è vuoto.
                # Misurato il 2026-08-17 sul dispatcher vero: 19 run, zero
                # avvisi, controllo morto tutto il tempo.
                #
                # Con ``escalate and outcome.spoke``: un avviso spontaneo sotto
                # soglia non veniva registrato, la soglia scattava lo stesso due
                # giri dopo e l'utente sentiva la stessa cosa due volte
                # (misurato alle 10:19). Si scelse il doppione, cioè la
                # direzione d'errore giusta fra due letture entrambe sbagliate.
                #
                # ``CHECK_WARNED`` toglie la scelta: il turno dice di aver
                # avvisato, e il timbro registra quello. Nessun ``escalate and``
                # — un avviso di propria iniziativa è un avviso, e registrarlo è
                # esattamente ciò che impedisce il doppione due giri dopo. Se il
                # modello dimentica la riga il guasto si ripete: rumore, non
                # silenzio.
                escalated=has_mark(outcome.final_text, WARNED_MARKER),
            )
        # L'esito lo dice da sé: per un monitor l'outbound finale è sempre None,
        # e ``spoke`` distingue "ho parlato col tool ``message``" da "non avevo
        # nulla da riferire" — che è un successo, non un fallimento.
        if not outcome.spoke:
            cron.write_run_record(
                run_id,
                {
                    **run_record_base,
                    "status": "silenced",
                    "delivery": "suppressed",
                },
            )
            raise CronJobSilencedError(f"cron monitor job {job.id} had nothing to report")

    record: dict[str, Any] = {
        **run_record_base,
        "status": "ok",
        "response": response,
    }
    if monitor:
        # L'unica consegna possibile per un monitor è il tool ``message``.
        record["delivery"] = "agent_message"
    cron.write_run_record(run_id, record)
    return response
