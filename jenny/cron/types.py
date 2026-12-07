"""Cron types."""

from dataclasses import dataclass, field
from typing import Any, Literal


class CronJobSilencedError(Exception):
    """Il job monitor ha deciso di non parlare: è un esito **normale**.

    Non segnala un guasto — al contrario, è il caso previsto per un job in
    ``mode="monitor"``: ha guardato, non c'era niente da riferire, e tacere è
    la risposta giusta. Viaggia come eccezione per lo stesso motivo di
    ``CronJobSkippedError`` (``cron/service.py``): la decisione nasce in fondo
    alla callback, dove l'unico modo di dire "chiudi qui senza consegnare
    niente" senza far passare un valore sentinella per tutti gli strati
    intermedi è sollevare.

    Sta in ``types.py`` e non accanto a ``CronJobSkippedError`` perché la
    sollevano i chiamanti (il runner del turno), che importano già i tipi cron
    ma non devono dipendere dal servizio.
    """


class CronMonitorCouldNotCheckError(CronJobSilencedError):
    """Il monitor ha girato ma **il controllo non è avvenuto**: terzo stato.

    Fino a qui un monitor aveva due esiti soli, e producevano lo stesso identico
    output — niente. "Ho guardato e va tutto bene" e "non sono riuscito a
    guardare" erano indistinguibili, quindi un monitor rotto sembrava un
    giardino sano. Questa eccezione è quel terzo stato, e resta **muta**: come
    ``CronJobSilencedError`` non consegna nulla all'utente, si limita a farsi
    registrare (v. ``CronJobState.consecutive_could_not_check``).

    Sottoclasse di ``CronJobSilencedError`` di proposito: chiunque oggi tratti
    il silenzio come "nessuna consegna è avvenuta" continua ad avere ragione
    anche qui. Chi vuole distinguere lo fa mettendo il proprio ``except`` per
    primo — è ciò che fa ``CronService._execute_job``.

    Attributes:
        reason: riga breve scritta dal modello su cosa lo ha bloccato.
        escalated: il turno **dichiara** di aver avvisato l'utente di questo
            guasto (riga ``CHECK_WARNED``). Il servizio lo usa per non ripetere
            l'avviso a ogni ciclo finché lo stato non cambia. Non è "è uscito un
            messaggio": quello era il difetto di prima, e un messaggio che
            parlava d'altro zittiva il guasto per sempre.
    """

    def __init__(
        self,
        message: str = "",
        *,
        reason: str | None = None,
        escalated: bool = False,
    ) -> None:
        super().__init__(message)
        self.reason = reason
        self.escalated = escalated


class CronMonitorDelegatedError(CronJobSilencedError):
    """Il monitor ha passato il controllo a un aiutante (``spawn``): l'esito arriva dopo.

    Muto come il silenzio, ma **non** è la prova che il controllo sia avvenuto:
    ``spawn`` ritorna subito, e il turno finisce prima che l'aiutante cominci.
    Leggerlo come ``silenced`` azzerava la sequenza dei controlli mancati e
    perdeva l'esito. Il verdetto lo scrive il turno d'annuncio dell'aiutante
    (:mod:`jenny.cron.monitor_followup`); se non arriva mai, lo chiude il run
    dopo (``resolve_pending_delegation``).
    """


# Vocabolario degli esiti registrati per un run. ``silenced`` è il "ho
# controllato e non c'era niente da dire" del piano (``no_finding``); il nome
# resta quello già scritto negli store esistenti e nella WebUI. ``delegated``:
# il controllo è nelle mani di un aiutante, l'esito arriva col suo annuncio.
CronRunStatus = Literal["ok", "error", "skipped", "silenced", "could_not_check", "delegated"]

# Quanto è precisa la data di un singolo: ``exact`` (giorno e ora), ``day`` (un
# giorno, suona alle 9), ``month`` («verso marzo», suona il primo alle 9). Serve
# solo a mostrarla: l'``at_ms`` è già calcolato.
CronPrecision = Literal["exact", "day", "month"]


@dataclass
class CronSchedule:
    """Schedule definition for a cron job."""
    kind: Literal["at", "every", "cron", "zone"]
    # For "at": timestamp in ms
    at_ms: int | None = None
    # For "every": interval in ms
    every_ms: int | None = None
    # For "cron": cron expression (e.g. "0 9 * * *")
    expr: str | None = None
    # Timezone for cron expressions
    tz: str | None = None
    # Solo per un ``at``: come mostrare la data (v. ``CronPrecision``). ``None``
    # vale ``exact``.
    precision: CronPrecision | None = None
    # Solo per una ``zone`` («quando arrivi lì», v. :mod:`jenny.cron.zones`): il
    # centro, il raggio in metri, il nome del posto (per dirlo all'utente e al
    # modello) e la scadenza, dopo la quale la zona sparisce da sola. ``None``
    # vale «non scade», ammesso solo per una zona «ogni arrivo».
    lat: float | None = None
    lng: float | None = None
    radius_m: float | None = None
    zone_name: str | None = None
    until_ms: int | None = None
    # Solo per una ``zone`` il cui raggio è una stima: la mappa dà un punto e non dice
    # quanto è grande il posto (un viale, un parco). Dentro ``core_m`` si è lì di sicuro;
    # fra ``core_m`` e ``radius_m`` forse. Una zona così, armata con l'utente già nella
    # parte incerta, si stringe al nucleo (``CronService.narrow_zone``): altrimenti da un
    # albergo a 600 m sarebbe «già dentro» e l'arrivo non si vedrebbe più. Lo mette solo
    # il flusso di un quaderno.
    core_m: float | None = None
    # Solo per una ``zone``, quando del posto si sa di più di un punto (v.
    # :mod:`jenny.cron.zones`). ``street``: il nome della sua via secondo la mappa del
    # telefono — «lì» è dovunque quella mappa dica lo stesso nome, e il cerchio è solo la
    # parte dove vale chiederlo; accanto al punto, entro ``core_m``, lo si è comunque.
    # ``shape``: la sua forma (``jenny.utils.geo_shape``), il
    # contorno di un'area o la linea di una via — «lì» è dentro o sopra, e il cerchio è
    # quello che la contiene. Li mette solo il flusso di un quaderno.
    street: str | None = None
    shape: dict[str, Any] | None = None
    # L'istante di questo job (``at_ms``, ``until_ms``) è l'ora di un posto, non quella
    # dell'orologio dell'utente: quando il telefono cambia fuso non si sposta
    # (``CronService.follow_timezone``). Lo mette solo il flusso di un quaderno, per un
    # campo che dice «è l'ora di quel posto»: l'arrivo di un volo è un istante solo,
    # dovunque sia il telefono.
    fixed: bool = False


@dataclass
class CronPayload:
    """What to do when the job runs."""
    kind: Literal["system_event", "agent_turn"] = "agent_turn"
    # "reminder" parla sempre; "monitor" gira in silenzio e parla solo se ha
    # qualcosa da dire. Default "reminder": gli store scritti prima di questo
    # campo si ricaricano con il comportamento che avevano.
    mode: Literal["reminder", "monitor"] = "reminder"
    message: str = ""
    session_key: str | None = None  # original session key for correct session recording
    origin_channel: str | None = None
    origin_chat_id: str | None = None
    origin_metadata: dict[str, Any] = field(default_factory=dict)
    # Un cron del quaderno: ``{notebook, card, section}``. Il job sta nel cassetto
    # di quella scheda, gira col recinto del quaderno e vi lascia il suo esito
    # (v. ``jenny/agent/tools/cron.py`` e ``bound_runner``). ``None`` per i cron
    # della chat personale.
    board: dict[str, Any] | None = None
    # La pagina della wiki del quaderno che spiega il perché del job (percorso
    # relativo a ``wiki/``). Il turno la legge e la usa per dire «cosa e perché».
    why: str | None = None
    # Il filtro di un ricorrente su un dato di un'app: ``{app, params, field, op,
    # value}``. A ogni scadenza il codice fa girare le funzioni a orario dell'app e
    # confronta; il turno parte solo quando la condizione diventa vera (v.
    # :mod:`jenny.cron.condition`). Mai su un ``at``.
    condition: dict[str, Any] | None = None
    # Il job se l'è messo Jenny da sola, svegliata da un altro job (il tool
    # ``cron`` dentro un turno di cron), e non l'utente in chat. Non cambia come
    # gira: è la firma «da Jenny» nell'elenco e nel conto dei risvegli.
    autonomous: bool = False


@dataclass
class CronRunRecord:
    """A single execution record for a cron job."""
    run_at_ms: int
    status: CronRunStatus
    duration_ms: int = 0
    error: str | None = None


@dataclass
class CronJobState:
    """Runtime state of a job."""
    next_run_at_ms: int | None = None
    last_run_at_ms: int | None = None
    last_status: CronRunStatus | None = None
    last_error: str | None = None
    run_history: list[CronRunRecord] = field(default_factory=list)

    # ── monitor: "non ho potuto controllare" ──
    # Il conteggio vive qui, nello store dei job, e non in un file a parte: è lo
    # stato per-job che la WebUI, il tool ``cron`` e il servizio leggono già
    # insieme al resto, e che eredita atomicità, backup e quarantena dello store.
    # Azzerato da un run che dimostra che il controllo è avvenuto (``ok`` o
    # ``silenced``); ``error`` e ``skipped`` lo lasciano com'è, perché non
    # dimostrano né l'una né l'altra cosa.
    consecutive_could_not_check: int = 0
    # Inizio della sequenza in corso: è la risposta a "da quando è rotto?", che
    # il conteggio da solo non dà.
    could_not_check_since_ms: int | None = None
    # L'utente è già stato avvisato di QUESTA sequenza. Ciò che rende l'avviso
    # uno solo per guasto invece di uno per ciclo.
    could_not_check_escalated: bool = False
    # *Quando* glielo si è detto. Senza, la sentinella dei controlli morti
    # (``silence_watchdog``) non sa se l'avviso è di adesso o di ieri, e
    # dalla sesta mancata riavvisava a ogni giro chi era già stato avvisato.
    could_not_check_escalated_at_ms: int | None = None

    # Il run precedente ha **delegato** il controllo a un aiutante e il verdetto
    # non è ancora tornato. Impedisce che quel silenzio azzeri la sequenza; vive
    # al massimo un ciclo (v. :mod:`jenny.cron.monitor_followup`).
    pending_since_ms: int | None = None

    # ── condizione: già avvisato ──
    # Un ricorrente con ``payload.condition`` ha parlato perché la condizione è
    # diventata vera, e non riparla finché non torna falsa. Una lettura falsa
    # lo riarma.
    condition_notified: bool = False

    # ── zona: dove si è ──
    # ``None`` = non si sa ancora (appena armata o ripresa: un fix che la trova
    # già dentro non la fa scattare). Lo scrive solo la sentinella, via
    # ``CronService.set_zone_inside`` / ``fire_zone``.
    zone_inside: bool | None = None
    # L'ultimo arrivo: quando, e il fix che l'ha visto (``zones.fix_record``).
    # Il turno li racconta; la finestra dei tentativi si conta dal primo.
    zone_entered_at_ms: int | None = None
    zone_fix: dict[str, Any] | None = None


@dataclass
class CronJob:
    """A scheduled job."""
    id: str
    name: str
    enabled: bool = True
    schedule: CronSchedule = field(default_factory=lambda: CronSchedule(kind="every"))
    payload: CronPayload = field(default_factory=CronPayload)
    state: CronJobState = field(default_factory=CronJobState)
    created_at_ms: int = 0
    updated_at_ms: int = 0
    delete_after_run: bool = False
    # Quando l'utente l'ha messo in pausa a mano; ``None`` se non lo e'.
    # **E' la sola cosa che distingue la pausa** dagli altri due modi in cui un
    # job e' ``enabled = False``: un ``at`` gia' eseguito e un job senza sessione
    # a cui consegnare. Senza, «Riprendi» su un promemoria concluso lo rifarebbe
    # partire. Assente negli store scritti prima del 26/09/2026: vale «non in
    # pausa», e una versione vecchia che non lo conosce lascia il job spento.
    paused_at_ms: int | None = None
    # I campi della riga che questa versione non conosce, per livello
    # (``""`` la riga, poi ``schedule``, ``payload``, ``state``, ``board``): li
    # ha scritti una versione più nuova, o un ramo con una funzione in più, e
    # tornano nella riga com'erano a ogni salvataggio
    # (``CronService._job_to_dict``). Senza, il primo salvataggio di una build
    # che non li conosce li cancellava.
    unknown: dict[str, dict[str, Any]] = field(default_factory=dict, compare=False, repr=False)

    @property
    def notebook(self) -> str | None:
        """Il quaderno a cui il job è legato (``payload.board.notebook``), o ``None``.

        L'unico posto che legge il legame: prima ogni filtro «i job di questo
        quaderno» se lo scriveva a mano.
        """
        link = self.payload.board
        name = link.get("notebook") if isinstance(link, dict) else None
        return name if isinstance(name, str) else None

    @classmethod
    def from_dict(cls, kwargs: dict):
        state_kwargs = dict(kwargs.get("state", {}))
        state_kwargs["run_history"] = [
            record if isinstance(record, CronRunRecord) else CronRunRecord(**record)
            for record in state_kwargs.get("run_history", [])
        ]
        state_kwargs.pop("task_checks", None)
        kwargs["schedule"] = CronSchedule(**kwargs.get("schedule", {"kind": "every"}))
        kwargs["payload"] = CronPayload(**kwargs.get("payload", {}))
        kwargs["state"] = CronJobState(**state_kwargs)
        return cls(**kwargs)


@dataclass
class CronStore:
    """Persistent store for cron jobs."""
    version: int = 1
    jobs: list[CronJob] = field(default_factory=list)


# Fino al 10/10/2026 un job senza nome prendeva come nome i primi 30 caratteri
# del suo ``message``, cioe' l'istruzione inglese per l'agente: e quel nome
# finiva nel titolo della notifica («Remind the user to water the p»). Ora un
# job senza nome resta senza; per quelli gia' nello store si riconosce il
# ripiego vecchio confrontandolo col messaggio.
_LEGACY_NAME_CHARS = 30


def job_user_label(job: CronJob) -> str | None:
    """Il nome del job da mostrare all'utente, o ``None`` se non ne ha uno vero.

    ``None`` per un nome vuoto e per il ripiego di una volta (``message[:30]``):
    e' quel che va nel titolo di una notifica, dove un'istruzione per l'agente
    non deve mai arrivare.
    """
    name = (job.name or "").strip()
    if not name:
        return None
    message = job.payload.message or ""
    if message and name == message[:_LEGACY_NAME_CHARS].strip():
        return None
    return name


def job_display_name(job: CronJob) -> str:
    """Un nome sempre non vuoto per elenchi e log: il nome, o l'inizio del messaggio.

    Per le superfici che hanno bisogno di *qualcosa* da scrivere (l'elenco del
    tool ``cron``, il pannello dei job) — mai per il titolo di una notifica, che
    usa :func:`job_user_label`.
    """
    name = (job.name or "").strip()
    if name:
        return name
    return (job.payload.message or "")[:_LEGACY_NAME_CHARS].strip() or job.id


def schedule_payload(schedule: CronSchedule) -> dict[str, Any]:
    """La schedulazione **strutturata** di un job, come esce sul filo.

    Una sola forma per la stanza dei promemoria (``webui/cron_api.py``) e per il cassetto della
    bacheca (``board/cron_link.job_snapshot``): il client la racconta con lo stesso
    ``describeSchedule`` (``assets/shared/cron-view.js``), nella sua lingua. Il
    tool ``cron`` invece la dice in inglese («every 30m»), perche' il suo lettore
    e' il modello.
    """
    from jenny.cron.cronexpr import shape

    return {
        "kind": schedule.kind,
        "every_ms": schedule.every_ms,
        "expr": schedule.expr,
        "at_ms": schedule.at_ms,
        "tz": schedule.tz,
        # La forma di un'espressione comune, per dirla a parole («ogni domenica
        # alle 18:30»); ``None`` quando non ce l'ha, e il client mostra l'espressione.
        "shape": shape(schedule.expr) if schedule.kind == "cron" and schedule.expr else None,
        # Solo su un ``at``: ``day`` (un giorno, senza ora) o ``month`` («marzo
        # 2027»); ``None`` vale l'ora esatta. Il client la dice nella sua lingua.
        "precision": schedule.precision if schedule.kind == "at" else None,
        # Solo su una zona: il posto e la scadenza. Le altre forme restano
        # identiche a prima, chiave per chiave.
        **({
            "zone": {
                "name": schedule.zone_name,
                "lat": schedule.lat,
                "lng": schedule.lng,
                "radiusM": schedule.radius_m,
            },
        } if schedule.kind == "zone" else {}),
        # La scadenza: di una zona, o di un ricorrente con un «fino a». Assente
        # dove non c'è, così le altre forme restano identiche a prima.
        **({"until_ms": schedule.until_ms}
           if schedule.kind == "zone" or schedule.until_ms is not None else {}),
    }
