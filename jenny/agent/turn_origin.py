"""Chi ha aperto il turno: l'utente con un messaggio, o il sistema.

La risposta la usano gli strumenti che scrivono (``tools/note.py``): solo in un
turno dell'utente una riga può essere «detta da te», e solo le sue parole — di
questo turno e dello scambio appena prima — nominano un quaderno in cui scrivere.
Sta in un modulo suo perché è una funzione pura dei metadati del turno, e così
si prova senza un loop.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from jenny.agent.tools.context import INTERNAL_ORIGIN, USER_ORIGIN, TurnFacts
from jenny.cron.session_turns import is_cron_turn
from jenny.plan.meta import PLAN_ID_META
from jenny.session.history_meta import INJECTED_EVENT_META
from jenny.session.keys import session_kind
from jenny.utils.helpers import content_text

# Il canale dei turni che il sistema apre da sé (il rientro di un aiutante, un
# annuncio): l'origine vera sta nel ``chat_id``.
_SYSTEM_CHANNEL = "system"

# Quanto dello scambio precedente si tiene: basta a ritrovare un nome, non a
# rimettere in gioco una conversazione.
_BEFORE_MAX_CHARS = 2000


def opened_by_user(
    *,
    user_text: str | None,
    channel: str,
    session_key: str | None,
    metadata: Mapping[str, Any] | None,
    ephemeral: bool = False,
    peer_act: Any = None,
) -> bool:
    """Vero se il turno nasce da un messaggio dell'utente in una sua conversazione.

    Falso per tutto ciò che il sistema apre da sé, anche dentro la chat
    dell'utente: un promemoria che scatta, il passo di un piano, il rientro di
    un aiutante, un turno chiesto da un'altra Jenny, un passaggio interno.
    """
    meta = metadata or {}
    return bool(
        user_text is not None
        and not ephemeral
        and channel != _SYSTEM_CHANNEL
        and session_kind(session_key or "") in ("personal", "project")
        and not is_cron_turn(meta)
        and not meta.get(INJECTED_EVENT_META)
        and not meta.get(PLAN_ID_META)
        and peer_act is None
    )


def exchange_before(
    messages: Sequence[Mapping[str, Any]] | None, current: str | None
) -> tuple[str, ...]:
    """L'ultimo messaggio dell'utente prima di questo e la risposta che ha avuto.

    Serve a un «sì, mettilo lì»: il quaderno l'ha nominato la proposta, non la
    risposta. Solo le righe scritte davvero: un rientro di aiutante o il passo di
    un piano hanno ruolo ``user`` ma non sono parole dell'utente.
    """
    return tuple(text for text in last_exchange(messages, current) if text)


def last_exchange(
    messages: Sequence[Mapping[str, Any]] | None, current: str | None
) -> tuple[str, str]:
    """``(messaggio dell'utente, risposta di Jenny)`` dello scambio prima, ciascuno
    vuoto se manca: come :func:`exchange_before`, ma con le due voci al loro posto."""
    if not messages:
        return "", ""
    rows = list(messages)
    # Il messaggio di questo turno può essere già in storia (salvato in anticipo).
    if rows and rows[-1].get("role") == "user" and current is not None:
        if content_text(rows[-1].get("content")).strip() == current.strip():
            rows.pop()
    reply = ""
    asked = ""
    for row in reversed(rows):
        role = row.get("role")
        if not reply:
            if role == "assistant":
                reply = content_text(row.get("content")).strip()
            continue
        if role == "user" and not row.get(INJECTED_EVENT_META):
            asked = content_text(row.get("content")).strip()
            break
    return asked[-_BEFORE_MAX_CHARS:], reply[-_BEFORE_MAX_CHARS:]


# Quanto del testo che ha aperto un turno del sistema si tiene per il moderatore.
_ASKED_MAX_CHARS = 2000


def _asker(meta: Mapping[str, Any], peer_act: Any) -> str:
    """Chi ha aperto un turno che non è dell'utente."""
    if peer_act is not None:
        return "peer"
    if is_cron_turn(meta):
        return "reminder"
    if meta.get(PLAN_ID_META):
        return "plan"
    return "system"


def _dream_said(session_key: str | None, metadata: Mapping[str, Any] | None) -> list[str] | None:
    """Le parole dell'utente che il passaggio di Dream sta mettendo in ordine.

    Dream gira dopo, ma lavora su quel che l'utente ha detto nella conversazione
    appena chiusa: una riga che tiene da lì è «detta da te» come una scritta nel
    turno. Vale solo per una sessione di Dream, che nessun canale può aprire, e
    solo con le parole che il codice ha letto dalla sessione (``agent/dream.py``).
    """
    from jenny.session.keys import DREAM_SESSION_PREFIX

    if not (isinstance(session_key, str) and session_key.startswith(DREAM_SESSION_PREFIX)):
        return None
    raw = (metadata or {}).get("_dream_said")
    if not isinstance(raw, list):
        return None
    return [text for text in raw if isinstance(text, str) and text.strip()]


def turn_facts_for(
    *,
    user_text: str | None,
    channel: str,
    session_key: str | None,
    metadata: Mapping[str, Any] | None,
    history: Sequence[Mapping[str, Any]] | None = None,
    ephemeral: bool = False,
    peer_act: Any = None,
) -> TurnFacts:
    said = _dream_said(session_key, metadata) if ephemeral else None
    if said is not None:
        return TurnFacts(origin=USER_ORIGIN, user_texts=said, live=False)
    if not opened_by_user(
        user_text=user_text, channel=channel, session_key=session_key,
        metadata=metadata, ephemeral=ephemeral, peer_act=peer_act,
    ):
        meta = metadata or {}
        return TurnFacts(
            origin=INTERNAL_ORIGIN, plan_step=bool(meta.get(PLAN_ID_META)),
            asker=_asker(meta, peer_act), asked=(user_text or "")[-_ASKED_MAX_CHARS:],
        )
    said_before, replied_before = last_exchange(history, user_text)
    return TurnFacts(
        origin=USER_ORIGIN,
        user_texts=[user_text] if user_text else [],
        before=tuple(text for text in (said_before, replied_before) if text),
        session=session_key or "",
        said_before=said_before,
        replied_before=replied_before,
    )
