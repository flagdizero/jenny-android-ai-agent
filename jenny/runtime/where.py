"""Dove sta un interruttore nella casa, detto con le parole della casa.

Un rifiuto che dice «si sblocca in Impostazioni → …» è utile solo se quella
strada esiste davvero, scritta come la vede l'utente. Fino al 12/12/2026 ogni
modulo la scriveva a mano, in inglese, e tre su una trentina erano già andate
alla deriva: «Web search» per la riga che la casa chiama «{name} goes on the
web», «Location» per «Share my location», «SSH» per «SSH servers».

Qui una strada è una **tupla di chiavi i18n**, dalla pagina Impostazioni alla
riga che si tocca: le etichette vengono dai file della casa
(``templates/ui/assets/i18n/{it,en}.json``), quindi se la casa cambia nome a una
riga, cambia anche nei rifiuti. Le chiavi le controlla
``tests/runtime/test_where.py``, contro i due file e contro il codice della casa
che disegna ogni riga; lo stesso test vieta una strada scritta a mano altrove.

La strada esce nella lingua dell'utente, fra virgolette basse: il modello la
legge dentro una frase inglese e la copia com'è, invece di tradurla (deciso con
l'utente il 12/12/2026). Chi scrive un testo che non dipende dalla lingua — la
descrizione di uno strumento, che non deve cambiare fra un turno e l'altro —
passa ``language="en"``.

:func:`applies` dice da quando vale un cambio, solo per gli interruttori in cui
è provato da un test: per gli altri tace, perché un «vale subito» sbagliato è
esattamente il guasto da cui nasce questo modulo (Moto G, 11/12/2026: «serve un
riavvio», ed era falso).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal

from loguru import logger

_UI_PACKAGE = "jenny.templates.ui"
_FALLBACK_LANGUAGE = "en"

_SETTINGS = "home.strip.settings"
_WORKSHOP = (_SETTINGS, "home.workshop")
_JENNY = (_SETTINGS, "home.jenny.title")

Applies = Literal["now", "chat_next_start"]


@dataclass(frozen=True)
class Switch:
    """Una riga della casa: la strada per arrivarci e, se provato, da quando vale."""

    path: tuple[str, ...]
    applies: Applies | None = None


SWITCHES: dict[str, Switch] = {
    # Pagine di Impostazioni (``home-you.js``).
    "model": Switch((_SETTINGS, "home.model.title")),
    "updates": Switch((_SETTINGS, "home.updates.title")),
    "backup": Switch((_SETTINGS, "home.backup.title")),
    "peers": Switch((_SETTINGS, "home.peers.title")),
    "reminders": Switch((_SETTINGS, "home.reminders.title")),
    # L'officina (``home-workshop.js::_index``).
    "telegram": Switch((*_WORKSHOP, "settings.telegram.title")),
    "ssh": Switch((*_WORKSHOP, "home.workshopRoom.ssh.title")),
    "ssh_add_host": Switch((*_WORKSHOP, "home.workshopRoom.ssh.title", "settings.ssh.addHost")),
    # ``network_commands._write`` riallinea il blocco SSRF nello stesso processo.
    "home_network": Switch((*_WORKSHOP, "settings.homeNet.title"), applies="now"),
    # Gli strumenti web di una chat si registrano all'avvio; un aiutante nuovo
    # rilegge la config viva (``network_commands.network_web_access``).
    "web": Switch((*_WORKSHOP, "settings.webAccess.enable"), applies="chat_next_start"),
    # La pagina che porta il nome di Jenny (``home-jenny.js``, ``home-phone.js``,
    # ``home-location.js``).
    # ``phone.consent`` legge il modo a ogni ``phone_do``.
    "phone": Switch((*_JENNY, "settings.phone.title"), applies="now"),
    "phone_apps": Switch((*_JENNY, "settings.phone.title", "settings.phone.apps.title")),
    "screen": Switch((*_JENNY, "settings.screenEnabled")),
    "location": Switch((*_JENNY, "settings.location.enable")),
}

_APPLIES_TEXT: dict[Applies, str] = {
    "now": "it takes effect at once, with no restart",
    "chat_next_start": (
        "for this chat it takes effect from the next start of the app; a new helper "
        "follows it at once"
    ),
}


@lru_cache(maxsize=4)
def _labels(language: str) -> dict[str, Any]:
    """Le etichette della casa in *language*; vuoto se il file non c'è.

    I file non cambiano mentre Jenny gira: si leggono una volta per lingua.
    """
    from jenny.utils.android_assets import read_asset

    data = read_asset(_UI_PACKAGE, f"assets/i18n/{language}.json")
    if data is None:
        return {}
    try:
        parsed = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        logger.warning("where: i18n file for {!r} is not readable", language)
        return {}
    return parsed if isinstance(parsed, dict) else {}


def label(key: str, language: str) -> str | None:
    """L'etichetta *key* (``home.model.title``) in *language*, o ``None``."""
    node: Any = _labels(language)
    for part in key.split("."):
        if not isinstance(node, dict):
            return None
        node = node.get(part)
    return node if isinstance(node, str) else None


def _language(language: str | None) -> str:
    if language is not None:
        return language.strip().lower() or _FALLBACK_LANGUAGE
    from jenny.runtime.user_text import current_language

    return current_language() or _FALLBACK_LANGUAGE


def path(switch: str, *, language: str | None = None, quoted: bool = True) -> str:
    """La strada per *switch*, fra virgolette basse: ``«Settings → Workshop → Home network»``.

    *language* ``None`` è la lingua dell'utente adesso. Un'etichetta che manca
    in quella lingua ripiega sull'inglese; ``{name}`` è il nome dato a Jenny.
    Un *switch* sconosciuto solleva ``KeyError``: è un errore di programmazione.
    ``quoted=False`` toglie le virgolette, per un testo fisso in inglese (la
    descrizione di uno strumento) dove la strada sta già fra parentesi.
    """
    keys = SWITCHES[switch].path
    lang = _language(language)
    parts = []
    for key in keys:
        text = label(key, lang) or label(key, _FALLBACK_LANGUAGE)
        if text is None:
            # I test lo impediscono; a runtime un rifiuto non deve fallire per questo.
            logger.warning("where: no label for {!r}", key)
            text = key
        if "{name}" in text:
            from jenny.runtime.user_text import current_bot_name

            text = text.replace("{name}", current_bot_name())
        parts.append(text)
    joined = " → ".join(parts)
    return f"«{joined}»" if quoted else joined


def applies(switch: str) -> str | None:
    """Da quando vale un cambio di *switch*, in una frase inglese; ``None`` se non è provato."""
    when = SWITCHES[switch].applies
    return _APPLIES_TEXT[when] if when is not None else None


def reset_cache() -> None:
    _labels.cache_clear()


__all__ = ["SWITCHES", "Switch", "applies", "label", "path", "reset_cache"]
