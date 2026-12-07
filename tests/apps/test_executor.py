"""Tests for the one door functions are called through (resolve, validate, dispatch)."""

from __future__ import annotations

import json

import pytest

from jenny.apps.executor import AppFunctionError, call_function
from jenny.apps.manifest import find_app, function_param_schema

MANIFEST = {
    "format": 3,
    "name": "Note",
    "description": "Note veloci",
    "data": {"notes": {"fields": {"testo": {"type": "string"}}, "required": ["testo"],
                       "ops": ["add", "query", "update", "delete"]}},
}


def _write_app(workspace, manifest=MANIFEST):
    app_dir = workspace / "apps" / "note"
    app_dir.mkdir(parents=True)
    (app_dir / "app.json").write_text(json.dumps(manifest), encoding="utf-8")
    return app_dir


class TestResolveErrors:
    async def test_unknown_app_is_404(self, tmp_path):
        with pytest.raises(AppFunctionError) as exc:
            await call_function(tmp_path, "manca", "x", {})
        assert exc.value.status == 404

    async def test_unknown_action_is_404(self, tmp_path):
        _write_app(tmp_path)
        with pytest.raises(AppFunctionError) as exc:
            await call_function(tmp_path, "note", "nope", {})
        assert exc.value.status == 404
        assert "no function 'nope'" in str(exc.value)

    async def test_broken_app_is_409(self, tmp_path):
        app_dir = tmp_path / "apps" / "rotta"
        app_dir.mkdir(parents=True)
        (app_dir / "app.json").write_text("{broken", encoding="utf-8")
        with pytest.raises(AppFunctionError) as exc:
            await call_function(tmp_path, "rotta", "x", {})
        assert exc.value.status == 409
        assert "broken" in str(exc.value)


class TestParamValidation:
    async def test_missing_required_param_is_400(self, tmp_path):
        _write_app(tmp_path)
        with pytest.raises(AppFunctionError) as exc:
            await call_function(tmp_path, "note", "notes.add", {})
        assert exc.value.status == 400
        assert "testo" in str(exc.value)

    async def test_unknown_param_is_rejected(self, tmp_path):
        _write_app(tmp_path)
        with pytest.raises(AppFunctionError) as exc:
            await call_function(tmp_path, "note", "notes.add", {"testo": "x", "extra": 1})
        assert exc.value.status == 400
        assert "unknown params: extra" in str(exc.value)

    async def test_wrong_type_is_400(self, tmp_path):
        _write_app(tmp_path)
        with pytest.raises(AppFunctionError) as exc:
            await call_function(tmp_path, "note", "notes.add", {"testo": 7})
        assert exc.value.status == 400

    async def test_params_must_be_object(self, tmp_path):
        _write_app(tmp_path)
        with pytest.raises(AppFunctionError):
            await call_function(tmp_path, "note", "notes.add", ["not", "a", "dict"])


class TestReservedParams:
    def _actions(self, tmp_path):
        _write_app(tmp_path)
        app = find_app(tmp_path, "note")
        assert app is not None and app.manifest is not None
        return {a.name: a for a in app.manifest.functions}

    def test_update_delete_get_required_id(self, tmp_path):
        actions = self._actions(tmp_path)
        for name in ("notes.update", "notes.delete"):
            schema = function_param_schema(actions[name])
            assert schema["properties"]["id"]["type"] == "string"
            assert "id" in schema["required"]

    def test_query_gets_optional_limit(self, tmp_path):
        actions = self._actions(tmp_path)
        schema = function_param_schema(actions["notes.query"])
        assert schema["properties"]["limit"]["type"] == "integer"
        assert "limit" not in schema["required"]
        assert schema["additionalProperties"] is False

    def test_append_gets_no_injection(self, tmp_path):
        actions = self._actions(tmp_path)
        schema = function_param_schema(actions["notes.add"])
        assert set(schema["properties"]) == {"testo"}


class TestDispatch:
    async def test_storage_round_trip(self, tmp_path):
        _write_app(tmp_path)
        added = await call_function(tmp_path, "note", "notes.add", {"testo": "ciao"})
        assert added["ok"] is True and "ts" in added["record"]

        listed = await call_function(tmp_path, "note", "notes.query", {"limit": 5})
        assert [r["testo"] for r in listed["records"]] == ["ciao"]

        rid = added["record"]["id"]
        edited = await call_function(tmp_path, "note", "notes.update", {"id": rid, "testo": "no"})
        assert edited["record"]["testo"] == "no"

        deleted = await call_function(tmp_path, "note", "notes.delete", {"id": rid})
        assert deleted == {"ok": True, "deleted": rid}

    async def test_update_without_id_is_400(self, tmp_path):
        _write_app(tmp_path)
        with pytest.raises(AppFunctionError) as exc:
            await call_function(tmp_path, "note", "notes.update", {"testo": "x"})
        assert exc.value.status == 400
        assert "id" in str(exc.value)

    async def test_storage_error_status_propagates(self, tmp_path):
        _write_app(tmp_path)
        with pytest.raises(AppFunctionError) as exc:
            await call_function(tmp_path, "note", "notes.delete", {"id": "manca"})
        assert exc.value.status == 404


# ── un nome solo dove serve una lista di nomi ────────────────────────────────


def test_one_name_where_a_list_of_names_is_wanted_becomes_that_list() -> None:
    """Lo sbaglio più frequente di un modello con una funzione d'app non costa un giro;
    quel che potrebbe essere altro (due nomi con una virgola, un numero come testo)
    resta com'è, e il rifiuto lo dice."""
    from jenny.apps.executor import as_meant

    names = {"type": "array", "items": {"type": "string"}}
    schema = {"type": "object", "properties": {
        "where": names, "people": {"type": "number"},
        "days": {"type": "array", "items": {"type": "object", "properties": {"see": names}}}}}
    assert as_meant({"where": "Lisbon", "people": "2",
                     "days": [{"see": "Alfama"}, {"see": ["Belém"]}]}, schema) == \
        {"where": ["Lisbon"], "people": "2", "days": [{"see": ["Alfama"]}, {"see": ["Belém"]}]}
    assert as_meant({"where": "Tokyo, Kyoto"}, schema) == {"where": "Tokyo, Kyoto"}
    assert as_meant({"where": "  "}, schema) == {"where": "  "}
    assert as_meant({"where": 3, "other": "x"}, schema) == {"where": 3, "other": "x"}
