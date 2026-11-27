"""Il turno interno: un turno effimero che nessuno legge, e come si chiude.

Lo usa Dream (``agent/dream.py``): legge un input, scrive qualcosa, e poi
registra di averlo letto. Qui stanno i tre pezzi che non sono di Dream ma di
*qualunque* turno così: farlo partire in silenzio (:func:`run_internal_turn`),
sapere se è finito bene (:func:`internal_run_completed`) e non lasciare in giro
le sue sessioni (:func:`prune_internal_sessions`).

Fino al 27/11/2026 lo usavano tre lavori a orario, e qui stava anche la regola
con cui decidevano se far avanzare il proprio cursore dopo una scrittura
rifiutata da un tetto. I tetti non ci sono più, e Dream decide dal registro del
suo turno (``dream._commit``).
"""

from __future__ import annotations

from typing import Any

from loguru import logger


async def run_internal_turn(
    agent: Any, prompt: str, *, session_key: str, tools: Any, reporter: Any = None,
    metadata: dict[str, Any] | None = None,
) -> Any:
    """Il turno effimero di una passata interna (Dream, la sua revisione, il
    giardiniere, la bacheca): con la cassetta della passata, e il progresso alla
    bolla di lavoro se qualcuno la guarda, a nessuno altrimenti."""
    from jenny.session.turn_visibility import silent_progress

    return await agent.process_direct(
        prompt,
        session_key=session_key,
        ephemeral=True,
        tools=tools,
        on_progress=reporter.on_progress if reporter is not None else silent_progress,
        on_retry_wait=reporter.on_retry_wait if reporter is not None else None,
        **({"metadata": metadata} if metadata else {}),
    )


def internal_run_completed(resp: object | None) -> bool:
    """Return True only when an ephemeral internal agent turn completed cleanly."""
    metadata = getattr(resp, "metadata", None)
    return isinstance(metadata, dict) and metadata.get("_stop_reason") == "completed"


def prune_internal_sessions(sessions: Any, prefix: str, *, keep: int = 10) -> list[str]:
    """Toglie le sessioni ``<prefix>:…`` meno recenti, tenendone *keep*.

    Solo le chiavi col prefisso; le sessioni di chiunque altro non si toccano.
    Ritorna le chiavi tolte, perché il chiamante tolga anche quel che tiene in
    memoria sotto la stessa chiave (cache del ``SessionManager``, task attivi,
    lock di sessione): togliere solo la sessione salvata lascerebbe quelle
    cache crescere per sempre.
    """
    list_keys = getattr(sessions, "list_keys", None)
    if not callable(list_keys):  # un doppio senza elenco: niente da potare
        return []
    keys = list_keys(f"{prefix}:")
    if len(keys) <= keep:
        return []
    removed_keys: list[str] = []
    for key in keys[: len(keys) - keep]:
        try:
            if sessions.delete(key):
                logger.debug("Pruned old {} session: {}", prefix, key)
                removed_keys.append(key)
        except Exception:  # noqa: BLE001 — una potatura mancata non ferma il lavoro
            logger.opt(exception=True).warning("Failed to prune {} session {}", prefix, key)
    return removed_keys
