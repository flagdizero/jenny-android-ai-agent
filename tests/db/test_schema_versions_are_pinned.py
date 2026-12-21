"""Le versioni degli schemi restano quelle della build di prima.

Il passaggio a «una sola Jenny» (27/11/2026) ha una via di ritorno: rimettere
l'APK di prima. Un database portato a una versione più alta da questa build
verrebbe **rifiutato** da quella (``SchemaTooNewError``: un file di una Jenny più
nuova non si tocca), e la via di ritorno non partirebbe nemmeno. Per questo il
taglio non cambia nessuno schema: le cose nuove stanno in file (il segno della
migrazione, le correzioni dal cassetto) o in righe che gli schemi avevano già.

Uno schema **nuovo** quella porta non la chiude: la build di prima non lo
chiede, quindi non lo controlla, e uno snapshot porta il DDL di ogni tabella
(``jenny/db/shards.build``), anche di quelle che il codice che ripristina non
conosce. Si aggiunge alla tabella con la data. ``notebook_inbox`` (30/11/2026)
è il primo.

Chi alza una versione qui sotto lo fa sapendo che chiude quella porta. Quando il
passaggio è confermato sul telefono dell'utente e la via di ritorno non serve
più, la tabella si aggiorna e basta.
"""

from __future__ import annotations

import importlib
import re
from pathlib import Path

from jenny.db.schema import Schema

_REPO = Path(__file__).resolve().parents[2]
_DECLARES = re.compile(r"^\w+\s*(?::\s*\w+\s*)?=\s*Schema\(", re.MULTILINE)

# Le versioni di ``main`` e di ``flows`` al 27/11/2026.
PINNED = {
    "chat_index": 1,
    "cron": 3,
    "memory_locks": 1,
    "memory_themes": 1,
    "migration_runs": 1,
    "moderator_rules": 1,  # nuovo, 17/12/2026 («Sblocca sempre»)
    "notebook_inbox": 1,   # nuovo, 30/11/2026
    "peer_followups": 1,   # nuovo, 21/12/2026 (``peer_ask then=…``)
    "peers": 4,
    "plans": 1,
    "sessions": 1,
    # ``staged`` (1) non è più dichiarato dal 14/12/2026: la tabella resta nei
    # database e la build di prima la ritrova com'era (``runtime/drafts_gone.py``
    # la svuota soltanto).
    "store": 1,
    "subagents": 1,
    "taint": 1,
    "token_usage": 1,
    "transcripts": 2,
    "turn_kept": 1,        # nuovo, 30/11/2026
    "turn_work": 1,
    "undo": 1,
}


def _declared() -> dict[str, int]:
    found: dict[str, int] = {}
    for package in ("jenny", "jenny_extensions"):
        for path in sorted((_REPO / package).rglob("*.py")):
            if not _DECLARES.search(path.read_text(encoding="utf-8")):
                continue
            module = importlib.import_module(".".join(path.relative_to(_REPO).with_suffix("").parts))
            for value in vars(module).values():
                if isinstance(value, Schema):
                    found[value.name] = value.version
    return found


def test_no_schema_moved_and_none_was_added() -> None:
    assert _declared() == PINNED


def test_the_build_still_installs_over_and_under_the_previous_one() -> None:
    """Il ``versionCode`` è pinnato: lo alza ``scripts/release.py`` al rilascio, insieme
    a questo numero. È quello dell'ultima release (3.1.0, 18/12/2026): 23, dopo la 3.0.0
    con 22, la 2.1.0 pubblicata con 19 e le 20-21 rimaste su ``main`` (la 20 la prima senza
    il motore dei flussi, la 21 col kit «casa» che i pezzi della bottega chiedono). Una build
    di sviluppo con lo stesso numero si installa sopra quella pubblicata senza disinstallare."""
    gradle = (_REPO / "android" / "app" / "build.gradle.kts").read_text(encoding="utf-8")
    assert re.search(r"^\s*versionCode = 23\s*$", gradle, re.MULTILINE)
