"""Le frasi che un'app dice a Jenny: scelte dal codice, scritte nel pezzo.

Un'app che conduce un quaderno dice a Jenny cosa fare adesso («ask for the dates»),
e una che aspettava un momento la sveglia («the flight leaves in three hours»). Se
quel testo lo componesse il Python dell'app, dentro ci finirebbe qualunque cosa stia
nei suoi dati: il nome di un albergo copiato da una pagina web, in un turno di ieri,
diventerebbe oggi un'istruzione in un turno pulito.

Quindi la regola è una, ed è tutta qui:

- il **testo** sta in ``app.json`` (``says``), scritto da chi ha fatto il pezzo;
- il **codice** sceglie quale frase (il suo id) e dà i valori dei segnaposto;
- i **valori** entrano come dati: passati da ``json.dumps``, quindi fra virgolette,
  e tagliati. Un valore non può chiudere la frase e aprirne un'altra.

Un'app che va in rete non ha ``says`` (``manifest._parse_manifest``).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from jenny.apps.manifest import AppManifest

# Quanto di un valore entra in una frase, e quanto può essere lunga una frase resa.
# Un valore può essere un elenco intero (i giorni di un viaggio di due settimane, coi
# posti di ognuno): il tetto è largo, ed è l'app a tenere corto quel che manda.
MAX_VALUE_CHARS = 8000
MAX_LINE_CHARS = 12000
# Quante frasi in una guida, e quanto pesa in tutto (le righe di ogni turno del quaderno).
MAX_GUIDE_LINES = 24
MAX_GUIDE_CHARS = 24000

_SLOT_RE = re.compile(r"\{([a-z][a-z0-9_]*)\}")


class SayError(ValueError):
    """Una frase che non si può dire: id sconosciuto, valore mancante, forma sbagliata."""


def slots(text: str) -> list[str]:
    """I segnaposto di una frase, nell'ordine."""
    return list(dict.fromkeys(_SLOT_RE.findall(text)))


def _value(value: Any) -> str:
    """Un valore come dato: JSON su una riga, tagliato."""
    try:
        text = json.dumps(value, ensure_ascii=False, separators=(", ", ": "))
    except (TypeError, ValueError) as exc:
        raise SayError(f"a value is not JSON: {exc}") from exc
    text = " ".join(text.split())
    if len(text) > MAX_VALUE_CHARS:
        # Tagliato dentro il JSON: resta un dato fra virgolette, non una frase.
        text = json.dumps(text[:MAX_VALUE_CHARS - 1] + "…", ensure_ascii=False)
    return text


def entry(raw: Any) -> tuple[str, dict[str, Any]]:
    """``"id"`` o ``{"id": …, "with": {…}}`` come ``(id, valori)``."""
    if isinstance(raw, str):
        return raw, {}
    if not isinstance(raw, Mapping) or not isinstance(raw.get("id"), str):
        raise SayError('a sentence is an id of `says`, or {"id": …, "with": {…}}')
    values = raw.get("with") or {}
    if not isinstance(values, Mapping):
        raise SayError("`with` must map the placeholders of the sentence to their values")
    return raw["id"], dict(values)


def render(manifest: AppManifest, raw: Any) -> str:
    """La frase resa: il testo di ``says`` coi valori al posto dei segnaposto."""
    say_id, values = entry(raw)
    text = manifest.says.get(say_id)
    if text is None:
        known = ", ".join(sorted(manifest.says)[:12]) or "none declared"
        raise SayError(f"`{say_id}` is not in the app's `says` ({known})")
    missing = [name for name in slots(text) if name not in values]
    if missing:
        raise SayError(f"`{say_id}` needs a value for: {', '.join(missing)}")
    line = _SLOT_RE.sub(lambda m: _value(values[m.group(1)]), text)
    line = " ".join(line.split())
    return line if len(line) <= MAX_LINE_CHARS else line[:MAX_LINE_CHARS - 1] + "…"


def render_guide(manifest: AppManifest, raw: Any) -> list[str]:
    """Una guida (``guide``): una lista di frasi, rese. Una lista vuota la toglie."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise SayError("`guide` must be a list of sentences")
    if len(raw) > MAX_GUIDE_LINES:
        raise SayError(f"`guide` has more than {MAX_GUIDE_LINES} sentences")
    lines = [render(manifest, item) for item in raw]
    if sum(len(line) for line in lines) > MAX_GUIDE_CHARS:
        raise SayError(f"`guide` is over {MAX_GUIDE_CHARS} characters in all")
    return lines


def label(manifest: AppManifest, slug: str = "") -> str:
    """Di chi è la riga che Jenny legge: dell'app, mai dell'utente. Per l'app che
    conduce c'è anche lo slug: è con quello che Jenny la chiama (``use_app``)."""
    if manifest.conducts:
        ref = f" (`{slug}`)" if slug else ""
        return f"[App «{manifest.name}»{ref}, which runs this notebook — not the user]"
    return f"[App «{manifest.name}», not the user]"
