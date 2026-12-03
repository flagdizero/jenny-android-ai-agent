"""I comandi ``turn.*``: «Ho fatto» sotto una risposta, e tornare a prima.

Il registro di ogni turno ordinario (``turn-<id>``) e la sua riga in
``undo.sqlite`` li scrive ``agent/turn_work.py``; qui li legge e li usa la
casa, con l'id del turno del verbale (lo stesso ``turn_id`` dei frame).

- ``turn.summaries {turns}`` → per ogni turno che ha toccato qualcosa, i conti
  della riga: ``{files, jobs, others, working, state}``. Un turno che non ha
  toccato niente non compare: niente riga sotto la sua risposta. Un turno che
  ha solo cercato sul web nemmeno — le ricerche si elencano dentro, quando c'e'
  dell'altro.
- ``turn.work {turn}`` → l'elenco intero, con il gettone dell'anteprima
  (``expect_end``) che ``turn.undo`` verifica. ``running`` dice che il turno
  stesso sta ancora lavorando: allora niente gettone. Un turno che non ha scritto
  file ma ha creato promemoria ha il gettone ``NO_FILES_TOKEN``.
- ``turn.undo {turn, expect_end}`` → rimette i file come prima del turno
  (anche quelli dei suoi aiutanti) e toglie i promemoria che il turno ha
  creato. Rifiuta finche' il turno e' in corso (``running``) o un suo aiutante
  lavora (``busy``), e se i file sono cambiati dall'anteprima (``conflict``).
- ``turn.keep {turn, kept}`` → «Va bene così» sulla scheda di un riordino che
  ha tolto qualcosa (``agent.dream_card``): la scheda resta chiusa riaprendo la
  chat. ``kept: false`` la riapre. Non cambia niente nei file.
- ``turn.compare {turn}`` → «Prima e dopo» di quella scheda: per ogni pagina che
  il turno ha cambiato e a cui adesso manca qualcosa, le righe di prima con
  segnate quelle che non ci sono più (``dream_card.compare``).
- ``turn.redo {turn}`` → l'«Annulla» dell'annulla: i file tornano come il turno
  li aveva lasciati, e i promemoria tornano (``CronService.restore_job``, finche'
  la sua finestra e' aperta).

Le righe del turno nella conversazione restano, segnate annullate
(``history_meta.UNDONE_META``): Dream alla chiusura e il consolidatore non ne
traggono memoria, e ``turn.redo`` toglie il segno.

Ogni annulla e ogni ripristino lasciano una nota in inglese nella sessione,
come fa il piano: senza, Jenny crederebbe che i file ci siano ancora.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.webui.commands import CommandContext, CommandError

# Quanti turni si chiedono in una volta: una pagina di storia.
MAX_TURNS = 120
# Il gettone di un turno che non ha scritto file ma ha creato promemoria: non c'è
# un registro da rivedere, ma la casa mostra «Torna a prima» solo con un gettone, e
# fino al 29/11/2026 un turno fatto solo di promemoria restava senza. ``turn.undo``
# lo accetta solo se nel frattempo non sono comparsi file.
NO_FILES_TOKEN = "no-files"

# Le note che non bastano da sole a fare una riga: cercare non cambia niente.
# Sono i ``what`` che gli strumenti dichiarano in ``Tool.outside_undo``: ``web``
# per ``web_search``, ``web_fetch`` e ``browser_open``, ``browser`` per
# ``browser_do``. Fino al 26/11/2026 qui c'erano i nomi degli strumenti
# (``web_search``, ``web_fetch``), che nessuno dichiara: ogni risposta che aveva
# guardato il web prendeva la riga.
_QUIET_NOTES = frozenset({"web", "browser"})


def _root(ctx: CommandContext) -> Path:
    return Path(ctx.get_workspace_root())


def _turn(params: Mapping[str, Any]) -> str:
    from jenny.agent.turn_work import _TURN_ID_RE

    value = params.get("turn")
    if not isinstance(value, str) or not _TURN_ID_RE.match(value):
        raise CommandError("bad_request", "turn required")
    return value


def _redo_journal_key(turn: str) -> str:
    """Il registro dell'«Annulla» di un ritorno: dove ``turn.redo`` annota i file che rimette."""
    from jenny.agent.turn_work import undo_journal_key

    return f"{undo_journal_key(turn)}-r"


def _cron(ctx: CommandContext) -> Any | None:
    getter = getattr(ctx, "get_cron_service", None)
    try:
        return getter() if getter else None
    except Exception:  # noqa: BLE001 — senza scheduler i promemoria non si toccano
        return None


class _JobsNow:
    """Quali promemoria esistono, letti sul loop: ``turn_items`` gira in un thread.

    Lo scheduler si legge sul loop, come fanno le route e il tool (in un thread
    ``list_jobs`` riassegnava lo store sotto di loro). Qui si fotografa prima, e
    il thread chiede alla foto.
    """

    def __init__(self, cron: Any | None) -> None:
        self._ids: set[str] = set()
        if cron is None:
            self._live = False
            return
        self._live = True
        try:
            self._ids = {j.id for j in cron.list_jobs(include_disabled=True)}
        except Exception:  # noqa: BLE001
            self._live = False

    def get_job(self, job_id: str) -> object | None:
        return True if self._live and job_id in self._ids else None

    @property
    def usable(self) -> "_JobsNow | None":
        return self if self._live else None


def _working(ctx: CommandContext, turn: str) -> bool:
    getter = getattr(ctx, "get_subagent_manager", None)
    try:
        manager = getter() if getter else None
        return bool(manager and manager.working_for_turn(turn))
    except Exception:  # noqa: BLE001
        return False


def _running(root: Path, turn: str) -> bool:
    """Se il turno *turn* sta ancora lavorando: non si torna a prima sotto i suoi piedi.

    In corso nel loop (``turn_work.in_flight``), oppure finito con un thread di
    ``python_exec`` che scrive ancora nel suo registro — quello che
    ``release_journal`` non lascia andare. Un registro vivo ma fermo non conta:
    lo riapre anche l'anteprima di ``turn.work``.
    """
    from jenny.agent.turn_work import in_flight, turn_journal_key
    from jenny.agent.write_journal import live_journal

    if in_flight(turn):
        return True
    try:
        journal = live_journal(root, turn_journal_key(turn))
        return journal is not None and bool(journal.busy)
    except Exception:  # noqa: BLE001 — nel dubbio decide ``in_flight``
        return False


def summarize(items: list[dict[str, Any]]) -> dict[str, int]:
    """I conti della riga chiusa: file, promemoria, il resto."""
    files = sum(1 for i in items if i.get("kind") == "file")
    jobs = sum(1 for i in items if i.get("kind") == "job")
    others = len(items) - files - jobs
    return {"files": files, "jobs": jobs, "others": others}


def worth_a_row(items: list[dict[str, Any]], working: bool) -> bool:
    """Se la risposta prende la riga «Ho fatto»: ha toccato qualcosa che resta.

    Le sole ricerche non bastano: ogni risposta che ha guardato il web
    porterebbe «Ho fatto: 1 ricerca». Un aiutante ancora al lavoro si',
    perche' i suoi file arriveranno.
    """
    if working:
        return True
    for item in items:
        if item.get("kind") in {"file", "job"}:
            return True
        if item.get("kind") != "file" and item.get("what") not in _QUIET_NOTES:
            return True
    return False


async def turn_summaries(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    from jenny.agent.turn_work import read_row, turn_items

    turns = params.get("turns")
    if not isinstance(turns, list) or len(turns) > MAX_TURNS:
        raise CommandError("bad_request", f"turns must be a list of at most {MAX_TURNS}")
    wanted = [_turn({"turn": t}) for t in turns]
    root = _root(ctx)
    cron = _JobsNow(_cron(ctx)).usable

    def read() -> dict[str, Any]:
        out: dict[str, Any] = {}
        for turn in wanted:
            items = turn_items(root, turn, cron=cron)
            working = _working(ctx, turn)
            if not worth_a_row(items, working):
                continue
            row = read_row(root, turn)
            out[turn] = {**summarize(items), "working": working,
                         "state": row["state"] if row else "open",
                         "kept": bool(row and row["kept_at"])}
        return out

    return {"ok": True, "turns": await asyncio.to_thread(read)}


async def turn_work(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    from jenny.agent.turn_work import (
        STATE_OPEN,
        journals_of,
        turn_view,
        undo_journal_key,
    )
    from jenny.agent.work_done import undo_journals

    turn = _turn(params)
    root = _root(ctx)
    cron = _JobsNow(_cron(ctx)).usable
    working = _working(ctx, turn)
    running = _running(root, turn)

    def read() -> dict[str, Any]:
        view = {**turn_view(root, turn, cron=cron, working=working), "running": running}
        token = None
        if view["state"] == STATE_OPEN and not working and not running:
            try:
                report = undo_journals(root, journals_of(root, turn), undo_journal_key(turn),
                                       dry_run=True)
                if report is not None:
                    token = report.token
                elif any(i.get("kind") == "job" and i.get("undoable") for i in view["items"]):
                    token = NO_FILES_TOKEN
            except Exception:  # noqa: BLE001 — senza anteprima si mostra l'elenco
                logger.opt(exception=True).warning("Turn {}: undo preview failed", turn)
        return {"ok": True, **view, "expect_end": token}

    return await asyncio.to_thread(read)


def _conversation_of(ctx: CommandContext, session: str) -> str:
    """La conversazione a cui dire di un annulla: quella del posto.

    Un passaggio di Dream gira in una sessione sua (``dream:<posto>:<timbro>``),
    che nessuno rilegge: la nota deve arrivare a Jenny nella chat di quel posto.
    """
    from jenny.session.keys import DREAM_SESSION_PREFIX
    from jenny.session.places import place_of_session

    if not session.startswith(DREAM_SESSION_PREFIX):
        return session
    try:
        place = place_of_session(_root(ctx), session)
    except Exception:  # noqa: BLE001
        place = None
    return place.session_key if place is not None else session


def _note(ctx: CommandContext, session: str, text: str) -> None:
    getter = getattr(ctx, "get_plan_driver", None)
    try:
        driver = getter() if getter else None
        host = getattr(driver, "host", None)
        if host is not None and session:
            host.append_note(_conversation_of(ctx, session), text)
    except Exception:  # noqa: BLE001 — la nota non deve far fallire il gesto
        logger.opt(exception=True).warning("Turn note for {} not written", session)


async def _turn_notes(ctx: CommandContext, turn: str, *, retracted: bool) -> int:
    """Ritira o rimette le righe del registro scritte da *turn*; quante erano.

    Una nota presa in un turno è un file (la pagina, ``USER.md``) **e** una riga
    del registro: i file li rimette l'annulla, la riga si ritira qui. Senza
    agente non c'è registro da toccare.
    """
    getter = getattr(ctx, "get_plan_driver", None)
    try:
        driver = getter() if getter else None
        setter = getattr(getattr(driver, "host", None), "set_turn_notes", None)
        if setter is None:
            return 0
        return int(await asyncio.to_thread(setter, turn, retracted=retracted))
    except Exception:  # noqa: BLE001 — il ritorno dei file è già fatto, e si dice
        logger.opt(exception=True).warning("Ledger rows of turn {} not updated", turn)
        return 0


def _turn_rows(ctx: CommandContext, session: str, turn: str, *, undone: bool) -> int:
    """Segna (o smarca) come annullate le righe di *turn* nella conversazione.

    Le righe restano — Jenny le vede, con la nota qui sotto — ma Dream alla
    chiusura e il consolidatore le saltano: senza, il fatto annullato tornava in
    memoria alla chiusura della conversazione. Senza agente non c'è sessione.
    """
    getter = getattr(ctx, "get_plan_driver", None)
    try:
        driver = getter() if getter else None
        setter = getattr(getattr(driver, "host", None), "set_turn_undone", None)
        if setter is None or not session:
            return 0
        return int(setter(session, turn, undone=undone))
    except Exception:  # noqa: BLE001 — il ritorno dei file è già fatto
        logger.opt(exception=True).warning("Conversation rows of turn {} not marked", turn)
        return 0


def _board_stays_as_undone(
    root: Path, turn: str, row: Mapping[str, Any] | None, counts: dict[str, Any],
) -> None:
    """Annullata una chiusura che aveva fatto crescere la bacheca di un quaderno,
    le pagine tornate senza scheda restano fuori: la chiusura dopo non le rimette.

    Prima, se il registro non ha potuto rimettere la bacheca (cambiata dopo:
    basta che la casa l'abbia aperta), quel che la chiusura ci aveva messo si
    toglie dalle sue righe (:func:`jenny.board.grow.take_back`), e la bacheca
    passa da «lasciata» a «rimessa» in *counts*.

    Le scritture entrano nel registro dell'annulla, così «rimetti» le toglie
    insieme al resto e ritrova la bacheca com'era dopo la chiusura.
    """
    from jenny.agent.turn_work import undo_journal_key
    from jenny.agent.write_journal import bind_journal, journal_for
    from jenny.board import grow
    from jenny.session.places import place_of_session

    session = str((row or {}).get("session") or "")
    lists = [counts.get(key) or [] for key in ("restored", "removed", "left")]
    if not session.startswith("dream:") or not any(
            str(p).endswith("board/board.json") for paths in lists for p in paths):
        return
    try:
        place = place_of_session(root, session)
        if place is None or not place.is_notebook:
            return
        journal = journal_for(root, undo_journal_key(turn))
        with bind_journal(journal):
            try:
                took = grow.take_back(place.root, turn)
                grow.undone(place.root)
            finally:
                journal.settle("board")
        left = counts.get("left")
        if took and isinstance(left, list):
            # Col ``.bak``: è la copia di rotazione della stessa bacheca, e segue lei.
            mine = ("board/board.json", "board/board.json.bak")
            for path in [p for p in left if str(p).endswith(mine)]:
                left.remove(path)
                counts.setdefault("restored", []).append(path)
    except Exception:  # noqa: BLE001 — l'annulla è fatto: questo è solo il seguito
        logger.opt(exception=True).warning("Turn {}: the board's growth not held back", turn)


async def turn_undo(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    from jenny.agent.turn_work import (
        STATE_OPEN,
        journals_of,
        mark_state,
        read_row,
        undo_journal_key,
    )
    from jenny.agent.work_done import undo_journals
    from jenny.agent.write_journal import UndoConflictError, drop_journals

    turn = _turn(params)
    token = params.get("expect_end")
    if token is not None and not isinstance(token, str):
        raise CommandError("bad_request", "expect_end must be a string")
    if _working(ctx, turn):
        raise CommandError("busy", "a helper of this turn is still working")
    root = _root(ctx)
    if _running(root, turn):
        raise CommandError("running", "this turn is still working")
    row = read_row(root, turn)
    if row is not None and row["state"] != STATE_OPEN:
        raise CommandError("bad_state", f"this turn is {row['state']}")
    cron = _cron(ctx)

    def undo() -> dict[str, Any]:
        # Il registro del ritorno riparte vuoto. Un ritorno di prima, già
        # rimesso con ``turn.redo``, ci ha lasciato le sue righe: con quelle di
        # questo la catena di ogni file avrebbe due «prima» uguali di fila, e il
        # redo dopo la leggerebbe come «cambiato in mezzo» e non rimetterebbe
        # niente (trovato il 26/11/2026). Il turno qui è ``open``: quelle righe
        # non servono più a nessuno.
        if token == NO_FILES_TOKEN:
            # L'anteprima non aveva file: se adesso ce ne sono, è cambiato
            # qualcosa dopo, ed è il caso del conflitto.
            if undo_journals(root, journals_of(root, turn), undo_journal_key(turn),
                             dry_run=True) is not None:
                raise UndoConflictError("files appeared after the preview")
            undo_token = None
        else:
            undo_token = token
        drop_journals(root, [undo_journal_key(turn), _redo_journal_key(turn)])
        report = undo_journals(root, journals_of(root, turn), undo_journal_key(turn),
                               token=undo_token)
        counts = report.outcomes() if report is not None else {}
        _board_stays_as_undone(root, turn, row, counts)
        mark_state(root, turn, "undone")
        return {"restored": len(counts.get("restored", ())), "removed": len(counts.get("removed", ())),
                "left": len(counts.get("left", ())), "jobs": 0}

    try:
        result = await asyncio.to_thread(undo)
    except UndoConflictError as exc:
        raise CommandError("conflict", "files changed since the preview") from exc
    # Lo scheduler sul loop, come le route e il tool ``cron``: due thread sul suo
    # store sarebbero due scrittori.
    if cron is not None and row is not None:
        for job in row["jobs"]:
            job_id = str(job.get("id") or "")
            if job_id and cron.get_job(job_id) is not None and cron.remove_job(job_id) == "removed":
                result["jobs"] += 1
    result["notes"] = await _turn_notes(ctx, turn, retracted=True)
    _turn_rows(ctx, row["session"] if row else "", turn, undone=True)
    _note(ctx, row["session"] if row else "", (
        "The user went back to before one of your earlier turns: "
        f"{result['restored']} file(s) restored, {result['removed']} removed, "
        f"{result['left']} left as they were because they changed afterwards, "
        f"{result['jobs']} reminder(s) you had created removed. "
        "What that turn wrote is no longer there."
    ))
    return {"ok": True, **result}


async def turn_redo(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    from jenny.agent.turn_work import mark_state, read_row, undo_journal_key
    from jenny.agent.work_done import undo_journals

    turn = _turn(params)
    root = _root(ctx)
    row = read_row(root, turn)
    if row is None or row["state"] != "undone":
        raise CommandError("bad_state", "this turn was not undone")
    cron = _cron(ctx)

    def redo() -> dict[str, Any]:
        report = undo_journals(root, [undo_journal_key(turn)], _redo_journal_key(turn))
        counts = report.outcomes() if report is not None else {}
        mark_state(root, turn, "open")
        return {"restored": len(counts.get("restored", ())), "removed": len(counts.get("removed", ())),
                "jobs": 0}

    result = await asyncio.to_thread(redo)
    if cron is not None:
        for job in row["jobs"]:
            job_id = str(job.get("id") or "")
            if job_id and cron.get_job(job_id) is None and cron.restore_job(job_id) == "restored":
                result["jobs"] += 1
    result["notes"] = await _turn_notes(ctx, turn, retracted=False)
    _turn_rows(ctx, row["session"], turn, undone=False)
    _note(ctx, row["session"], (
        "The user undid going back: what that earlier turn of yours wrote is there again "
        f"({result['restored']} file(s) restored, {result['jobs']} reminder(s) back)."
    ))
    return {"ok": True, **result}


async def turn_keep(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    from jenny.agent.turn_work import mark_kept

    turn = _turn(params)
    kept = params.get("kept", True)
    if not isinstance(kept, bool):
        raise CommandError("bad_request", "kept must be a boolean")
    await asyncio.to_thread(mark_kept, _root(ctx), turn, kept)
    return {"ok": True, "kept": kept}


async def turn_compare(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    from jenny.agent.dream_card import compare

    turn = _turn(params)
    root = _root(ctx)
    try:
        pages = await asyncio.to_thread(compare, root, turn)
    except Exception as exc:  # noqa: BLE001 — il registro può non esserci più
        logger.opt(exception=True).warning("Turn {}: before and after not read", turn)
        raise CommandError("unavailable", "the text from before is not there") from exc
    return {"ok": True, "pages": pages}


TURN_COMMANDS = {
    "turn.summaries": turn_summaries,
    "turn.work": turn_work,
    "turn.undo": turn_undo,
    "turn.redo": turn_redo,
    "turn.keep": turn_keep,
    "turn.compare": turn_compare,
}
