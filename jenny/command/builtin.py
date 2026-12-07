"""Built-in slash command handlers."""

from __future__ import annotations

from contextlib import suppress

from jenny import __version__
from jenny.bus.events import OutboundMessage
from jenny.command.router import CommandContext, CommandRouter
from jenny.runtime.user_text import say
from jenny.utils.helpers import build_status_content, clip, content_text


async def cmd_stop(ctx: CommandContext) -> OutboundMessage:
    """Ferma il turno in corso; gli aiutanti in background continuano.

    ``/stop`` ferma quel che Jenny sta facendo adesso nella chat, ma **non** i
    subagent lanciati prima: sono lavori che
    l'utente vede ciascuno nella propria bolla, e da li' li ferma uno per uno.
    Fino al 10/10/2026 li cancellava tutti, e un «basta» detto alla risposta
    corrente buttava via anche un lavoro lungo che non c'entrava. ``/stop all``
    (:func:`cmd_stop_all`) e' la forma di prima: ferma tutto.
    """
    return await _stop(ctx, spare_subagents=True)


async def cmd_stop_all(ctx: CommandContext) -> OutboundMessage:
    """Ferma tutto: il turno e ogni aiutante della sessione."""
    return await _stop(ctx, spare_subagents=False)


async def _stop(ctx: CommandContext, *, spare_subagents: bool) -> OutboundMessage:
    loop = ctx.loop
    msg = ctx.msg
    total = await loop._cancel_active_tasks(ctx.key, spare_subagents=spare_subagents)
    # Le funzioni d'app partite in background da questa chat non sono task del
    # turno: si fermano qui (quelle chiamate dentro il turno le ferma la sua
    # cancellazione, ``apps/functions.call``).
    with suppress(Exception):
        from jenny.apps.functions import stop_session

        total += stop_session(ctx.key)
    if total:
        # Il turno ripudiato salta il proprio restore/turn_end: li emette /stop,
        # in modo deterministico (la UI riceve sempre turn_end) — ma **dopo** la
        # propria risposta (v. `CommandContext.after_reply`).
        loop._restore_cancelled_turn(ctx.key)
        ctx.after_reply.append(lambda: loop._emit_stop_turn_end(msg, ctx.key))
    # Nella chat di un piano partito (un quaderno, o la personale), ``/stop``
    # e' «Ferma e tieni»: senza, il driver aprirebbe il passo dopo a turno fermato, e gli
    # aiutanti del passo continuerebbero a scrivere nel quaderno.
    driver = getattr(loop, "plan_driver", None)
    if driver is not None and driver.held_status(ctx.key) is not None:
        if await driver.stop_for_session(ctx.key):
            # Un piano personale non ha un quaderno di cui parlare.
            place = driver.place_of(ctx.key)
            in_notebook = place is None or bool(place.notebook)
            return OutboundMessage(
                channel=msg.channel, chat_id=msg.chat_id,
                content=say("plan.stopped" if in_notebook else "plan.stopped_personal"),
                metadata=dict(msg.metadata or {}),
            )
    # Un ``/stop`` mentre si prepara un piano chiude anche la pianificazione:
    # senza, il messaggio dopo sarebbe ancora in sola lettura, con Jenny che
    # riprende le domande del piano che l'utente ha appena fermato.
    from jenny.plan.driver import PlanDriver

    if isinstance(driver, PlanDriver) and driver.drafting_for(ctx.key) is not None:
        if await driver.end_drafting(ctx.key, "stop") and not total:
            return OutboundMessage(
                channel=msg.channel, chat_id=msg.chat_id,
                content=say("plan.stopped_planning"), metadata=dict(msg.metadata or {}),
            )
    parts = [say("stop.done" if total else "stop.none")]
    if spare_subagents:
        helpers = 0
        with suppress(Exception):
            counted = loop.subagents.get_running_count_by_session(ctx.key)
            helpers = counted if isinstance(counted, int) else 0
        if helpers == 1:
            parts.append(say("stop.helper_running"))
        elif helpers > 1:
            parts.append(say("stop.helpers_running", count=helpers))
    return OutboundMessage(
        channel=msg.channel, chat_id=msg.chat_id, content=" ".join(parts),
        metadata=dict(msg.metadata or {})
    )


async def cmd_status(ctx: CommandContext) -> OutboundMessage:
    """Build an outbound status message for a session."""
    loop = ctx.loop
    session = ctx.session or loop.sessions.get_or_create(ctx.key)
    # Il numero vero dell'ultima chiamata, quando c'e': la stima e' un ripiego.
    # ``_last_usage`` invece somma tutte le chiamate di un turno, e non e' la
    # grandezza della conversazione.
    from jenny.utils.token_calibration import last_real

    ctx_est = last_real(ctx.key) or 0
    if ctx_est <= 0:
        with suppress(Exception):
            ctx_est, _ = loop.consolidator.estimate_session_prompt_tokens(session)

    active_tasks = loop._active_tasks.get(ctx.key, [])
    task_count = sum(1 for t in active_tasks if not t.done())
    with suppress(Exception):
        task_count += loop.subagents.get_running_count_by_session(ctx.key)
    return OutboundMessage(
        channel=ctx.msg.channel,
        chat_id=ctx.msg.chat_id,
        content=build_status_content(
            version=__version__, model=loop.model,
            start_time=loop._start_time, last_usage=loop._last_usage,
            context_window_tokens=loop.context_window_tokens,
            session_msg_count=len(session.get_history(max_messages=0)),
            context_tokens_estimate=ctx_est,
            active_task_count=task_count,
            max_completion_tokens=getattr(
                getattr(loop.provider, "generation", None), "max_tokens", 8192
            ),
        ),
        metadata={**dict(ctx.msg.metadata or {}), "render_as": "text"},
    )


async def cmd_new(ctx: CommandContext) -> OutboundMessage:
    """Stop active task and start a fresh session."""
    # Import locale: ``jenny.agent.memory`` passa da ``jenny.agent.__init__``,
    # che importa ``AgentLoop``, che importa questo modulo. E' lo stesso motivo
    # per cui gli altri handler qui dentro importano dove servono.
    from jenny.agent.memory import HISTORY_FLOOR_METADATA_KEY

    loop = ctx.loop
    cancelled = await loop._cancel_active_tasks(ctx.key)
    # Una conversazione nuova non continua un piano in preparazione: senza, il
    # primo messaggio dopo ``/new`` sarebbe ancora in sola lettura, con Jenny
    # che riprende le domande di un piano che la conversazione non ricorda più.
    from jenny.plan.driver import PlanDriver

    driver = getattr(loop, "plan_driver", None)
    if isinstance(driver, PlanDriver) and driver.drafting_for(ctx.key) is not None:
        await driver.end_drafting(ctx.key, "new")
    if cancelled:
        # Materializza il lavoro parziale del turno fermato PRIMA dello
        # snapshot, così finisce nell'archivio invece di andare perso.
        loop._restore_cancelled_turn(ctx.key)
        ctx.after_reply.append(lambda: loop._emit_stop_turn_end(ctx.msg, ctx.key))
    session = ctx.session or loop.sessions.get_or_create(ctx.key)
    snapshot = session.messages[session.last_consolidated:]
    # ``/new`` butta la conversazione: è una chiusura, e Dream la legge prima
    # che sparisca (``agent/dream.py``). Il materiale si raccoglie qui, il
    # passaggio gira dopo, in sottofondo.
    closing = loop.dream_material(ctx.key)
    session.clear()
    # Il diario non entra piu' nel prompt di questa sessione da qui in giu'.
    # Senza questa riga `/new` azzerava i messaggi ma lasciava nel system prompt
    # il blocco `# Recent History`, cioe' i riassunti di ogni auto-compattazione
    # della conversazione appena buttata: il modello ripartiva "pulito" con
    # davanti il sommario di quel che aveva smesso di ricordare. Il cursore di
    # Dream resta dov'e' — quelle voci devono ancora finire in MEMORY.md. Vedi
    # ``memory.HISTORY_FLOOR_METADATA_KEY``.
    session.metadata[HISTORY_FLOOR_METADATA_KEY] = loop.context.memory.current_history_cursor()
    # La vista del diario si ricongela: le sue righe «nuove da allora» e «non
    # piu' in sospeso» parlavano alla conversazione appena buttata. Il diario
    # resta (e' memoria, non conversazione): cambia solo da quando si conta.
    from jenny.agent.diary import DIARY_STATE_KEY

    session.metadata.pop(DIARY_STATE_KEY, None)
    loop.sessions.save(session)
    loop.sessions.invalidate(session.key)
    # La conversazione e' vuota, quindi non contiene piu' il contenuto di nessun
    # file: il dedup delle letture va dimenticato insieme ai messaggi, o la prima
    # lettura della sessione nuova torna «invariato dall'ultima lettura» a chi non
    # ha mai letto niente.
    loop.forget_file_reads(session.key)
    if closing is not None:
        loop._schedule_background(loop.close_with(closing))
    if snapshot:
        # L'altra meta' dello stesso confine, e non e' coperta dal pavimento: il
        # riassunto di questo snapshot lo scrive l'archiviazione **dopo**, quindi
        # con un cursore piu' alto. `prompt_visible=False` lo dichiara roba di
        # Dream e non di prompt, una volta e sulla voce, cosi' non serve
        # nessuna seconda scrittura del pavimento a task finito — che arriverebbe
        # a sessione ormai ricaricata.
        loop._schedule_background(
            loop.consolidator.archive(
                snapshot, session_key=ctx.key, prompt_visible=False,
            )
        )
    return OutboundMessage(
        channel=ctx.msg.channel, chat_id=ctx.msg.chat_id,
        content=say("cmd.new.done"),
        # `_session_boundary` dice ai client di rendere questa conferma come
        # separatore invece che come bolla. Il transcript NON viene toccato da
        # /new (si azzera il contesto del modello, non il registro visibile):
        # senza un confine esplicito la conversazione prosegue a schermo come
        # se il comando fosse stato ignorato.
        metadata={**dict(ctx.msg.metadata or {}), "_session_boundary": True},
    )


def _format_preset_names(names: list[str]) -> str:
    return ", ".join(f"`{name}`" for name in names) if names else say("cmd.model.none_configured")


def _model_preset_names(loop) -> list[str]:
    return sorted(loop.model_presets)


def _active_model_preset_name(loop) -> str:
    return loop.model_preset or say("cmd.model.no_preset")


def _command_error_message(exc: Exception) -> str:
    return str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else str(exc)


def _model_command_status(loop) -> str:
    return say(
        "cmd.model.status",
        model=loop.model,
        preset=_active_model_preset_name(loop),
        presets=_format_preset_names(_model_preset_names(loop)),
    )


async def cmd_model(ctx: CommandContext) -> OutboundMessage:
    """Show or switch model presets."""
    loop = ctx.loop
    args = ctx.args.strip()
    metadata = {**dict(ctx.msg.metadata or {}), "render_as": "text"}

    if not args:
        return OutboundMessage(
            channel=ctx.msg.channel,
            chat_id=ctx.msg.chat_id,
            content=_model_command_status(loop),
            metadata=metadata,
        )

    parts = args.split()
    if len(parts) != 1:
        return OutboundMessage(
            channel=ctx.msg.channel,
            chat_id=ctx.msg.chat_id,
            content=say("cmd.model.usage"),
            metadata=metadata,
        )

    name = parts[0]
    try:
        await loop.set_model_preset(name)
    except (KeyError, ValueError) as exc:
        names = _model_preset_names(loop)
        return OutboundMessage(
            channel=ctx.msg.channel,
            chat_id=ctx.msg.chat_id,
            content=say(
                "cmd.model.switch_failed",
                error=_command_error_message(exc),
                presets=_format_preset_names(names),
            ),
            metadata=metadata,
        )

    max_tokens = getattr(getattr(loop.provider, "generation", None), "max_tokens", None)
    lines = [say(
        "cmd.model.switched",
        preset=loop.model_preset, model=loop.model, window=loop.context_window_tokens,
    )]
    if max_tokens is not None:
        lines.append(say("cmd.model.max_output", max_tokens=max_tokens))
    return OutboundMessage(
        channel=ctx.msg.channel,
        chat_id=ctx.msg.chat_id,
        content="\n".join(lines),
        metadata=metadata,
    )


async def cmd_dream(ctx: CommandContext) -> OutboundMessage:
    """Mette in ordine adesso il posto di questa conversazione (``agent/dream.py``).

    Lo stesso passaggio che parte da solo quando una conversazione tace, chiesto
    a mano: tiene quel che è stato detto e scrive nelle pagine le note in attesa.
    Risponde subito e lavora in sottofondo; l'esito arriva come messaggio, con
    il «Torna a prima» del suo turno.
    """
    from jenny.agent import dream
    from jenny.bus.events import WEBSOCKET_CHANNEL, WEBUI_TURN_METADATA_KEY
    from jenny.session.places import place_of_session

    loop = ctx.loop
    msg = ctx.msg
    place = place_of_session(
        loop.workspace, ctx.key, wikis_dir=loop.workspace_scopes.projects_subdir)
    if place is None or not place.exists:
        return _reply(msg, say("cmd.unavailable", command="/dream"))
    if place.id in dream.in_flight():
        return _reply(msg, say("cmd.dream.already_running"))

    async def _run() -> None:
        outcome = await dream.run_dream(loop, place, manual=True)
        text = dream.describe(outcome)
        if msg.channel == WEBSOCKET_CHANNEL and loop.say_in_chat is not None:
            await loop.say_in_chat(msg.chat_id, text, turn_id=outcome.turn or None)
            return
        metadata = {WEBUI_TURN_METADATA_KEY: outcome.turn} if outcome.turn else {}
        await loop.bus.publish_outbound(OutboundMessage(
            channel=msg.channel, chat_id=msg.chat_id, content=text, metadata=metadata,
        ))

    # Tracciato dal loop, non ``create_task`` nudo: lo shutdown lo aspetta o lo
    # cancella, e asyncio non ne perde il riferimento a metà passaggio.
    loop._schedule_background(_run())
    return _reply(msg, say("cmd.dream.started"))


async def cmd_gardener(ctx: CommandContext) -> OutboundMessage:
    """``/gardener`` non c'è più: lo si dice, invece di mandarlo al modello.

    Una cortesia verso la memoria delle dita: il prefisso resta registrato solo
    per arrivare qui. Da togliere due versioni dopo la 2.x che l'ha ritirato.
    """
    return _reply(ctx.msg, say("cmd.gardener.gone"))


def _reply(msg, content: str) -> OutboundMessage:
    return OutboundMessage(
        channel=msg.channel, chat_id=msg.chat_id, content=content,
        metadata={"render_as": "text"},
    )


_HISTORY_DEFAULT_COUNT = 10
_HISTORY_MAX_COUNT = 50
_HISTORY_MAX_CONTENT_CHARS = 200


def _format_history_message(msg: dict) -> str | None:
    """Format a single history message for display. Returns None to skip."""
    role = msg.get("role")
    if role not in ("user", "assistant"):
        return None
    content = content_text(msg.get("content")).strip()
    if not content:
        return None
    content = clip(content, _HISTORY_MAX_CONTENT_CHARS)
    label = say("cmd.history.you") if role == "user" else say("cmd.history.bot")
    return f"{label}: {content}"


async def cmd_history(ctx: CommandContext) -> OutboundMessage:
    """Show the last N messages of the current session (default 10, max 50).

    Usage: /history [count]
    """
    count = _HISTORY_DEFAULT_COUNT
    if ctx.args.strip():
        try:
            count = max(1, min(int(ctx.args.strip()), _HISTORY_MAX_COUNT))
        except ValueError:
            return OutboundMessage(
                channel=ctx.msg.channel, chat_id=ctx.msg.chat_id,
                content=say("cmd.history.usage"),
                metadata=dict(ctx.msg.metadata or {}),
            )

    session = ctx.session or ctx.loop.sessions.get_or_create(ctx.key)
    history = session.get_history(max_messages=0)
    visible = [_format_history_message(m) for m in history]
    visible = [m for m in visible if m is not None]
    recent = visible[-count:]

    if not recent:
        return OutboundMessage(
            channel=ctx.msg.channel, chat_id=ctx.msg.chat_id,
            content=say("cmd.history.empty"),
            metadata=dict(ctx.msg.metadata or {}),
        )

    header = say("cmd.history.header", count=len(recent)) + "\n"
    return OutboundMessage(
        channel=ctx.msg.channel, chat_id=ctx.msg.chat_id,
        content=header + "\n".join(recent),
        metadata={**dict(ctx.msg.metadata or {}), "render_as": "text"},
    )


async def cmd_skill(ctx: CommandContext) -> OutboundMessage:
    """List all enabled skills (name and description only)."""
    loop = ctx.loop
    skills = loop.context.skills.list_skills(filter_unavailable=False)
    if not skills:
        content = say("cmd.skill.none")
    else:
        lines = [say("cmd.skill.header", count=len(skills)), ""]
        for entry in skills:
            desc = loop.context.skills._get_skill_description(entry["name"])
            lines.append(f"- **{entry['name']}** — {desc}")
        content = "\n".join(lines)
    return OutboundMessage(
        channel=ctx.msg.channel,
        chat_id=ctx.msg.chat_id,
        content=content,
        metadata=dict(ctx.msg.metadata or {}),
    )


async def cmd_help(ctx: CommandContext) -> OutboundMessage:
    """Return available slash commands."""
    return OutboundMessage(
        channel=ctx.msg.channel,
        chat_id=ctx.msg.chat_id,
        content=build_help_text(ctx.key),
        metadata={**dict(ctx.msg.metadata or {}), "render_as": "text"},
    )


def build_help_text(session_key: str | None = None) -> str:
    """Build canonical help text shared across channels.

    Elenca i comandi che **in questa conversazione** hanno un soggetto: dentro un
    progetto niente ``/dream`` (la memoria personale non passa da qui) e fuori
    niente ``/tidy``. ``None`` vuol dire "scope non noto" e mostra tutto.

    Prima filtrava solo la tendina della WebUI, e le due superfici non dicevano la
    stessa cosa: su Telegram — che e' **sempre** la sessione personale
    (``session_key_for_channel``) — ``/help`` pubblicizzava ``/tidy`` e ``/init``,
    che su quel canale non possono funzionare mai.
    """
    from jenny.command.scope import visible_specs

    lines = [say("cmd.help.header")]
    for spec in visible_specs(session_key):
        command = spec.command
        if spec.arg_hint:
            command = f"{command} {spec.arg_hint}"
        lines.append(f"{command} — {say(spec.help_key)}")
    return "\n".join(lines)


def _scope_refusal(ctx: CommandContext) -> OutboundMessage | None:
    """Il cancello di scope del router: un rifiuto, o ``None`` per procedere.

    Sta qui e non in ``router.py`` perche' e' l'unico punto in cui il router deve
    comporre un messaggio, e comporre messaggi e' di questo modulo. La decisione
    invece e' tutta in :mod:`jenny.command.scope`.
    """
    from jenny.command.scope import refusal_for_line

    text = refusal_for_line(ctx.raw, ctx.key)
    return None if text is None else _reply(ctx.msg, text)


def register_builtin_commands(router: CommandRouter) -> None:
    """Register the default set of slash commands."""
    # Il cancello prima delle voci: un router costruito e non registrato non ha
    # comandi, quindi non c'e' finestra in cui accetti senza controllare.
    router.availability = _scope_refusal
    router.priority("/stop", cmd_stop)
    router.priority("/stop all", cmd_stop_all)
    router.priority("/status", cmd_status)
    router.exact("/new", cmd_new)
    router.exact("/model", cmd_model)
    router.prefix("/model ", cmd_model)
    router.exact("/history", cmd_history)
    router.prefix("/history ", cmd_history)
    router.exact("/dream", cmd_dream)
    router.prefix("/dream ", cmd_dream)
    router.exact("/gardener", cmd_gardener)
    router.prefix("/gardener ", cmd_gardener)
    router.exact("/skill", cmd_skill)
    router.exact("/help", cmd_help)
