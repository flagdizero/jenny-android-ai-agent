"""Il manifest di un'app nel formato 3: dati, funzioni, stato, rete e chiavi.

Caricare non solleva mai: un'app sbagliata torna rotta con un errore che si legge,
e ``scan_apps`` va avanti. Un manifest del formato di prima è rotto con un errore
che dice di riscriverlo.
"""

from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from jenny.apps.manifest import (
    OLD_FORMAT_ERROR,
    find_app,
    function_param_schema,
    function_signature,
    load_app,
    scan_apps,
)
from jenny.apps.summary_view import field_value, summary_view

NOW = datetime(2026, 10, 6, 12, 0, tzinfo=timezone.utc)

PIANTE = {
    "format": 3,
    "name": "Piante",
    "description": "Monitoraggio piante",
    "icon": "ti-plant",
    "data": {"cure": {"fields": {"pianta": {"type": "string"}, "nota": {"type": "string"}},
                      "required": ["pianta"],
                      "ops": {"add": "Annota una cura", "query": "Il registro"}}},
    "net": ["hub.example.com"],
    "secrets": {"HUB_TOKEN": {"host": "hub.example.com", "header": "Authorization",
                              "prefix": "Bearer "}},
    "functions": {
        "leggi": {"description": "Legge l'umidità", "net": "read", "every": 30},
        "annaffia": {"description": "Apre la valvola", "net": "send", "writes": ["cure"],
                     "params": {"pianta": {"type": "string"}, "secondi": {"type": "integer"}},
                     "required": ["pianta"], "timeout": 90},
    },
    "state": {"key": "pianta", "fields": {
        "pianta": {"label": "Pianta", "type": "text"},
        "umidita": {"label": "Umidità", "type": "number", "unit": "%", "min": 0, "max": 100}}},
    "components": [{"id": "main", "name": "Main", "params": {"pianta": {"type": "string"}}, "where": {"pianta": "$pianta"},
                "primary": "umidita", "alarm": {"field": "umidita", "op": "<", "value": 20}}],
}
RUN = "def leggi(ctx):\n    return {'state': []}\n\n\ndef annaffia(ctx, pianta, secondi=10):\n    return {}\n"


def _write(root: Path, slug: str, manifest: object, *, run: str | None = RUN,
           data: dict | None = None) -> Path:
    d = root / "apps" / slug
    d.mkdir(parents=True, exist_ok=True)
    (d / "app.json").write_text(
        manifest if isinstance(manifest, str) else json.dumps(manifest), encoding="utf-8")
    if run is not None:
        (d / "run.py").write_text(run, encoding="utf-8")
    for name, rows in (data or {}).items():
        (d / "data").mkdir(exist_ok=True)
        (d / "data" / f"{name}.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return d


def _with(path: tuple, value: object) -> dict:
    data = copy.deepcopy(PIANTE)
    node = data
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return data


def _error(tmp_path: Path, manifest: object, **kw) -> str:
    app = load_app(_write(tmp_path, "piante", manifest, **kw))
    assert app.broken and app.manifest is None
    return app.error


# ── carica ──────────────────────────────────────────────────────────────────


def test_a_whole_app_loads(tmp_path: Path) -> None:
    app = load_app(_write(tmp_path, "piante", PIANTE))
    assert not app.broken, app.error
    m = app.manifest
    assert (m.name, m.icon, m.lives) == ("Piante", "ti-plant", "general")
    assert [f.name for f in m.functions] == [
        "cure.add", "cure.query", "leggi", "annaffia", "state.query"]
    assert m.function("cure.add").description == "Annota una cura"
    assert m.net == ("hub.example.com",)
    assert m.secrets["HUB_TOKEN"].header == "Authorization"
    assert (m.state["primary"], m.state_key, m.state["alarm"]["value"]) == ("umidita", "pianta", 20)
    assert m.section.collection == "readings" and m.section.field == "umidita"


def test_what_each_function_is(tmp_path: Path) -> None:
    m = load_app(_write(tmp_path, "piante", PIANTE)).manifest
    leggi, annaffia = m.function("leggi"), m.function("annaffia")
    assert (leggi.net, leggi.sends, leggi.acts, leggi.every, leggi.unattended) == (
        True, False, False, 30, True)
    assert (annaffia.sends, annaffia.writes, annaffia.acts, annaffia.timeout_s) == (
        True, ("cure",), True, 90.0)
    assert m.function("cure.add").changes_data and not m.function("cure.query").changes_data
    assert function_signature(annaffia) == "annaffia(pianta, secondi?)"
    assert function_signature(m.function("cure.add")) == "cure.add(pianta, nota?)"


def test_the_ready_functions_get_their_params(tmp_path: Path) -> None:
    data = {"note": {"fields": {"testo": {"type": "string"}}, "required": ["testo"],
                     "ops": ["add", "set", "update", "delete", "query"]}}
    m = load_app(_write(tmp_path, "note", {"format": 3, "name": "N", "description": "d",
                                           "data": data}, run=None)).manifest
    schema = {f.op: function_param_schema(f) for f in m.functions}
    assert set(schema["add"]["properties"]) == {"testo"} and schema["add"]["required"] == ["testo"]
    assert schema["set"]["required"] == ["id", "testo"]
    assert schema["update"]["required"] == ["id"] and "testo" in schema["update"]["properties"]
    assert set(schema["delete"]["properties"]) == {"id"}
    assert schema["query"]["properties"]["limit"]["type"] == "integer"
    assert schema["query"]["required"] == [] and schema["query"]["additionalProperties"] is False


def test_a_display_only_app_declares_nothing(tmp_path: Path) -> None:
    app = load_app(_write(tmp_path, "orologio", {"format": 3, "name": "Orologio",
                                                 "description": "Che ore sono"}, run=None))
    assert not app.broken and app.manifest.functions == [] and app.manifest.section is None
    assert summary_view(tmp_path, app, {})["state"] == "no_section"


def test_an_external_view_is_its_server(tmp_path: Path) -> None:
    app = load_app(_write(tmp_path, "tv", {
        "format": 3, "name": "Remote", "description": "x",
        "server": {"baseUrl": "http://192.168.1.50:8091"}, "view": {"kind": "external"}},
        run=None))
    assert not app.broken, app.error
    assert (app.manifest.view_kind, app.manifest.server_base_url) == (
        "external", "http://192.168.1.50:8091")


# ── il formato di prima ─────────────────────────────────────────────────────


@pytest.mark.parametrize("old", [
    {"name": "Old", "description": "x", "actions": []},
    {"name": "Old", "description": "x"},
    {"format": 2, "name": "Old", "description": "x"},
])
def test_an_old_manifest_is_broken_and_says_to_rewrite_it(tmp_path: Path, old: dict) -> None:
    assert _error(tmp_path, old, run=None) == OLD_FORMAT_ERROR
    assert "format" in OLD_FORMAT_ERROR and "app tool" in OLD_FORMAT_ERROR


@pytest.mark.parametrize("gone", ["actions", "reader", "section"])
def test_the_old_blocks_are_named_when_refused(tmp_path: Path, gone: str) -> None:
    error = _error(tmp_path, {**PIANTE, gone: {}})
    assert f"'{gone}'" in error and "old format" in error


# ── errori che si leggono ───────────────────────────────────────────────────


@pytest.mark.parametrize("path, value, fragment", [
    (("name",), "", "'name' is required"),
    (("lives",), "everywhere", "'lives' must be one of"),
    (("data", "cure", "ops"), ["append"], "'ops' must list some of"),
    (("data", "cure", "required"), ["manca"], "subset of fields"),
    (("data", "cure", "fields"), {"id": {"type": "string"}}, "not usable"),
    (("data",), {"readings": {"ops": ["query"]}}, "where the state is kept"),
    (("data",), {"Bad Name": {"ops": []}}, "lowercase"),
    (("functions", "leggi", "description"), "", "'description' is required"),
    (("functions", "annaffia", "writes"), ["altro"], "not a collection in data"),
    (("functions", "annaffia", "required"), ["manca"], "subset of params"),
    (("functions", "annaffia", "timeout"), 601, "over the limit of 600"),
    (("functions", "leggi", "timeout"), 61, "runs by itself"),
    (("functions", "leggi", "required"), ["x"], "subset of params"),
    (("functions", "leggi", "on"), ["full_moon"], "unknown event 'full_moon'"),
    (("functions", "leggi", "net"), "maybe", "'net' must be false"),
    (("functions", "annaffia", "wake"), True, "'wake' is for a background function"),
    (("net",), ["https://hub.example.com/x"], "host names only"),
    (("net",), ["a.it", "b.it", "c.it", "d.it", "e.it"], "at most 4 hosts"),
    (("secrets", "HUB_TOKEN", "host"), "altro.example.com", "one of the hosts in net"),
    (("secrets", "HUB_TOKEN", "query"), "key", "exactly one of 'header', 'query' or 'mail'"),
    (("secrets",), {"hub_token": {"host": "hub.example.com", "header": "X"}}, "UPPER_CASE"),
    (("state", "key"), "umidita", "must name a text field"),
    (("state", "fields"), {}, "declare the fields"),
    (("view",), {"kind": "native"}, "view.kind must be one of"),
    (("view",), {"kind": "external"}, "requires a 'server.baseUrl'"),
    (("server",), {"baseUrl": "http://x.test"}, "only for view.kind 'external'"),
])
def test_a_bad_manifest_is_a_readable_error(tmp_path: Path, path, value, fragment) -> None:
    assert fragment in _error(tmp_path, _with(path, value))


def test_a_function_that_runs_by_itself_takes_no_required_params(tmp_path: Path) -> None:
    bad = _with(("functions", "leggi"), {
        "description": "x", "every": 30, "params": {"quale": {"type": "string"}},
        "required": ["quale"]})
    assert "cannot require params" in _error(tmp_path, bad)


def test_a_network_function_cannot_wake_jenny(tmp_path: Path) -> None:
    bad = _with(("functions", "annaffia"), {
        "description": "x", "net": "send", "background": True, "wake": True})
    assert "cannot wake Jenny" in _error(tmp_path, bad)


MAIL = {
    "format": 3, "name": "Posta", "description": "Reads the mail.",
    "secrets": {"MAILBOX": {"mail": True, "label": "Mailbox"}},
    "functions": {"cerca": {"description": "Search", "mail": "read"}},
}
MAIL_RUN = "def cerca(ctx):\n    return {}\n"


def test_an_app_that_reads_mail(tmp_path: Path) -> None:
    app = load_app(_write(tmp_path, "posta", MAIL, run=MAIL_RUN))
    assert not app.broken, app.error
    cerca = app.manifest.function("cerca")
    secret = app.manifest.secrets["MAILBOX"]
    assert secret.mail and secret.host == "" and secret.label == "Mailbox"
    assert app.manifest.mail_secret is secret
    assert app.manifest.mail and app.manifest.goes_out and not app.manifest.net
    assert cerca.mail and cerca.goes_out and not cerca.net and not cerca.sends


@pytest.mark.parametrize("change, fragment", [
    ({"mail": True}, "not a top-level key"),
    ({"secrets": {}}, "has no mail secret"),
    ({"net": ["api.example.com"]}, "cannot also declare hosts in 'net'"),
    ({"says": {"hi": "Hello."}, "lives": "notebook"}, "cannot have 'says'"),
    ({"functions": {"cerca": {"description": "x", "mail": True}}}, "false or \"read\""),
    ({"functions": {"cerca": {"description": "x", "mail": "send"}}}, "false or \"read\""),
    ({"functions": {"cerca": {"description": "x", "mail": "read", "background": True,
                              "wake": True}}}, "cannot wake Jenny"),
    ({"secrets": {"MAILBOX": {"mail": True, "host": "imap.example.com"}}},
     "has no 'host' or 'prefix'"),
    ({"secrets": {"MAILBOX": {"mail": True, "header": "X-Key"}}}, "exactly one of"),
    ({"secrets": {"MAILBOX": {"mail": "yes"}}}, "'mail' is true"),
    ({"secrets": {"A": {"mail": True}, "B": {"mail": True}}}, "at most one mail secret"),
])
def test_the_rules_of_an_app_that_reads_mail(tmp_path: Path, change: dict,
                                             fragment: str) -> None:
    app = load_app(_write(tmp_path, "posta", {**MAIL, **change}, run=MAIL_RUN))
    assert app.broken and fragment in app.error, app.error


def test_a_secret_has_exactly_one_use(tmp_path: Path) -> None:
    both = {**MAIL, "secrets": {}, "functions": {}, "net": ["api.example.com"]}
    both["secrets"] = {"KEY": {"host": "api.example.com", "header": "X-Key", "query": "k"}}
    assert "exactly one of 'header', 'query' or 'mail'" in _error(tmp_path, both, run=None)
    none = {**both, "secrets": {"KEY": {"host": "api.example.com"}}}
    assert "exactly one of 'header', 'query' or 'mail'" in _error(tmp_path, none, run=None)


def test_python_functions_need_run_py(tmp_path: Path) -> None:
    assert "run.py is missing" in _error(tmp_path, PIANTE, run=None)


def test_every_out_of_range_is_fixed_for_a_live_app_and_refused_for_a_draft(
        tmp_path: Path) -> None:
    d = _write(tmp_path, "piante", _with(("functions", "leggi", "every"), 5))
    assert load_app(d).manifest.function("leggi").every == 15
    assert "out of range" in load_app(d, strict=True).error


def test_malformed_json_a_missing_manifest_and_a_bad_slug_are_broken(tmp_path: Path) -> None:
    assert "invalid JSON" in _error(tmp_path, "{broken", run=None)
    empty = tmp_path / "apps" / "vuota"
    empty.mkdir(parents=True)
    assert load_app(empty).error == "app.json is missing"
    bad = load_app(_write(tmp_path, "Bad_Slug", PIANTE))
    assert bad.broken and "not a valid slug" in bad.error


# ── un tipo sbagliato non è un'eccezione ────────────────────────────────────

_WRONG = {
    "top level": ["not", "an", "object"],
    "data": _with(("data",), ["cure"]),
    "collection": _with(("data", "cure"), "cure"),
    "ops": _with(("data", "cure", "ops"), [["add"]]),
    "fields": _with(("data", "cure", "fields"), ["pianta"]),
    "data required": _with(("data", "cure", "required"), [{"x": 1}]),
    "functions": _with(("functions",), ["leggi"]),
    "function": _with(("functions", "leggi"), "def"),
    "params": _with(("functions", "annaffia", "params"), ["pianta"]),
    "required": _with(("functions", "annaffia", "required"), [{"x": 1}]),
    "writes": _with(("functions", "annaffia", "writes"), [["cure"]]),
    "on": _with(("functions", "leggi", "on"), [["turn"]]),
    "every": _with(("functions", "leggi", "every"), "spesso"),
    "net": _with(("net",), [["hub.example.com"]]),
    "secrets": _with(("secrets",), ["HUB_TOKEN"]),
    "secret": _with(("secrets", "HUB_TOKEN"), "token"),
    "state": _with(("state",), ["umidita"]),
    "view kind": _with(("view",), {"kind": ["external"]}),
    "components": _with(("components",), {"id": "main"}),
    "component": _with(("components",), [["umidita"]]),
}


@pytest.mark.parametrize("case", sorted(_WRONG))
def test_a_wrong_type_is_a_broken_app(tmp_path: Path, case: str) -> None:
    error = _error(tmp_path, _WRONG[case])
    assert error and "Traceback" not in error


def test_scan_apps_survives_every_broken_manifest(tmp_path: Path) -> None:
    for i, case in enumerate(sorted(_WRONG)):
        _write(tmp_path, f"app-{i}", _WRONG[case])
    _write(tmp_path, "buona", PIANTE)
    (tmp_path / "apps" / ".drafts").mkdir()
    (tmp_path / "apps" / "file.txt").write_text("x")
    apps = scan_apps(tmp_path)
    assert {a.slug: a.broken for a in apps}["buona"] is False
    assert sum(a.broken for a in apps) == len(_WRONG)
    assert find_app(tmp_path, "buona").manifest.name == "Piante"
    assert find_app(tmp_path, "manca") is None and scan_apps(tmp_path / "nowhere") == []


def test_scan_apps_never_raises_even_if_a_folder_cannot_be_read(tmp_path, monkeypatch) -> None:
    _write(tmp_path, "buona", PIANTE)

    def _refuse(self, *a, **k):
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "read_text", _refuse)
    assert [a.broken for a in scan_apps(tmp_path)] == [True]


# ── il riassunto ────────────────────────────────────────────────────────────

SPESA = {
    "format": 3, "name": "Spesa", "description": "Shopping list",
    "data": {"items": {"fields": {"what": {"type": "string"}, "done": {"type": "boolean"}},
                       "ops": ["add"]}},
    "components": [{"id": "main", "name": "Main", "collection": "items", "view": "list", "where": {"done": False},
        "label": "to buy", "columns": {"what": {"label": "What"}},
    }],
}


def test_a_list_summary_counts_and_shows_the_records(tmp_path: Path) -> None:
    app = load_app(_write(tmp_path, "spesa", SPESA, run=None, data={"items": [
        {"id": "1", "ts": "2026-10-06T09:00:00+00:00", "what": "latte", "done": False},
        {"id": "2", "ts": "2026-10-06T10:00:00+00:00", "what": "uova", "done": False},
        {"id": "3", "ts": "2026-10-06T08:00:00+00:00", "what": "pane", "done": True},
    ]}))
    assert not app.broken, app.error
    view = summary_view(tmp_path, app, {}, now=NOW)
    assert (view["value"], view["view"], view["aggregate"]) == (2, "list", "count")
    assert view["rows"] == [{"what": "uova"}, {"what": "latte"}]
    assert field_value(app, {}, "count", now=NOW) == (2, True)


def test_a_list_summary_needs_columns_and_counts(tmp_path: Path) -> None:
    bad = copy.deepcopy(SPESA)
    del bad["components"][0]["columns"]
    assert "columns" in load_app(_write(tmp_path, "spesa", bad, run=None)).error
    bad = copy.deepcopy(SPESA)
    bad["components"][0]["aggregate"] = "last"
    assert "count" in load_app(_write(tmp_path, "spesa2", bad, run=None)).error


def test_a_component_has_no_buttons(tmp_path: Path) -> None:
    """Fuori dall'app si legge e basta: un verbo, o un blocco coi tasti, è un errore che
    dice dove va il controllo."""
    bad = copy.deepcopy(SPESA)
    bad["components"][0]["verbs"] = ["items.add"]
    assert "screen" in load_app(_write(tmp_path, "spesa", bad, run=None)).error
    bad = copy.deepcopy(SPESA)
    bad["components"][0]["blocks"] = [{"kind": "counter", "items": []}]
    assert "control" in load_app(_write(tmp_path, "spesa2", bad, run=None)).error


def test_summary_is_from_before_components(tmp_path: Path) -> None:
    old = copy.deepcopy(SPESA)
    old["summary"] = old.pop("components")[0]
    assert "components" in load_app(_write(tmp_path, "spesa", old, run=None)).error


async def test_an_unchanged_state_moves_the_last_one_forward(tmp_path: Path) -> None:
    """Un sensore fermo letto ogni 15 minuti non riempie la collezione di copie."""
    from jenny.apps.functions import append_readings, read_readings

    d = _write(tmp_path, "piante", PIANTE)
    acero = {"pianta": "acerello", "umidita": 55}
    monstera = {"pianta": "monstera", "umidita": 17}
    await append_readings(d, [acero, monstera], key="pianta", now=NOW)
    later = NOW + timedelta(minutes=15)
    await append_readings(d, [dict(acero), {**monstera, "umidita": 16}], key="pianta", now=later)
    rows = read_readings(d)
    assert [(r["pianta"], r["umidita"]) for r in rows] == [
        ("acerello", 55), ("monstera", 17), ("monstera", 16)]
    # La copia non c'e', ma l'ora si': il dato resta fresco.
    assert rows[0]["ts"] == later.isoformat(timespec="seconds")
    assert rows[1]["ts"] == NOW.isoformat(timespec="seconds")
    await append_readings(d, [dict(acero)], key="pianta", now=later + timedelta(minutes=15))
    assert len(read_readings(d)) == 3


def test_a_name_per_language_is_read_by_the_user_in_theirs(tmp_path: Path, monkeypatch) -> None:
    """Il nome può essere una scritta per lingua: l'utente legge la sua, Jenny quella inglese;
    senza la sua lingua, quella di Jenny. Una scritta sola vale per tutti."""
    from jenny.board import place

    spec = {**copy.deepcopy(PIANTE), "name": {"it": "Viaggio", "en": "Trip"}}
    folder = _write(tmp_path, "viaggio", spec)
    manifest = load_app(folder).manifest
    assert manifest is not None and manifest.name == "Trip"
    assert [manifest.name_for(code) for code in ("it", "en", "fr", None)] == [
        "Viaggio", "Trip", "Trip", "Trip"]
    # La scheda sulla bacheca prende il nome nella lingua della casa.
    monkeypatch.setattr("jenny.runtime.user_text.current_language", lambda: "it")
    assert place.app_title(tmp_path, "viaggio") == "Viaggio"

    (folder / "app.json").write_text(json.dumps({**spec, "name": "Piante"}), encoding="utf-8")
    plain = load_app(folder).manifest
    assert plain is not None and plain.name_for("it") == plain.name == "Piante"

    (folder / "app.json").write_text(json.dumps({**spec, "name": {"IT": "x"}}), encoding="utf-8")
    assert "'name' is required" in (load_app(folder).error or "")
