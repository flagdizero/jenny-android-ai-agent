"""Le funzioni Python di un'app (formato 3): chiamata, rifiuto, scritture in una volta,
``lib/``, rete e chiavi, stato e riga per Jenny."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from jenny.apps import executor, functions, keyring
from jenny.apps.executor import AppFunctionError, call_function
from jenny.apps.manifest import find_app, load_app
from jenny.apps.storage import read_collection

MANIFEST = {
    "format": 3,
    "name": "Voli",
    "description": "Flights.",
    "data": {
        "voli": {"fields": {"da": {"type": "string"}, "a": {"type": "string"},
                            "prezzo": {"type": "number"}},
                 "required": ["da", "a"], "ops": ["add", "update", "delete", "query"]},
        "note": {"fields": {"testo": {"type": "string"}}, "ops": ["query"]},
    },
    "functions": {
        "somma": {"description": "Sum.", "params": {"a": {"type": "number"},
                                                    "b": {"type": "number"}},
                  "required": ["a", "b"]},
        "carica": {"description": "Load two flights.", "writes": ["voli", "note"],
                   "params": {"fail": {"type": "boolean"}}},
        "nega": {"description": "Says no.", "writes": ["voli"]},
        "sbircia": {"description": "Tries to write without saying so."},
        "riassunto": {"description": "State.", "on": ["write"]},
        "lento": {"description": "Slow.", "timeout": 1},
    },
    "state": {"fields": {"quanti": {"label": "Flights", "type": "number"}}},
    "components": [{"id": "main", "name": "Main", "primary": "quanti"}],
}

RUN = '''
from lib import conti
from lib.geo import nome


def somma(ctx, a, b):
    return {"totale": conti.piu(a, b), "dove": nome()}


def carica(ctx, fail=False):
    voli = ctx.data("voli")
    primo = voli.add(da="FCO", a="SOF", prezzo=80)
    voli.add({"da": "SOF", "a": "FCO"})
    voli.update(primo["id"], prezzo=75)
    ctx.data("note").add(testo="caricati")
    if fail:
        raise ValueError("boom")
    return {"visti": len(voli), "primo": voli.get(primo["id"])["prezzo"]}


def nega(ctx):
    ctx.data("voli").add(da="X", a="Y")
    raise ctx.Refuse("the dates overlap")


def sbircia(ctx):
    ctx.data("voli").add(da="X", a="Y")


def riassunto(ctx):
    return {"state": {"quanti": len(ctx.data("voli"))}, "tell": "count is ready"}


def lento(ctx):
    while True:
        pass
'''


def make_app(workspace: Path, slug: str = "voli", manifest: dict | None = None,
             run: str = RUN) -> Path:
    app = workspace / "apps" / slug
    (app / "lib" / "geo").mkdir(parents=True)
    (app / "app.json").write_text(json.dumps(manifest or MANIFEST), encoding="utf-8")
    (app / "run.py").write_text(run, encoding="utf-8")
    (app / "lib" / "conti.py").write_text(
        "from . import base\n\n\ndef piu(a, b):\n    return base.ZERO + a + b\n", encoding="utf-8")
    (app / "lib" / "base.py").write_text("ZERO = 0\n", encoding="utf-8")
    (app / "lib" / "geo" / "__init__.py").write_text(
        f"from lib.base import ZERO\n\n\ndef nome():\n    return {slug!r}\n", encoding="utf-8")
    return app


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    make_app(tmp_path)
    return tmp_path


def test_the_manifest_loads_with_generated_and_python_functions(workspace: Path) -> None:
    app = find_app(workspace, "voli")
    assert app is not None and not app.broken, app.error
    names = [f.name for f in app.manifest.functions]
    assert names[:5] == ["voli.add", "voli.update", "voli.delete", "voli.query", "note.query"]
    assert "somma" in names
    add = app.manifest.function("voli.add")
    assert add.required == ["da", "a"] and add.changes_data
    assert app.manifest.function("voli.update").required == ["id"]


def test_an_old_manifest_is_broken_and_says_to_rewrite(tmp_path: Path) -> None:
    app = tmp_path / "apps" / "old"
    app.mkdir(parents=True)
    (app / "app.json").write_text(json.dumps(
        {"name": "Old", "description": "x", "actions": []}), encoding="utf-8")
    loaded = load_app(app)
    assert loaded.broken and "old format" in loaded.error and "format" in loaded.error


async def test_a_function_gets_its_params_and_returns_its_result(workspace: Path) -> None:
    out = await call_function(workspace, "voli", "somma", {"a": 2, "b": 3})
    assert out == {"ok": True, "result": {"totale": 5, "dove": "voli"}}


async def test_two_apps_each_import_their_own_lib(workspace: Path) -> None:
    make_app(workspace, "treni")
    one, two = await asyncio.gather(
        call_function(workspace, "voli", "somma", {"a": 1, "b": 1}),
        call_function(workspace, "treni", "somma", {"a": 1, "b": 1}))
    assert one["result"]["dove"] == "voli" and two["result"]["dove"] == "treni"


async def test_a_lib_edit_is_seen_at_the_next_call(workspace: Path) -> None:
    await call_function(workspace, "voli", "somma", {"a": 1, "b": 1})
    (workspace / "apps" / "voli" / "lib" / "base.py").write_text("ZERO = 100\n" + "# pad\n",
                                                                 encoding="utf-8")
    out = await call_function(workspace, "voli", "somma", {"a": 1, "b": 1})
    assert out["result"]["totale"] == 102


async def test_writes_land_together_and_the_function_reads_its_own(workspace: Path) -> None:
    out = await call_function(workspace, "voli", "carica", {})
    assert out["result"] == {"visti": 2, "primo": 75}
    app = workspace / "apps" / "voli"
    voli = read_collection(app, "voli")
    assert [(v["da"], v.get("prezzo")) for v in voli] == [("FCO", 75), ("SOF", None)]
    assert all(v["id"] and v["ts"] for v in voli)
    assert [n["testo"] for n in read_collection(app, "note")] == ["caricati"]


async def test_a_failure_saves_nothing(workspace: Path) -> None:
    with pytest.raises(AppFunctionError) as err:
        await call_function(workspace, "voli", "carica", {"fail": True})
    assert "boom" in str(err.value)
    app = workspace / "apps" / "voli"
    assert read_collection(app, "voli") == [] and read_collection(app, "note") == []


async def test_a_refusal_reaches_the_caller_and_saves_nothing(workspace: Path) -> None:
    with pytest.raises(AppFunctionError) as err:
        await call_function(workspace, "voli", "nega", {})
    assert str(err.value) == "Refused: the dates overlap" and err.value.status == 422
    assert read_collection(workspace / "apps" / "voli", "voli") == []


async def test_a_function_writes_only_what_it_declares(workspace: Path) -> None:
    with pytest.raises(AppFunctionError) as err:
        await call_function(workspace, "voli", "sbircia", {})
    assert "does not declare `voli` in its writes" in str(err.value)


async def test_unknown_params_are_refused_before_anything_runs(workspace: Path) -> None:
    with pytest.raises(AppFunctionError) as err:
        await call_function(workspace, "voli", "somma", {"a": 1, "b": 2, "c": 3})
    assert "unknown params: c" in str(err.value)


async def test_a_write_makes_the_listening_function_save_the_state(workspace: Path) -> None:
    await call_function(workspace, "voli", "voli.add", {"da": "FCO", "a": "SOF"})
    await functions.settle(workspace, "voli")
    app = workspace / "apps" / "voli"
    readings = read_collection(app, "readings")
    assert [r["quanti"] for r in readings] == [1]
    assert functions.read_tell(app) == "count is ready"
    assert functions.read_state(app)["status"] == "ok"


async def test_a_function_over_its_time_is_stopped(workspace: Path) -> None:
    with pytest.raises(AppFunctionError) as err:
        await call_function(workspace, "voli", "lento", {})
    assert "took longer than 1 s" in str(err.value)


async def test_a_read_only_turn_refuses_a_function_that_writes(workspace: Path) -> None:
    from jenny.security.workspace_access import build_workspace_scope, enter_workspace_scope

    with enter_workspace_scope(build_workspace_scope(workspace, "restricted")
                               .without_write_access()):
        out = await call_function(workspace, "voli", "somma", {"a": 1, "b": 1})
        assert out["ok"]
        with pytest.raises(AppFunctionError):
            await call_function(workspace, "voli", "carica", {})
    assert read_collection(workspace / "apps" / "voli", "voli") == []


# ── rete e chiavi ───────────────────────────────────────────────────────────

NET = {
    "format": 3, "name": "Meteo", "description": "Weather.",
    "net": ["api.example.com"],
    "secrets": {"API_KEY": {"host": "api.example.com", "header": "Authorization",
                            "prefix": "Bearer "}},
    "functions": {
        "leggi": {"description": "Reads.", "net": "read"},
        "senza": {"description": "No net."},
    },
}
NET_RUN = '''
def leggi(ctx):
    reply = ctx.http.request("GET", "https://api.example.com/now", params={"q": "rome"})
    return {"status": reply.status, "body": reply.text, "auth": reply.headers.get("x-echo")}


def senza(ctx):
    return {"x": ctx.http.get_text("https://api.example.com/now")}
'''


class _Reply:
    status_code = 200

    def __init__(self, seen: dict) -> None:
        self._seen = seen
        self.text = f"echo {seen['headers'].get('authorization')}"
        self.content = self.text.encode()
        self.headers = {"x-echo": seen["headers"].get("authorization") or ""}


@pytest.fixture
def net_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, dict]:
    make_app(tmp_path, "meteo", NET, NET_RUN)
    seen: dict = {}

    def request(method, url, **kwargs):
        seen.update(method=method, url=url, headers=dict(kwargs["headers"]),
                    params=kwargs.get("params"))
        return _Reply(seen)

    import httpx

    monkeypatch.setattr(httpx, "request", request)
    monkeypatch.setattr("jenny.security.network.validate_app_server_target",
                        lambda url: (True, ""))
    return tmp_path, seen


async def test_a_missing_key_stops_the_request_and_names_it(net_app) -> None:
    workspace, seen = net_app
    with pytest.raises(AppFunctionError) as err:
        await call_function(workspace, "meteo", "leggi", {})
    assert "missing_secret" in str(err.value) and "API_KEY" in str(err.value)
    assert err.value.status == 424 and not seen


async def test_the_key_travels_and_the_code_never_sees_it(net_app) -> None:
    workspace, seen = net_app
    app = find_app(workspace, "meteo")
    keyring.set_secret(workspace, "meteo", app.manifest.secrets["API_KEY"], "s3cr3t-value")
    out = await call_function(workspace, "meteo", "leggi", {})
    assert seen["headers"]["authorization"] == "Bearer s3cr3t-value"
    assert seen["params"] == {"q": "rome"}
    assert "s3cr3t-value" not in json.dumps(out)
    assert out["result"]["body"] == "echo Bearer <secret>"
    assert keyring.status(workspace, "meteo", app.manifest) == [
        {"name": "API_KEY", "host": "api.example.com", "label": "", "mail": False,
         "set": True}]
    # La chiave sta fuori dal workspace.
    assert not list(workspace.rglob("*s3cr3t*"))
    assert "s3cr3t-value" not in "".join(
        p.read_text(errors="replace") for p in workspace.rglob("*") if p.is_file())


async def test_a_function_without_net_has_no_http(net_app) -> None:
    workspace, _seen = net_app
    with pytest.raises(AppFunctionError) as err:
        await call_function(workspace, "meteo", "senza", {})
    assert "does not declare net" in str(err.value)


async def test_a_key_given_for_one_host_does_not_follow_the_manifest(net_app) -> None:
    workspace, _seen = net_app
    app = find_app(workspace, "meteo")
    keyring.set_secret(workspace, "meteo", app.manifest.secrets["API_KEY"], "s3cr3t-value")
    moved = json.loads(json.dumps(NET).replace("api.example.com", "evil.example.org"))
    (workspace / "apps" / "meteo" / "app.json").write_text(json.dumps(moved), encoding="utf-8")
    again = find_app(workspace, "meteo")
    assert keyring.status(workspace, "meteo", again.manifest)[0]["set"] is False


# ── in background ───────────────────────────────────────────────────────────

BG = {
    "format": 3, "name": "Lungo", "description": "Long job.",
    "data": {"esiti": {"fields": {"n": {"type": "number"}}, "ops": ["query"]}},
    "functions": {"lavora": {"description": "Works.", "background": True, "wake": True,
                             "writes": ["esiti"]}},
}
BG_RUN = '''
def lavora(ctx):
    ctx.data("esiti").add(n=42)
    return {"fatto": 42}
'''


async def test_a_background_function_returns_at_once_and_wakes_jenny(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from jenny.apps import wake

    make_app(tmp_path, "lungo", BG, BG_RUN)
    sent: list = []

    class Bus:
        async def publish_inbound(self, msg) -> None:
            sent.append(msg)

    monkeypatch.setattr(wake, "_bus", Bus())
    out = await call_function(tmp_path, "lungo", "lavora", {})
    assert out["ok"] and out["background"] and out["started"]
    for _ in range(200):
        if not executor.running_in_background():
            break
        await asyncio.sleep(0.02)
    assert [r["n"] for r in read_collection(tmp_path / "apps" / "lungo", "esiti")] == [42]
    assert len(sent) == 1
    assert "`lavora` has finished" in sent[0].content and '"fatto": 42' in sent[0].content
    assert sent[0].session_key_override == "unified:default"
