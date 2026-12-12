"""Cron tool for scheduling reminders and tasks."""

from __future__ import annotations

from contextvars import ContextVar
from datetime import datetime
from typing import Any

from jenny.agent.tools.base import Tool, tool_parameters
from jenny.agent.tools.context import ContextAware, RequestContext
from jenny.agent.tools.schema import (
    BooleanSchema,
    IntegerSchema,
    NumberSchema,
    ObjectSchema,
    StringSchema,
    tool_parameters_schema,
)
from jenny.cron import zones as _zone_rules
from jenny.cron.purposes import system_job_purpose
from jenny.cron.service import CronService
from jenny.cron.types import CronJob, CronJobState, CronSchedule, job_display_name
from jenny.runtime.where import path as house_path
from jenny.security.workspace_access import (
    READONLY_TOOL_REFUSAL,
    current_turn_is_readonly,
)
from jenny.session.keys import is_project_session_key, project_name
from jenny.utils.helpers import safe_zoneinfo, validate_timezone_name

# Modi accettati da action='add'. Vive qui e non in cron/types.py perché è la
# lista che il tool valida e mostra all'LLM; il tipo canonico resta CronPayload.
_JOB_MODES = ("reminder", "monitor")
# Una zona resta armata al massimo un anno.
_MAX_ZONE_DAYS = 366
_DEFAULT_JOB_MODE = "reminder"

# Il «dove» di un job decide solo il recinto e la chat in cui consegna, non come
# funziona (decisione del 31/10/2026): un job per un quaderno si crea da
# qualunque chat, e un quaderno senza bacheca lo accetta sul quaderno intero.
_NOTEBOOK_NOTE = (
    "A job belongs to the personal chat, or to a notebook (`notebook`; in a notebook chat it "
    "is that notebook by default) and then to the card it is about (`card`), or to the whole "
    "notebook when `card` is empty; you decide, do not ask. A notebook job runs inside that "
    "notebook and delivers in its chat, wherever it was asked."
)

_CRON_PARAMETERS = tool_parameters_schema(
    notebook=StringSchema(
        "The notebook this job belongs to, by name. In a notebook chat it defaults to that "
        "notebook; leave it empty in the personal chat for a personal job."
    ),
    personal=BooleanSchema(
        description="In a notebook chat: true for a reminder that is the user's own and not "
                    "this notebook's (a dentist, a call). It rings in the main chat.",
    ),
    card=StringSchema(
        "Only for a notebook job: the card (title or id) this job is about — it hangs from "
        "that card on the board. Leave it empty when the job concerns the whole notebook, "
        "several cards, or nothing on the board. Decide; do not ask the user."
    ),
    action=StringSchema(
        "Action to perform", enum=["add", "list", "remove", "pause", "resume"],
    ),
    name=StringSchema(
        "Short human label for the job, in the user's language, as the user would name it "
        "(e.g. 'Annaffiare le piante', 'Weekly report'). It is the title of the phone "
        "notification, so never put the instruction from `message` here. Omit it and the job "
        "has no name."
    ),
    message=StringSchema(
        "REQUIRED when action='add'. Instruction for the agent to execute when the job triggers "
        "(e.g., 'Send a reminder at 9am' or 'Check system status and report'). "
        "Not used for the other actions."
    ),
    every_seconds=IntegerSchema(
        description="Interval in seconds (for recurring tasks)", minimum=1
    ),
    cron_expr=StringSchema("Cron expression like '0 9 * * *' (for scheduled tasks)"),
    tz=StringSchema(
        "Optional IANA timezone for cron expressions (e.g. 'America/Vancouver'). "
        "When omitted with cron_expr, the tool's default timezone applies."
    ),
    date=StringSchema(
        "One-time job: the day, 'YYYY-MM-DD', or just the month, 'YYYY-MM' ('around March'). "
        "Without `time` a day rings at 09:00 and a month at 09:00 on the 1st, and the user "
        "sees them as a day or a month. For 'in 20 minutes' or 'tonight at 9', compute the "
        "day from the current time and give `time` too."
    ),
    time=StringSchema(
        "Only with a `date` day, and only when the user said a time (or a delay like 'in 20 "
        "minutes'): 'HH:MM', 24-hour, in the tool's default timezone. Omit it when the user "
        "named only a day: never pick an hour for them."
    ),
    condition=ObjectSchema(
        {
            "app": StringSchema("The mini app's slug."),
            "params": ObjectSchema(description="Which series of the app (e.g. which sensor).",
                                   additional_properties=True),
            "field": StringSchema("The field of the app's data to watch."),
            "op": StringSchema("Comparison.", enum=["<", "<=", ">", ">=", "==", "!="]),
            "value": {"type": ["number", "string"], "description": "The threshold."},
        },
        description=(
            "Only with every_seconds or cron_expr: a filter on a mini app's latest value. At "
            "each run the app is read first, and the job speaks only when the condition has "
            "just become true (once, until it goes back to false). Use the cadence the user "
            "said; if they did not say one, pick the widest that does the job and tell them "
            "which in your reply."
        ),
        required=["app", "field", "op", "value"],
    ),
    zone=ObjectSchema(
        {
            "name": StringSchema("The place, as the user calls it ('Fushimi Inari', 'the gym')."),
            "latitude": NumberSchema(description="From find_place or get_location.",
                                     minimum=-90, maximum=90),
            "longitude": NumberSchema(description="From find_place or get_location.",
                                      minimum=-180, maximum=180),
            "radius_m": IntegerSchema(
                description=(
                    f"Metres around the point that count as arrived: default "
                    f"{_zone_rules.DEFAULT_RADIUS_M}; larger for a big place (a park, a "
                    f"station, a district). From {_zone_rules.MIN_RADIUS_M} to "
                    f"{_zone_rules.MAX_RADIUS_M}."
                ),
                minimum=_zone_rules.MIN_RADIUS_M, maximum=_zone_rules.MAX_RADIUS_M,
            ),
        },
        description=(
            "Instead of a time: the job fires when the phone ARRIVES at this place ('when I get "
            "to the station', 'when I'm at the supermarket'). The code watches the position; "
            "you are woken only on arrival. Take latitude and longitude from find_place, or from "
            "get_location for 'here': never guess them. Not with every_seconds, cron_expr, date, "
            "time or condition; it always speaks on arrival. If the phone is already there when you arm it, "
            "it fires on the next arrival, after leaving."
        ),
        required=["name", "latitude", "longitude"],
    ),
    every_arrival=BooleanSchema(
        description=(
            "Only with `zone`: true fires at every arrival ('every time I get to the gym'); "
            "false (default) fires once and the job goes away."
        ),
    ),
    until_date=StringSchema(
        "With `zone`, every_seconds or cron_expr: the last day the job stays on, 'YYYY-MM-DD' "
        "(the whole day counts); after it the job goes away. Give it whenever the thing has "
        "a natural end (a flight that leaves, a trip that ends). Default for a one-time zone: "
        "tonight (tomorrow night if it is already late). Without it a recurring job or an "
        "every-arrival zone never expires. Not with date."
    ),
    until_time=StringSchema(
        "Only with until_date, and only if the user said an hour: 'HH:MM', 24-hour."
    ),
    why=StringSchema(
        "Only for a notebook job: the wiki page (path under wiki/) that explains why this "
        "matters. The job reads it when it fires, to say what and why."
    ),
    job_id=StringSchema(
        "REQUIRED when action='remove', action='pause' or action='resume'. Job ID (obtain via "
        "action='list')."
    ),
    mode=StringSchema(
        "Optional for action='add'. 'reminder' (default) always messages the user when it fires; "
        "'monitor' runs silently and speaks only when the check finds something worth reporting. "
        "Use 'monitor' whenever the request is CONDITIONAL — 'only tell me if...', 'warn me when...', "
        "'let me know if it drops below...': staying silent is then the expected outcome of most runs, "
        "and a 'reminder' would post filler like 'All clear.' every single time. "
        "'monitor' requires every_seconds or cron_expr; it cannot be used with date.",
        enum=["reminder", "monitor"],
    ),
    required=["action"],
    description=(
        "Action-specific parameters: add requires a non-empty message plus one schedule "
        "(every_seconds, cron_expr, date with an optional time, or zone); remove, pause and "
        "resume "
        "require job_id; "
        "list only needs action. "
        "Per-action requirements are enforced at runtime (see field descriptions) so the "
        "top-level schema stays compatible with providers (e.g. OpenAI Codex/Responses) that "
        "reject oneOf/anyOf/allOf/enum/not at the root of function parameters."
    ),
)


def _note_in_turn(job: CronJob) -> None:
    """Il job appena creato, nella riga del turno ordinario in corso (``agent.turn_work``):
    «Ho fatto» lo elenca, e «Torna a prima» lo toglie."""
    from jenny.agent import turn_work

    turn_work.note_job(job.id, job_display_name(job))


@tool_parameters(_CRON_PARAMETERS)
class CronTool(Tool, ContextAware):
    """Tool to schedule reminders and recurring tasks."""

    _scopes = {"core", "orchestrator"}

    def __init__(self, cron_service: CronService, default_timezone: str = "UTC"):
        self._cron = cron_service
        self._fallback_timezone = default_timezone
        self._session_key: ContextVar[str] = ContextVar("cron_session_key", default="")
        self._origin_channel: ContextVar[str] = ContextVar("cron_origin_channel", default="")
        self._origin_chat_id: ContextVar[str] = ContextVar("cron_origin_chat_id", default="")
        self._origin_metadata: ContextVar[dict[str, Any] | None] = ContextVar(
            "cron_origin_metadata",
            default=None,
        )
        self._in_cron_context: ContextVar[bool] = ContextVar("cron_in_context", default=False)

    @property
    def _default_timezone(self) -> str:
        """Il fuso dell'utente adesso: quello che il servizio segue, non una copia dell'avvio.

        Il telefono cambia fuso a gateway acceso (``CronService.follow_timezone``):
        un'ora detta dopo l'atterraggio va letta nel fuso nuovo. Fuori dal gateway
        il servizio non ne ha uno, e vale quello passato alla costruzione.
        """
        live = getattr(self._cron, "timezone", None)
        return live if isinstance(live, str) and live else self._fallback_timezone

    @classmethod
    def enabled(cls, ctx: Any) -> bool:
        return ctx.cron_service is not None

    @classmethod
    def create(cls, ctx: Any) -> Tool:
        return cls(cron_service=ctx.cron_service, default_timezone=ctx.timezone)

    def set_context(self, ctx: RequestContext) -> None:
        """Set the current session context for scheduled cron job ownership.

        La chiave registrata e' **quella del turno**, senza eccezioni. Fino al
        2026-08-21 un turno sulla conversazione unica veniva registrato come
        ``f"{channel}:{chat_id}"``: il job restava "attaccato alla chat che lo
        ha creato", ma quella forma non e' una sessione — ``bound_runner`` la usa
        come chiave del turno, quindi un promemoria creato dalla WebUI girava in
        ``websocket:default``, un secondo file di sessione accanto alla
        conversazione a cui il promemoria appartiene. L'attaccamento alla chat
        vive dove e' sempre vissuto e dove serve alla consegna:
        ``origin_channel`` / ``origin_chat_id``, qui sotto.

        Una chiave di sessione esplicita del canale (thread) resta invece
        l'owner del job, come prima: quella *e'* una sessione.
        """
        self._session_key.set(ctx.session_key or "")
        self._origin_channel.set(ctx.channel or "")
        self._origin_chat_id.set(ctx.chat_id or "")
        self._origin_metadata.set(dict(ctx.metadata or {}))

    def set_cron_context(self, active: bool):
        """Mark whether the tool is executing inside a cron job callback."""
        return self._in_cron_context.set(active)

    def reset_cron_context(self, token) -> None:
        """Restore previous cron context."""
        self._in_cron_context.reset(token)

    def _in_scheduled_run(self) -> bool:
        """Se questo turno l'ha aperto un job (e non l'utente in chat).

        Lo dice il messaggio del turno, che porta ``CRON_TRIGGER_META``: il
        ContextVar di ``set_cron_context`` da solo non basta, perché il runner lo
        accende nel suo task e il turno gira in quello della coda dell'agente
        (``AgentLoop.submit_cron_turn``), dove non arriva. Visto sul telefono
        l'11/11/2026: tre job creati da un turno di cron, nessuno firmato.
        """
        from jenny.cron.session_turns import CRON_TRIGGER_META

        return self._in_cron_context.get() or CRON_TRIGGER_META in (self._origin_metadata.get() or {})

    @staticmethod
    def _validate_timezone(tz: str) -> str | None:
        # Degrada (accetta) quando il database tzdata manca del tutto.
        msg = validate_timezone_name(tz)
        return f"Error: {msg}" if msg else None

    def _display_timezone(self, schedule: CronSchedule) -> str:
        """Pick the most human-meaningful timezone for display."""
        return schedule.tz or self._default_timezone

    @staticmethod
    def _format_timestamp(ms: int, tz_name: str) -> str:
        tz = safe_zoneinfo(tz_name)
        dt = datetime.fromtimestamp(ms / 1000, tz=tz)
        return f"{dt.isoformat()} ({tz_name})"

    @property
    def name(self) -> str:
        return "cron"

    @property
    def description(self) -> str:
        return (
            "Schedule reminders and recurring tasks. Actions: add, list, remove, pause, resume. "
            "Three kinds: one-time (date, plus time only if the user said one), recurring "
            "(every_seconds or cron_expr), and on arrival at a place (zone: fires when the phone "
            "gets there, once or at every arrival, until an end date). A one-time job disappears "
            "once it has fired. "
            "mode='reminder' (default) always speaks when it fires; mode='monitor' is a recurring "
            "check that runs silently and speaks only when something changed or is worth "
            "reporting (needs every_seconds or cron_expr, never date). A recurring job can carry a "
            "`condition` on a mini app's value, checked in code at each run. "
            f"If tz is omitted, cron expressions and a date's time use {self._default_timezone}. "
            + _NOTEBOOK_NOTE
        )

    def validate_params(self, params: dict[str, Any]) -> list[str]:
        errors = super().validate_params(params)
        action = params.get("action")
        if action == "add" and not str(params.get("message") or "").strip():
            errors.append("message is required when action='add'")
        if action in ("remove", "pause", "resume") and not str(params.get("job_id") or "").strip():
            errors.append(f"job_id is required when action='{action}'")
        # Il valore ammesso lo controlla già l'enum dello schema; qui resta solo
        # la regola che lo schema non sa esprimere.
        mode = str(params.get("mode") or "").strip()
        one_time = str(params.get("date") or "").strip()
        recurring = params.get("every_seconds") or params.get("cron_expr")
        # ``at`` non c'è più: una sessione che lo usava per abitudine lo rimanda.
        # Si risponde con la forma nuova, così si corregge alla prima chiamata.
        if "at" in params:
            errors.append(
                "`at` does not exist: use date='YYYY-MM-DD', and time='HH:MM' only if the "
                "user said a time"
            )
        if str(params.get("time") or "").strip() and not one_time:
            errors.append("time needs a date (the day it belongs to)")
        if one_time and recurring:
            errors.append("date is for a one-time job: not together with every_seconds or cron_expr")
        # Un one-shot che decide di tacere non avvisa mai nessuno: la
        # combinazione non ha un comportamento sensato, quindi si rifiuta invece
        # di crearla e lasciarla scattare a vuoto.
        if mode == "monitor" and one_time:
            errors.append(
                "mode='monitor' cannot be used with date; use every_seconds or cron_expr"
            )
        if params.get("condition") and not (params.get("every_seconds") or params.get("cron_expr")):
            errors.append(
                "a condition needs every_seconds or cron_expr: the cadence it is checked at"
            )
        errors.extend(self._zone_param_errors(params, mode=mode))
        return errors

    @staticmethod
    def _zone_param_errors(params: dict[str, Any], *, mode: str) -> list[str]:
        """Le regole di una zona che lo schema non sa dire."""
        errors: list[str] = []
        zone = params.get("zone")
        until_day = str(params.get("until_date") or "").strip()
        if not zone:
            if params.get("every_arrival"):
                errors.append("every_arrival goes with a zone")
            until_time = str(params.get("until_time") or "").strip()
            recurring = params.get("every_seconds") or params.get("cron_expr")
            if (until_day or until_time) and not recurring:
                errors.append(
                    "until_date and until_time end a recurring job (every_seconds, cron_expr) "
                    "or a zone: a one-time job ends by itself"
                )
            if until_time and not until_day:
                errors.append("until_time needs until_date")
            return errors
        clash = [k for k in ("every_seconds", "cron_expr", "date", "time", "condition")
                 if params.get(k)]
        if clash:
            errors.append(
                f"a zone is its own 'when': not together with {', '.join(clash)}"
            )
        if mode == "monitor":
            errors.append("a zone always speaks on arrival: use mode='reminder' (the default)")
        if str(params.get("until_time") or "").strip() and not until_day:
            errors.append("until_time needs until_date")
        return errors

    async def execute(
        self,
        action: str,
        name: str | None = None,
        message: str = "",
        every_seconds: int | None = None,
        cron_expr: str | None = None,
        tz: str | None = None,
        date: str | None = None,
        time: str | None = None,
        job_id: str | None = None,
        mode: str | None = None,
        **kwargs: Any,
    ) -> str:
        in_notebook_chat = is_project_session_key(self._session_key.get())
        # Un job e' fra le cose piu' durature che Jenny possa creare: sopravvive
        # al turno, alla conversazione e al riavvio. In sola lettura non si tocca
        # niente. Leggere i job non scrive: l'elenco resta, in ogni chat (in una
        # pianificazione personale Jenny deve poter vedere cosa è già programmato).
        if current_turn_is_readonly() and action != "list":
            return READONLY_TOOL_REFUSAL
        personal = kwargs.get("personal") is True and action == "add"
        notebook, root, err = self._target_notebook(kwargs.get("notebook"), personal=personal)
        if err:
            return err
        if action == "list":
            return self._list_jobs(notebook if in_notebook_chat else None)
        if action in ("remove", "pause", "resume"):
            job = self._cron.get_job(str(job_id or ""))
            # Dalla chat di un quaderno si toccano solo i job di quel quaderno.
            if job is None or (in_notebook_chat and job.notebook != notebook):
                where = "in this notebook" if in_notebook_chat else ""
                return f"No job `{job_id}` {where} (action='list' shows them).".replace("  ", " ")
            if action == "remove" and (job.payload.board or {}).get("app"):
                # Quel che un'app del quaderno aspetta (``jenny/apps/wants.py``): lo
                # tiene l'app, e lo rimetterebbe alla prossima chiamata.
                return (f"Job `{job_id}` belongs to an app of this notebook: it is not "
                        "removed here, the app would create it again. Change it through "
                        "the app (`use_app`); pausing it is fine.")
            if action == "remove":
                return await self._remove_job(job_id)
            return await self._pause_job(job, paused=action == "pause")
        if action != "add":
            return f"Unknown action: {action}"
        zone = kwargs.get("zone") or None
        every_arrival = bool(kwargs.get("every_arrival"))
        if zone:
            if refusal := self._zone_refusal():
                return refusal
            try:
                schedule = self._zone_schedule(zone, kwargs.get("until_date"),
                                               kwargs.get("until_time"), every_arrival)
            except ValueError as exc:
                return f"Error: {exc}"
        else:
            try:
                schedule = self._schedule(every_seconds, cron_expr, tz, date, time, mode)
                self._end_recurring(schedule, kwargs.get("until_date"), kwargs.get("until_time"))
            except ValueError as exc:
                return f"Error: {exc}"
        condition = kwargs.get("condition") or None
        why = str(kwargs.get("why") or "").strip() or None
        once = schedule.kind == "zone" and not every_arrival
        # Svegliata da un job, Jenny si mette quel che le serve (dall'11/11/2026
        # senza limiti: prima da lì passava solo una zona «una volta»). Il job
        # nasce firmato, così l'utente vede cosa si è messa da sola.
        autonomous = self._in_scheduled_run()
        if notebook is None:
            if why:
                return "Error: `why` is a page of a notebook's wiki; it needs `notebook`."
            return self._add_personal_job(name, message, schedule, mode, condition=condition,
                                          once=once, autonomous=autonomous,
                                          to_main=in_notebook_chat)
        return await self._add_notebook_job(notebook, root, kwargs.get("card"), name, message,
                                            schedule, mode, condition=condition, why=why,
                                            once=once, autonomous=autonomous)

    def _end_recurring(self, schedule: CronSchedule, until_date: Any, until_time: Any) -> None:
        """Mette il «fino a» su un ricorrente. Solleva ``ValueError`` col testo per il modello."""
        from jenny.cron.dates import zone_until

        day = str(until_date or "").strip()
        if not day:
            return
        if schedule.kind == "at":
            raise ValueError("until_date ends a recurring job or a zone: a one-time job "
                             "ends by itself")
        schedule.until_ms = zone_until(day, self._default_timezone,
                                       str(until_time or "").strip() or None)

    # ── zone ────────────────────────────────────────────────────────────────

    @staticmethod
    def _zone_refusal() -> str | None:
        """Perché una zona non si può armare qui, o ``None``.

        Il tool resta in lista anche dove le zone non vanno (una condizione è un
        rifiuto, mai un tool nascosto: la lista dei tool non cambia fra un turno
        e l'altro).
        """
        from jenny.runtime.context import get_android_context

        if get_android_context() is None:
            return "Error: a zone needs the phone's position, and this is not running on the phone."
        try:
            from jenny.config.loader import load_config

            enabled = bool(load_config().tools.location.enable)
        except Exception:  # noqa: BLE001 — un config illeggibile non arma niente
            enabled = False
        if not enabled:
            return (f"Error: location is switched off ({house_path('location')}), and a "
                    "zone needs it. Tell the user; do not arm it another way.")
        return None

    def _zone_schedule(self, zone: Any, until_date: Any, until_time: Any,
                       every_arrival: bool) -> CronSchedule:
        """Il «quando» di una zona. Solleva ``ValueError`` col testo per il modello."""
        from jenny.cron.dates import default_zone_until, zone_until
        from jenny.utils.clock import now_ms

        if not isinstance(zone, dict):
            raise ValueError("zone must be an object with name, latitude and longitude")
        try:
            lat, lng = float(zone["latitude"]), float(zone["longitude"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("zone needs numeric latitude and longitude (from find_place)") from None
        radius = zone.get("radius_m") or _zone_rules.DEFAULT_RADIUS_M
        try:
            radius = float(radius)
        except (TypeError, ValueError):
            raise ValueError("zone.radius_m must be a number of metres") from None
        day = str(until_date or "").strip()
        now = now_ms()
        if day:
            until = zone_until(day, self._default_timezone, str(until_time or "").strip() or None)
        elif every_arrival:
            until = None
        else:
            until = default_zone_until(now, self._default_timezone)
        if until is not None and until - now > _MAX_ZONE_DAYS * 86_400_000:
            raise ValueError(f"a zone can stay armed at most {_MAX_ZONE_DAYS} days")
        return CronSchedule(kind="zone", lat=lat, lng=lng, radius_m=radius,
                            zone_name=str(zone.get("name") or "").strip(), until_ms=until)

    def _target_notebook(
        self, requested: Any, *, personal: bool = False
    ) -> tuple[str | None, Any, str | None]:
        """Il quaderno del job: ``(nome, cartella, errore)``; tutto ``None`` = personale.

        Nella chat di un quaderno il job è di quel quaderno, se non si dice
        altro; ma da lì si programma anche per un altro quaderno, per nome, e un
        promemoria dell'utente (*personal*). Fino al 26/11/2026 da un quaderno si
        poteva solo il suo: una sveglia per il dentista chiesta lì restava
        attaccata al quaderno in cui si stava parlando.
        """
        from jenny.board.cron_link import notebook_root
        from jenny.security.workspace_access import current_place

        # «Qui» dalla chiave della sessione, e non dal solo scope: una chat che
        # porta il nome di un quaderno che non c'è non deve creare niente — né
        # un job di quel quaderno, né uno personale al suo posto.
        session = self._session_key.get()
        here = project_name(session) if is_project_session_key(session) else None
        if here is not None:
            place = current_place()
            mine = (place.root if place is not None and place.is_notebook
                    and place.name == here and place.exists else notebook_root(here))
            if mine is None:
                return None, None, f"No notebook «{here}» behind this chat."
        if personal:
            return None, None, None
        name = str(requested or "").strip() or here
        if name is None:
            return None, None, None
        if here is not None and name == here:
            return name, mine, None
        root = notebook_root(name)
        if root is None:
            return None, None, f"No notebook «{name}»."
        return name, root, None

    def _schedule(self, every_seconds: int | None, cron_expr: str | None, tz: str | None,
                  date: Any, time: Any, mode: str | None) -> CronSchedule:
        """Il quando di un job nuovo. Solleva ``ValueError`` col testo per il modello."""
        from jenny.cron.dates import date_schedule

        if tz and not cron_expr:
            raise ValueError("tz can only be used with cron_expr")
        if tz and (err := self._validate_timezone(tz)):
            raise ValueError(err.removeprefix("Error: "))
        if every_seconds:
            return CronSchedule(kind="every", every_ms=every_seconds * 1000)
        if cron_expr:
            effective_tz = tz or self._default_timezone
            if err := self._validate_timezone(effective_tz):
                raise ValueError(err.removeprefix("Error: "))
            return CronSchedule(kind="cron", expr=cron_expr, tz=effective_tz)
        when = str(date or "").strip()
        if not when:
            raise ValueError("either every_seconds, cron_expr, or date is required")
        # La data e' solo una data: l'ora, se c'e', sta in ``time``. Un ISO
        # completo qui rimetterebbe l'ora inventata dove non si vede.
        if "T" in when or " " in when:
            raise ValueError("date is only the day (YYYY-MM-DD) or the month (YYYY-MM): "
                             "put the hour in time='HH:MM', and only if the user said one")
        # Un monitor tace quando non c'è niente da dire: se scatta una volta
        # sola, quel silenzio è definitivo e il job non serve a nulla.
        if (mode or "").strip() == "monitor":
            raise ValueError(
                "mode=\"monitor\" cannot be scheduled once (date), because a one-shot "
                "job that decides to stay silent never reports anything. Use every_seconds "
                "or cron_expr for a monitor, or mode=\"reminder\" for a one-time reminder."
            )
        if err := self._validate_timezone(self._default_timezone):
            raise ValueError(err.removeprefix("Error: "))
        return date_schedule(when, self._default_timezone, str(time or "").strip() or None)

    async def _add_notebook_job(self, notebook: str, root: Any, card_ref: Any, name: str | None,
                                message: str, schedule: CronSchedule, mode: str | None, *,
                                condition: Any, why: str | None, once: bool = False,
                                autonomous: bool = False) -> str:
        """Un job del quaderno: su una scheda o sul quaderno intero, da qualunque chat."""
        from jenny.board.cron_link import add_notebook_job
        from jenny.board.model import NOTEBOOK
        from jenny.board.notify import board_changed
        from jenny.board.place import find_card
        from jenny.board.store import read_board

        if not message:
            return "Error: cron action='add' requires a non-empty 'message' parameter."
        job_mode = (mode or _DEFAULT_JOB_MODE).strip() or _DEFAULT_JOB_MODE
        if job_mode not in _JOB_MODES:
            return f"Error: invalid mode '{mode}'. Use \"reminder\" or \"monitor\"."
        board = read_board(root)
        ref = str(card_ref or "").strip()
        card = find_card(board, ref) if ref and board is not None else None
        if ref and card is None:
            titles = ", ".join(f"«{c['title']}» ({c['id']})"
                               for c in (board or {}).get("cards") or [])
            return (f"No card «{ref}» on the board of «{notebook}». Cards: {titles or 'none'}. "
                    "Use one of them, or leave `card` empty if the job is for the whole notebook.")
        try:
            job = add_notebook_job(
                self._cron, notebook, card["id"] if card else NOTEBOOK,
                name=(name or "").strip(), message=message, schedule=schedule, mode=job_mode,
                why=why, condition=condition, delete_after_run=once, autonomous=autonomous,
            )
        except ValueError as exc:
            return f"Error: {exc}"
        _note_in_turn(job)
        await board_changed(notebook)
        out = self._created(job)
        where = (f"on the card «{card['title']}»" if card is not None
                 else "for the whole notebook")
        return f"{out} — in the notebook «{notebook}», {where}; it runs and delivers there."

    async def _pause_job(self, job: CronJob, *, paused: bool) -> str:
        from jenny.board.cron_link import set_job_paused

        result = await set_job_paused(self._cron, job.id, paused)
        return {
            "paused": f"Paused job {job.id}.",
            "resumed": f"Resumed job {job.id}.",
            "unchanged": f"Job {job.id} was already {'paused' if paused else 'running'}.",
            "expired": f"Job {job.id} cannot resume: its time passed while it was paused.",
            "protected": f"Job {job.id} is a protected system job.",
        }.get(result, f"Job {job.id} not found")

    def _add_personal_job(
        self,
        name: str | None,
        message: str,
        schedule: CronSchedule,
        mode: str | None = None,
        *,
        condition: Any = None,
        once: bool = False,
        autonomous: bool = False,
        to_main: bool = False,
    ) -> str:
        if not message:
            return (
                "Error: cron action='add' requires a non-empty 'message' parameter "
                "describing what to do when the job triggers "
                "(e.g. the reminder text). Retry including message=\"...\"."
            )
        session_key = self._session_key.get()
        if not session_key:
            return "Error: scheduled cron jobs must be created from a chat session"
        # Un promemoria chiesto da un'altra Jenny (``jenny.peers.acting``) suona
        # nella chat personale di questo telefono, non nella sessione interna
        # della richiesta (che è muta). I metadati d'origine portano ancora la
        # richiesta: quando scatta, vale il suo cancello, e l'annulla lo toglie.
        from jenny.peers.gate import act_of

        if act_of(self._origin_metadata.get()) is not None:
            from jenny.session.keys import UNIFIED_SESSION_KEY

            session_key = UNIFIED_SESSION_KEY
        origin_channel = self._origin_channel.get()
        origin_chat_id = self._origin_chat_id.get()
        if to_main:
            # Un promemoria dell'utente chiesto dalla chat di un quaderno: suona
            # nella chat principale, non in quella in cui è stato chiesto.
            from jenny.bus.events import WEBSOCKET_CHANNEL, WEBUI_DEFAULT_CHAT_ID
            from jenny.session.keys import UNIFIED_SESSION_KEY

            session_key = UNIFIED_SESSION_KEY
            origin_channel, origin_chat_id = WEBSOCKET_CHANNEL, WEBUI_DEFAULT_CHAT_ID
        if not origin_channel or not origin_chat_id:
            return "Error: scheduled cron jobs must be created from a chat session"
        job_mode = (mode or _DEFAULT_JOB_MODE).strip() or _DEFAULT_JOB_MODE
        if job_mode not in _JOB_MODES:
            return (
                f"Error: invalid mode '{mode}'. Use mode=\"reminder\" for a job that always "
                "messages the user, or mode=\"monitor\" for a recurring check that stays silent "
                "unless it finds something worth reporting."
            )
        # Il taint del turno lo aggiunge ``CronService.add_job``, per ogni porta.
        origin_metadata = dict(self._origin_metadata.get() or {})
        try:
            job = self._cron.add_job(
                name=(name or "").strip(),
                schedule=schedule,
                message=message,
                mode=job_mode,
                session_key=session_key,
                origin_channel=origin_channel,
                origin_chat_id=origin_chat_id,
                origin_metadata=origin_metadata,
                condition=condition,
                delete_after_run=once,
                autonomous=autonomous,
            )
        except ValueError as exc:
            # Il rifiuto del servizio (un'espressione che non si legge o non
            # scatta mai) torna al modello come le altre risposte d'errore di
            # questo tool, da correggere e riprovare.
            return f"Error: {exc}"
        _note_in_turn(job)
        return self._created(job)

    def _created(self, job: CronJob) -> str:
        """La risposta a un ``add``: il job e **quando** suona, com'è stato detto.

        Il modello riprende questa riga nella risposta all'utente: un singolo
        senza ora detto «alle 09:00» diventerebbe un appuntamento che l'utente
        non ha mai dato. Per questo un giorno dice che l'ora non c'è.
        """
        head = f"Created job '{job.name}' (id: {job.id})" if job.name else f"Created job (id: {job.id})"
        if job.schedule.kind == "zone":
            return f"{head}, {self._format_timing(job.schedule)}. {self._zone_now(job)}"
        if job.schedule.kind != "at":
            if job.schedule.until_ms is not None:
                return f"{head}, {self._format_timing(job.schedule)}"
            return head
        if job.schedule.precision in ("day", "month"):
            return f"{head}, {self._format_timing(job.schedule)} (no time: it rings at 09:00)"
        return f"{head}, {self._format_timing(job.schedule)}"

    def _format_timing(self, schedule: CronSchedule) -> str:
        """Format schedule as a human-readable timing string."""
        # Il «fino a» di un ricorrente: dopo, il job se ne va da solo.
        until = (f", until {self._format_timestamp(schedule.until_ms, self._default_timezone)}"
                 if schedule.until_ms and schedule.kind in ("cron", "every") else "")
        if schedule.kind == "cron":
            tz = f" ({schedule.tz})" if schedule.tz else ""
            return f"cron: {schedule.expr}{tz}{until}"
        if schedule.kind == "every" and schedule.every_ms:
            ms = schedule.every_ms
            if ms % 3_600_000 == 0:
                return f"every {ms // 3_600_000}h{until}"
            if ms % 60_000 == 0:
                return f"every {ms // 60_000}m{until}"
            if ms % 1000 == 0:
                return f"every {ms // 1000}s{until}"
            return f"every {ms}ms{until}"
        if schedule.kind == "zone":
            until = (f", until {self._format_timestamp(schedule.until_ms, self._default_timezone)}"
                     if schedule.until_ms else ", no end date")
            return (f"on arrival at {schedule.zone_name or 'the place'} "
                    f"(within {int(schedule.radius_m or 0)} m){until}")
        if schedule.kind == "at" and schedule.at_ms:
            if schedule.precision in ("day", "month"):
                from jenny.cron.dates import schedule_date

                return f"once, on {schedule_date(schedule, self._default_timezone)}"
            return f"at {self._format_timestamp(schedule.at_ms, self._display_timezone(schedule))}"
        return schedule.kind

    def _format_state(self, state: CronJobState, schedule: CronSchedule) -> list[str]:
        """Format job run state as display lines."""
        lines: list[str] = []
        display_tz = self._display_timezone(schedule)
        if state.last_run_at_ms:
            info = (
                f"  Last run: {self._format_timestamp(state.last_run_at_ms, display_tz)}"
                f" — {state.last_status or 'unknown'}"
            )
            if state.last_error:
                info += f" ({state.last_error})"
            lines.append(info)
        # Un monitor rotto deve saperlo dire quando gli si chiede l'elenco:
        # ``last_status`` da solo racconta l'ultimo giro, non da quanto dura.
        if state.consecutive_could_not_check:
            note = f"  Could not check: {state.consecutive_could_not_check} consecutive run(s)"
            if state.could_not_check_since_ms:
                note += f", since {self._format_timestamp(state.could_not_check_since_ms, display_tz)}"
            if state.could_not_check_escalated:
                note += "; the user has been warned"
            lines.append(note)
        if state.pending_since_ms:
            lines.append("  The last check was handed to a helper; waiting for its result")
        if schedule.kind == "zone":
            where = {True: "inside the zone now", False: "outside the zone",
                     None: "not known yet"}[state.zone_inside]
            lines.append(f"  Phone: {where}")
            if state.next_run_at_ms:
                lines.append("  An arrival is being delivered")
            return lines
        if state.next_run_at_ms:
            lines.append(f"  Next run: {self._format_timestamp(state.next_run_at_ms, display_tz)}")
        return lines

    def _zone_now(self, job: CronJob) -> str:
        """Dov'è il telefono rispetto a una zona appena armata, per la risposta all'utente."""
        from jenny.cron.zone_watch import current_state
        from jenny.runtime.location import cached_location, distance_m

        state = current_state()
        if state == "blind":
            return ("Note: right now the phone cannot read its position with the screen off; "
                    "it will once the user opens Jenny. Tell them.")
        if state == "no_permission":
            return ("Note: Jenny has no location permission, so the zone cannot fire until "
                    "the user allows it again. Tell them.")
        try:
            from jenny.config.loader import load_config

            here = cached_location(load_config().tools.location)
        except Exception:  # noqa: BLE001 — la risposta non dipende dalla posizione
            here = None
        s = job.schedule
        if here is None or s.lat is None or s.lng is None:
            return "Watching from now."
        d = distance_m(here.latitude, here.longitude, s.lat, s.lng)
        if d <= (s.radius_m or 0):
            return ("The phone looks already there: it fires on the next arrival, after "
                    "leaving. Say so.")
        km = f"{d / 1000:.1f} km" if d >= 1000 else f"{int(d)} m"
        return f"The phone is about {km} away now."

    @staticmethod
    def _system_job_purpose(job: CronJob) -> str:
        """La riga con cui un job di sistema si presenta nell'elenco.

        La tabella sta in ``jenny/cron/purposes.py`` e non qui da quando i lettori
        sono due: questo elenco, che la mostra al modello, e la WebUI, che la
        mostra all'utente. Due copie divergono, e la prima a divergere e' stata
        questa — le mancava il giardiniere.

        Per ``id`` e non per ``name``: e' l'id che il container passa a
        ``register_system_job`` ed e' per id che ``retire_system_job`` toglie. I
        due coincidono per tutti e quattro i lavoratori, ma il nome e' una
        stringa che un promemoria dell'utente puo' riusare.
        """
        return system_job_purpose(job.id)

    def _list_jobs(self, notebook: str | None = None) -> str:
        """Tutti i job, o — dalla chat di un quaderno — solo quelli di *notebook*."""
        # I job spenti restano fuori (un job senza sessione), tranne quelli **in
        # pausa**: l'utente li ha fermati e torneranno. Senza, Jenny non li
        # vedrebbe e ne creerebbe un doppione.
        jobs = [
            j for j in self._cron.list_jobs(include_disabled=True)
            if (j.enabled or j.paused_at_ms is not None)
            and (notebook is None or j.notebook == notebook)
        ]
        if not jobs:
            return "No scheduled jobs in this notebook." if notebook else "No scheduled jobs."
        lines = []
        for j in jobs:
            timing = self._format_timing(j.schedule)
            # Solo i monitor si annunciano: un reminder è il caso normale e la
            # sua riga resta identica a prima.
            mode = getattr(j.payload, "mode", _DEFAULT_JOB_MODE)
            mode_note = (
                ", monitor (silent unless it has something to report)"
                if mode == "monitor"
                else ""
            )
            # Quel che si è messa da sola, svegliata da un altro job: lo sa dire.
            own = ", set by you during a scheduled run" if j.payload.autonomous else ""
            parts = [f"- {job_display_name(j)} (id: {j.id}, {timing}{mode_note}{own})"]
            if j.payload.board:
                parts.append(
                    f"  In the notebook {j.notebook}, "
                    f"{_where(j.payload.board)}: it belongs there."
                )
                if j.payload.why:
                    parts.append(f"  Why: wiki/{j.payload.why}")
            if j.payload.condition:
                from jenny.cron.condition import describe

                parts.append(f"  Only when {describe(j.payload.condition)} "
                             f"(app {j.payload.condition.get('app')})")
            if j.payload.kind == "system_event":
                parts.append(f"  Purpose: {self._system_job_purpose(j)}")
                parts.append("  Protected: visible for inspection, but cannot be removed.")
            if j.paused_at_ms is not None:
                since = self._format_timestamp(j.paused_at_ms, self._display_timezone(j.schedule))
                parts.append(
                    f"  Paused since {since}: it does not run until it is resumed "
                    f"(action='resume', or {house_path('reminders')}). Do not recreate it; "
                    "remove it only if they ask to drop it for good."
                )
            parts.extend(self._format_state(j.state, j.schedule))
            lines.append("\n".join(parts))
        return "Scheduled jobs:\n" + "\n".join(lines)

    async def _remove_job(self, job_id: str | None) -> str:
        """Toglie un job; se era di un quaderno, anche quel che ne resta sulla bacheca."""
        from jenny.board.cron_link import detach_job

        if not job_id:
            return "Error: job_id is required for remove"
        return self._remove_message(job_id, await detach_job(self._cron, job_id))

    def _remove_message(self, job_id: str, result: str) -> str:
        if result == "removed":
            return f"Removed job {job_id}"
        if result == "protected":
            return (
                f"Cannot remove job `{job_id}`.\n"
                "This is a protected system-managed cron job."
            )
        return f"Job {job_id} not found"


def _where(link: dict[str, Any] | None) -> str:
    """Dove sta un cron del quaderno, in una frase per il modello."""
    from jenny.board.cron_link import scope_of
    from jenny.board.model import NOTEBOOK

    scope = scope_of(link or {})
    return "for the whole notebook" if scope == NOTEBOOK else f"on the card `{scope}`"


# Registrazione esplicita dei tool di questo modulo (Fase 5.3): il
# ToolLoader legge questa lista invece della reflection dir(). Un nuovo
# tool va aggiunto qui esplicitamente.
TOOLS = [CronTool]

