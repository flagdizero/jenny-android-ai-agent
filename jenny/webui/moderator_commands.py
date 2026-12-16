"""Il comando ``moderator.unlock``: il tasto «Sblocca e rifai» della scheda del moderatore.

Quando il moderatore (``jenny/security/moderator.py``) ferma qualcosa in un turno
che l'utente legge, il loop consegna dopo la risposta una scheda a sé
(``agent_ui.moderator_stop``, con un gettone). Il tasto della scheda è l'unico
modo di far passare quell'azione: un «sì» scritto non basta più.

Come ``plan.*``, è caricato per prefisso in ``dispatch_command`` e nessuno
strumento del modello lo raggiunge: **lo sblocco è una decisione dell'utente per
costruzione**. Il turno che rifà l'azione lo apre il dispatcher dei canali
(``WebSocketDispatcher.unlock_moderator``, legato in ``CommandContext``), che ha
in mano sia la casa sia Telegram: il gettone sa in quale chat era la risposta.

Il contratto (la WebUI ci scrive contro, ``shared/unlock-card.js``):

- ``moderator.unlock {token}`` → ``{ok: true}``: le azioni della scheda passano
  una volta, e nella chat della risposta parte un turno dell'utente con la riga
  del codice («Sbloccato: …. Rifallo.»).

Errori (``CommandError``): ``bad_request`` (manca il gettone), ``gone`` (il
gettone non vale più: scaduto, già usato, o l'utente ha scritto altro dopo),
``unavailable`` (il gateway non ha un dispatcher che apra il turno).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from jenny.webui.commands import CommandContext, CommandError

# Il gettone è ``secrets.token_urlsafe(12)``: 16 caratteri. Un tetto largo basta
# a non far confrontare stringhe arbitrarie.
_TOKEN_MAX_CHARS = 64


async def moderator_unlock(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    token = params.get("token")
    if not isinstance(token, str) or not token.strip() or len(token) > _TOKEN_MAX_CHARS:
        raise CommandError("bad_request", "token required")
    unlock = ctx.unlock_moderator
    if unlock is None:
        # Prima di toccare il gettone: senza chi apre il turno, lo sblocco
        # sarebbe consumato per niente.
        raise CommandError("unavailable", "unlocking is not available")
    if not await unlock(token.strip()):
        raise CommandError("gone", "this button is no longer valid")
    return {"ok": True}


MODERATOR_COMMANDS = {
    "moderator.unlock": moderator_unlock,
}
