"""``store.take``: un pezzo che vive nei quaderni, messo in un quaderno in un colpo.

Il corso: installato, il quaderno creato, l'app che lo conduce posata e partita. Un'app di quaderno:
sulla bacheca. Una skill di quaderno: copiata. E la macchina che nessun quaderno
usa più va via da sola (``jenny/store/homes.py``).
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from jenny.apps import executor, tell, voice
from jenny.board.placements import placed_slugs
from jenny.config.paths import get_workspace_path, set_workspace_dir
from jenny.store import catalog as catalog_mod
from jenny.store import installer, ledger
from jenny.utils.helpers import sync_workspace_templates
from jenny.webui.commands import CommandContext, CommandError
from jenny.webui.store_commands import (
    store_get,
    store_install,
    store_installed,
    store_take,
    store_update,
)
from tests.store.sample_pieces import APP_ID, samples
from tests.store.shop_catalog import put_on_shelf

REPO = Path(__file__).resolve().parents[2]
COURSE = "jenny.corso-tedesco"
SLUG = "corso-tedesco"


class _Bus:
    def __init__(self) -> None:
        self.sent: list = []

    async def publish_inbound(self, msg) -> None:
        self.sent.append(msg)


@pytest.fixture
def ws(tmp_path: Path, monkeypatch):
    before = get_workspace_path()
    root = tmp_path / "workspace"
    root.mkdir()
    sync_workspace_templates(root, silent=True)
    scripts = root / "skills" / "llm-wiki" / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO / "jenny" / "skills" / "llm-wiki" / "scripts" / "reindex_wikis.py",
                scripts / "reindex_wikis.py")
    (root / "apps").mkdir(exist_ok=True)
    set_workspace_dir(str(root))
    put_on_shelf(monkeypatch)  # la vetrina: i pezzi dei sorgenti
    try:
        yield root
    finally:
        set_workspace_dir(str(before))


@pytest.fixture
def samples_on_shelf(ws: Path, monkeypatch) -> None:
    """Il catalogo di serie piu' i pezzi da prova (un'app generale fra questi)."""
    shelf = catalog_mod.catalog() + samples()
    monkeypatch.setattr(catalog_mod, "catalog", lambda: shelf)


@pytest.fixture
def ctx(ws: Path) -> CommandContext:
    return CommandContext(get_workspace_root=lambda: ws, invalidate_session=lambda _key: None,
                          busy_session_keys=lambda: ())


@pytest.fixture
def bus(ws: Path):
    bus = _Bus()
    voice.bind(bus=bus)  # un'app che conduce apre la conversazione da qui
    try:
        yield bus
    finally:
        voice.bind()


def _notebook(ws: Path, name: str) -> Path:
    root = ws / "wikis" / name
    (root / "wiki").mkdir(parents=True)
    (root / "raw" / "journal").mkdir(parents=True)
    return root


async def test_one_tap_installs_creates_and_starts(ctx, ws, bus) -> None:
    out = await store_take(ctx, {"id": COURSE, "new": True, "lang": "it"})
    assert out["notebook"] == "Tedesco" and out["created"] is True
    assert out["installed"] == [COURSE]
    root = ws / "wikis" / "Tedesco"
    # La conversazione vive nel quaderno, non fra le skill di tutte le chat.
    assert out["copied"] == ["jenny.conversazione"]
    assert (root / "skills" / "conversazione" / "SKILL.md").is_file()
    assert not (ws / "skills" / "conversazione").exists()
    # Il corso è un'app che conduce il quaderno: è sulla bacheca, e ha già detto a Jenny
    # cosa fare per primo.
    assert placed_slugs(root) == {SLUG} and out["placed"] == [SLUG]
    assert bus.sent, "Jenny opens the conversation"
    assert "why they want to learn German" in "\n".join(tell.tell_lines(ws, "Tedesco"))
    detail = (await store_get(ctx, {"id": COURSE, "lang": "it"}))["item"]
    assert detail["state"] == "installed" and detail["ready"] is True
    assert {"name": "Tedesco", "has": True} in detail["notebooks"]
    assert detail["new_notebook"] == "Tedesco-2"


async def test_the_course_is_taken_in_the_language_chosen(ctx, ws, bus) -> None:
    """La lingua scelta nella Bottega: il nome del quaderno e la riga ``language`` del
    quaderno, che fa leggere all'app il set di quella lingua — e parlare Jenny in quella."""
    from jenny.apps.data_home import language_of
    from jenny.apps.manifest import find_app

    out = await store_take(ctx, {"id": COURSE, "new": True, "lang": "en", "language": "id"})
    assert out["notebook"] == "Jerman"
    app = find_app(ws, SLUG)
    assert language_of(ws, app, "Jerman") == "id"
    assert '"Indonesian"' in "\n".join(tell.tell_lines(ws, "Jerman"))
    # Un altro quaderno dello stesso corso resta nella sua lingua.
    await store_take(ctx, {"id": COURSE, "new": True, "lang": "it"})
    assert language_of(ws, app, "Tedesco") == "it"
    # Il francese, scelto da una casa in italiano.
    out = await store_take(ctx, {"id": COURSE, "new": True, "lang": "it", "language": "fr"})
    assert out["notebook"] == "Allemand"
    assert language_of(ws, app, "Allemand") == "fr"
    # Lo spagnolo: «Deutsch» (i nomi di quaderno sono ASCII).
    out = await store_take(ctx, {"id": COURSE, "new": True, "lang": "it", "language": "es"})
    assert out["notebook"] == "Deutsch"
    assert language_of(ws, app, "Deutsch") == "es"
    # Una lingua che il corso non ha non si sceglie: vale quella di partenza.
    out = await store_take(ctx, {"id": COURSE, "new": True, "lang": "it", "language": "pt"})
    assert language_of(ws, app, out["notebook"]) == "it"


def _older_shelf(language: str) -> tuple:
    """Il catalogo com'era prima che il corso avesse *language*."""
    import dataclasses

    def strip(package):
        if package.id != COURSE:
            return package
        payload = {k: v for k, v in package.payload.items()
                   if not k.startswith(f"data/lang/{language}/")}
        return dataclasses.replace(package, version="0.1", payload=payload)

    return tuple(strip(p) for p in catalog_mod.catalog())


async def test_a_language_the_old_version_lacks_brings_the_new_one(
        ctx, ws, bus, monkeypatch) -> None:
    """Il corso preso in una lingua che la versione installata non ha: prima si aggiorna,
    poi il quaderno nasce in quella lingua. Su jenny_s22 una 1.5 senza inglese lasciava un
    quaderno «German» vuoto."""
    from jenny.apps.data_home import language_of
    from jenny.apps.manifest import find_app

    real = catalog_mod.catalog()
    old = _older_shelf("en")
    monkeypatch.setattr(catalog_mod, "catalog", lambda: old)
    await store_take(ctx, {"id": COURSE, "new": True, "lang": "it"})
    monkeypatch.setattr(catalog_mod, "catalog", lambda: real)
    assert (await store_get(ctx, {"id": COURSE, "lang": "en"}))["item"]["state"] == "update"

    out = await store_take(ctx, {"id": COURSE, "new": True, "lang": "en", "language": "en"})
    assert out["notebook"] == "German"
    assert language_of(ws, find_app(ws, SLUG), "German") == "en"
    assert ledger.get(ws, COURSE).version == catalog_mod.find(COURSE).version
    assert (await store_get(ctx, {"id": COURSE, "lang": "en"}))["item"]["state"] == "installed"





async def test_a_second_start_gets_a_second_notebook(ctx, ws, bus) -> None:
    await store_take(ctx, {"id": COURSE, "new": True, "lang": "it"})
    out = await store_take(ctx, {"id": COURSE, "new": True, "lang": "it"})
    assert out["notebook"] == "Tedesco-2" and out["installed"] == []
    assert placed_slugs(ws / "wikis" / "Tedesco-2") == {SLUG}
    assert (ws / "wikis" / "Tedesco-2" / "skills" / "conversazione" / "SKILL.md").is_file()


async def test_a_ready_notebook_never_goes_into_one_that_exists(ctx, ws, bus) -> None:
    """Un quaderno pronto nasce sempre nuovo: in uno che c'è le sue regole si
    mescolerebbero a quelle dell'utente. Rifiutato prima che si muova qualcosa."""
    root = _notebook(ws, "Deutsch")
    owned = ledger.all_items(ws)
    with pytest.raises(CommandError) as err:
        await store_take(ctx, {"id": COURSE, "notebook": "Deutsch", "lang": "en"})
    assert err.value.code == "bad_request"
    assert ledger.all_items(ws) == owned  # niente installato
    assert not (root / "skills").exists()
    assert not (ws / "wikis" / "German").exists()


async def test_the_app_you_already_have_is_reused(ctx, ws, bus) -> None:
    installer.install(ws, catalog_mod.find(COURSE), origin="bottega", reviewed=True)
    out = await store_take(ctx, {"id": COURSE, "new": True, "lang": "it"})
    assert COURSE not in out["installed"]
    assert not (ws / "apps" / f"{SLUG}-2").exists()


async def test_mine_lists_no_piece_of_a_notebook(ctx, ws, bus, samples_on_shelf) -> None:
    """«Già tue» è l'inventario delle cose generali: un corso e la sua app stanno nel quaderno."""
    await store_take(ctx, {"id": COURSE, "new": True, "lang": "it"})
    await store_install(ctx, {"id": APP_ID})
    ids = {i["id"] for i in (await store_installed(ctx, {"lang": "it"}))["items"]}
    assert ids == {APP_ID}


async def test_the_card_says_what_comes_with_it(ctx, ws, bus) -> None:
    detail = (await store_get(ctx, {"id": COURSE, "lang": "en"}))["item"]
    assert [p["id"] for p in detail["includes"]] == ["jenny.conversazione"]
    assert all(p["state"] == "available" for p in detail["includes"])
    # Il quaderno nuovo prende il nome nella lingua in cui si segue il corso: una casa in
    # inglese propone il corso in inglese, quindi «German».
    assert detail["languages"] == [{"code": "it", "name": "Italiano"},
                                   {"code": "id", "name": "Bahasa Indonesia"},
                                   {"code": "en", "name": "English"},
                                   {"code": "fr", "name": "Français"},
                                   {"code": "es", "name": "Español"}]
    assert detail["new_notebook"] == "German"
    assert detail["new_notebooks"] == {"it": "Tedesco", "id": "Jerman", "en": "German",
                                       "fr": "Allemand", "es": "Deutsch"}
    skill = (await store_get(ctx, {"id": "jenny.conversazione", "lang": "en"}))["item"]
    assert skill["part_of"] == COURSE


async def test_a_general_piece_is_installed_not_taken(ctx, ws, bus, samples_on_shelf) -> None:
    with pytest.raises(CommandError) as err:
        await store_take(ctx, {"id": APP_ID, "new": True})
    assert err.value.code == "bad_request"


async def test_a_notebook_piece_is_never_installed(ctx, ws, bus) -> None:
    for piece in ("jenny.conversazione", COURSE):
        with pytest.raises(CommandError) as err:
            await store_install(ctx, {"id": piece})
        assert err.value.code == "bad_request"
    assert ledger.all_items(ws) == []


def _notebook_tool():
    """Un'app di quaderno che non conduce: un attrezzo, entra anche in un quaderno che c'è."""
    import json as _json

    from jenny.store.package import read_zip
    from tests.store.support import APP_JSON, meta, zip_of

    return read_zip(zip_of({
        "package.json": _json.dumps(meta("app", pkg_id="jenny.cards")),
        "payload/app.json": _json.dumps({**APP_JSON, "name": "Cards", "lives": "notebook"}),
        "payload/app/index.html": "<h1>cards</h1>",
    }))


async def test_a_notebook_app_goes_on_the_board(ctx, ws, bus, monkeypatch) -> None:
    put_on_shelf(monkeypatch, _notebook_tool())
    root = _notebook(ws, "Lingue")
    _notebook(ws, "Orto")
    out = await store_take(ctx, {"id": "jenny.cards", "notebook": "Lingue"})
    assert out["placed"] == ["cards"] and out["installed"] == ["jenny.cards"]
    assert placed_slugs(root) == {"cards"}
    again = await store_take(ctx, {"id": "jenny.cards", "notebook": "Lingue"})
    assert again["installed"] == [] and len(placed_slugs(root)) == 1
    detail = (await store_get(ctx, {"id": "jenny.cards", "lang": "it"}))["item"]
    assert detail["lives"] == "notebook" and detail["ready"] is False
    assert {"name": "Lingue", "has": True} in detail["notebooks"]
    assert {"name": "Orto", "has": False} in detail["notebooks"]


async def test_a_notebook_skill_is_copied_into_it(ctx, ws, bus) -> None:
    out = await store_take(ctx, {"id": "jenny.conversazione", "new": True, "lang": "it"})
    root = ws / "wikis" / out["notebook"]
    assert out["copied"] == ["jenny.conversazione"] and out["installed"] == []
    assert (root / "skills" / "conversazione" / "SKILL.md").is_file()
    assert not (ws / "skills" / "conversazione").exists()
    detail = (await store_get(ctx, {"id": "jenny.conversazione", "lang": "it"}))["item"]
    assert {"name": out["notebook"], "has": True} in detail["notebooks"]


async def test_the_machine_no_notebook_uses_goes_away(ctx, ws, bus) -> None:
    from jenny.store.homes import remove_homeless

    await store_take(ctx, {"id": COURSE, "new": True, "lang": "it"})
    await store_take(ctx, {"id": COURSE, "new": True, "lang": "it"})
    assert remove_homeless(ws) == []
    shutil.rmtree(ws / "wikis" / "Tedesco")
    # Il corso gira ancora in Tedesco-2: la sua macchina resta.
    assert remove_homeless(ws) == []
    shutil.rmtree(ws / "wikis" / "Tedesco-2")
    assert remove_homeless(ws) == [COURSE]
    assert not (ws / "apps" / SLUG).exists()


async def test_the_apps_list_says_the_app_lives_in_its_notebooks(ctx, ws, bus) -> None:
    from jenny.webui.apps_api import list_apps_payload

    installer.install(ws, catalog_mod.find(COURSE), origin="bottega", reviewed=True)
    app = next(a for a in list_apps_payload(ws)["apps"] if a["slug"] == SLUG)
    assert app["per_notebook"] is True and app["notebooks"] == []


async def test_deleting_the_notebook_takes_everything_and_a_new_one_starts_from_zero(
        ctx, ws, bus, monkeypatch) -> None:
    from jenny.webui import commands
    from jenny.webui.project_delete import describe_project

    monkeypatch.setattr(commands, "_require_wiki_enabled", lambda: None)
    await store_take(ctx, {"id": COURSE, "new": True, "lang": "it"})
    root = ws / "wikis" / "Tedesco"
    progress = root / "apps" / SLUG / "data" / "progress.jsonl"
    progress.parent.mkdir(parents=True, exist_ok=True)
    progress.write_text('{"unit": 1}\n', encoding="utf-8")
    seen = describe_project(wikis_dir=ws / "wikis", workspace=ws, name="Tedesco")
    assert seen["app_data"] >= 1 and seen["skills"] == 1
    out = await commands.project_delete(ctx, {"name": "Tedesco"})
    assert out["removed_pieces"] == [COURSE]
    again = await store_take(ctx, {"id": COURSE, "new": True, "lang": "it"})
    assert again["notebook"] == "Tedesco"
    assert not progress.exists()


def _newer_course() -> object:
    """Il corso del catalogo in una versione dopo."""
    import dataclasses

    return dataclasses.replace(catalog_mod.find(COURSE), version="9.0")


async def test_an_update_reaches_the_notebooks_where_the_course_runs(
        ctx, ws, bus, monkeypatch) -> None:
    """«Aggiorna» porta la versione nuova: la macchina è una, i quaderni dove il corso gira
    restano dov'erano, coi loro dati e con la guida di adesso."""
    await store_take(ctx, {"id": COURSE, "new": True, "lang": "it"})
    await executor.call_function(ws, SLUG, "set_goal", {"why": "Lavoro", "minutes": 10},
                                 notebook="Tedesco", by=executor.BY_JENNY)
    shelf = [_newer_course() if p.id == COURSE else p for p in catalog_mod.catalog()]
    monkeypatch.setattr(catalog_mod, "catalog", lambda: tuple(shelf))
    assert (await store_get(ctx, {"id": COURSE, "lang": "it"}))["item"]["state"] == "update"
    await store_update(ctx, {"id": COURSE})
    assert (await store_get(ctx, {"id": COURSE, "lang": "it"}))["item"]["state"] == "installed"
    assert ledger.get(ws, COURSE).version == "9.0"
    assert placed_slugs(ws / "wikis" / "Tedesco") == {SLUG}
    assert "chooses where to start" in "\n".join(tell.tell_lines(ws, "Tedesco"))





def _whole_notebook_piece():
    """Un'app che conduce un quaderno privato e porta una skill generale e una di quaderno."""
    import json as _json

    from jenny.store.package import read_zip
    from tests.store.support import SKILL_MD, meta, zip_of

    parts = ["jenny.door", "jenny.talk"]
    app = {"format": 3, "name": "Diary", "description": "A diary.", "lives": "notebook",
           "conducts": True, "says": {"hello": "Greet the user."},
           "functions": {"start": {"description": "Placed.", "on": ["start"]}, "go_to": {"description": "The user picks a stage from the notebook.", "params": {"phase": {"type": "string"}, "copy": {"type": "string"}}, "required": ["phase"]},}}
    piece = read_zip(zip_of({
        "package.json": _json.dumps(meta("app", pkg_id="jenny.whole", includes=parts,
                                         notebook={"it": "Diario", "en": "Diary"},
                                         private=True)),
        "payload/app.json": _json.dumps(app),
        "payload/run.py": "def start(ctx):\n    return {\"say\": \"hello\"}\n"
                          "def go_to(ctx, phase, copy=None):\n    return {}\n",
    }))
    door = read_zip(zip_of({
        "package.json": _json.dumps(meta("skill", pkg_id="jenny.door", part_of="jenny.whole")),
        "payload/SKILL.md": SKILL_MD.replace("interview", "door"),
        "payload/references/library/a.md": "# A\n",
    }))
    talk = read_zip(zip_of({
        "package.json": _json.dumps(meta("skill", pkg_id="jenny.talk", part_of="jenny.whole",
                                         lives="notebook")),
        "payload/SKILL.md": SKILL_MD.replace("interview", "talk"),
    }))
    return piece, door, talk


async def test_a_private_piece_brings_a_general_skill_and_a_notebook_skill(
        ctx, ws, bus, monkeypatch) -> None:
    pieces = _whole_notebook_piece()
    put_on_shelf(monkeypatch, *pieces)
    out = await store_take(ctx, {"id": "jenny.whole", "new": True, "lang": "en"})
    root = ws / "wikis" / out["notebook"]
    # La skill generale va fra quelle di tutte le chat, con la sua biblioteca.
    assert (ws / "skills" / "door" / "references" / "library" / "a.md").is_file()
    # Quella di quaderno solo nel quaderno.
    assert (root / "skills" / "talk" / "SKILL.md").is_file()
    assert not (ws / "skills" / "talk").exists()
    # L'app che conduce è sulla bacheca, e ha aperto la conversazione.
    assert placed_slugs(root) == {"whole"} and bus.sent
    # Il quaderno nasce privato.
    head = (root / "AGENTS.md").read_text(encoding="utf-8").split("\n---", 1)[0]
    assert "\nprivate: true" in head


async def test_a_piece_that_does_not_ask_leaves_its_notebook_open(ctx, ws, bus) -> None:
    out = await store_take(ctx, {"id": COURSE, "new": True, "lang": "it"})
    text = (ws / "wikis" / out["notebook"] / "AGENTS.md").read_text(encoding="utf-8")
    assert "private:" not in text


def _old_format_shelf() -> tuple:
    """Il catalogo con il corso ancora nel formato di prima (un ``summary`` in cima)."""
    import dataclasses
    import json

    def age(package):
        if package.id != COURSE:
            return package
        app = json.loads(package.payload["app.json"])
        app["summary"] = {"blocks": []}
        payload = {**package.payload, "app.json": json.dumps(app).encode("utf-8")}
        return dataclasses.replace(package, payload=payload)

    return tuple(age(p) for p in catalog_mod.catalog())


async def test_a_piece_in_an_older_format_says_so_before_asking_anything(
        ctx, ws, bus, monkeypatch) -> None:
    # La scheda lo dice (la casa spegne il tasto e non chiede né lingua né quaderno), e
    # un ``take`` arrivato lo stesso è rifiutato prima di creare il quaderno.
    shelf = _old_format_shelf()
    monkeypatch.setattr(catalog_mod, "catalog", lambda: shelf)
    item = (await store_get(ctx, {"id": COURSE, "lang": "en"}))["item"]
    assert item["outdated"] is True and item["lives"] == "notebook"
    with pytest.raises(CommandError) as err:
        await store_take(ctx, {"id": COURSE, "new": True, "lang": "en"})
    assert err.value.code == "outdated"
    assert not (ws / "wikis" / "German-course").exists() and not (ws / "apps" / SLUG).exists()
    assert ledger.get(ws, COURSE) is None
