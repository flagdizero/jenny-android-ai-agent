"""Le strade della casa (``jenny/runtime/where.py``): vere, in un posto solo, e provate.

Tre cose tengono in piedi il modulo nel tempo:

- ogni chiave di ogni strada esiste nei due file i18n, ed è un'etichetta che il
  codice della casa disegna davvero;
- nessun testo di Jenny scrive una strada «Settings → …» a mano: passa da qui;
- «da quando vale» si dice solo dove un test lo prova, chiamando il comando vero.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from jenny.runtime import where
from jenny.runtime.user_text import say

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / "jenny" / "templates" / "ui"
LANGUAGES = ("en", "it")


def _i18n(language: str) -> dict:
    return json.loads((UI / "assets" / "i18n" / f"{language}.json").read_text(encoding="utf-8"))


def _get(tree: dict, key: str) -> object:
    node: object = tree
    for part in key.split("."):
        if not isinstance(node, dict):
            return None
        node = node.get(part)
    return node


# ── Le chiavi ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_key_of_every_path_is_a_label_in_both_languages(language: str) -> None:
    tree = _i18n(language)
    missing = [
        f"{switch}: {key}"
        for switch, item in where.SWITCHES.items()
        for key in item.path
        if not isinstance(_get(tree, key), str)
    ]
    assert not missing, missing


# I prefissi con cui i moduli della casa abbreviano le chiavi (``const t = …``).
_SHORTHANDS = ("home.workshopRoom.", "settings.location.", "settings.")


def test_every_label_of_every_path_is_drawn_by_the_house() -> None:
    """Una chiave che c'è nel file ma che nessuna pagina disegna è una strada finta."""
    code = "\n".join(
        p.read_text(encoding="utf-8")
        for p in (UI / "assets").rglob("*.js")
    )
    undrawn = []
    for switch, item in where.SWITCHES.items():
        for key in item.path:
            forms = [key] + [key[len(p):] for p in _SHORTHANDS if key.startswith(p)]
            if not any(f"'{form}'" in code for form in forms):
                undrawn.append(f"{switch}: {key}")
    assert not undrawn, undrawn


# ── Le strade ────────────────────────────────────────────────────────────────


def test_the_path_is_in_the_language_asked_for_and_quoted() -> None:
    assert where.path("home_network", language="en") == "«Settings → Workshop → Home network»"
    assert where.path("home_network", language="it") == "«Impostazioni → Officina → Rete di casa»"
    assert where.path("reminders", language="en", quoted=False) == "Settings → Reminders"


def test_without_a_language_the_path_follows_the_user(monkeypatch) -> None:
    monkeypatch.setattr("jenny.runtime.user_text.current_language", lambda: "it")
    assert where.path("ssh") == "«Impostazioni → Officina → Server SSH»"


def test_the_name_given_to_jenny_goes_into_the_path(monkeypatch) -> None:
    monkeypatch.setattr("jenny.runtime.user_text.current_bot_name", lambda: "Mia")
    assert where.path("web", language="en") == "«Settings → Workshop → Mia goes on the web»"
    assert where.path("location", language="it") == (
        "«Impostazioni → Mia → Condividi la mia posizione»"
    )


def test_an_unknown_language_falls_back_to_english() -> None:
    assert where.path("model", language="xx") == "«Settings → Who answers»"


def test_an_unknown_switch_is_a_programming_error() -> None:
    with pytest.raises(KeyError):
        where.path("no_such_switch")


@pytest.mark.parametrize("language,expected", [
    ("en", "«Settings → Who answers»"),
    ("it", "«Impostazioni → Chi risponde»"),
])
def test_user_text_fills_the_path_in_the_language_of_the_sentence(language, expected) -> None:
    assert expected in say("error.auth", language)
    assert "{where_" not in say("telegram.location_off", language)


# ── Niente strade scritte a mano ─────────────────────────────────────────────

# «Settings →» o «Impostazioni →» dentro un testo; non le Impostazioni di Android.
_HAND_WRITTEN = re.compile(r"(?<!Android )\b(Settings|Impostazioni) [→>]")


def _docstrings(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def _python_texts(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skip = _docstrings(tree)
    return [
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip
    ]


def test_no_text_writes_a_settings_path_by_hand() -> None:
    """Una strada scritta a mano è una strada che va alla deriva: passa da ``where``.

    Valgono le stringhe del codice (non i commenti né le docstring, che parlano a
    chi legge il codice) e i Markdown che legge il modello.
    """
    hits = []
    for package in ("jenny", "jenny_extensions"):
        for path in sorted((ROOT / package).rglob("*.py")):
            if path.name == "where.py" or "__pycache__" in path.parts:
                continue
            for line, text in _python_texts(path):
                if _HAND_WRITTEN.search(text):
                    hits.append(f"{path.relative_to(ROOT)}:{line}: {text[:80]!r}")
    for folder in ("templates/agent", "skills"):
        for path in sorted((ROOT / "jenny" / folder).rglob("*.md")):
            for line, text in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if _HAND_WRITTEN.search(text):
                    hits.append(f"{path.relative_to(ROOT)}:{line}: {text[:80]!r}")
    assert not hits, "\n".join(hits)


def test_the_docs_name_the_rows_as_the_house_does() -> None:
    """I nomi che la casa non usa più, o non ha mai usato, per le righe di ``where``.

    Il manuale è generato da ``docs/`` e Jenny lo legge: un nome vecchio lì lo
    ripete lei all'utente.
    """
    retired = (
        "Workshop → Web search",
        "Jenny → Location",
        "**Use the phone**",
    )
    hits = [
        f"{path.relative_to(ROOT)}: {word}"
        for path in sorted((ROOT / "docs").rglob("*.md"))
        for word in retired
        if word in path.read_text(encoding="utf-8")
    ]
    assert not hits, hits


# ── Da quando vale ───────────────────────────────────────────────────────────

# Gli interruttori il cui «da quando» è provato qui sotto. Uno nuovo in
# ``where.SWITCHES`` con ``applies`` e senza test fa fallire questo elenco.
_PROVEN = {"home_network", "web", "phone"}


def test_only_proven_switches_say_when_a_change_applies() -> None:
    claimed = {name for name, item in where.SWITCHES.items() if item.applies is not None}
    assert claimed == _PROVEN
    assert where.applies("ssh") is None


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    from jenny.config import store
    from jenny.config.loader import save_config
    from jenny.config.schema import Config
    from jenny.runtime.context import get_runtime_context
    from jenny.security import network

    path = tmp_path / "config.json"
    save_config(Config(), path)
    monkeypatch.setattr(get_runtime_context(), "config_path", path)
    store.reset_config_store_state()
    monkeypatch.setattr("jenny.channels.ws_remote.on_remote_listener", lambda: False)
    yield path
    network.configure_ssrf_whitelist([])


async def test_home_network_applies_at_once(config_file) -> None:
    """Aggiunto dalla casa, l'indirizzo passa nello stesso processo, senza riavvio."""
    from jenny.security.network import validate_url_target
    from jenny.webui.commands import dispatch_command

    assert where.SWITCHES["home_network"].applies == "now"
    assert validate_url_target("http://192.168.1.50/")[0] is False
    await dispatch_command(None, "network.add", {"address": "192.168.1.50", "name": "NAS"})
    assert validate_url_target("http://192.168.1.50/") == (True, "")


async def test_web_applies_to_the_chat_from_the_next_start(config_file) -> None:
    """Il comando lo dice alla casa: un cambio vuole un riavvio per la chat."""
    from jenny.webui.commands import dispatch_command

    assert where.SWITCHES["web"].applies == "chat_next_start"
    out = await dispatch_command(None, "network.web_access", {"enabled": False})
    assert out["requires_restart"] is True


async def test_phone_applies_at_once(config_file) -> None:
    """Il cancello legge il modo a ogni ``phone_do``, e gli strumenti ci sono sempre."""
    from types import SimpleNamespace

    from jenny.agent.tools.phone import PhoneDoTool
    from jenny.config.store import mutate
    from jenny.phone.consent import ConfigSettings

    assert where.SWITCHES["phone"].applies == "now"
    settings = ConfigSettings()
    before = settings.mode()

    def turn_off(config) -> None:
        config.tools.phone.mode = "off"

    await mutate(turn_off)
    assert before != "off" and settings.mode() == "off"
    ctx = SimpleNamespace(android_context=object(), config=SimpleNamespace())
    assert PhoneDoTool.enabled(ctx) is True
