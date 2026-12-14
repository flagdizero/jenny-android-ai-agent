"""La nota rapida dal polso (``jenny/runtime/wear_note.py``).

Con Note installata la nota diventa un record di ``notes``, scritto dal codice, e
l'orologio sente «Annotato in Note». Senza (mai presa, nel cestino, rotta) la frase
va nella chat personale con la scheda di Note, e l'orologio lo sa. In nessun caso
parte un turno.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from jenny.config import paths as paths_mod
from jenny.runtime import wear as wear_mod
from jenny.runtime import wear_note as wn
from jenny.runtime.user_text import say
from jenny.session.places import main_place
from jenny.store import ledger

# La collezione ``notes`` di ``jenny.note`` 2.3 (``jenny-store``,
# ``catalog/jenny.note/payload/app.json``), copiata qui: il record che scrive il
# polso deve passare lo schema vero dell'app, non uno inventato per il test.
NOTES_COLLECTION = {
    "fields": {
        "folder": {"type": "string"},
        "kind": {"type": "string", "enum": ["note", "list"]},
        "pinned": {"type": "boolean"},
        "title": {"type": "string", "minLength": 1, "maxLength": 200},
        "text": {"type": "string", "maxLength": 5000},
        "updated": {"type": "string"},
    },
    "required": ["title", "kind", "text", "folder", "pinned", "updated"],
    "ops": {
        "query": "Notes and lists",
        "add": "Create a note or a list",
        "update": "Change some fields",
        "delete": "Delete a note or list",
    },
}

NOW = datetime(2026, 12, 13, 9, 30, tzinfo=timezone(timedelta(hours=1)))


@pytest.fixture
def workspace(tmp_path: Path) -> Iterator[Path]:
    previous = paths_mod.get_workspace_path()
    root = tmp_path / "workspace"
    root.mkdir()
    paths_mod.set_workspace_dir(str(root))
    try:
        yield root
    finally:
        paths_mod.set_workspace_dir(str(previous) if previous else "")


@pytest.fixture
def replies(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str | None]]:
    sent: list[tuple[str, str | None]] = []

    async def fake_send_reply(text: str, address: str | None) -> bool:
        sent.append((text, address))
        return True

    monkeypatch.setattr(wear_mod, "send_reply", fake_send_reply)
    return sent


class _Chat:
    def __init__(self) -> None:
        self.said: list[tuple[str, str]] = []

    async def __call__(self, chat_id: str, content: str, **_: object) -> None:
        self.said.append((chat_id, content))


def _install_notes(workspace: Path, *, folder: str = "note", manifest: object = None,
                   trashed: bool = False) -> None:
    app = workspace / "apps" / folder
    app.mkdir(parents=True)
    body = manifest if manifest is not None else {
        "format": 3, "name": {"it": "Note", "en": "Notes"}, "description": "Notes",
        "data": {"notes": NOTES_COLLECTION},
    }
    text = body if isinstance(body, str) else json.dumps(body)
    (app / "app.json").write_text(text, encoding="utf-8")
    item = ledger.new_item(item_id=wn.NOTES_ID, kind="app", folder=folder, version="2.3",
                           origin="bottega", content_hash="x", reviewed=True, meta={})
    if trashed:
        item.trash_id = "t1"
    ledger.put(workspace, item)


def _records(workspace: Path, folder: str = "note") -> list[dict]:
    path = workspace / "apps" / folder / "data" / "notes.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


class TestTitle:
    def test_a_short_note_is_all_title(self):
        assert wn.split_title("  comprare   il latte ") == ("comprare il latte", "")

    def test_a_long_note_keeps_every_word_in_the_text(self):
        text = ("chiamare l'idraulico per il lavandino del bagno che perde da ieri sera, "
                "e chiedere anche della caldaia")
        title, body = wn.split_title(text)
        assert len(title) <= wn.TITLE_MAX_CHARS + 1
        assert title.endswith("…") and not title.endswith(" …")
        assert text.startswith(title[:-1])
        assert body == text

    def test_the_cut_falls_between_words(self):
        title, _ = wn.split_title("parola " * 20)
        assert title == ("parola " * 8).strip() + "…"


class TestInNotes:
    async def test_a_record_the_app_accepts(self, workspace: Path, replies):
        _install_notes(workspace)
        chat = _Chat()

        out = await wn.take_note(workspace, "comprare il latte", "nodo/1",
                                 say_in_chat=chat, now=NOW)

        assert out == wn.IN_NOTES
        (rec,) = _records(workspace)
        assert rec["title"] == "comprare il latte"
        assert rec["text"] == ""
        assert rec["kind"] == "note" and rec["folder"] == "" and rec["pinned"] is False
        assert rec["updated"] == "2026-12-13T09:30:00+01:00"
        assert replies == [(say("wear_note.saved"), "nodo/1")]
        assert chat.said == []

    async def test_the_folder_comes_from_the_register(self, workspace: Path, replies):
        """Un nome già preso dà alla cartella un suffisso (``installer``): si legge
        dal registro, non si indovina."""
        _install_notes(workspace, folder="note-2")
        await wn.take_note(workspace, "x", "nodo/1", say_in_chat=_Chat(), now=NOW)
        assert len(_records(workspace, "note-2")) == 1

    async def test_it_writes_as_the_user_from_the_watch(
        self, workspace: Path, replies, monkeypatch: pytest.MonkeyPatch,
    ):
        """Un gesto dell'utente come un tasto, non di Jenny: niente journal di
        annullamento (``journal=by == BY_JENNY``), si toglie dalla schermata di Note."""
        from jenny.apps import executor

        calls: list[dict] = []
        real = executor.call_function

        async def spy(*args, **kwargs):
            calls.append(kwargs)
            return await real(*args, **kwargs)

        monkeypatch.setattr(executor, "call_function", spy)
        _install_notes(workspace)
        await wn.take_note(workspace, "x", "nodo/1", say_in_chat=_Chat(), now=NOW)
        assert [c["by"] for c in calls] == [executor.BY_WATCH]
        assert executor.BY_WATCH != executor.BY_JENNY


class TestInChat:
    @pytest.mark.parametrize("setup", ["missing", "trashed", "broken", "no_folder"])
    async def test_without_notes_the_chat_has_it_and_the_card(
        self, workspace: Path, replies, setup: str,
    ):
        if setup == "trashed":
            _install_notes(workspace, trashed=True)
        elif setup == "broken":
            _install_notes(workspace, manifest="{not json")
        elif setup == "no_folder":
            _install_notes(workspace)
            (workspace / "apps" / "note" / "app.json").unlink()
            (workspace / "apps" / "note").rmdir()
        chat = _Chat()

        out = await wn.take_note(workspace, "comprare il latte", "nodo/1",
                                 say_in_chat=chat, now=NOW)

        assert out == wn.IN_CHAT
        ((chat_id, content),) = chat.said
        assert chat_id == main_place(workspace).chat_id
        assert "«comprare il latte»" in content
        # La riga da sola che la casa disegna come scheda con Installa.
        assert "\n[" in content and content.rstrip().endswith("](jenny://store/jenny.note)")
        assert replies == [(say("wear_note.in_chat_watch"), "nodo/1")]
        assert _records(workspace) == []

    async def test_a_refused_write_falls_back_to_the_chat(
        self, workspace: Path, replies, monkeypatch: pytest.MonkeyPatch,
    ):
        """Un'app Note di un'altra versione, che non accetta il record: la nota non
        si perde."""
        manifest = {"format": 3, "name": "Notes", "description": "Notes",
                    "data": {"notes": {**NOTES_COLLECTION, "required": [
                        *NOTES_COLLECTION["required"], "colour"],
                        "fields": {**NOTES_COLLECTION["fields"],
                                   "colour": {"type": "string"}}}}}
        _install_notes(workspace, manifest=manifest)
        chat = _Chat()
        out = await wn.take_note(workspace, "comprare il latte", "nodo/1",
                                 say_in_chat=chat, now=NOW)
        assert out == wn.IN_CHAT
        assert len(chat.said) == 1
        assert _records(workspace) == []


def test_both_languages_have_the_phrases():
    for key in ("wear_note.saved", "wear_note.in_chat_watch"):
        assert say(key, "it") != say(key, "en")
    for lang in ("it", "en"):
        assert "jenny://store/jenny.note" in say("wear_note.in_chat", lang, text="x")
