"""Ogni strumento che fa qualcosa che non si annulla passa dal moderatore, o dice perché no.

``Tool.outside_undo`` è già l'inventario di quel che il registro dell'annulla
non rimette: un messaggio partito, una pagina aperta, un comando su un server.
Qui ogni strumento che lo dichiara deve dichiarare anche ``to_moderate`` (le
azioni che il moderatore guarda) oppure stare fra i liberi, con la ragione. Uno
strumento nuovo non classificato fa fallire il test.
"""

from __future__ import annotations

import importlib

from jenny.agent.tools.base import Tool
from jenny.agent.tools.loader import _HARDCODED_TOOL_MODULES

#: Non si annullano, ma non passano dal moderatore — e perché.
FREE: dict[str, str] = {
    "web_search": "va solo al motore di ricerca, con le parole della ricerca",
    "message": "arriva solo all'utente stesso",
    "peer_ask": "va a un'altra Jenny dell'utente, che ha il suo moderatore",
    "peer_line": "passa la linea a un'altra Jenny dell'utente, che ha il suo moderatore",
}


def _tool_classes() -> list[type[Tool]]:
    found: list[type[Tool]] = []
    for name in _HARDCODED_TOOL_MODULES:
        module = importlib.import_module(f"jenny.agent.tools.{name}")
        found.extend(getattr(module, "TOOLS", []))
    return found


def _declares(cls: type, attr: str) -> bool:
    return any(attr in vars(k) for k in cls.__mro__ if k is not Tool and k is not object)


def _name(cls: type[Tool]) -> str:
    """Il nome dello strumento, sia attributo sia proprietà (letta senza costruirlo)."""
    for k in cls.__mro__:
        if "name" not in vars(k):
            continue
        value = vars(k)["name"]
        if isinstance(value, property) and value.fget is not None:
            value = value.fget(None)  # le proprietà ``name`` tornano una costante
        if isinstance(value, str):
            return value
    return cls.__name__


def test_every_tool_that_cannot_be_undone_is_moderated_or_declared_free() -> None:
    unclassified = []
    for cls in _tool_classes():
        if not _declares(cls, "outside_undo"):
            continue
        if _declares(cls, "to_moderate"):
            continue
        if _name(cls) in FREE or cls.__name__ in FREE:
            continue
        unclassified.append(f"{cls.__module__}.{cls.__name__}")
    assert not unclassified, (
        "strumenti che non si annullano, senza to_moderate né una riga in FREE: "
        f"{unclassified}")


def test_the_free_list_names_real_tools() -> None:
    names = {_name(cls) for cls in _tool_classes()} | {c.__name__ for c in _tool_classes()}
    assert set(FREE) <= names, set(FREE) - names
