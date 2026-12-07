"""Un'app che aspetta l'utente in un posto: la zona, l'arrivo, «sono qui».

Il caso è inventato: un giro a piedi. L'app «giro» vive nel quaderno «sofia» e dice dove
aspetta l'utente, per nome (``wants``: ``place``, ``near``). Il nocciolo cerca il punto
sulla mappa, tiene la zona, e quando l'utente ci entra chiama la funzione dell'app che
ascolta ``arrive``, senza modello. Di posti e di mappe l'app non sa niente: sa i nomi.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from support.cron import running_cron

from jenny.apps import hooks, tell, voice, wants
from jenny.apps.executor import BY_JENNY, AppFunctionError, call_function
from jenny.apps.manifest import HERE_FN, KIND_HERE, _parse_manifest, find_app
from jenny.board.place import place_app
from jenny.cron.types import CronJobSilencedError
from jenny.cron.zones import MIN_RADIUS_M
from jenny.places import book as places_book
from jenny.places import zone
from jenny.utils.clock import now_ms

NB = "sofia"
APP = "giro"
TZ = "Europe/Rome"
NOW = datetime(2027, 2, 20, 10, 0, tzinfo=ZoneInfo(TZ))

MANIFEST = {
    "format": 3, "name": "Giro", "description": "A walk, place by place.",
    "lives": "notebook", "conducts": True,
    "says": {"go": "Tell the user where to go next.",
             "here": "The user is at {place}: tell them what to look at."},
    "functions": {
        "parti": {"description": "Starts the walk through these places.",
                  "params": {"posti": {"type": "array", "items": {"type": "string"}}}},
        "arrivo": {"description": "The user is at a place.", "on": ["arrive"]},
        "go_to": {"description": "The user picks a stage from the notebook.", "params": {"phase": {"type": "string"}, "copy": {"type": "string"}}, "required": ["phase"]},
        "dove": {"description": "What the map knows of these places.",
                 "params": {"posti": {"type": "array", "items": {"type": "string"}}}},
    },
    "state": {"fields": {"visti": {"label": "Seen", "type": "text"},
                         "come": {"label": "How", "type": "text"}}},
    "components": [{"id": "main", "name": "Main", "primary": "visti"}],
}
RUN = '''
EXTRA = {"Domani": {"armed": False},
         "Museo": {"until": "2099-01-01T12:00"},
         "Chiuso": {"until": "2020-01-01T12:00"}}


def parti(ctx, posti=()):
    wants = [{"id": "p%d" % n, "place": name, "near": "Sofia", **EXTRA.get(name, {})}
             for n, name in enumerate(posti)]
    return {"state": {"visti": "", "come": ""}, "wants": wants, "guide": ["go"]}


def dove(ctx, posti=()):
    return {"near": {name: ctx.place(name, near="Sofia") for name in posti},
            "bare": ctx.place("Mercato"), "blank": ctx.place("  ")}


def arrivo(ctx):
    event = ctx.event
    seen = [event["place"]] + [other["place"] for other in event["also"]]
    out = {"state": {"visti": ", ".join(seen),
                     "come": "said by %s" % event["by"] if event.get("said") else "seen"}}
    if event["place"] != "Muto":
        out["say"] = {"id": "here", "with": {"place": event["place"]}}
    return out

def go_to(ctx, phase, copy=None):
    raise ctx.Refuse('not here')
'''

# La mappa finta: Sofia, con due posti a cinquanta metri e un lago a un chilometro.
MAP = {
    "Mercato": {"lat": 42.7000, "lng": 23.3200, "kind": "place"},
    "Moschea": {"lat": 42.7005, "lng": 23.3200, "kind": "place"},
    "Lago": {"lat": 42.7090, "lng": 23.3200, "kind": "area"},
    "Muto": {"lat": 42.6500, "lng": 23.3500, "kind": "address"},
    "Domani": {"lat": 42.6000, "lng": 23.3000, "kind": "place"},
    "Museo": {"lat": 42.5500, "lng": 23.3000, "kind": "place"},
    "Chiuso": {"lat": 42.5000, "lng": 23.3000, "kind": "place"},
    "Chiesa di Santa Sofia": {"lat": 42.6966, "lng": 23.3312, "kind": "place"},
    "Sofia Tech Park": {"lat": 42.6680, "lng": 23.3740, "kind": "place"},
}


class _Bus:
    def __init__(self) -> None:
        self.sent: list = []

    async def publish_inbound(self, msg) -> None:
        self.sent.append(msg)


class _Map:
    def __init__(self) -> None:
        self.asked: list[tuple[str, str | None]] = []

    async def locate(self, name: str, near: str | None) -> dict | None:
        self.asked.append((name, near))
        hit = MAP.get(name)
        return {**hit, "name": name, "address": f"{name}, Sofia", "country": "BG",
                "tz": "Europe/Sofia"} if hit else None


@pytest.fixture
async def setup(tmp_path: Path, monkeypatch):
    from jenny.config.paths import get_workspace_path, set_workspace_dir
    from jenny.utils.helpers import sync_workspace_templates

    before = get_workspace_path()
    ws = tmp_path / "workspace"
    root = ws / "wikis" / NB
    (root / "wiki").mkdir(parents=True)
    (root / "raw" / "journal").mkdir(parents=True)
    app = ws / "apps" / APP
    app.mkdir(parents=True)
    (app / "app.json").write_text(json.dumps(MANIFEST), encoding="utf-8")
    (app / "run.py").write_text(RUN, encoding="utf-8")
    sync_workspace_templates(ws, silent=True)
    set_workspace_dir(str(ws))
    monkeypatch.setattr("jenny.board.cron_link.notebook_root",
                        lambda name: root if name == NB else None)
    monkeypatch.setattr("jenny.board.cron_link.user_timezone", lambda: TZ)
    place_app(root, APP, workspace=ws)
    bus, world = _Bus(), _Map()

    async def say_in_chat(chat_id: str, content: str, **_kw) -> None:
        raise AssertionError(f"nothing should be said in chat here: {content}")

    async with running_cron(ws) as cron:
        wants.bind(lambda: cron)
        voice.bind(bus=bus, say_in_chat=say_in_chat)
        places_book.bind(locate=world.locate)
        try:
            yield ws, cron, bus, world
        finally:
            await wants.settled()
            wants.bind(None)
            voice.bind()
            places_book.bind()
            set_workspace_dir(str(before))


def _jobs(cron) -> dict[str, object]:
    return {wants.app_link(j.payload.board)["id"]: j for j in wants.jobs_of(cron, NB, APP)}


def _home(ws: Path) -> Path:
    return ws / "wikis" / NB / "apps" / APP


def _book(ws: Path) -> dict:
    return places_book.read(wants.places_home(_home(ws)))


def _state(ws: Path) -> dict:
    rows = _home(ws) / "data" / "readings.jsonl"
    return json.loads(rows.read_text(encoding="utf-8").splitlines()[-1])


async def _parti(ws: Path, *posti: str) -> dict:
    out = await call_function(ws, APP, "parti", {"posti": list(posti)}, notebook=NB,
                              by=BY_JENNY)
    await wants.settled()
    return out


def _enter(cron, *jobs) -> None:
    """La sentinella ha visto l'utente entrare in queste zone, con la stessa lettura."""
    for job in jobs:
        job.state.zone_inside = True
        job.state.zone_entered_at_ms = now_ms() - 5
        job.state.next_run_at_ms = now_ms() - 5
    cron._save_store()


# ── il manifest ──────────────────────────────────────────────────────────────


def test_an_app_that_hears_arrivals_gets_the_i_am_here_door() -> None:
    m = _parse_manifest(MANIFEST, strict=True)
    door = m.function(HERE_FN)
    assert door is not None and door.kind == KIND_HERE and door.required == ["place"]
    assert door.changes_data, "un posto risulta visto: un lavoro che non può scrivere non la usa"
    deaf = json.loads(json.dumps(MANIFEST))
    del deaf["functions"]["arrivo"]
    assert _parse_manifest(deaf, strict=True).function(HERE_FN) is None


@pytest.mark.parametrize(("raw", "message"), [
    ({"id": "a", "place": "X", "at": "2027-01-01T10:00"}, "either `at`"),
    ({"id": "a", "place": "  "}, "name of a place"),
    ({"id": "a", "place": "x" * 121}, "at most 120"),
    ({"id": "a", "place": "X", "near": 3}, "town to look it up in"),
    ({"id": "a", "place": "X", "until": "tomorrow"}, "until"),
])
def test_a_place_that_is_refused(raw: dict, message: str) -> None:
    with pytest.raises(wants.WantError, match=message):
        wants.validate([raw])


# ── dal nome alla zona ───────────────────────────────────────────────────────


async def test_a_place_becomes_a_zone_once_the_map_finds_it(setup) -> None:
    ws, cron, _bus, world = setup
    await call_function(ws, APP, "parti", {"posti": ["Mercato"]}, notebook=NB, by=BY_JENNY)
    assert _jobs(cron) == {}, "chi ha chiamato l'app non ha aspettato la mappa"
    await wants.settled()
    assert world.asked == [("Mercato", "Sofia")]
    job = _jobs(cron)["p0"]
    assert job.schedule.kind == "zone" and job.schedule.zone_name == "Mercato"
    assert (job.schedule.lat, job.schedule.lng) == (42.7, 23.32)
    assert job.schedule.radius_m == zone.ZONE_RADIUS_M["place"]
    assert job.name == "Mercato"
    assert _book(ws)["mercato @ sofia"]["tz"] == "Europe/Sofia"
    # Un altro giro non richiede niente alla mappa, e la zona resta quella.
    await wants.reconcile(ws, find_app(ws, APP), NB)
    await wants.settled()
    assert world.asked == [("Mercato", "Sofia")] and _jobs(cron)["p0"].id == job.id


async def test_a_place_the_map_does_not_know_waits_and_is_asked_again_later(setup) -> None:
    ws, cron, _bus, world = setup
    await _parti(ws, "Nowhere")
    assert _jobs(cron) == {}
    assert _book(ws)["nowhere @ sofia"]["missing"] is True
    await wants.reconcile(ws, find_app(ws, APP), NB)
    await wants.settled()
    assert len(world.asked) == 1, "non si richiede a ogni giro"
    MAP["Nowhere"] = {"lat": 42.1, "lng": 23.1, "kind": "address"}
    try:
        later = datetime.now(ZoneInfo(TZ)) + places_book.RETRY + timedelta(minutes=1)
        await wants.reconcile(ws, find_app(ws, APP), NB, now=later)
        await wants.settled()
    finally:
        del MAP["Nowhere"]
    assert len(world.asked) == 2
    assert _jobs(cron)["p0"].schedule.radius_m == zone.ZONE_RADIUS_M["address"]


async def test_a_place_for_later_is_looked_up_but_has_no_zone_yet(setup) -> None:
    ws, cron, *_ = setup
    await _parti(ws, "Domani", "Museo", "Chiuso")
    assert set(_book(ws)) == {"domani @ sofia", "museo @ sofia", "chiuso @ sofia"}
    jobs = _jobs(cron)
    assert set(jobs) == {"p1"}, "non armato, e scaduto, non hanno zona"
    until = datetime.fromtimestamp(jobs["p1"].schedule.until_ms / 1000, ZoneInfo(TZ))
    assert until == datetime(2099, 1, 1, 12, 0, tzinfo=ZoneInfo(TZ))


async def test_a_zone_stops_halfway_to_its_neighbour(setup) -> None:
    ws, cron, *_ = setup
    await _parti(ws, "Mercato", "Moschea", "Lago")
    jobs = _jobs(cron)
    # Mercato e moschea a cinquanta metri: una zona non scende sotto il minimo, e
    # restano una dentro l'altra (il loro arrivo è un messaggio solo, v. sotto).
    assert jobs["p0"].schedule.radius_m == jobs["p1"].schedule.radius_m == MIN_RADIUS_M
    # Il lago è largo un chilometro di stima: si ferma a metà strada dalla moschea.
    assert 450 <= jobs["p2"].schedule.radius_m <= 500
    assert jobs["p2"].schedule.core_m == zone.ZONE_CORE_M["area"]


async def test_a_zone_the_watcher_narrowed_is_not_made_wide_again(setup) -> None:
    """Chi all'accensione è già nella parte incerta di un posto grande ha la zona stretta
    al nucleo (``CronService.narrow_zone``): rifarla la riallargherebbe."""
    ws, cron, *_ = setup
    await _parti(ws, "Lago")
    lake = _jobs(cron)["p0"]
    assert (lake.schedule.radius_m, lake.schedule.core_m) == (1000.0, 400.0)
    assert cron.narrow_zone(lake.id)
    await wants.reconcile(ws, find_app(ws, APP), NB)
    after = _jobs(cron)["p0"]
    assert after.id == lake.id
    assert (after.schedule.radius_m, after.schedule.core_m) == (400.0, None)


async def test_a_place_put_where_a_visited_one_was_gets_its_own_arrival(setup) -> None:
    ws, cron, *_ = setup
    await _parti(ws, "Mercato")
    await call_function(ws, APP, HERE_FN, {"place": "Mercato"}, notebook=NB, by=BY_JENNY)
    assert _jobs(cron) == {}
    await _parti(ws, "Mercato")
    assert _jobs(cron) == {}, "lo stesso posto, già visto: non risuona"
    await _parti(ws, "Moschea")
    assert _jobs(cron)["p0"].schedule.zone_name == "Moschea", "stessa voce, un altro posto"


async def test_the_user_can_put_a_place_where_it_really_is(setup) -> None:
    ws, cron, _bus, world = setup
    await _parti(ws, "Mercato", "Nowhere")
    home = wants.places_home(_home(ws))
    book = places_book.read(home)
    book["nowhere @ sofia"] = places_book.pinned(
        "Nowhere", "Sofia", {"lat": "42.2", "lng": 23.2, "name": "Nowhere bar",
                             "address": "ul. Nowhere 3", "kind": "address", "country": "BG"})
    places_book.write(home, book)
    await wants.reconcile(ws, find_app(ws, APP), NB)
    await wants.settled()
    assert _jobs(cron)["p1"].schedule.lat == 42.2
    assert len(world.asked) == 2, "un posto messo a mano non si ricerca"
    row = places_book.row("Nowhere", "Sofia", _book(ws)["nowhere @ sofia"])
    assert row["state"] == "found" and row["pinned"] and row["address"] == "ul. Nowhere 3"
    assert places_book.row("X", None, None)["state"] == "pending"
    assert places_book.row("X", None, {"missing": True})["state"] == "missing"
    with pytest.raises(ValueError, match="out of range"):
        places_book.pinned("X", None, {"lat": 142, "lng": 0})


async def test_a_function_reads_what_the_map_knows_of_a_place(setup) -> None:
    """``ctx.place``: cercato e trovato (col suo fuso), cercato e non trovato, mai cercato.
    Il punto no: la zona la fa il nocciolo."""
    ws, *_ = setup
    await _parti(ws, "Mercato", "Nowhere")
    out = await call_function(ws, APP, "dove", {"posti": ["Mercato", "Nowhere", "Lago"]},
                              notebook=NB, by=BY_JENNY)
    near = out["result"]["near"]
    assert near["Mercato"] == {"found": True, "name": "Mercato", "address": "Mercato, Sofia",
                               "tz": "Europe/Sofia", "kind": "place"}
    assert near["Nowhere"] == {"found": False}
    assert near["Lago"] is None, "nessuno l'ha chiesto alla mappa"
    assert out["result"]["bare"] is None, "senza il «vicino a» è un altro posto"
    assert out["result"]["blank"] is None
    # Un posto corretto a mano dall'utente si legge come trovato, coi suoi nomi.
    home = wants.places_home(_home(ws))
    book = places_book.read(home)
    book["nowhere @ sofia"] = places_book.pinned(
        "Nowhere", "Sofia", {"lat": 42.2, "lng": 23.2, "name": "Nowhere bar",
                             "address": "ul. Nowhere 3", "kind": "address", "country": "BG"})
    places_book.write(home, book)
    out = await call_function(ws, APP, "dove", {"posti": ["Nowhere"]}, notebook=NB,
                              by=BY_JENNY)
    nowhere = out["result"]["near"]["Nowhere"]
    assert nowhere["found"] and nowhere["name"] == "Nowhere bar"
    assert nowhere["address"] == "ul. Nowhere 3" and nowhere["kind"] == "address"
    assert nowhere["tz"] == "Europe/Sofia"


def test_what_the_map_says_late_does_not_undo_what_the_user_did() -> None:
    mine = {"lat": 1.0, "lng": 2.0, "by": "user"}
    book = {"a": dict(mine), "b": {"missing": True, "at": "2027-01-01T00:00:00+00:00"},
            "c": {"lat": 5.0, "lng": 6.0, "kind": "area", "shape_at": "x"}}
    redo = places_book.merge(book, {
        "a": {"lat": 9.0, "lng": 9.0},                      # cercato mentre l'utente correggeva
        "b": {"lat": 3.0, "lng": 4.0},                      # trovato adesso
        "c": {"_for": [5.0, 6.0], "street": "ul. Rakovski"},  # la via del punto di prima
        "d": {"_for": [0.0, 0.0], "street": "nope"},        # di un posto che non c'è più
    })
    assert redo and book["a"] == mine and book["b"] == {"lat": 3.0, "lng": 4.0}
    assert book["c"] == {"lat": 5.0, "lng": 6.0, "kind": "area", "street": "ul. Rakovski"}
    assert "d" not in book
    moved = {"c": {"lat": 5.5, "lng": 6.0}}
    assert not places_book.merge(moved, {"c": {"_for": [5.0, 6.0], "street": "old"}})
    assert moved == {"c": {"lat": 5.5, "lng": 6.0}}


# ── l'arrivo ─────────────────────────────────────────────────────────────────


async def test_an_arrival_runs_the_code_and_wakes_jenny_even_at_night(setup) -> None:
    ws, cron, bus, _world = setup
    await _parti(ws, "Mercato", "Lago")
    job = _jobs(cron)["p0"]
    _enter(cron, job)
    turn = await hooks.before_turn(job, now=NOW.replace(hour=3))
    assert turn is not None and turn.label == "Giro"
    assert 'The user is at "Mercato": tell them what to look at.' in turn.message
    assert turn.metadata == {}, "chi arriva è sveglio: suona"
    assert "has just arrived at a place the app was waiting for them at." in turn.message
    assert _state(ws) == {**_state(ws), "visti": "Mercato", "come": "seen"}
    assert bus.sent == [], "il turno lo apre il job, non un secondo messaggio"
    # Visto: la sua zona se ne va e non torna; quella del lago resta.
    cron.remove_job(job.id)
    await wants.reconcile(ws, find_app(ws, APP), NB)
    assert set(_jobs(cron)) == {"p1"}
    with pytest.raises(CronJobSilencedError, match="no longer waits"):
        await hooks.before_turn(job, now=NOW)


async def test_an_arrival_told_late_says_so(setup) -> None:
    """Senza rete all'arrivo il messaggio esce dopo: l'utente può essere già altrove."""
    ws, cron, *_ = setup
    await _parti(ws, "Mercato")
    job = _jobs(cron)["p0"]
    _enter(cron, job)
    job.state.zone_entered_at_ms = now_ms() - 12 * 60_000
    turn = await hooks.before_turn(job, now=NOW)
    assert "waiting for them at, 12 minutes ago" in turn.message
    assert "they may have moved on" in turn.message


async def test_an_arrival_with_nothing_to_say_is_silent(setup) -> None:
    ws, cron, *_ = setup
    await _parti(ws, "Muto")
    job = _jobs(cron)["p0"]
    _enter(cron, job)
    with pytest.raises(CronJobSilencedError, match="nothing to say"):
        await hooks.before_turn(job, now=NOW)
    assert _state(ws)["visti"] == "Muto"


async def test_two_arrivals_seen_together_are_one_message(setup) -> None:
    ws, cron, *_ = setup
    await _parti(ws, "Mercato", "Moschea", "Lago")
    jobs = _jobs(cron)
    _enter(cron, jobs["p0"], jobs["p1"])
    turn = await hooks.before_turn(jobs["p1"], now=NOW)
    assert turn is not None and '"Moschea"' in turn.message
    assert _state(ws)["visti"] == "Moschea, Mercato"
    with pytest.raises(CronJobSilencedError, match="no longer waits"):
        await hooks.before_turn(jobs["p0"], now=NOW)
    assert _state(ws)["visti"] == "Moschea, Mercato", "l'app non è stata chiamata due volte"
    assert set(_jobs(cron)) == {"p2"}


async def test_a_zone_entered_alone_does_not_carry_the_neighbour(setup) -> None:
    ws, cron, *_ = setup
    await _parti(ws, "Mercato", "Moschea")
    jobs = _jobs(cron)
    _enter(cron, jobs["p0"])
    await hooks.before_turn(jobs["p0"], now=NOW)
    assert _state(ws)["visti"] == "Mercato"
    assert set(_jobs(cron)) == {"p1"} or set(_jobs(cron)) == {"p0", "p1"}
    assert "p1" in _jobs(cron)


# ── «sono qui» ───────────────────────────────────────────────────────────────


async def test_jenny_is_told_where_the_app_waits_and_how_to_say_i_am_here(setup) -> None:
    ws, *_ = setup
    await _parti(ws, "Mercato", "Domani")
    lines = tell.tell_lines(ws, NB)
    assert lines[0] == "[App «Giro» (`giro`), which runs this notebook — not the user]"
    assert lines[1] == "- Tell the user where to go next."
    assert lines[2].startswith('- The app is waiting for the user at these places: ["Mercato"].')
    assert f'fn "{HERE_FN}"' in lines[2]
    await call_function(ws, APP, HERE_FN, {"place": "Mercato"}, notebook=NB, by=BY_JENNY)
    assert len(tell.tell_lines(ws, NB)) == 2, "non aspetta più da nessuna parte, oggi"


async def test_jenny_knows_which_places_the_map_does_not_know(setup) -> None:
    """Senza un punto non c'è zona: l'arrivo non si vedrà, e Jenny lo sa in tempo."""
    ws, *_ = setup
    await _parti(ws, "Mercato", "Nowhere")
    line = tell.tell_lines(ws, NB)[2]
    assert 'at these places: ["Mercato", "Nowhere"]' in line
    assert 'The map does not know these places of the app: ["Nowhere"].' in line
    assert "never guess one" in line
    await _rpc(ws, "places.set", app=APP, key="nowhere @ sofia",
               place={"lat": 42.2, "lng": 23.2, "kind": "address"})
    assert "The map does not know" not in tell.tell_lines(ws, NB)[2]


async def test_i_am_here_said_to_jenny_is_an_arrival(setup) -> None:
    ws, cron, bus, _world = setup
    await _parti(ws, "Mercato", "Lago")
    out = await call_function(ws, APP, HERE_FN, {"place": "il mercato"}, notebook=NB,
                              by=BY_JENNY)
    assert _state(ws)["visti"] == "Mercato" and _state(ws)["come"] == "said by jenny"
    assert out["result"]["answer"] == ['The user is at "Mercato": tell them what to look at.']
    assert bus.sent == [], "Jenny lo sa già: glielo dice la risposta, non un altro turno"
    assert set(_jobs(cron)) == {"p1"}
    with pytest.raises(AppFunctionError, match="waits for the user at") as err:
        await call_function(ws, APP, HERE_FN, {"place": "Mercato"}, notebook=NB, by=BY_JENNY)
    assert '["Lago"]' in str(err.value) and err.value.status == 409


async def test_i_am_here_from_the_sheet_wakes_jenny(setup) -> None:
    ws, _cron, bus, _world = setup
    await _parti(ws, "Mercato")
    await call_function(ws, APP, HERE_FN, {"place": "Mercato"}, notebook=NB)
    assert _state(ws)["come"] == "said by screen"
    assert len(bus.sent) == 1 and '"Mercato"' in bus.sent[0].content


async def test_a_place_not_armed_yet_can_still_be_said(setup) -> None:
    ws, _cron, *_ = setup
    await _parti(ws, "Domani")
    await call_function(ws, APP, HERE_FN, {"place": "Domani"}, notebook=NB, by=BY_JENNY)
    assert _state(ws)["visti"] == "Domani"


async def test_a_name_that_could_be_two_places_does_not_choose(setup) -> None:
    ws, *_ = setup
    await _parti(ws, "Chiesa di Santa Sofia", "Sofia Tech Park")
    with pytest.raises(AppFunctionError, match="No place the app waits at matches"):
        await call_function(ws, APP, HERE_FN, {"place": "Sofia"}, notebook=NB, by=BY_JENNY)
    assert _state(ws)["visti"] == ""
    await call_function(ws, APP, HERE_FN, {"place": "santa sofia"}, notebook=NB, by=BY_JENNY)
    assert _state(ws)["visti"] == "Chiesa di Santa Sofia"


async def test_i_am_here_with_nothing_awaited_says_so(setup) -> None:
    ws, *_ = setup
    with pytest.raises(AppFunctionError, match="not waiting for the user anywhere"):
        await call_function(ws, APP, HERE_FN, {"place": "Mercato"}, notebook=NB, by=BY_JENNY)


# ── detto fuori dal quaderno ─────────────────────────────────────────────────


async def test_the_personal_chat_knows_where_apps_wait_and_passes_an_arrival_on(setup) -> None:
    """La mascotte e le notifiche portano alla chat personale: «siamo al mercato» detto lì
    raggiunge l'app del quaderno che aspetta in quel posto."""
    from jenny.apps import turns

    ws, cron, bus, _world = setup
    assert turns.runtime_lines(ws, "unified:default") == []
    await _parti(ws, "Mercato", "Lago", "Domani")
    line, = turns.runtime_lines(ws, "unified:default")
    assert 'notebook "sofia", app `giro`: ["Mercato", "Lago"]' in line
    assert f'fn "{HERE_FN}"' in line and '"notebook": "<that notebook>"' in line
    out = await call_function(ws, APP, HERE_FN, {"place": "al mercato"}, by=BY_JENNY)
    assert out["result"]["answer"] == ['The user is at "Mercato": tell them what to look at.']
    assert _state(ws)["visti"] == "Mercato" and set(_jobs(cron)) == {"p1"}
    assert bus.sent == []
    with pytest.raises(AppFunctionError, match=r"by notebook\): \{\"sofia\": \[\"Lago\", \"Domani\"\]\}"):
        await call_function(ws, APP, HERE_FN, {"place": "Colosseo"}, by=BY_JENNY)
    with pytest.raises(AppFunctionError, match="not waiting for the user anywhere"):
        await call_function(ws, APP, HERE_FN, {"place": "Lago", "notebook": "altro"},
                            by=BY_JENNY)
    await call_function(ws, APP, HERE_FN, {"place": "Lago", "notebook": NB}, by=BY_JENNY)
    assert turns.runtime_lines(ws, "unified:default") == [], \
        "resta un posto non armato: non è di oggi, e la riga non c'è"


# ── il foglio dei luoghi ─────────────────────────────────────────────────────


def _ctx(ws: Path):
    from jenny.webui.commands import CommandContext

    return CommandContext(get_workspace_root=lambda: ws, invalidate_session=lambda _k: None,
                          busy_session_keys=lambda: ())


async def _rpc(ws: Path, method: str, **params) -> dict:
    from jenny.webui.commands import dispatch_command

    out = await dispatch_command(_ctx(ws), method, {"notebook": NB, **params})
    await wants.settled()
    return out


async def test_the_sheet_lists_where_the_app_waits(setup) -> None:
    ws, *_ = setup
    await _parti(ws, "Mercato", "Nowhere", "Domani")
    rows = {r["name"]: r for r in (await _rpc(ws, "places.list"))["places"]}
    assert list(rows) == ["Mercato", "Nowhere", "Domani"]
    market = rows["Mercato"]
    assert (market["app"], market["appName"], market["key"]) == ("giro", "Giro", "mercato @ sofia")
    assert (market["state"], market["armed"], market["seen"], market["pinned"]) == (
        "found", True, False, False)
    assert market["address"] == "Mercato, Sofia" and market["map"]
    assert rows["Nowhere"]["state"] == "missing"
    assert rows["Domani"]["armed"] is False
    await _rpc(ws, "places.here", app=APP, key="mercato @ sofia")
    rows = {r["name"]: r for r in (await _rpc(ws, "places.list"))["places"]}
    assert rows["Mercato"]["seen"] is True


async def test_i_am_here_from_the_sheet_is_an_arrival(setup) -> None:
    from jenny.webui.commands import CommandError

    ws, cron, bus, _world = setup
    await _parti(ws, "Mercato", "Lago")
    out = await _rpc(ws, "places.here", key="mercato @ sofia")
    assert [r["seen"] for r in out["places"]] == [True, False]
    assert _state(ws)["come"] == "said by screen" and len(bus.sent) == 1
    assert set(_jobs(cron)) == {"p1"}
    with pytest.raises(CommandError) as err:
        await _rpc(ws, "places.here", key="mercato @ sofia")
    assert err.value.code == "bad_state"
    with pytest.raises(CommandError) as err:
        await _rpc(ws, "places.here", key="da nessuna parte")
    assert err.value.code == "not_found"


async def test_the_user_moves_a_place_from_the_sheet(setup) -> None:
    from jenny.webui.commands import CommandError

    ws, cron, _bus, world = setup
    await _parti(ws, "Mercato", "Nowhere")
    out = await _rpc(ws, "places.set", app=APP, key="nowhere @ sofia",
                     place={"lat": 42.2, "lng": 23.2, "name": "Nowhere bar",
                            "address": "ul. Nowhere 3", "kind": "address"})
    row = out["places"][1]
    assert (row["state"], row["pinned"], row["address"]) == ("found", True, "ul. Nowhere 3")
    assert _jobs(cron)["p1"].schedule.lat == 42.2
    assert len(world.asked) == 2, "un posto messo a mano non si ricerca"
    # «Rimetti quello della mappa»: il punto torna da cercare, e la mappa non lo sa.
    out = await _rpc(ws, "places.set", app=APP, key="nowhere @ sofia", place=None)
    assert len(world.asked) == 3 and "p1" not in _jobs(cron)
    assert (await _rpc(ws, "places.list"))["places"][1]["state"] == "missing"
    with pytest.raises(CommandError) as err:
        await _rpc(ws, "places.set", app=APP, key="mercato @ sofia", place={"lat": 300, "lng": 0})
    assert err.value.code == "bad_request"
    with pytest.raises(CommandError) as err:
        await dispatch_none(ws)
    assert err.value.code == "not_found"


async def dispatch_none(ws: Path) -> dict:
    from jenny.webui.commands import dispatch_command

    return await dispatch_command(_ctx(ws), "places.list", {"notebook": "non-esiste"})
