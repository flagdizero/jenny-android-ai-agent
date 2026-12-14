"""Leggere la posta lascia il lavoro «ha letto da fuori», e dice che era posta.

Una funzione d'app con ``"mail": "read"`` riporta testo scritto da chiunque, come
una pagina; ed è anche roba dell'utente. Il moderatore non legge la posta, ma legge
le fonti già lette (``Scene.outside``): ``mail:<slug>`` invece di ``app:<slug>`` gli
dice di guardare con più attenzione quel che il lavoro vuole mandare fuori dopo.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jenny.security.subagent_policy import (
    APP_HTTP_GET,
    APP_HTTP_SEND,
    SubagentRunPolicy,
    TurnTaint,
    app_action_kind,
    current_turn_taint,
    enter_subagent_policy,
    enter_turn_taint,
    policy_after_tool,
)

POSTA = {
    "format": 3, "name": "Posta", "description": "x",
    "secrets": {"MAILBOX": {"mail": True}},
    "data": {"visti": {"fields": {"uid": {"type": "string"}}}},
    "functions": {
        "cerca": {"description": "Search", "mail": "read"},
        "ricorda": {"description": "Search and keep the headers", "mail": "read",
                    "writes": ["visti"]},
        "conta": {"description": "Counts what it kept"},
    },
}
METEO = {
    "format": 3, "name": "Meteo", "description": "x", "net": ["api.example.com"],
    "functions": {"oggi": {"description": "Today", "net": "read"}},
}
RUN = {
    "posta": "def cerca(ctx):\n    return {}\n\n\ndef ricorda(ctx):\n    return {}\n\n\n"
             "def conta(ctx):\n    return {}\n",
    "meteo": "def oggi(ctx):\n    return {}\n",
}


@pytest.fixture
def ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "workspace"
    for slug, manifest in (("posta", POSTA), ("meteo", METEO)):
        app = root / "apps" / slug
        app.mkdir(parents=True)
        (app / "app.json").write_text(json.dumps(manifest), encoding="utf-8")
        (app / "run.py").write_text(RUN[slug], encoding="utf-8")
    monkeypatch.setattr("jenny.config.paths.get_workspace_path", lambda: root)
    return root


@pytest.mark.parametrize(("fn", "kind"), [
    ("cerca", APP_HTTP_GET),
    # Scrivere i propri dati non fa della lettura della posta un'uscita: quel che si
    # cerca va solo al server che l'utente ha scritto con la password.
    ("ricorda", APP_HTTP_GET),
    ("conta", "read"),
])
def test_what_a_mail_function_is(ws: Path, fn: str, kind: str) -> None:
    assert app_action_kind(ws, {"app": "posta", "fn": fn}) == kind


def test_an_http_read_that_writes_is_still_judged_as_sending(ws: Path) -> None:
    meteo = {**METEO, "data": {"giorni": {"fields": {"t": {"type": "string"}}}},
             "functions": {"oggi": {"description": "x", "net": "read", "writes": ["giorni"]}}}
    (ws / "apps" / "meteo" / "app.json").write_text(json.dumps(meteo), encoding="utf-8")
    assert app_action_kind(ws, {"app": "meteo", "fn": "oggi"}) == APP_HTTP_SEND


def test_a_helper_that_read_the_mail_says_so(ws: Path) -> None:
    policy = SubagentRunPolicy.for_run("t1", ws)
    with enter_subagent_policy(policy):
        policy_after_tool("use_app", {"app": "posta", "fn": "conta"})
        assert not policy.untrusted, "i dati dell'app sono dell'utente"
        policy_after_tool("use_app", {"app": "posta", "fn": "cerca"})
        policy_after_tool("use_app", {"app": "meteo", "fn": "oggi"})
    assert policy.untrusted
    assert policy.taint_sources() == ("mail:posta", "app:meteo")


def test_jennys_own_turn_that_read_the_mail_says_so(ws: Path) -> None:
    taint = TurnTaint()
    with enter_turn_taint(taint):
        policy_after_tool("use_app", {"app": "posta", "fn": "conta"})
        assert current_turn_taint() == ()
        policy_after_tool("use_app", {"app": "posta", "fn": "ricorda"})
        assert current_turn_taint() == ("mail:posta",)
