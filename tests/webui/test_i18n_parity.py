"""Parità delle chiavi fra i due file i18n della WebUI.

Una chiave presente solo in ``it.json`` (o solo in ``en.json``) non fallisce da
nessuna parte: ``i18n.t()`` ritorna la chiave grezza, e l'utente dell'altra
lingua si ritrova ``subagents.relaunch`` stampato nell'interfaccia. Questo test
è il posto dove quella divergenza si nota.
"""

from __future__ import annotations

import json
import re

from support.js_harness import ASSETS

_I18N_DIR = ASSETS / "i18n"


def _flatten(value: dict, prefix: str = "") -> set[str]:
    keys: set[str] = set()
    for key, child in value.items():
        full = f"{prefix}.{key}" if prefix else key
        if isinstance(child, dict):
            keys |= _flatten(child, full)
        else:
            keys.add(full)
    return keys


def _load(locale: str) -> dict:
    return json.loads((_I18N_DIR / f"{locale}.json").read_text(encoding="utf-8"))


def test_it_and_en_have_the_same_keys() -> None:
    it_keys = _flatten(_load("it"))
    en_keys = _flatten(_load("en"))
    assert it_keys - en_keys == set(), "chiavi presenti solo in it.json"
    assert en_keys - it_keys == set(), "chiavi presenti solo in en.json"


def test_placeholders_match_between_locales() -> None:
    """Gli stessi ``{segnaposto}`` nelle due lingue: uno mancante stampa ``{n}``."""
    import re

    def placeholders(text: str) -> set[str]:
        return set(re.findall(r"\{(\w+)\}", text))

    def flat_strings(value: dict, prefix: str = "") -> dict[str, str]:
        out: dict[str, str] = {}
        for key, child in value.items():
            full = f"{prefix}.{key}" if prefix else key
            if isinstance(child, dict):
                out.update(flat_strings(child, full))
            elif isinstance(child, str):
                out[full] = child
        return out

    it_strings = flat_strings(_load("it"))
    en_strings = flat_strings(_load("en"))
    mismatched = [
        key
        for key, text in it_strings.items()
        if key in en_strings and placeholders(text) != placeholders(en_strings[key])
    ]
    assert mismatched == []


def _leaves(value: dict, prefix: str = ""):
    for key, child in value.items():
        full = f"{prefix}.{key}" if prefix else key
        if isinstance(child, dict):
            yield from _leaves(child, full)
        else:
            yield full, child


def test_a_notebook_is_never_called_a_project_on_screen() -> None:
    """La cartella con le sue pagine e la sua conversazione è un quaderno, in casa
    come in officina; «progetto» e «scope» restano nomi interni (`project:`,
    `PROJECT_SESSION_PREFIX`). Erano tre vocabolari per una cosa sola.

    Fa eccezione ``workspace.fileHelp.*``, dove «progetto» non è la cartella ma
    quel che l'utente sta facendo (il contesto di lavoro in MEMORY.md)."""
    word = re.compile(r"progett|project|\bscope\b", re.IGNORECASE)
    for locale in ("it", "en"):
        for key, text in _leaves(_load(locale)):
            if key.startswith("workspace.fileHelp."):
                continue
            assert not word.search(str(text)), f"{locale}: {key} dice ancora «progetto»/«scope»"


def test_no_text_sends_to_a_screen_that_no_longer_exists() -> None:
    """«Tu e Jenny» / «You and Jenny» era la pagina delle impostazioni della
    casa; oggi il backup sta in Impostazioni › Backup, e il testo di «Local
    history» mandava ancora là (collaudo del 27/09/2026)."""
    gone = re.compile(r"Tu e Jenny|You and Jenny")
    for locale in ("it", "en"):
        for key, text in _leaves(_load(locale)):
            assert not gone.search(str(text)), f"{locale}: {key} manda a «Tu e Jenny»"
