"""Consolidator — memoria a due fasi (estratto da memory.py).

Consolida la history di sessione sotto il **lock rientrante per-task**
condiviso (invariante Fase 1: turno e consolidation condividono lo stesso
dominio di lock). Spostato verbatim da ``memory.py``; ``MemoryStore`` e le
costanti d'archivio sono importate da lì. ``memory`` re-esporta ``Consolidator``
in coda per preservare l'API (``from jenny.agent.memory import Consolidator``).
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from loguru import logger

from jenny.agent.context_governor import blank_closed_reasoning, closed_reasoning_can_be_blank
from jenny.agent.hook import AgentHook, AgentHookContext
from jenny.agent.memory import (
    _ARCHIVE_SUMMARY_MAX_CHARS,
    _RAW_ARCHIVE_MAX_CHARS,
    MemoryStore,
    iter_fact_lines,
)
from jenny.providers.opencode import conversation_scope
from jenny.security.workspace_access import WorkspaceScopeResolver
from jenny.session.history_meta import COMPACTED_META
from jenny.session.keys import is_project_session_key, project_name
from jenny.session.manager import (
    CLOSED_UNTIL_METADATA_KEY,
    DIARY_HARVEST_METADATA_KEY,
    Session,
)
from jenny.utils.helpers import (
    CHARS_PER_TOKEN,
    channel_delivery_aware_user_start,
    estimate_message_tokens,
    estimate_prompt_tokens_chain,
    find_legal_message_start,
    recent_message_start_index,
    truncate_text,
    truncate_text_to_tokens,
)
from jenny.utils.path import append_lines_durable
from jenny.utils.prompt_templates import render_template
from jenny.utils.wiki_paths import discover_wiki_roots

if TYPE_CHECKING:
    from jenny.agent.session_locks import ReentrantSessionLock, SessionLocks
    from jenny.providers.base import LLMProvider
    from jenny.session.manager import SessionManager


# Dove un progetto tiene la copia grezza di quel che la compattazione gli
# rimuove dalla sessione. Sotto ``raw/`` e **accanto** a ``raw/journal/``:
#
# - ``raw/`` perché una conversazione è materiale grezzo per definizione — è la
#   stessa ragione per cui il diario sta lì (v. ``wiki_paths.JOURNAL_DIRNAME``) —
#   e perché è il ramo che nessun sottosistema cammina: albero, grafo, ricerca e
#   impronta guardano solo ``wiki/``, quindi una cartella qui non chiede a
#   nessuno di imparare a non trattarla da pagina.
# - **Accanto** e non *dentro* il diario, che è la scelta vera: una pagina di
#   diario è un fatto per riga, append-only, con un cursore di righe che
#   Dream avanza. Rovesciarci dentro una conversazione intera gli farebbe
#   promuovere un dump a pagina, cioè romperebbe l'unico consumatore del diario
#   per salvare dei byte che non gli servono.
#
# Il lint della wiki non ci passa: chiede un riassunto solo a
# ``raw/articles|papers|notes`` e controlla la forma solo di ``raw/journal/``.
_PROJECT_COMPACTED_SUBDIR = "raw/compacted"

# Il default della sottocartella dei progetti. Letto dal risolutore del turno
# invece di riscritto, perché è la stessa cartella: due letterali ``"wikis"``
# sarebbero due cose da tenere allineate, e la conseguenza di disallinearle è
# che questa copia finisce dove nessuno la cerca. Resta solo un default: chi
# costruisce il Consolidator passa la ``wikis_dir`` configurata, perché su
# un'installazione che l'ha cambiata cercare qui non troverebbe il progetto.
_PROJECTS_SUBDIR = WorkspaceScopeResolver.projects_subdir


# La finestra ridotta **di un turno**, per le consolidazioni che partono dal suo
# task (v. :meth:`Consolidator.reduced_window`). Una ``ContextVar`` e non un
# attributo: i turni delle altre sessioni girano in altri task e non la vedono.
_WINDOW_OVERRIDE: ContextVar[int | None] = ContextVar("consolidator_window_override", default=None)


def _estimate_tokens(text: str) -> int:
    """Stima in token, con la stessa convenzione di ``truncate_text_to_tokens``.

    Quattro caratteri per token, e conta che sia la *stessa* convenzione del
    troncatore: se qui si stimasse più fine, il budget sottratto e il budget
    applicato divergerebbero, e la differenza si manifesterebbe come una
    richiesta fuori finestra invece che come un troncamento.
    """
    return len(text) // CHARS_PER_TOKEN


# Quanto riassunto archiviato torna nel prompt di un quaderno, al massimo.
SUMMARY_MAX_CHARS = 6_000

# Le righe che un riassunto oltre il tetto perde per prime, in quest'ordine
# (v. :func:`accumulate_summary`).
_PRUNED_FIRST = ("[skip]", "[ephemeral]")


# Il confine fra i fatti (per Dream) e lo stato del lavoro (per il prompt) nella
# risposta di un archivio con passaggio di consegne (``consolidator_handoff.md``).
_WORKING_STATE_MARKER = re.compile(
    r"^\s*#{1,4}\s*working state\s*:?\s*$", re.IGNORECASE | re.MULTILINE,
)
WORKING_STATE_MAX_CHARS = 2_000


def split_working_state(text: str) -> tuple[str, str | None]:
    """I fatti e lo stato del lavoro di una risposta, separati.

    Senza il confine la risposta e' tutta fatti, come prima che esistesse: un
    modello che non lo scrive non porta niente di temporaneo nella memoria, perde
    solo lo stato. Quel che sta dopo il confine non va mai a ``history.jsonl``:
    Dream lo prenderebbe per un fatto.
    """
    match = _WORKING_STATE_MARKER.search(text)
    if match is None:
        return text, None
    facts = text[: match.start()].strip() or "(nothing)"
    state = text[match.end():].strip()[:WORKING_STATE_MAX_CHARS]
    return facts, state or None


def with_working_state(meta: dict[str, Any], state: str | None, when: datetime) -> dict[str, Any]:
    """*meta* (un ``_last_summary``) con lo stato del lavoro di questa compattazione.

    Uno solo, il piu' recente: a differenza dei fatti non si accumula, perche'
    ogni stato riscrive il precedente (``consolidator_handoff.md`` glielo passa).
    Una compattazione che non ne ha scritto toglie quello vecchio, che descrive
    un punto della conversazione ormai archiviato anche lui.
    """
    meta = dict(meta)
    if state:
        meta["working_state"] = state
        meta["working_state_at"] = when.isoformat(timespec="minutes")
    else:
        meta.pop("working_state", None)
        meta.pop("working_state_at", None)
    return meta


def last_working_state(session: Session) -> str | None:
    """Lo stato del lavoro dell'ultima compattazione di *session*, da aggiornare."""
    meta = session.metadata.get("_last_summary")
    state = meta.get("working_state") if isinstance(meta, dict) else None
    return state if isinstance(state, str) and state.strip() else None


def accumulate_summary(previous: Any, texts: list[str], when: datetime) -> dict[str, Any]:
    """Il riassunto di un quaderno con i pezzi nuovi in coda, datati.

    I pezzi stanno in ``pieces`` (``[{"at", "text"}]``) e ``text`` e' la loro
    resa, cosi' chi legge solo ``text`` (la stima, il prompt) non cambia. Un
    riassunto nel formato di prima diventa il primo pezzo. Oltre
    :data:`SUMMARY_MAX_CHARS` cadono i pezzi piu' vecchi, e la resa lo dice.
    """
    pieces: list[dict[str, str]] = []
    if isinstance(previous, dict):
        old = previous.get("pieces")
        if isinstance(old, list):
            pieces = [p for p in old if isinstance(p, dict) and p.get("text")]
        elif previous.get("text"):
            pieces = [{"at": str(previous.get("last_active") or ""), "text": str(previous["text"])}]
    stamp = when.isoformat(timespec="minutes")
    # Solo testo: un riassunto che non lo e' (un doppio di prova, un provider
    # che risponde altro) non e' un pezzo, e non deve far cadere la compattazione.
    pieces += [{"at": stamp, "text": t.strip()} for t in texts
               if isinstance(t, str) and t.strip()]

    def size() -> int:
        return sum(len(p["text"]) + 40 for p in pieces)

    # Prima di perdere un pezzo intero se ne tolgono, dal piu' vecchio, le righe
    # che valgono meno: sul Titan, dopo un'ora di prove, il tetto faceva gia'
    # cadere i primi pezzi, e con loro le app create all'inizio della sessione.
    # Prima le ``[skip]``, che il consolidatore stesso ha giudicato da non
    # tenere, poi le ``[ephemeral]`` (lo stato di un lavoro di quel momento).
    # Fino al 12/10/2026 si toglievano solo le seconde, e le ``[skip]`` restavano
    # tutte: nel quaderno etf-finance del Titan erano 1.531 caratteri su 4.837,
    # mentre i pezzi piu' vecchi, con i loro fatti, erano gia' caduti.
    for mark in _PRUNED_FIRST:
        for piece in pieces[:-1]:
            if size() <= SUMMARY_MAX_CHARS:
                break
            kept = [ln for ln in piece["text"].splitlines()
                    if not ln.lstrip("- ").startswith(mark)]
            piece["text"] = "\n".join(kept).strip()
    pieces = [p for p in pieces if p["text"]]
    dropped = 0
    while len(pieces) > 1 and size() > SUMMARY_MAX_CHARS:
        pieces.pop(0)
        dropped += 1
    lines = ["(older summaries left out)"] if dropped else []
    lines += [f"[{p['at'][:16]}]\n{p['text']}" for p in pieces]
    return {"text": "\n\n".join(lines), "last_active": when.isoformat(), "pieces": pieces}


class Consolidator:
    """Lightweight consolidation: summarizes evicted messages into history.jsonl."""

    _MAX_CONSOLIDATION_ROUNDS = 5
    # Riassunti consentiti in linea, prima di un turno (v. maybe_consolidate_by_tokens).
    INLINE_ROUNDS = 1

    # Turni di fila con la consolidazione per lunghezza fallita, sulla stessa
    # sessione, prima di ripiegare sul dump grezzo e avanzare.
    # Sotto la soglia un fallimento non avanza niente e il turno dopo
    # riprova; alla soglia si torna al comportamento di prima, perche' un chunk
    # che il modello rifiuta *per la sua forma* costerebbe altrimenti una
    # chiamata a ogni turno, per sempre, con la sessione che cresce.
    _TOKEN_FAILURES_BEFORE_RAW_DUMP = 3

    _SAFETY_BUFFER = 1024  # extra headroom for tokenizer estimation drift

    def __init__(
        self,
        store: MemoryStore,
        provider: LLMProvider,
        model: str,
        sessions: SessionManager,
        context_window_tokens: int,
        build_messages: Callable[..., list[dict[str, Any]]],
        get_tool_definitions: Callable[[], list[dict[str, Any]]],
        max_completion_tokens: int = 4096,
        consolidation_ratio: float = 0.5,
        session_locks: "SessionLocks | None" = None,
        projects_subdir: str = _PROJECTS_SUBDIR,
        usage_hooks: Iterable[AgentHook] = (),
    ):
        self.store = store
        self.provider = provider
        self.model = model
        self.sessions = sessions
        self.context_window_tokens = context_window_tokens
        self.max_completion_tokens = max_completion_tokens
        self.consolidation_ratio = consolidation_ratio
        self._build_messages = build_messages
        self._get_tool_definitions = get_tool_definitions
        # La ``config.wiki.wikis_dir`` viva, non il default: la copia della coda
        # di un progetto si scrive dentro la cartella del progetto, e su
        # un'installazione che ha spostato i progetti il default cercherebbe
        # dove non c'è niente — cioè rifiuterebbe di compattare per sempre.
        self._projects_subdir = projects_subdir
        # Dominio di lock condiviso col turno (AgentLoop). Se non iniettato (es.
        # costruzione diretta nei test) ne crea uno privato: la consolidation
        # resta serializzata con sé stessa, ma perde la mutua esclusione col
        # turno — che in produzione arriva sempre iniettata dall'AgentLoop.
        from jenny.agent.session_locks import SessionLocks

        self._session_locks: SessionLocks = session_locks or SessionLocks()
        # Il conto di ``_TOKEN_FAILURES_BEFORE_RAW_DUMP``, per sessione. In
        # memoria e non nei metadata: un riavvio che lo azzera concede al
        # modello tre tentativi in piu', che e' il verso innocuo dello sbaglio.
        self._token_failures: dict[str, int] = {}
        # Il turno che ha contato l'ultimo fallimento, per sessione. Un turno
        # chiama la consolidazione piu' volte (prima del prompt, dopo il
        # salvataggio, dopo un overflow): la soglia conta i turni, non le
        # chiamate, altrimenti due turni di modello giu' bastavano per la resa.
        self._token_failure_turns: dict[str, str] = {}
        # Gli hook di misura del loop (oggi ``TokenUsageHook``): la chiamata di
        # consolidazione va al provider da sé, fuori da ogni ``AgentRunner``, e
        # senza questi la sua spesa non arrivava in ``token-usage.json``.
        # Si registra sotto la chiave della sessione
        # consolidata.
        self.usage_hooks: list[AgentHook] = list(usage_hooks)

    def set_provider(
        self,
        provider: LLMProvider,
        model: str,
        context_window_tokens: int,
    ) -> None:
        self.provider = provider
        self.model = model
        self.context_window_tokens = context_window_tokens
        self.max_completion_tokens = provider.generation.max_tokens

    def get_lock(self, session_key: str) -> "ReentrantSessionLock":
        """Return the shared per-session lock (same object the turn uses)."""
        return self._session_locks.get(session_key)

    def pick_consolidation_boundary(
        self,
        session: Session,
        tokens_to_remove: int,
    ) -> tuple[int, int] | None:
        """Pick a user-turn boundary that removes enough old prompt tokens."""
        start = session.last_consolidated
        if start >= len(session.messages) or tokens_to_remove <= 0:
            return None

        removed_tokens = 0
        last_boundary: tuple[int, int] | None = None
        # Stessa unita' della stima: se i ragionamenti dei turni chiusi non
        # partono, non contano nemmeno in cio' che si toglie.
        blank = self._blanks_closed_reasoning()
        for idx in range(start, len(session.messages)):
            message = session.messages[idx]
            if idx > start and message.get("role") == "user":
                last_boundary = (idx, removed_tokens)
                if removed_tokens >= tokens_to_remove:
                    return last_boundary
            # Una riga sostituita dal checkpoint di un turno lungo non e' nel
            # prompt (``Session.get_history`` la salta): toglierla non libera niente.
            if message.get(COMPACTED_META):
                continue
            if blank and message.get("role") == "assistant" and message.get("reasoning_content"):
                message = {**message, "reasoning_content": ""}
            removed_tokens += estimate_message_tokens(message)

        return last_boundary

    @staticmethod
    def _full_unconsolidated_history(session: Session) -> list[dict[str, Any]]:
        """Return the whole unconsolidated tail for consolidation decisions."""
        unconsolidated_count = len(session.messages) - session.last_consolidated
        if unconsolidated_count <= 0:
            return []
        return session.get_history(
            max_messages=unconsolidated_count,
            include_timestamps=True,
        )

    @staticmethod
    def _replay_overflow_boundary(
        session: Session,
        replay_max_messages: int | None,
    ) -> int | None:
        if not replay_max_messages or replay_max_messages <= 0:
            return None
        # Come ``Session.get_history``, di cui rifa' il taglio: le righe sostituite
        # dal checkpoint di un turno lungo non contano nella finestra.
        tail = [
            (idx, message)
            for idx, message in enumerate(
                session.messages[session.last_consolidated:], session.last_consolidated)
            if not message.get(COMPACTED_META)
        ]
        if len(tail) <= replay_max_messages:
            return None

        tail_messages = [message for _idx, message in tail]
        start_idx = recent_message_start_index(
            tail_messages,
            replay_max_messages,
            extend_to_user=True,
        )
        sliced = tail[start_idx:]
        user_start = channel_delivery_aware_user_start(
            [message for _idx, message in sliced]
        )
        if user_start is not None:
            sliced = sliced[user_start:]

        legal_start = find_legal_message_start([message for _idx, message in sliced])
        if legal_start:
            sliced = sliced[legal_start:]
        if not sliced:
            return len(session.messages)

        first_visible_idx = sliced[0][0]
        if first_visible_idx <= session.last_consolidated:
            return None
        return first_visible_idx

    async def _consolidate_replay_overflow(
        self,
        session: Session,
        replay_max_messages: int | None,
        working_state_out: list[str] | None = None,
    ) -> str | None:
        """Archive messages that would be hidden by the replay message window."""
        end_idx = self._replay_overflow_boundary(session, replay_max_messages)
        if end_idx is None:
            return None
        chunk = session.messages[session.last_consolidated:end_idx]
        if not chunk:
            return None
        logger.info(
            "Replay-window consolidation for {}: chunk={} msgs, replay_max={}",
            session.key,
            len(chunk),
            replay_max_messages,
        )
        summary = await self.archive(
            chunk,
            session_key=session.key,
            handoff=True,
            previous_working_state=last_working_state(session),
            working_state_out=working_state_out,
        )
        session.last_consolidated = end_idx
        self.sessions.save(session)
        return summary

    def _persist_summaries(
        self,
        session: Session,
        summaries: list[str],
        working_state: str | None = None,
    ) -> None:
        """I riassunti di questa compattazione, nel riassunto che torna nel prompt.

        **Si accumulano, in ogni posto**: e' l'unico modo in cui la parte
        archiviata della conversazione torna al modello. Fino al 07/10/2026 ogni
        compattazione sovrascriveva la precedente, e in una sessione lunga il
        modello vedeva solo l'ultimo pezzo; fino al 27/11/2026 nella chat
        personale restava l'ultimo, perche' la' l'archivio tornava come
        ``# Recent History`` — che una conversazione dell'utente non ha piu'.
        """
        texts = [t for t in summaries if t and t != "(nothing)"]
        if not texts and not working_state:
            return
        previous = session.metadata.get("_last_summary")
        meta = accumulate_summary(previous, texts, session.updated_at)
        session.metadata["_last_summary"] = with_working_state(
            meta, working_state, session.updated_at)
        self.sessions.save(session)

    def estimate_session_prompt_tokens(
        self,
        session: Session,
    ) -> tuple[int, str]:
        """Estimate prompt size from the full unconsolidated session tail."""
        history = self._full_unconsolidated_history(session)
        channel, chat_id = (session.key.split(":", 1) if ":" in session.key else (None, None))
        # Include archived summary in estimation so the budget accounts for it.
        meta = session.metadata.get("_last_summary")
        summary = meta.get("text") if isinstance(meta, dict) else None
        probe_messages = self._build_messages(
            history=history,
            current_message="[token-probe]",
            channel=channel,
            chat_id=chat_id,
            sender_id=None,
            session_summary=summary,
            session_metadata=session.metadata,
            session_key=session.key,
            workspace=self._probe_workspace(session.key),
        )
        if self._blanks_closed_reasoning():
            # La stima misura la richiesta che partira': v. ``blank_closed_reasoning``.
            probe_messages = blank_closed_reasoning(probe_messages, flagged_only=True)
        return estimate_prompt_tokens_chain(
            self.provider,
            self.model,
            probe_messages,
            self._get_tool_definitions(),
        )

    def _blanks_closed_reasoning(self) -> bool:
        return closed_reasoning_can_be_blank(self.provider, self.model)

    @property
    def _workspace_scopes(self) -> WorkspaceScopeResolver:
        """**Il risolutore del turno, non una seconda aritmetica di percorsi.**

        "Quale cartella" ha un solo proprietario:
        ``WorkspaceScopeResolver.for_project``, la stessa chiamata che
        ``AgentLoop`` fa per le sessioni di progetto. Comporre qui un
        ``workspace / wikis_dir / nome`` a mano vorrebbe dire una seconda
        risposta alla stessa domanda, con la sua guardia sui ``..`` da riscrivere
        e da tenere allineata (la lezione di ``WorkspaceScope.write_root``).

        Gli ingressi sono i due che questa classe ha gia', e sono gli **unici
        due** che ``for_project`` legge: la radice dello store e la ``wikis_dir``
        configurata. ``default_restrict_to_workspace`` non entra in quel percorso
        — dentro un progetto lo scope e' ``restricted`` per definizione — quindi
        non c'e' un terzo dato da tenere allineato.

        Proprieta' e non attributo del costruttore, per la stessa ragione per cui
        ``_project_dump_dir`` legge ``self.store.workspace`` al momento dell'uso:
        ``store`` puo' essere un doppio, e costringerlo a esporre ``workspace``
        solo per costruire questo oggetto trasformerebbe una dipendenza di una
        funzione in una dipendenza di **tutta** la classe.
        """
        return WorkspaceScopeResolver(
            default_workspace=self.store.workspace,
            default_restrict_to_workspace=True,
            projects_subdir=self._projects_subdir,
        )

    def _probe_workspace(self, session_key: str) -> Path | None:
        """La radice su cui la sonda costruisce il prompt. **T3.8.**

        Fino a T3.8 la sonda non passava ``workspace``, quindi per una sessione
        ``project:*`` costruiva il prompt sulla radice dell'installazione: il
        blocco di progetto — mappa, pagine, ``AGENTS.md`` del progetto — restava
        **fuori dalla stima**. La conseguenza non era un numero curioso: la
        decisione di autocompattazione e ``/status`` leggevano un valore
        sistematicamente basso proprio sulle sessioni il cui prompt e' cresciuto
        di piu', cioe' la compattazione arrivava tardi dove serviva prima.

        La cartella si chiede al **risolutore del turno**, con la stessa chiamata
        che ``AgentLoop`` usa per le sessioni di progetto
        (``workspace_scopes.for_project``): la sonda deve misurare il prompt che
        il turno costruira', e due strade per la stessa cartella divergono.

        ``for_turn`` non serve e sarebbe sbagliato: vuole il *canale* del
        messaggio, e qui non c'e' un messaggio — il canale che questa classe
        ricava dalla chiave (``"project"``) non e' quello scoped, quindi
        ``for_turn`` ricadrebbe sulla radice di default, cioe' sul difetto.

        ``None`` fuori dai progetti, che e' il default di ``build_messages``:
        sessione personale e sessioni interne (cron, Dream) sono
        misurate esattamente come prima.
        """
        if not is_project_session_key(session_key):
            return None
        return self._workspace_scopes.for_project(session_key).project_path

    @property
    def _window(self) -> int:
        """La finestra con cui consolidare adesso: quella ridotta del turno, se c'e'."""
        override = _WINDOW_OVERRIDE.get()
        return override if override is not None else self.context_window_tokens

    @contextmanager
    def reduced_window(self, tokens: int) -> Iterator[None]:
        """Consolida con *tokens* di finestra, solo dentro il blocco e solo in questo task.

        Lo usa il recupero da un overflow di contesto.
        Prima il callback scriveva la finestra ridotta in ``context_window_tokens``,
        e da li' valeva per ogni consolidazione successiva di ogni sessione fino
        al riavvio.
        """
        token = _WINDOW_OVERRIDE.set(tokens)
        try:
            yield
        finally:
            _WINDOW_OVERRIDE.reset(token)

    @property
    def _input_token_budget(self) -> int:
        """Available input token budget for consolidation LLM."""
        return self._window - self.max_completion_tokens - self._SAFETY_BUFFER

    def _truncate_to_token_budget(self, text: str, *, reserved_tokens: int = 0) -> str:
        """Truncate text so it fits within the consolidation LLM's token budget.

        *reserved_tokens* è lo spazio già speso nel system prompt da qualcosa
        che non è la conversazione — oggi il blocco "già registrato" della
        fase 4. Va sottratto qui e non altrove: il budget è la finestra del
        modello meno la risposta, e un blocco aggiunto al system senza toglierlo
        da questo conto è una richiesta che sfora la finestra, cioè una
        consolidation che fallisce e raw-dumpa la conversazione in history.
        """
        budget = self._input_token_budget - max(0, reserved_tokens)
        if budget <= 0:
            return truncate_text(text, _RAW_ARCHIVE_MAX_CHARS)
        return truncate_text_to_tokens(text, budget)

    def messages_fitting_budget(
        self, messages: list[dict], *, session_key: str | None = None,
    ) -> int:
        """Quanti dei primi *messages* entrano **interi** nell'input di :meth:`archive`.

        :meth:`archive` tronca l'input al budget del modello, e il troncamento
        taglia la coda: chi segna dei messaggi come riassunti deve sapere quanti
        ci sono entrati davvero. Il conto e' quello di
        ``archive``: il budget d'input meno il blocco "già registrato", in
        caratteri a ``CHARS_PER_TOKEN``. Almeno uno, se ce n'e': un messaggio che
        da solo sfora si tronca comunque, e zero vorrebbe dire non avanzare mai.
        """
        if not messages:
            return 0
        known = self.store.get_known_facts_context(session_key=session_key)
        budget = self._input_token_budget - _estimate_tokens(known)
        limit = budget * CHARS_PER_TOKEN if budget > 0 else _RAW_ARCHIVE_MAX_CHARS
        used = 0
        count = 0
        for message in messages:
            cost = len(MemoryStore._format_messages([message]))
            if cost:
                cost += 1 if used else 0
            if count and used + cost > limit:
                break
            used += cost
            count += 1
        return count

    async def _record_usage(self, response: Any, session_key: str | None) -> None:
        """Passa l'usage di una chiamata agli hook di misura, come un'iterazione.

        Un hook che solleva non rompe la consolidazione: e' contabilita', e il
        riassunto conta di piu'.
        """
        if not self.usage_hooks:
            return
        usage = getattr(response, "usage", None)
        context = AgentHookContext(
            iteration=0,
            messages=[],
            response=response,
            usage=dict(usage) if isinstance(usage, dict) else {},
            session_key=session_key,
        )
        for hook in self.usage_hooks:
            try:
                await hook.after_iteration(context)
            except Exception:
                logger.exception("Usage hook {} failed on a consolidation call", type(hook).__name__)

    async def archive(
        self,
        messages: list[dict],
        *,
        session_key: str | None = None,
        summary_messages: list[dict] | None = None,
        prompt_visible: bool = True,
        raw_dump_on_failure: bool = True,
        handoff: bool = False,
        previous_working_state: str | None = None,
        working_state_out: list[str] | None = None,
    ) -> str | None:
        """Summarize messages via LLM and append to history.jsonl.

        ``messages`` are the messages being archived (removed from the live
        session); they are what gets raw-dumped if the LLM call fails.
        ``summary_messages``, when given, lets callers include retained
        messages in the summary without archiving them.

        ``prompt_visible=False`` scrive la voce per Dream e non per i prompt di
        turno: e' ``/new``, che archivia qui una conversazione che l'utente ha
        deciso di non avere piu' davanti (v. ``MemoryStore.append_history``). Il
        default resta ``True``, che e' il caso normale — l'auto-compattazione
        riassume una conversazione **che continua**, e il modello deve
        continuare a vederne la coda.

        ``raw_dump_on_failure=False`` non scrive niente quando la chiamata
        fallisce: e' per chi **riprova** (la compattazione per inattivita', quella
        per lunghezza sotto la soglia dei fallimenti), perche' il dump e' tagliato a
        ``_RAW_ARCHIVE_MAX_CHARS`` e ogni riprova ne scriverebbe un altro. Chi lo
        passa non deve dare per consolidati i messaggi quando torna ``None``.

        ``handoff=True`` chiede, oltre ai fatti, lo **stato del lavoro**: dove
        era arrivata la conversazione, per i turni che la continuano
        (``consolidator_handoff.md``). E' per le compattazioni di una
        conversazione che va avanti — per lunghezza e per inattivita' — non per
        ``/new`` ne' per la raccolta del diario. Lo stato non va in
        ``history.jsonl``: finisce in *working_state_out*, e il chiamante lo mette
        nel riassunto che torna nel prompt. *previous_working_state* e' quello
        della compattazione prima, da aggiornare.

        Returns the summary text on success, None if nothing to archive.
        """
        if not messages:
            return None
        messages_to_summarize = summary_messages if summary_messages is not None else messages
        try:
            formatted = MemoryStore._format_messages(messages_to_summarize)
            if not formatted.strip():
                # Niente da riassumere — per esempio solo le righe di un turno
                # annullato con «Torna a prima», che ``_format_messages`` salta:
                # una chiamata col messaggio vuoto qualche provider la rifiuta, e
                # chi riprova riproverebbe per sempre. «Niente» è un riassunto.
                return "(nothing)"
            # Il blocco sta nel system e non in coda alla conversazione: è
            # istruzione, non materiale da riassumere, e in fondo al messaggio
            # utente si leggerebbe come l'ultima cosa detta nella chat.
            known = self.store.get_known_facts_context(session_key=session_key)
            system = render_template("agent/consolidator_archive.md", strip=True)
            # Si riserva quel che si aggiunge al prompt fisso, come per il blocco
            # «già registrato»: il prompt fisso resta fuori dal conto, come in
            # ``messages_fitting_budget``.
            extra = known
            if handoff:
                addendum = render_template(
                    "agent/consolidator_handoff.md",
                    strip=True,
                    previous=(previous_working_state or "").strip(),
                )
                system = f"{system}\n\n{addendum}"
                extra = f"{addendum}\n\n{known}"
            if known:
                system = f"{system}\n\n{known}"
            formatted = self._truncate_to_token_budget(
                formatted, reserved_tokens=_estimate_tokens(extra),
            )
            # Chiamata ausiliaria, fuori dal turno: senza questo scope
            # partirebbe senza dire a quale conversazione appartiene, ed è
            # proprio la compattazione a riassumere *quella* conversazione.
            # Con un tetto: senza, una chiamata rimasta appesa teneva la sessione
            # in ``AutoCompact._archiving`` fino al riavvio, cioe' senza piu'
            # compattazione per inattivita' (visto su jenny_s22 il 26/10/2026: la
            # chiamata delle 00:53 ancora senza risposta alle 01:12). Allo scadere
            # e' un fallimento come gli altri, e chi riprova riprova.
            from jenny.config.runtime_env import llm_timeout_s

            timeout_s = llm_timeout_s()
            with conversation_scope(session_key):
                call = self.provider.chat_with_retry(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": system},
                        {"role": "user", "content": formatted},
                    ],
                    tools=None,
                    tool_choice=None,
                    # Riassumere non chiede ragionamento: con l'effort dei
                    # default (medium) il modello pensava a lungo prima di un
                    # testo che sa scrivere di getto, e la sessione restava
                    # ferma ad aspettarlo.
                    reasoning_effort="low",
                )
                response = await (
                    asyncio.wait_for(call, timeout=timeout_s) if timeout_s > 0 else call
                )
            await self._record_usage(response, session_key)
            if response.finish_reason == "error":
                raise RuntimeError(f"LLM returned error: {response.content}")
            summary = response.content or "[no summary]"
            if handoff:
                summary, state = split_working_state(summary)
                if state and working_state_out is not None:
                    working_state_out.append(state)
            self._log_extraction(summary, known, session_key)
            # L'I/O di MemoryStore è bloccante-by-design (open+write+fsync sotto
            # threading.Lock): girando qui in un metodo async, lo spostiamo fuori
            # dall'event loop con to_thread per non bloccare il loop sul fsync.
            await asyncio.to_thread(
                self.store.append_history,
                summary,
                max_chars=_ARCHIVE_SUMMARY_MAX_CHARS,
                session_key=session_key,
                prompt_visible=prompt_visible,
            )
            return summary
        except Exception:
            if not raw_dump_on_failure:
                logger.warning(
                    "Consolidation LLM call failed for {}; nothing written, it will be retried",
                    session_key or "-",
                )
                return None
            logger.warning("Consolidation LLM call failed, raw-dumping to history")
            await asyncio.to_thread(
                self.store.raw_archive,
                messages,
                session_key=session_key,
                prompt_visible=prompt_visible,
            )
            return None

    @staticmethod
    def _log_extraction(summary: str, known: str, session_key: str | None) -> None:
        """La misura della fase 4: quanto di ciò che esce era già dentro.

        ``repeats`` conta le ripetizioni **verbatim**, ed è quindi un limite
        inferiore: un fatto riestratto con altre parole non lo tocca. È scritto
        così di proposito — l'alternativa sarebbe un confronto approssimato, che
        darebbe un numero più alto e meno vero. Serve come segnale, non come
        percentuale: sopra zero vuol dire che il blocco è nel prompt e il
        modello lo sta ignorando, che è l'unico esito di questa fase che nessun
        test locale può vedere.
        """
        from jenny.agent.tools.memory_entries import entry_id, parse_entries

        facts = [fact for mark, fact in iter_fact_lines(summary) if mark != "skip"]
        known_ids = {entry.id for entry in parse_entries(known)} if known else set()
        repeats = sum(1 for fact in facts if entry_id(f"- {fact}") in known_ids)
        logger.info(
            "Consolidation for {}: {} facts extracted, {} already recorded shown, "
            "{} verbatim repeats",
            session_key or "-",
            len(facts),
            len(known_ids),
            repeats,
        )

    async def maybe_consolidate_by_tokens(
        self,
        session: Session,
        *,
        replay_max_messages: int | None = None,
        max_rounds: int | None = None,
    ) -> None:
        """Loop: archive old messages until prompt fits within safe budget.

        The budget reserves space for completion tokens and a safety buffer
        so the LLM request never exceeds the context window.

        *max_rounds* limita i riassunti di questa chiamata. Prima di un turno si
        passa ``INLINE_ROUNDS``: con la stima onesta una sessione lunga ne
        chiederebbe fino a cinque, ognuno una chiamata al modello, e l'utente
        aspetterebbe minuti prima della risposta. Il resto lo fa il giro in
        background dopo il turno, e intanto il governatore del runner taglia.
        """
        if self._window <= 0:
            return

        lock = self.get_lock(session.key)
        async with lock:
            # Refresh session reference: AutoCompact may have replaced it.
            fresh = self.sessions.get_or_create(session.key)
            if fresh is not session:
                session = fresh
            if not session.messages:
                return

            budget = self._input_token_budget
            target = int(budget * self.consolidation_ratio)
            working: list[str] = []
            overflow_summary = await self._consolidate_replay_overflow(
                session,
                replay_max_messages,
                working_state_out=working,
            )
            summaries = [overflow_summary] if overflow_summary else []
            try:
                estimated, source = self.estimate_session_prompt_tokens(
                    session,
                )
            except Exception:
                logger.exception("Token estimation failed for {}", session.key)
                estimated, source = 0, "error"
            if estimated <= 0:
                self._persist_summaries(session, summaries, working[-1] if working else None)
                return
            if estimated < budget:
                unconsolidated_count = len(session.messages) - session.last_consolidated
                logger.debug(
                    "Token consolidation idle {}: {}/{} budget via {}, msgs={}",
                    session.key,
                    estimated,
                    budget,
                    source,
                    unconsolidated_count,
                )
                self._persist_summaries(session, summaries, working[-1] if working else None)
                return

            rounds = self._MAX_CONSOLIDATION_ROUNDS if max_rounds is None else max(
                0, min(max_rounds, self._MAX_CONSOLIDATION_ROUNDS))
            for round_num in range(rounds):
                if estimated <= target:
                    break

                boundary = self.pick_consolidation_boundary(session, max(1, estimated - target))
                if boundary is None:
                    logger.debug(
                        "Token consolidation: no safe boundary for {} (round {})",
                        session.key,
                        round_num,
                    )
                    break

                end_idx = boundary[0]

                chunk = session.messages[session.last_consolidated:end_idx]
                if not chunk:
                    break

                logger.info(
                    "Token consolidation round {} for {}: {}/{} via {}, chunk={} msgs",
                    round_num,
                    session.key,
                    estimated,
                    self._window,
                    source,
                    len(chunk),
                )
                # Un riassunto fallito **non** avanza il cursore.
                # Avanzava sempre, col dump grezzo per briciola: ma il
                # dump e' tagliato a ``_RAW_ARCHIVE_MAX_CHARS``, e i messaggi oltre
                # ``last_consolidated`` la compattazione per inattivita' li butta —
                # quindi quel che il taglio lasciava fuori spariva da sessione e
                # diario. Ora il chunk resta da consolidare, senza dump (niente
                # doppioni) e il turno dopo riprova; alla soglia dei fallimenti di
                # fila si torna al dump e all'avanzamento.
                # Il conto e' per turno: un secondo fallimento nello stesso turno
                # non avvicina la resa. Fuori da un turno (nessun id legato)
                # ogni chiamata conta da sola.
                from jenny.agent.tools.context import current_turn_id

                turn_id = current_turn_id()
                failures = self._token_failures.get(session.key, 0)
                same_turn = (
                    turn_id is not None
                    and self._token_failure_turns.get(session.key) == turn_id
                )
                counted = failures if same_turn else failures + 1
                give_up = counted >= self._TOKEN_FAILURES_BEFORE_RAW_DUMP
                summary = await self.archive(
                    chunk,
                    session_key=session.key,
                    raw_dump_on_failure=give_up,
                    handoff=True,
                    previous_working_state=working[-1] if working
                    else last_working_state(session),
                    working_state_out=working,
                )
                if not summary and not give_up:
                    self._token_failures[session.key] = counted
                    if turn_id is not None:
                        self._token_failure_turns[session.key] = turn_id
                    logger.warning(
                        "Token consolidation for {} failed ({} turns in a row); the chunk "
                        "stays unconsolidated and the next turn retries",
                        session.key, counted,
                    )
                    break
                self._token_failures.pop(session.key, None)
                self._token_failure_turns.pop(session.key, None)
                if summary:
                    summaries.append(summary)
                session.last_consolidated = end_idx
                self.sessions.save(session)
                if not summary:
                    # LLM is degraded — stop hammering it this call;
                    # the next invocation can retry a fresh chunk.
                    break

                try:
                    estimated, source = self.estimate_session_prompt_tokens(
                        session,
                    )
                except Exception:
                    logger.exception("Token estimation failed for {}", session.key)
                    estimated, source = 0, "error"
                if estimated <= 0:
                    break

            # Persist the last summary to session metadata so it can be injected
            # into the runtime context on the next prepare_session() call, aligning
            # the summary injection strategy with AutoCompact._archive().
            self._persist_summaries(session, summaries, working[-1] if working else None)

    async def compact_idle_session(
        self,
        session_key: str,
        max_suffix: int = 8,
    ) -> str | None:
        """Hard-truncate an idle session under the consolidation lock.

        Used by AutoCompact so all session mutation goes through a single
        lock-protected path.  Returns the summary text on success, ``None``
        if the LLM failed, or ``""`` if there was nothing to archive.

        **A LLM giu' la conversazione personale non si tronca**.
        Si troncava comunque, con il dump grezzo a fare da copia; ma il
        dump e' tagliato a ``_RAW_ARCHIVE_MAX_CHARS``, e in una conversazione
        lunga la maggior parte dei messaggi spariva da sessione e diario. Ora
        niente dump, niente troncatura e niente salvataggio: ``updated_at`` resta
        vecchio, la sessione resta scaduta e AutoCompact riprova (con il suo
        intervallo, v. ``AutoCompact._RETRY_AFTER_FAILURE_S``). Un progetto resta
        com'era: la sua copia integrale in ``raw/compacted/`` rende gia'
        reversibile la troncatura, e il suo caso ha i suoi test.
        """
        lock = self.get_lock(session_key)
        async with lock:
            self.sessions.invalidate(session_key)
            session = self.sessions.get_or_create(session_key)

            messages_to_summarize = list(session.messages[session.last_consolidated:])
            if not messages_to_summarize:
                session.updated_at = datetime.now()
                self.sessions.save(session)
                return ""

            probe = Session(
                key=session.key,
                messages=messages_to_summarize.copy(),
                created_at=session.created_at,
                updated_at=session.updated_at,
                metadata={},
                last_consolidated=0,
            )
            dropped, already_consolidated = probe.retain_recent_legal_suffix(max_suffix, extend_to_user=True)
            messages_to_keep = probe.messages
            messages_to_remove = dropped[already_consolidated:]

            if not messages_to_remove and not messages_to_keep:
                session.updated_at = datetime.now()
                self.sessions.save(session)
                return ""

            last_active = session.updated_at
            summary: str | None = ""
            working: list[str] = []
            is_project = is_project_session_key(session_key)
            if messages_to_remove:
                # Summarize the retained suffix too, but only remove/raw-dump
                # the messages that are no longer kept in the live session.
                summary = await self.archive(
                    messages_to_remove,
                    session_key=session_key,
                    summary_messages=messages_to_summarize,
                    raw_dump_on_failure=is_project,
                    handoff=True,
                    previous_working_state=last_working_state(session),
                    working_state_out=working,
                )

            if messages_to_remove and summary is None and not is_project:
                logger.warning(
                    "Idle-session compact for {} postponed: the summary call failed, so the "
                    "{} messages stay in the session; retrying at the next idle window",
                    session_key,
                    len(messages_to_remove),
                )
                return None

            if messages_to_remove and summary is None and is_project:
                # ``archive()`` ha fallito la chiamata LLM e ha raw-dumpato in
                # ``history.jsonl``. **Dall'08/09/2026 quel dump viene scritto
                # anche per un progetto** (``append_history`` non rifiuta più una
                # chiave ``project:``), e la copia qui serve lo stesso: sono due
                # depositi per due lettori diversi. Il dump in history è la coda
                # da cui Dream estrae i fatti *sulla persona*, e da un prompt di
                # progetto non è raggiungibile — il filtro di
                # ``read_recent_history_for_prompt`` lo esclude. La copia invece
                # resta **dentro il progetto**, che è l'unico posto dove quella
                # conversazione può essere ritrovata da chi ci lavora.
                #
                # Quindi qui, e solo qui, la copia va fatta prima di troncare:
                # senza, la troncatura di sotto butterebbe i messaggi dal
                # progetto — e il fatto che una copia esista in una coda che il
                # progetto non può leggere non è un rimedio.
                copy = await asyncio.to_thread(
                    self._copy_removed_into_project, session_key, messages_to_remove
                )
                if copy is None:
                    # **Non si tronca.** Una compattazione mancata costa contesto
                    # alla prossima finestra di inattività, che riprova; una
                    # troncatura senza copia costa la conversazione. La sessione
                    # non viene nemmeno salvata: ``updated_at`` resta vecchio,
                    # quindi resta scaduta e AutoCompact la ripesca.
                    logger.warning(
                        "Idle-session compact for {} aborted: the LLM failed and no copy "
                        "could be written into the project, so the {} messages stay in the "
                        "session; retrying at the next idle window",
                        session_key,
                        len(messages_to_remove),
                    )
                    return None
                logger.info(
                    "Idle-session compact for {}: {} messages copied to {} before truncating",
                    session_key,
                    len(messages_to_remove),
                    copy,
                )

            state = working[-1] if working else None
            if (summary and summary != "(nothing)") or state:
                facts = [summary] if summary and summary != "(nothing)" else []
                previous = session.metadata.get("_last_summary")
                # In ogni posto i pezzi si accumulano (v. ``_persist_summaries``).
                meta = accumulate_summary(previous, facts, last_active)
                session.metadata["_last_summary"] = with_working_state(meta, state, last_active)

            # L'indice della raccolta del diario di un progetto conta i messaggi
            # della sessione: dopo la troncatura va riportato sui messaggi
            # tenuti, come fa ``Session.retain_recent_legal_suffix``. Rimasto
            # com'era puntava oltre la fine, e la raccolta saltava i messaggi
            # nuovi finché la sessione non tornava lunga come prima. Con un
            # riassunto riuscito la coda tenuta è già dentro (il riassunto copre
            # anche lei, v. ``summary_messages``); senza, restano raccolti solo
            # i tenuti che lo erano già.
            harvested = session.metadata.get(DIARY_HARVEST_METADATA_KEY)
            if isinstance(harvested, int) and not isinstance(harvested, bool):
                if messages_to_remove and summary:
                    harvested = len(messages_to_keep)
                else:
                    kept = {id(m) for m in messages_to_keep}
                    harvested = sum(
                        1 for i, m in enumerate(session.messages)
                        if i < harvested and id(m) in kept
                    )
                session.metadata[DIARY_HARVEST_METADATA_KEY] = harvested

            # Il segno di Dream scorre allo stesso modo: dei tenuti, quanti
            # erano già stati messi in ordine.
            closed = session.metadata.get(CLOSED_UNTIL_METADATA_KEY)
            if isinstance(closed, int) and not isinstance(closed, bool):
                kept_ids = {id(m) for m in messages_to_keep}
                session.metadata[CLOSED_UNTIL_METADATA_KEY] = sum(
                    1 for i, m in enumerate(session.messages)
                    if i < closed and id(m) in kept_ids
                )

            session.messages = messages_to_keep
            session.last_consolidated = 0
            session.updated_at = datetime.now()
            self.sessions.save(session)

            if messages_to_remove:
                logger.info(
                    "Idle-session compact for {}: archived={}, kept={}, summary={}",
                    session_key,
                    len(messages_to_remove),
                    len(messages_to_keep),
                    bool(summary),
                )

            return summary

    def _project_dump_dir(self, session_key: str) -> Path | None:
        """La cartella delle copie del progetto di *session_key*, o ``None``.

        Il nome del progetto si **cerca** fra le cartelle che esistono davvero
        invece di comporre un percorso: arriva da una chiave di sessione, cioè in
        ultima analisi da un client, e una ricerca per chiave in un dizionario non
        ha nessun ``..`` da validare — non c'è aritmetica di percorsi da
        sbagliare. Che la cartella sia una wiki vera viene gratis dalla stessa
        funzione, e serve: se il progetto è stato cancellato o rinominato non c'è
        posto dove scrivere, e il chiamante deve saperlo invece di inventarne uno
        (la lezione del passo 6, la stessa di ``for_project``).

        La sottocartella dei progetti arriva iniettata (``config.wiki.wikis_dir``),
        non dal default della classe: se la si leggesse dal default, su
        un'installazione che ha spostato i progetti questa ricerca non troverebbe
        mai niente e la compattazione di un progetto verrebbe rifiutata per
        sempre — un difetto silenzioso travestito da prudenza.
        """
        name = project_name(session_key)
        roots = discover_wiki_roots(self.store.workspace / self._projects_subdir)
        root = roots.get(name)
        return None if root is None else root / _PROJECT_COMPACTED_SUBDIR

    def _copy_removed_into_project(
        self,
        session_key: str,
        messages: list[dict],
    ) -> Path | None:
        """Copia *messages* dentro il progetto. Il percorso scritto, o ``None``.

        **JSONL, un messaggio per riga, e non il testo formattato** di
        ``raw_archive``: questa non è una briciola da rileggere, è la copia che
        rende reversibile la troncatura che le segue. Il formato è quello delle
        righe di un file di sessione (v. ``SessionManager.save``), quindi
        rimetterle dentro è un innesto e non una ricostruzione a mano; e non
        perde i messaggi senza ``content`` — un giro di tool — che
        ``_format_messages`` scarta perché a lui servono da riassumere.

        Niente tetto di lunghezza, per la stessa ragione: i tetti di
        ``raw_archive`` proteggono un prompt, e questo file in nessun prompt
        entra. Mezza copia non renderebbe reversibile mezza troncatura.

        In append e con ``fsync``: append perché due passate nello stesso secondo
        cadono sullo stesso nome e appendere non ne perde nessuna, ``fsync``
        perché subito dopo il chiamante butta gli originali — la copia deve
        essere su disco *prima*, non nella page cache.
        """
        directory = self._project_dump_dir(session_key)
        if directory is None:
            return None
        page = directory / f"{datetime.now():%Y%m%d-%H%M%S}.jsonl"
        try:
            directory.mkdir(parents=True, exist_ok=True)
            append_lines_durable(
                page, [json.dumps(message, ensure_ascii=False) for message in messages],
            )
        except (OSError, TypeError, ValueError) as exc:
            # ``TypeError``/``ValueError``: un messaggio non serializzabile in
            # JSON. Non è mai capitato — le sessioni si salvano con lo stesso
            # ``json.dumps`` — ma qui un'eccezione non gestita passerebbe per un
            # fallimento di ``compact_idle_session``, e la conversazione
            # resterebbe intera senza che nessuno dica perché.
            logger.warning("Project copy of the compacted tail failed ({}): {}", page, exc)
            return None
        return page
