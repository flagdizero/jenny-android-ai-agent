"""I comandi ``moderator.*``: i tasti della scheda del moderatore e le regole «Sblocca sempre».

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

- ``moderator.unlock {token, always?}`` → ``{ok: true}``: le azioni della scheda
  passano una volta, e nella chat della risposta parte un turno dell'utente con la
  riga del codice («Sbloccato: …. Rifallo.»). La scheda di un promemoria fermato
  (``reminder`` nella scheda) invece sblocca la prossima corsa di quel promemoria e
  la fa partire subito, senza nessun messaggio in chat. Con ``always: true`` («Sblocca
  sempre») prima si salvano le regole che la scheda proponeva (``always`` della
  scheda): quelle decise dal codice quando l'ha fatta, mai altro da qui.
- ``moderator.rules.list {}`` → ``{rules: [{id, kind, label, rule, origin,
  made_at, used_at, uses}]}``: le regole salvate, per le Impostazioni. ``made_at``
  e ``used_at`` in millisecondi (``used_at`` ``null`` se mai usata); ``origin`` è
  una frase del codice su dove è nata («Dalla chat», «Dal quaderno Piante», «Dal
  promemoria «Smistamento»»).
- ``moderator.rules.remove {id}`` → ``{ok: true}``: la regola non vale più.

Errori (``CommandError``): ``bad_request`` (manca il gettone o l'id), ``gone`` (il
gettone non vale più: scaduto, già usato, o l'utente ha scritto altro dopo; la
regola non c'è più), ``unavailable`` (il gateway non ha un dispatcher che apra il
turno).

Nessuno strumento del modello legge o scrive le regole: esistono solo qui e nel
moderatore (``security/moderator_rules.py``).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from loguru import logger

from jenny.webui.commands import CommandContext, CommandError

# Il gettone è ``secrets.token_urlsafe(12)``: 16 caratteri. Un tetto largo basta
# a non far confrontare stringhe arbitrarie.
_TOKEN_MAX_CHARS = 64


async def moderator_unlock(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    token = params.get("token")
    if not isinstance(token, str) or not token.strip() or len(token) > _TOKEN_MAX_CHARS:
        raise CommandError("bad_request", "token required")
    always = params.get("always", False)
    if not isinstance(always, bool):
        raise CommandError("bad_request", "always must be a boolean")
    unlock = ctx.unlock_moderator
    if unlock is None:
        # Prima di toccare il gettone: senza chi apre il turno, lo sblocco
        # sarebbe consumato per niente.
        raise CommandError("unavailable", "unlocking is not available")
    if not await unlock(token.strip(), always):
        raise CommandError("gone", "this button is no longer valid")
    return {"ok": True}


def _job_namer(ctx: CommandContext) -> Any:
    """Il nome di un promemoria dal suo id, per una regola nata dalla sua scheda; ``None``
    se il job non c'è più o lo scheduler non c'è."""
    from jenny.cron.types import job_display_name

    getter = ctx.get_cron_service
    cron = getter() if getter is not None else None
    if cron is None:
        return None

    def name(job_id: str) -> str | None:
        job = cron.get_job(job_id)
        return job_display_name(job) if job is not None else None

    return name


async def moderator_rules_list(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    from jenny.security import moderator_rules

    namer = _job_namer(ctx)
    return {"rules": [
        {
            "id": r.id,
            "kind": r.kind,
            "label": moderator_rules.label_of(r),
            "rule": r.rule,
            "origin": moderator_rules.origin_text(r.made_in, namer),
            "made_at": r.made_at,
            "used_at": r.used_at,
            "uses": r.uses,
        }
        for r in moderator_rules.list_rules()
    ]}


async def moderator_rules_remove(ctx: CommandContext,
                                 params: Mapping[str, Any]) -> dict[str, Any]:
    from jenny.security import moderator_rules

    rule_id = params.get("id")
    if isinstance(rule_id, bool) or not isinstance(rule_id, int) or rule_id <= 0:
        raise CommandError("bad_request", "id required")
    if not moderator_rules.remove(rule_id):
        raise CommandError("gone", "this rule no longer exists")
    logger.info("moderator: RULE removed id={}", rule_id)
    return {"ok": True}


MODERATOR_COMMANDS = {
    "moderator.unlock": moderator_unlock,
    "moderator.rules.list": moderator_rules_list,
    "moderator.rules.remove": moderator_rules_remove,
}
