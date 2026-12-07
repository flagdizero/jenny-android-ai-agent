"""Il job di un'app scatta: lo scheduler chiama il codice, non il modello.

Quel che un'app aspetta (``jenny/apps/wants.py``) è un job del quaderno col legame
``app``. Quando tocca a lui, ``cron/bound_runner`` passa di qui prima di aprire un turno:
la funzione dell'app che ascolta ``wake`` gira con ``ctx.event = {"kind": "wake", "id",
"at"}`` — o, per un posto, quella che ascolta ``arrive`` con ``{"kind": "arrive", "id",
"place", "near", "also"}`` — salva, dice cosa aspetta adesso. Poi:

- senza ``say`` il job **tace** (``CronJobSilencedError``): nessun turno, nessun token;
- con ``say`` il turno nasce con quella frase, e lo consegna il runner come ogni
  promemoria del quaderno (notifica, Telegram), di notte senza suonare.

Una chiamata fallita si riprova (``wants.mark_failed``); finiti i tentativi l'utente lo
legge in chat. Mai un silenzio: è la sveglia del giorno della partenza.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.apps.manifest import ON_ARRIVE, ON_WAKE


@dataclass
class AppTurn:
    """Il turno di un job di un'app: il messaggio, i metadati in più, il nome per l'utente."""

    message: str
    metadata: dict[str, Any] = field(default_factory=dict)
    label: str | None = None


def _silence(job: Any, why: str) -> None:
    from jenny.cron.types import CronJobSilencedError

    raise CronJobSilencedError(f"app job {job.id}: {why}")


def _workspace() -> Path:
    from jenny.config.paths import get_workspace_path

    return get_workspace_path()


async def before_turn(job: Any, *, now: datetime | None = None) -> AppTurn | None:
    """Il turno di un job di un'app, o ``None`` se il job non è di un'app.

    Solleva ``CronJobSilencedError`` quando il codice ha fatto il suo e non c'è niente
    da dire (il caso normale).
    """
    from jenny.apps import functions, voice, wants
    from jenny.apps.data_home import readings_dir
    from jenny.apps.executor import placed_in
    from jenny.apps.manifest import find_app

    board = job.payload.board or {}
    part = wants.app_link(board)
    if part is None:
        return None
    notebook, slug, want_id = str(board.get("notebook")), str(part["slug"]), str(part["id"])
    workspace = _workspace()
    keep = frozenset({job.id})
    app = find_app(workspace, slug)
    home = readings_dir(workspace, app, notebook) if app is not None else None
    if app is None or app.broken or app.manifest is None or home is None \
            or not placed_in(workspace, slug, notebook):
        if app is not None:
            await wants.reconcile(workspace, app, notebook, keep_ids=keep)
        _silence(job, "the app is gone, broken, or no longer placed here")
    assert app is not None and app.manifest is not None and home is not None
    current = now or datetime.now(wants.user_tz())
    async with functions.serial(workspace, slug, notebook):
        # Dentro il lock: un arrivo che un altro job ha già detto (due posti a cento
        # metri, :func:`_arrived_too`) qui risulta suonato, e questo job tace.
        data = wants.read(home)
        want = next((w for w in data["wants"] if w["id"] == want_id), None)
        kind = wants.listens(want) if want is not None else ON_WAKE
        fns = app.manifest.listening(kind)
        if want is None or wants.fired(data, want) or not fns:
            await wants.reconcile(workspace, app, notebook, keep_ids=keep)
            _silence(job, "the app no longer waits for this")
        assert want is not None
        fn = fns[0]
        event: dict[str, Any] = {"kind": kind, "id": want_id}
        also: list[dict[str, Any]] = []
        if kind == ON_ARRIVE:
            also = _arrived_too(job, notebook, slug, data)
            event.update(place=want["place"], near=want.get("near") or "",
                         also=[{"id": w["id"], "place": w["place"]} for w in also])
        else:
            event["at"] = want["at"]
        outcome = await functions.call(workspace, app, fn, {}, notebook=notebook,
                                       unattended=True, event=event)
        retry = False
        if outcome.status == "ok":
            try:
                for done in (want, *also):
                    wants.mark_fired(home, done["id"])
                await functions.save(workspace, app, outcome, notebook=notebook, keep_ids=keep)
            except Exception as exc:  # noqa: BLE001 — un salvataggio fallito è un giro fallito
                outcome = functions.Outcome("error", error=f"could not save: {exc}",
                                            at=outcome.at)
        if outcome.status != "ok":
            retry = wants.mark_failed(home, want_id, current)
        if outcome.status != "ok" or outcome.wants is None:
            await wants.reconcile(workspace, app, notebook, keep_ids=keep)
    functions._record(app, fn, outcome, current)
    from jenny.apps.notify import data_changed

    await data_changed(slug)
    name = str(want.get("label") or want.get("place") or want_id)
    if outcome.status != "ok":
        logger.warning("apps: {}.{} failed on {} {} in {}: {}", slug, fn.name, kind, want_id,
                       notebook, outcome.error)
        if not retry:
            await voice.tell_failure(workspace, app, notebook, name)
        _silence(job, f"the app function failed ({outcome.status}); "
                 + ("it will be tried again" if retry else "the user was told"))
    if not outcome.say:
        _silence(job, "the app function ran, nothing to say")
    assert outcome.say is not None
    took = voice.take_turn(home, current)
    if took == "over":
        _silence(job, "the app opened too many turns today")
    if took == "last":
        await voice.tell_user(workspace, notebook, "apps.too_many_wakes",
                              app=app.manifest.name, count=voice.MAX_PER_DAY)
    late = 0
    entered = getattr(job.state, "zone_entered_at_ms", None)
    if kind == ON_ARRIVE and entered:
        from jenny.utils.clock import now_ms

        # Sotto i 5 minuti è il giro normale del timer, non un ritardo da dire.
        late = max(0, now_ms() - int(entered)) // 60_000
        late = late if late >= 5 else 0
    # Chi arriva è sveglio: un arrivo suona anche di notte.
    return AppTurn(message=voice.prompt(app, outcome.say, cron=True,
                                        arrived=kind == ON_ARRIVE, minutes_late=late),
                   metadata=voice.metadata(current, ring=outcome.ring or kind == ON_ARRIVE),
                   label=str(want.get("label") or app.manifest.name))


def _arrived_too(job: Any, notebook: str, slug: str,
                 data: dict[str, Any]) -> list[dict[str, Any]]:
    """Gli altri arrivi che la stessa lettura della posizione ha visto: li dice questo giro.

    Due posti a cento metri sono uno dentro la zona dell'altro (``places.zone.fitted``
    non stringe sotto il raggio minimo): chi arriva al mercato è arrivato anche alla
    moschea di fronte, e la sentinella fa scattare i due job insieme. Un arrivo, un
    messaggio: il primo job che gira porta all'app anche gli altri (``event["also"]``),
    che risultano suonati e i cui job spariscono prima di girare.
    """
    from jenny.apps import wants
    from jenny.utils.clock import now_ms

    cron = wants._cron()
    if cron is None or getattr(job.state, "zone_entered_at_ms", None) is None:
        return []  # non è un arrivo visto dalla sentinella (un giro a mano, un ritentativo)
    by_id = {w["id"]: w for w in data["wants"] if "place" in w}
    now = now_ms()
    out = []
    for other in wants.jobs_of(cron, notebook, slug):
        part = wants.app_link(other.payload.board) or {}
        want = by_id.get(str(part.get("id")))
        due = other.state.next_run_at_ms
        if (other.id == job.id or other.schedule.kind != "zone" or not other.enabled
                or want is None or other.state.zone_entered_at_ms is None
                or not due or due > now or wants.fired(data, want)):
            continue
        out.append(want)
    return out
