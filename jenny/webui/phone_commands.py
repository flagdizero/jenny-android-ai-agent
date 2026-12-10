"""Il comando ``phone.update``: l'interruttore di «Usa il telefono» e le app accese.

Una scrittura, quindi un comando del WebSocket e non una route ``/api/``
(``CONTRIBUTING.md``). La logica sta in ``phone_api.py``; qui c'è la porta.

**Solo dal telefono.** Chi è collegato da lontano non accende le mani di Jenny
né toglie la conferma: è la stessa regola delle route che agiscono sul telefono
(``phone_only.py``).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from jenny.webui.commands import CommandContext, CommandError

#: Un nome di pacchetto Android: segmenti di lettere, cifre e ``_``, con almeno
#: un punto. Dalla pagina si accendono solo app: un sito entra in elenco solo
#: da una domanda di Jenny («Sempre»), e da qui si può solo spegnere.
_PACKAGE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$")

#: Più di quante app abbia un telefono vero: oltre, è un messaggio sbagliato.
_MAX_TARGETS = 1000


def _targets(params: Mapping[str, Any], key: str) -> list[str]:
    """``params[key]`` come elenco di stringhe: una sola o una lista."""
    raw = params.get(key)
    if raw is None:
        return []
    items = [raw] if isinstance(raw, str) else raw
    if (not isinstance(items, list) or len(items) > _MAX_TARGETS
            or not all(isinstance(t, str) and 0 < len(t) <= 256 for t in items)):
        raise CommandError("bad_request", f"{key} must be a string or a list of strings")
    return items


async def phone_update(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Accende o spegne (``mode``), accende app (``trust``), le spegne
    (``forget``) o le spegne tutte (``forgetAll``)."""
    from jenny.channels.ws_remote import on_remote_listener
    from jenny.webui.phone_api import MODES, update_phone

    if on_remote_listener():
        raise CommandError("phone_only", "this is changed from the phone itself")
    mode = params.get("mode")
    if mode is not None and mode not in MODES:
        raise CommandError("bad_request", "mode must be off or confirm")
    trust = _targets(params, "trust")
    if not all(_PACKAGE_RE.match(t) for t in trust):
        raise CommandError("bad_request", "trust takes app packages only")
    forget = _targets(params, "forget")
    forget_all = params.get("forgetAll", False)
    if not isinstance(forget_all, bool):
        raise CommandError("bad_request", "forgetAll must be true or false")
    return {"ok": True, "phone": await update_phone(
        mode=mode, trust=trust, forget=forget, forget_all=forget_all)}


PHONE_COMMANDS = {
    "phone.update": phone_update,
}
