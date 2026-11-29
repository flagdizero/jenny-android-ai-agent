"""Auto compact: what happens when a conversation goes quiet.

Una conversazione dell'utente — la chat principale o quella di un quaderno —
che tace da ``session_ttl_minutes`` è **chiusa**. Alla chiusura succedono due
cose, in quest'ordine:

1. **Dream mette in ordine quel posto** (``agent/dream.py``, il gancio
   ``close``): tiene quel che è stato detto e nessuno ha tenuto, scrive nelle
   pagine le note che aspettano.
2. **La conversazione si compatta**: i messaggi vecchi diventano un riassunto,
   restano gli ultimi.

L'ordine è la regola: la compattazione taglia solo quel che Dream ha già
letto. Se Dream non ha potuto — l'utente è tornato, un piano tiene il quaderno,
il modello è giù — la conversazione resta com'è e si riprova più tardi. Vale
per ogni posto allo stesso modo: fino al 27/11/2026 la conversazione di un
quaderno non si compattava mai per inattività, perché era l'unico posto in cui
stava quel che vi si era detto; ora sta nelle note e nelle pagine.

Un quaderno può avere note da mettere in ordine anche senza una conversazione
che si chiude: una nota di scheda, un fatto arrivato dalla chat principale. Per
quelli c'è un giro più lento (:data:`AutoCompact._NOTES_SWEEP_INTERVAL_S`).
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Collection
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Coroutine

from loguru import logger

from jenny.security.workspace_access import WorkspaceScopeResolver
from jenny.session.keys import (
    DREAM_SESSION_PREFIX,
    PROJECT_SESSION_PREFIX,
    UNIFIED_SESSION_KEY,
    project_session_key,
)
from jenny.session.manager import Session, SessionManager

# La sottocartella dei quaderni quando nessuno la passa. Dalla stessa costante
# che usa il ``Consolidator``, non da un letterale: ``config.wiki.wikis_dir`` e'
# configurabile, e due default scritti a mano divergono al primo che cambia.
_PROJECTS_SUBDIR = WorkspaceScopeResolver.projects_subdir

if TYPE_CHECKING:
    from jenny.agent.memory import Consolidator

# Il gancio della chiusura: la chiave della sessione del posto, e torna vero se
# la conversazione è in ordine (o non c'era niente da fare) e si può compattare.
CloseHook = Callable[[str], Awaitable[bool]]


class AutoCompact:
    _RECENT_SUFFIX_MESSAGES = 8
    # Quante conversazioni scadute si chiudono (Dream, poi compattazione) in
    # un'ora. L'uso normale ne chiude due o tre; il tetto serve all'arretrato.
    _CLOSES_PER_HOUR = 6
    # Sottoinsieme *deliberatamente stretto* del vocabolario di
    # :mod:`jenny.session.keys`: qui "interna" non vuol dire "non e' l'utente",
    # vuol dire "non deve avere ne archiviazione per inattivita ne reiniezione
    # di ``_last_summary``". Allargarlo a ``cron:``/``internal:``/
    # ``subagent:`` toglierebbe a quelle sessioni il summary che oggi
    # ``prepare_session`` ricarica quando superano il budget di token.
    _INTERNAL_SESSION_PREFIXES = (DREAM_SESSION_PREFIX,)

    # Quanto aspetta una chiusura non riuscita prima di riprovare. A modello giu'
    # la sessione non si tronca e resta scaduta, e il giro passa ogni 60
    # secondi: senza questa attesa sarebbe una chiamata al minuto per tutta la
    # durata del guasto.
    _RETRY_AFTER_FAILURE_S = 600.0

    # Ogni quanto si guardano i quaderni che non hanno una conversazione che si
    # chiude: una nota di scheda o un fatto arrivato da fuori aspettano al più
    # questo. Il controllo guarda le date dei file, non li apre.
    _NOTES_SWEEP_INTERVAL_S = 600.0

    def __init__(self, sessions: SessionManager, consolidator: Consolidator,
                 session_ttl_minutes: int = 0,
                 projects_subdir: str = _PROJECTS_SUBDIR,
                 close: CloseHook | None = None):
        self.sessions = sessions
        self.consolidator = consolidator
        self._ttl = session_ttl_minutes
        self._projects_subdir = projects_subdir
        # Chi mette in ordine un posto alla chiusura. Senza (fuori dal gateway,
        # nei test) la chiusura è la sola compattazione.
        self.close = close
        self._archiving: set[str] = set()
        # Il momento (``time.monotonic``) prima del quale una sessione la cui
        # chiusura non e' riuscita non si riprova. V. ``_RETRY_AFTER_FAILURE_S``.
        self._retry_not_before: dict[str, float] = {}
        self._last_notes_sweep = time.monotonic()
        self._recent_closes: list[float] = []
        # L'``updated_at`` che ogni sessione aveva dopo la sua ultima chiusura:
        # finché è quello, nella conversazione non è successo niente e non si
        # richiude. Senza, ogni sessione ferma verrebbe ricaricata e
        # ricompattata a vuoto a ogni scadenza, per sempre.
        self._settled: dict[str, Any] = {}

    @property
    def _workspace(self) -> Path | None:
        """La radice del workspace, dedotta da chi tiene le sessioni."""
        directory = getattr(self.sessions, "workspace", None)
        return directory if isinstance(directory, Path) else None

    def _is_expired(self, ts: datetime | str | None,
                    now: datetime | None = None) -> bool:
        if self._ttl <= 0 or not ts:
            return False
        if isinstance(ts, str):
            try:
                ts = datetime.fromisoformat(ts)
            except ValueError:
                # ``updated_at`` arriva grezzo dal file di sessione (un backup
                # di un'altra versione, un edit a mano): un valore illeggibile
                # non e' una scadenza, e alzare qui — dentro il giro TTL di
                # ``AgentLoop.run`` — spegnerebbe il gateway a ogni riavvio.
                return False
        if not isinstance(ts, datetime):
            return False
        return ((now or datetime.now()) - ts).total_seconds() >= self._ttl * 60

    @staticmethod
    def _format_summary(
        text: str,
        last_active: datetime,
        *,
        working_state: str | None = None,
        working_state_at: Any = None,
    ) -> str:
        """Il riassunto archiviato per il prompt: i fatti, poi dove si era rimasti.

        Lo stato del lavoro viene dopo i fatti e dice quando e' stato scritto: i
        messaggi che seguono nel prompt sono piu' recenti, e dove non concordano
        vincono loro.
        """
        parts: list[str] = []
        if text.strip():
            parts.append(
                f"Previous conversation summary (last active {last_active.isoformat()}):\n{text}")
        if working_state and working_state.strip():
            at = f" ({working_state_at})" if working_state_at else ""
            parts.append(
                f"Where the conversation stood when it was compacted{at}; the messages after "
                f"this point are newer and win where they disagree:\n{working_state.strip()}")
        return "\n\n".join(parts)

    @classmethod
    def _is_internal_session(cls, key: str) -> bool:
        return key.startswith(cls._INTERNAL_SESSION_PREFIXES)

    def _idle_candidates(self) -> tuple[str, ...]:
        """Le conversazioni dell'utente: la principale e quelle dei quaderni.

        Si guardano le **sessioni**, non le cartelle: un quaderno senza
        conversazione non ha niente da chiudere (le sue note le trova il giro
        lento, v. :meth:`_places_to_sweep`).
        """
        keys = [UNIFIED_SESSION_KEY]
        list_keys = getattr(self.sessions, "list_keys", None)
        if callable(list_keys):
            keys.extend(sorted(list_keys(PROJECT_SESSION_PREFIX)))
        return tuple(keys)

    def _places_to_sweep(self, known: Collection[str]) -> tuple[str, ...]:
        """Ogni posto dell'utente, per chiave: le conversazioni che ci sono e i
        quaderni su disco che non ne hanno una."""
        keys = dict.fromkeys(known)
        workspace = self._workspace
        if workspace is not None:
            from jenny.agent.tools.journal import notebook_roots

            try:
                keys.update(dict.fromkeys(
                    project_session_key(name) for name in sorted(notebook_roots(workspace))))
            except OSError:
                pass
        return tuple(keys)

    def busy_session_keys(self) -> tuple[str, ...]:
        """Le sessioni che una chiusura sta riscrivendo **adesso**.

        Dream ci annota fin dove ha letto, la compattazione la accorcia, e
        tutte e due salvano dopo una chiamata al modello. Lo chiede
        ``AgentLoop.busy_session_keys``: un rinomino o una cancellazione di
        quaderno in quella finestra lascerebbe una chat sotto il nome vecchio.
        """
        return tuple(sorted(self._archiving))

    def check_expired(self, schedule_background: Callable[[Coroutine], None],
                      active_session_keys: Collection[str] = ()) -> None:
        """Schedule the close of idle conversations, unless a task is in flight."""
        now = time.monotonic()
        candidates = self._idle_candidates()
        closing: set[str] = set()
        for key in candidates:
            if not self._may_start(key, active_session_keys, now):
                continue
            info = self.sessions.read_session_metadata(key)
            if info is None or not self._is_expired(info.get("updated_at")):
                continue
            if key in self._settled and self._settled[key] == info.get("updated_at"):
                continue
            # Una alla volta, e poche l'ora: al primo avvio dopo un aggiornamento
            # tutte le chat ferme da tempo scadono insieme (sui dati di un
            # telefono vero, 27/11/2026: dodici quaderni compattati nel primo
            # minuto, dodici chiamate al modello che nessuno aveva chiesto). Le
            # altre restano scadute e tocca a loro ai giri dopo.
            if self._archiving or not self._room_this_hour(now):
                break
            self._recent_closes.append(now)
            closing.add(key)
            self._archiving.add(key)
            schedule_background(self._close(key, compact=True))
        if self.close is None or now - self._last_notes_sweep < self._NOTES_SWEEP_INTERVAL_S:
            return
        # Il giro lento: una nota di scheda, o un fatto arrivato da un'altra
        # chat, in un posto la cui conversazione non è cambiata — o che non ne
        # ha una. Solo Dream, che per prima cosa guarda se c'è qualcosa
        # (``dream.due``, senza aprire file); una conversazione viva si lascia.
        self._last_notes_sweep = now
        for key in self._places_to_sweep(candidates):
            if key in closing or not self._may_start(key, active_session_keys, now):
                continue
            info = self.sessions.read_session_metadata(key)
            if info is not None and not self._is_expired(info.get("updated_at")):
                continue
            self._archiving.add(key)
            schedule_background(self._close(key, compact=False))

    def _room_this_hour(self, now: float) -> bool:
        self._recent_closes[:] = [t for t in self._recent_closes if now - t < 3600]
        return len(self._recent_closes) < self._CLOSES_PER_HOUR

    def _may_start(self, key: str, active: Collection[str], now: float) -> bool:
        return (key not in self._archiving and key not in active
                and self._retry_not_before.get(key, 0.0) <= now)

    async def _close(self, key: str, *, compact: bool) -> None:
        """La chiusura di una conversazione: Dream, poi la compattazione.

        Se Dream non ha chiuso, la conversazione non si tocca: quel che non è
        stato letto non si taglia. Senza una conversazione (*compact* falso)
        c'è solo Dream.
        """
        try:
            if self._is_internal_session(key):
                return
            if self.close is not None and not await self.close(key):
                self._retry_not_before[key] = time.monotonic() + self._RETRY_AFTER_FAILURE_S
                return
            if not compact:
                return
            summary = await self.consolidator.compact_idle_session(
                key, self._RECENT_SUFFIX_MESSAGES,
            )
            # ``None`` e' il fallimento: la sessione non e' stata toccata e resta
            # scaduta, quindi si riprova — ma non al prossimo giro.
            if summary is None:
                self._retry_not_before[key] = time.monotonic() + self._RETRY_AFTER_FAILURE_S
            else:
                self._retry_not_before.pop(key, None)
                info = self.sessions.read_session_metadata(key)
                self._settled[key] = info.get("updated_at") if info else None
        except Exception:
            logger.exception("Auto-compact: closing {} failed", key)
            self._retry_not_before[key] = time.monotonic() + self._RETRY_AFTER_FAILURE_S
        finally:
            self._archiving.discard(key)

    async def _archive(self, key: str) -> None:
        """La chiusura di *key*, per chi la pianifica a mano."""
        self._archiving.add(key)
        await self._close(key, compact=True)

    def prepare_session(self, session: Session, key: str) -> tuple[Session, str | None]:
        if self._is_internal_session(key):
            self._archiving.discard(key)
            return session, None
        if key in self._archiving or self._is_expired(session.updated_at):
            # Il log sta *dentro* il confronto e non prima della chiamata: se la
            # sessione e' gia in ``SessionManager._cache`` — il caso normale, ed
            # e' l'unico che un job ricorrente incontra a ogni giro — ``get_or_create``
            # restituisce lo stesso oggetto e non ha ricaricato niente. Loggare
            # "reloading" li faceva credere a un ricaricamento a ogni battito.
            reloaded = self.sessions.get_or_create(key)
            if reloaded is not session:
                logger.info(
                    "Auto-compact: reloaded session {} (archiving={})",
                    key, key in self._archiving,
                )
            session = reloaded
        return session, self.summary_for(session, key)

    def summary_for(self, session: Session, key: str) -> str | None:
        """Il riassunto archiviato da mettere nel prompt, letto dai metadati.

        Una sola fonte. C'era anche un percorso «caldo» in memoria, pieno dopo
        una compattazione per inattivita', che mostrava l'ultimo pezzo mentre i
        metadati di un quaderno ne tengono diversi (``accumulate_summary``):
        due risposte alla stessa domanda. La sessione e' gia' in memoria, quindi
        leggere i metadati non costa niente.
        """
        if self._is_internal_session(key):
            return None
        meta = session.metadata.get("_last_summary")
        if not isinstance(meta, dict):
            return None
        state = meta.get("working_state")
        if not meta.get("text") and not state:
            return None
        try:
            last_active = datetime.fromisoformat(meta["last_active"])
        except (KeyError, TypeError, ValueError):
            return None
        return self._format_summary(
            str(meta.get("text") or ""), last_active,
            working_state=state if isinstance(state, str) else None,
            working_state_at=meta.get("working_state_at"),
        )
