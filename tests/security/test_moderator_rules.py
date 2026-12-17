"""Le regole «Sblocca sempre» (``jenny/security/moderator_rules.py``): l'ampiezza
che decide il codice, cosa copre una regola e cosa no, e l'archivio."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from jenny import db
from jenny.security import moderator_rules as rules
from jenny.security.actions import Action, web_actions
from jenny.utils.locations import runtime_root_for


@pytest.fixture(autouse=True)
def _italian(monkeypatch):
    monkeypatch.setattr("jenny.runtime.user_text.current_language", lambda: "it")


@pytest.fixture
def store(tmp_path):
    ws = tmp_path / "workspace"
    ws.mkdir()
    bound = rules.bind(ws)
    assert bound is not None
    yield bound
    rules.unbind()
    db.forget(runtime_root_for(ws), db.STATE)


def _get(url: str, tool: str = "web_fetch") -> Action:
    return web_actions(tool, url, verb="GET")[0]


def _code(url: str, method: str) -> Action:
    from urllib.parse import urlsplit

    return Action(tool="python_exec", kind="web", target=urlsplit(url).hostname or "",
                  detail=url, verb=method)


def _socket(host: str, port: int) -> Action:
    return Action(tool="python_exec", kind="web", target=host, detail=f"{host}:{port}")


def _ssh(command: str, host: str = "hps") -> Action:
    return Action(tool="ssh_exec", kind="ssh", target=host, detail=f"{host}: {command}",
                  names=(host,), verb=rules.command_verb(command))


# ── l'ampiezza ─────────────────────────────────────────────────────────────


def test_a_read_gives_the_whole_server_read_only() -> None:
    (rule,) = rules.propose([_get("https://waha.casa.example/api/default/chats/123?x=1")])
    assert (rule.kind, rule.target, rule.scope, rule.verb) == (
        "web", "waha.casa.example", "/", "GET")
    assert rule.rule == "GET waha.casa.example/…"
    assert rule.label == "Leggere da un sito"


def test_the_waha_case_one_rule_covers_the_other_branch_of_the_api() -> None:
    # Il Motorola, 17/12/2026: fermato su /api/sessions/<id>, poi le chiamate
    # vanno a /api/<id>/chats/… — un prefisso di percorso le lasciava fuori.
    (rule,) = rules.propose([_code("http://100.124.67.77:8097/api/sessions/s_01", "GET")])
    assert rule.target == "100.124.67.77:8097"
    assert rules.covers(rule, _code(
        "http://100.124.67.77:8097/api/s_01/chats/39333%40c.us/messages?limit=100", "GET"))
    assert not rules.covers(rule, _code("http://100.124.67.77:8097/api/sendText", "POST"))
    assert not rules.covers(rule, _code("http://100.124.67.77:3000/api/x", "GET"))


def test_several_addresses_give_one_rule_per_server() -> None:
    found = rules.propose([
        _get("https://api.example/v1/chats/1/messages"),
        _get("https://api.example/v2/other"),
        _get("https://other.example/a/b"),
    ])
    assert [(r.target, r.scope) for r in found] == [("api.example", "/"), ("other.example", "/")]


def test_a_write_has_no_rule() -> None:
    found = rules.propose([_code("https://api.example/v1/x", "GET"),
                           _code("https://api.example/v1/y", "POST")])
    assert [(r.verb, r.label) for r in found] == [("GET", "Leggere da un sito")]
    assert rules.propose([_code("https://api.example/v1/y", "POST")]) == []


def test_a_raw_socket_is_the_whole_server_and_says_so() -> None:
    (rule,) = rules.propose([_socket("db.example", 5432)])
    assert (rule.target, rule.scope, rule.verb) == ("db.example:5432", "", "")
    assert rule.label == "Collegarsi a un server intero"
    assert rules.covers(rule, _socket("db.example", 5432))
    assert not rules.covers(rule, _socket("db.example", 22))
    assert not rules.covers(rule, _code("https://db.example:5432/x", "GET"))


@pytest.mark.parametrize("action", [
    Action(tool="phone_do", kind="costly", target="Banca:Paga", detail="«Paga»"),
    Action(tool="browser_do", kind="page", target="x.example", detail="form"),
    Action(tool="my", kind="settings", target="tools.x", detail="x"),
    Action(tool="install_update", kind="update", target="Jenny", detail="Jenny"),
    Action(tool="app", kind="app_live", target="a:x.example", detail="a"),
    # La prova di una bozza: un host senza indirizzo né metodo.
    Action(tool="app", kind="web", target="x.example", detail="test run of the app draft a"),
])
def test_kinds_and_actions_without_a_rule(action) -> None:
    assert rules.propose([action]) == []


def test_ssh_is_the_server_and_the_first_word_of_a_simple_command() -> None:
    (rule,) = rules.propose([_ssh("docker ps -a")])
    assert (rule.target, rule.verb, rule.rule) == ("hps", "docker", "hps: docker …")
    assert rules.covers(rule, _ssh("docker logs web"))
    assert not rules.covers(rule, _ssh("docker ps; rm -rf ~"))
    assert not rules.covers(rule, _ssh("ls"))
    assert not rules.covers(rule, _ssh("docker ps", host="other"))


@pytest.mark.parametrize("command", [
    "ls && rm -rf ~", "cat a | sh", "echo $(id)", "ls > /etc/x", "sudo ls", "sh -c ls",
    "env X=1 ls", "FOO=1 ls", "python3 x.py", "",
])
def test_a_compound_or_wrapped_command_has_no_rule(command) -> None:
    assert rules.command_verb(command) == ""
    assert rules.propose([_ssh(command)]) == []


def test_an_app_and_an_app_function() -> None:
    app = Action(tool="phone_do", kind="app", target="com.whatsapp", label="WhatsApp")
    send = Action(tool="use_app", kind="app_send", target="mail.send", label="Mail: send")
    found = rules.propose([app, send, app])
    assert [(r.kind, r.target, r.rule) for r in found] == [
        ("app", "com.whatsapp", "WhatsApp (com.whatsapp)"),
        ("app_send", "mail.send", "Mail: send (mail.send)")]
    assert rules.covers(found[0], app)
    assert not rules.covers(found[0], Action(tool="phone_do", kind="app", target="com.x"))
    assert not rules.covers(found[1], Action(tool="use_app", kind="app_send", target="mail.read"))


# ── cosa copre ─────────────────────────────────────────────────────────────


def test_a_rule_covers_its_server_only() -> None:
    (rule,) = rules.propose([_get("https://h.example/api/chats/1")])
    assert rules.covers(rule, _get("https://h.example/"))
    assert rules.covers(rule, _get("https://www.h.example/admin/x"))
    assert not rules.covers(rule, _get("https://h.example:8443/api/chats/1"))
    assert not rules.covers(rule, _get("https://evil.h.example/api/chats/1"))
    assert not rules.covers(rule, _get("https://h.example.evil/api/chats/1"))


def test_an_old_rule_with_a_path_prefix_still_covers_whole_segments_only() -> None:
    # Le regole salvate prima del 17/12/2026 avevano un prefisso: vale ancora quello.
    rule = rules.Rule("web", "h.example", "/api/chats", "GET")
    assert rules.covers(rule, _get("https://h.example/api/chats/9/messages?all=1"))
    assert not rules.covers(rule, _get("https://h.example/api/chatsend"))
    assert not rules.covers(rule, _get("https://h.example/api/chats/../../admin"))
    assert not rules.covers(rule, _get("https://h.example/api/chats/%2e%2e/admin"))


def test_a_read_does_not_open_a_write() -> None:
    (rule,) = rules.propose([_code("https://h.example/api/x", "GET")])
    assert rules.covers(rule, _code("https://h.example/api/y", "GET"))
    assert rules.covers(rule, _get("https://h.example/api/z"))
    assert not rules.covers(rule, _code("https://h.example/api/y", "POST"))


# ── l'archivio ─────────────────────────────────────────────────────────────


def test_without_a_store_there_is_no_rule() -> None:
    rules.unbind()
    assert rules.match(_get("https://h.example/a/b")) is None
    assert rules.list_rules() == [] and rules.add([], "x") == []
    assert rules.remove(1) is False


def test_add_match_touch_remove(store, tmp_path) -> None:
    proposed = rules.propose([_get("https://h.example/api/chats/1")])
    (saved,) = rules.add(proposed, "unified:default")
    assert saved.id > 0 and saved.made_at > 0 and saved.uses == 0 and saved.used_at is None
    assert saved.made_in == "unified:default"
    # Una regola uguale non si raddoppia.
    assert [r.id for r in rules.add(proposed, "project:Piante")] == [saved.id]
    assert rules.match(_get("https://h.example/api/chats/7")).id == saved.id
    assert rules.match(_get("https://other.example/api/chats/7")) is None
    rules.touch(saved.id)
    rules.touch(saved.id)
    (used,) = rules.list_rules()
    assert used.uses == 2 and used.used_at is not None
    # Nel database, non solo in memoria.
    again = rules.RulesStore(tmp_path / "workspace")
    assert [(r.id, r.uses) for r in again.list_rules()] == [(saved.id, 2)]
    assert rules.remove(saved.id) is True
    assert rules.remove(saved.id) is False
    assert rules.match(_get("https://h.example/api/chats/7")) is None


def test_origin_is_a_line_of_the_code() -> None:
    assert rules.origin_text("unified:default") == "Dalla chat"
    assert rules.origin_text("project:Piante") == "Dal quaderno Piante"
    assert rules.origin_text("") == "Da un'altra conversazione"


def test_match_from_many_threads_while_rules_change(store) -> None:
    proposed = rules.propose([_get("https://h.example/a/b/c")])
    errors: list[BaseException] = []
    stop = threading.Event()

    def reader() -> None:
        try:
            while not stop.is_set():
                rules.match(_get("https://h.example/a/b/x"))
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=reader) for _ in range(4)]
    for t in threads:
        t.start()
    for _ in range(20):
        (rule,) = rules.add(proposed, "unified:default")
        rules.touch(rule.id)
        rules.remove(rule.id)
    stop.set()
    for t in threads:
        t.join()
    assert errors == []
    assert rules.list_rules() == []


def test_the_table_is_a_store_of_state_sqlite(store, tmp_path) -> None:
    database = db.database_for_workspace(Path(tmp_path / "workspace"), db.STATE)
    assert database.schema_version("moderator_rules") == 1
