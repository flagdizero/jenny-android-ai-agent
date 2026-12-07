"""Tests for ``use_app``: every function of every Jenny App behind one tool."""

from __future__ import annotations

import json

from jenny.agent.tools.app_actions import AppToolsSyncer, UseAppTool
from jenny.agent.tools.registry import ToolRegistry
from jenny.apps.manifest import AppFunction, function_signature


def _write_note_app(workspace, slug="note", agent_md=False):
    app_dir = workspace / "apps" / slug
    app_dir.mkdir(parents=True)
    (app_dir / "app.json").write_text(json.dumps({
        "format": 3, "name": "Note", "description": "Note veloci",
        "data": {"notes": {
            "fields": {"testo": {"type": "string"}, "quando": {"type": "string"}},
            "required": ["testo"], "ops": ["add", "query", "delete"]}},
    }), encoding="utf-8")
    if agent_md:
        (app_dir / "AGENT.md").write_text("# Note\n", encoding="utf-8")
    return app_dir


def _tool(workspace) -> UseAppTool:
    registry = ToolRegistry()
    AppToolsSyncer(workspace).sync(registry)
    tool = registry.get("use_app")
    assert isinstance(tool, UseAppTool)
    return tool


class TestSignature:
    def test_required_then_optional(self):
        fn = AppFunction(name="add_todo", description="d", kind="py",
                         params={"due": {"type": "string"}, "text": {"type": "string"}},
                         required=["text"])
        assert function_signature(fn) == "add_todo(text, due?)"

    def test_the_data_functions_carry_their_own_params(self, tmp_path):
        from jenny.apps.manifest import load_app

        manifest = load_app(_write_note_app(tmp_path)).manifest
        assert function_signature(manifest.function("notes.delete")) == "notes.delete(id)"
        assert function_signature(manifest.function("notes.query")) == (
            "notes.query(testo?, quando?, limit?)")


class TestExecute:
    async def test_storage_round_trip(self, tmp_path):
        _write_note_app(tmp_path)
        outcome = await _tool(tmp_path).execute(app="note", fn="notes.add",
                                                args={"testo": "ciao"})
        assert outcome.ok is True
        result = json.loads(outcome.render())
        assert result["ok"] is True and result["record"]["testo"] == "ciao"
        assert "ciao" in (tmp_path / "apps" / "note" / "data" / "notes.jsonl").read_text()

    async def test_args_sent_as_json_text_are_read(self, tmp_path):
        _write_note_app(tmp_path)
        outcome = await _tool(tmp_path).execute(app="note", fn="notes.add",
                                                args='{"testo": "ciao"}')
        assert outcome.ok is True

    async def test_wrong_args_answer_with_the_real_schema(self, tmp_path):
        _write_note_app(tmp_path)
        outcome = await _tool(tmp_path).execute(app="note", fn="notes.add",
                                                args={"text": "ciao"})
        assert outcome.ok is False
        assert outcome.error is not None and outcome.error.code == "app_action"
        text = outcome.render()
        assert "notes.add(testo, quando?)" in text and '"testo"' in text

    async def test_only_the_app_describes_it(self, tmp_path):
        _write_note_app(tmp_path, agent_md=True)
        outcome = await _tool(tmp_path).execute(app="note")
        assert outcome.ok is True
        text = outcome.render()
        assert "`notes.add(testo, quando?)` (changes data)" in text
        assert "`notes.query(testo?, quando?, limit?)` (reads)" in text
        assert '"quando": {"type": "string"}' in text
        assert "apps/note/AGENT.md" in text

    async def test_an_unknown_app_lists_the_ones_there_are(self, tmp_path):
        _write_note_app(tmp_path)
        outcome = await _tool(tmp_path).execute(app="todo", fn="add")
        assert outcome.ok is False and "`note`" in outcome.render()

    async def test_an_unknown_function_lists_the_app_functions(self, tmp_path):
        _write_note_app(tmp_path)
        outcome = await _tool(tmp_path).execute(app="note", fn="add")
        assert outcome.ok is False and "`notes.add(testo, quando?)`" in outcome.render()

    async def test_a_read_only_turn_reads_and_does_not_write(self, tmp_path):
        from jenny.security.workspace_access import (
            READONLY_TOOL_REFUSAL,
            build_workspace_scope,
            enter_workspace_scope,
        )

        _write_note_app(tmp_path)
        tool = _tool(tmp_path)
        scope = build_workspace_scope(tmp_path, "restricted").without_write_access()
        with enter_workspace_scope(scope):
            write = await tool.execute(app="note", fn="notes.add", args={"testo": "x"})
            read = await tool.execute(app="note", fn="notes.query")
        assert write.ok is False and READONLY_TOOL_REFUSAL in write.render()
        assert read.ok is True

    async def test_storage_mutation_announces_data_changed_from_any_channel(self, tmp_path):
        """L'avviso va alla WebUI (``apps.notify``), non sul canale del turno: da
        un turno Telegram lo schermo aperto dell'app si rilegge lo stesso."""
        from jenny.agent.tools.context import (
            RequestContext,
            bind_request_context,
            reset_request_context,
        )
        from jenny.runtime import ui_events

        heard: list[dict] = []

        async def note(event: dict) -> None:
            heard.append(event)

        _write_note_app(tmp_path)
        tool = _tool(tmp_path)
        ui_events.set_publisher(note)
        req = bind_request_context(RequestContext(channel="telegram", chat_id="42",
                                                  session_key="unified:default"))
        try:
            await tool.execute(app="note", fn="notes.add", args={"testo": "ciao"})
            await tool.execute(app="note", fn="notes.query")
        finally:
            reset_request_context(req)
            ui_events.set_publisher(None)
        assert heard == [{"_app_data_changed": True, "app_slug": "note"}]


async def test_an_app_with_data_per_notebook_uses_the_turns_notebook(tmp_path, monkeypatch):
    """Il quaderno lo mette il turno: Jenny non lo passa, i dati finiscono nel quaderno, e
    dalla chat personale è rifiutato."""
    from types import SimpleNamespace

    from jenny.board.place import place_app

    app_dir = tmp_path / "apps" / "corso"
    app_dir.mkdir(parents=True)
    (app_dir / "app.json").write_text(json.dumps({
        "format": 3, "name": "Corso", "description": "Un corso", "lives": "notebook",
        "data": {"trials": {"fields": {"n": {"type": "integer"}}, "required": ["n"],
                            "ops": ["add"]}}}), encoding="utf-8")
    root = tmp_path / "wikis" / "tedesco"
    (root / "wiki").mkdir(parents=True)
    place_app(root, "corso", workspace=tmp_path)
    tool = _tool(tmp_path)

    monkeypatch.setattr("jenny.security.workspace_access.current_place",
                        lambda: SimpleNamespace(name="tedesco", is_main=False))
    monkeypatch.setattr("jenny.apps.permissions.write_refusal", lambda app_dir: None)
    done = await tool.execute(app="corso", fn="trials.add", args={"n": 1})
    assert done.ok, done.content
    assert (root / "apps" / "corso" / "data" / "trials.jsonl").is_file()
    monkeypatch.setattr("jenny.security.workspace_access.current_place", lambda: None)
    refused = await tool.execute(app="corso", fn="trials.add", args={"n": 1})
    assert not refused.ok and "lives in a notebook" in refused.content


async def test_the_old_name_of_the_parameter_is_refused_not_guessed(tmp_path):
    """Le regole di sicurezza giudicano ``fn``: una chiamata con ``action`` capita lo
    stesso passerebbe senza giudizio. Si rifiuta, dicendo come rifarla."""
    _write_note_app(tmp_path)
    outcome = await _tool(tmp_path).execute(app="note", action="notes.add",
                                            args={"testo": "ciao"})
    assert outcome.ok is False and 'fn="notes.add"' in outcome.render()
    assert not (tmp_path / "apps" / "note" / "data" / "notes.jsonl").exists()
