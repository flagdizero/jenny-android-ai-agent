"""Le app Android nascoste dal cassetto: ``config.home.hiddenApps``.

Si scrivono col comando ``home.apps.hide``, un'app per volta, e arrivano al
cassetto nella stessa risposta della lista delle app (``hidden`` accanto ad
``apps``). Il banco difende tre cose:

1. la scrittura passa da ``store.mutate`` e legge l'elenco dentro il lock, cosi'
   due tocchi su due app non si cancellano a vicenda;
2. i rifiuti arrivano come ``bad_request``, non come ``internal``;
3. un elenco storto nel file costa la voce storta, non l'intero ``config.json``.
"""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from websockets.http11 import Headers
from websockets.http11 import Request as WsRequest

from jenny.config.schema import MAX_HIDDEN_APPS, HomeConfig
from jenny.webui.commands import CommandError, dispatch_command
from jenny.webui.ws_http import GatewayHTTPHandler

_AUTH_SECRET = "test-secret"


@pytest.fixture()
def env(tmp_path: Path, monkeypatch):
    """Un ``config.json`` vero su tmp_path, e l'handler HTTP completo."""
    workspace = tmp_path / "workspace"
    workspace.mkdir(parents=True)
    path = workspace / "config.json"

    from jenny.config import paths as paths_mod
    from jenny.config.loader import save_config
    from jenny.config.schema import Config
    from jenny.runtime.context import get_runtime_context

    save_config(Config(), path)
    monkeypatch.setattr(paths_mod, "get_workspace_path", lambda: workspace)
    monkeypatch.setattr(get_runtime_context(), "config_path", path)

    handler = GatewayHTTPHandler(
        config=SimpleNamespace(
            workspace=SimpleNamespace(enabled=True),
            wiki=SimpleNamespace(enabled=True, wikis_dir="wikis"),
            token_issue_secret=_AUTH_SECRET,
            verbose=False,
        ),
        session_manager=None,
        runtime_model_name=lambda: "test-model",
        bus=MagicMock(),
        media=MagicMock(),
        workspaces=MagicMock(),
    )
    ctx = SimpleNamespace(get_workspace_root=lambda: workspace)
    return SimpleNamespace(handler=handler, config_path=path, ctx=ctx)


async def _hide(env, package, hidden=True) -> dict:
    return await dispatch_command(env.ctx, "home.apps.hide", {"package": package, "hidden": hidden})


def _on_disk(env) -> list:
    return json.loads(env.config_path.read_text(encoding="utf-8"))["home"].get("hiddenApps", [])


async def _app_list(env) -> dict:
    token = urllib.parse.quote(_AUTH_SECRET)
    req = WsRequest(path=f"/api/webui/android-apps?token={token}", headers=Headers())
    response = await env.handler._handle_webui_android_apps(req)
    return json.loads(response.body.decode("utf-8"))


# ── Il comando ──────────────────────────────────────────────────────────────


def test_the_write_is_a_registered_command() -> None:
    from jenny.webui.commands import COMMANDS, home_apps_hide

    assert COMMANDS["home.apps.hide"] is home_apps_hide


async def test_hiding_and_putting_back(env) -> None:
    assert await _hide(env, "com.example.social") == {"ok": True, "hidden": ["com.example.social"]}
    assert _on_disk(env) == ["com.example.social"]
    assert await _hide(env, "com.example.social", hidden=False) == {"ok": True, "hidden": []}
    assert _on_disk(env) == []


async def test_a_second_app_does_not_erase_the_first(env) -> None:
    await _hide(env, "com.example.one")
    await _hide(env, "com.example.two")
    assert _on_disk(env) == ["com.example.one", "com.example.two"]


async def test_hiding_twice_does_not_rewrite_the_file(env) -> None:
    await _hide(env, "com.example.one")
    before = env.config_path.stat().st_mtime_ns
    assert await _hide(env, "com.example.one") == {"ok": True, "hidden": ["com.example.one"]}
    assert env.config_path.stat().st_mtime_ns == before


async def test_the_write_goes_through_the_funnel(env, monkeypatch) -> None:
    from jenny.config import store as store_mod

    steps: list[str] = []
    real = store_mod.mutate

    async def _spy(fn):
        steps.append("mutate")
        return await real(fn)

    monkeypatch.setattr(store_mod, "mutate", _spy)
    await _hide(env, "com.example.one")
    assert steps == ["mutate"]


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"package": ""},
        {"package": "not a package"},
        {"package": "nodots"},
        {"package": 42},
        {"package": "com.example.one", "hidden": "yes"},
    ],
)
async def test_a_bad_request_is_refused_before_writing(env, params) -> None:
    with pytest.raises(CommandError) as err:
        await dispatch_command(env.ctx, "home.apps.hide", params)
    assert err.value.code == "bad_request"
    assert _on_disk(env) == []


async def test_the_cap_is_a_bad_request_not_an_internal_error(env) -> None:
    from jenny.config import store

    full = [f"com.example.a{i}" for i in range(MAX_HIDDEN_APPS)]

    def _fill(config) -> bool:
        config.home.hidden_apps = list(full)
        return True

    await store.mutate(_fill)
    with pytest.raises(CommandError) as err:
        await _hide(env, "com.example.one_more")
    assert err.value.code == "bad_request"
    assert len(_on_disk(env)) == MAX_HIDDEN_APPS


# ── La lettura ──────────────────────────────────────────────────────────────


async def test_the_hidden_list_travels_with_the_apps(env) -> None:
    """Senza contesto Android la lista delle app e' vuota, ma le nascoste ci
    sono lo stesso: il cassetto le riceve nella stessa risposta."""
    await _hide(env, "com.example.one")
    body = await _app_list(env)
    assert body["apps"] == []
    assert body["hidden"] == ["com.example.one"]


# ── Il file ─────────────────────────────────────────────────────────────────


def test_a_crooked_list_costs_the_entry_not_the_file() -> None:
    home = HomeConfig.model_validate(
        {"hiddenApps": ["com.ok.one", "com.ok.one", "bad entry", 7, None, "org.ok.two"]}
    )
    assert home.hidden_apps == ["com.ok.one", "org.ok.two"]
    assert HomeConfig.model_validate({"hiddenApps": "com.not.a.list"}).hidden_apps == []


def test_the_list_is_capped_on_read() -> None:
    many = [f"com.example.a{i}" for i in range(MAX_HIDDEN_APPS + 20)]
    assert len(HomeConfig.model_validate({"hiddenApps": many}).hidden_apps) == MAX_HIDDEN_APPS
