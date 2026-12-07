"""``note`` — l'unico modo di tenere una cosa, uguale in ogni posto.

Prende il posto di ``journal_append`` (che resta come nome accettato: v.
``ToolRegistry``), e ne tiene la proprietà che contava: è **stretto**. Una riga,
aggiunta in coda dal codice, mai una riscrittura. Cambia che cosa si può
indirizzare:

- ``about="here"`` — il posto del turno. In un quaderno: la riga nel diario del
  giorno e nel registro (``memory/history.jsonl``), e — se si nomina una pagina
  — in fondo a quella pagina, datata. Nella chat principale: il registro, e la
  pagina se nominata.
- ``about="user"`` — un fatto su di te: una voce di ``USER.md``, da qualunque
  posto. Con ``replaces`` sostituisce una voce, e la formulazione vecchia va in
  archivio.
- ``about="rules"`` — una regola per questo posto: una riga nel suo ``AGENTS.md``.
- ``notebook="<nome>"`` — la riga va nel diario di quel quaderno, che la legge da
  lì. Sulla *pagina* di un altro quaderno si scrive solo se l'utente l'ha
  nominato in questo scambio.

Due cose le decide il codice e non il modello. **«Detto da te»** vale solo in un
turno aperto da un messaggio dell'utente (``agent/turn_origin.py``): negli altri
la riga è scritta ``inferred``, e la risposta lo dice. E una nota verso
``USER.md`` o ``AGENTS.md`` da un turno che ha in vista contenuto non fidato
diventa una **bozza** da approvare, a meno che i suoi nomi e numeri stiano nelle
parole dell'utente.
"""

from __future__ import annotations

import asyncio
import hashlib
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.agent import turn_work
from jenny.agent.tools.base import Tool, tool_parameters
from jenny.agent.tools.context import (
    current_request_context,
    current_turn_facts,
    current_turn_id,
)
from jenny.agent.tools.journal import (
    INFERRED_MARKER,
    SAID_MARKER,
    append_journal_line,
    notebook_roots,
)
from jenny.agent.tools.place_files import find_page, page_title, write_page
from jenny.agent.tools.schema import StringSchema, tool_parameters_schema
from jenny.security.subagent_policy import (
    current_subagent_policy,
    current_turn_taint,
    journal_touch,
)
from jenny.security.workspace_access import (
    READONLY_TOOL_REFUSAL,
    current_place,
    current_turn_is_readonly,
)
from jenny.session.keys import UNIFIED_SESSION_KEY
from jenny.session.places import Place, main_place, notebook_place
from jenny.utils.clock import local_now
from jenny.utils.page_notes import add_note, format_note
from jenny.utils.path import atomic_write
from jenny.utils.wiki_paths import (
    fold,
    is_private_notebook,
    private_flag_at_risk,
    private_flag_refusal,
)

__all__ = [
    "NOTE_ALIASES",
    "NoteTool",
    "PRIVATE_NOTEBOOK_REFUSAL",
    "RULES_MARKER",
    "add_rule",
    "said_by_the_user",
    "user_named",
]

# I nomi con cui lo strumento si lasciava chiamare. Le conversazioni dei
# quaderni hanno mesi di ``journal_append`` in cronologia, e un modello imita la
# propria cronologia: il registro li porta qui invece di rispondere «non esiste».
NOTE_ALIASES = ("journal_append",)

_MAX_TEXT_CHARS = 500

_ATTRIBUTIONS = {"said": SAID_MARKER, "inferred": INFERRED_MARKER}
_DEFAULT_ATTRIBUTION = "inferred"

_ABOUT = ("here", "user", "rules")

# Il blocco dell'``AGENTS.md`` di un posto in cui il codice aggiunge le regole
# dette a voce. Un segno e non un titolo, come per le note di una pagina
# (``utils/page_notes.py``): il file è dell'utente e nella sua lingua.
RULES_MARKER = "<!-- jenny:rules -->"

_USER_FILE = "USER.md"

# La risposta a ``about="user"`` in un quaderno privato (``private: true``
# nell'``AGENTS.md``): non si scrive niente, né in ``USER.md`` né in bozza. La
# usa anche la passata di Dream (``agent/dream.py``), con le stesse parole.
PRIVATE_NOTEBOOK_REFUSAL = (
    "Not kept: this notebook is private, and nothing said here is kept about the user. "
    "Nothing was written. If they ask you to keep it, keep it in this notebook with "
    "about='here'."
)

_PARAMETERS = tool_parameters_schema(
    text=StringSchema(
        "The fact, as one short line in the user's own terms: what will still be true next "
        "week. No leading '- ', no date: both are added. "
        f"At most {_MAX_TEXT_CHARS} characters."
    ),
    about=StringSchema(
        "'here' (default): something about this place's subject. 'user': a fact about the "
        "person themselves — who they are, what they like, their people; it travels "
        "everywhere, so not their health, sex, money troubles or faith unless they ask. "
        "'rules': how they want you to work in this place.",
        enum=list(_ABOUT),
    ),
    page=StringSchema(
        "With about='here': the page this belongs on, by its title. The line is added at the "
        "bottom of that page. Leave it empty when no page fits: the note is kept anyway."
    ),
    notebook=StringSchema(
        "With about='here': another notebook this fact belongs to, by name. Leave it empty "
        "for the place you are in."
    ),
    attribution=StringSchema(
        "'said' when the user stated it themselves; 'inferred' when you concluded it — "
        "including when you offered the options and they only rejected one. "
        "Defaults to 'inferred'.",
        enum=["said", "inferred"],
    ),
    replaces=StringSchema(
        "With about='user', when this corrects something already known: a few words of the "
        "old entry. The old wording is archived and this line takes its place."
    ),
    required=["text"],
)


def user_named(name: str, *, exchange: str) -> bool:
    """Se le parole dell'utente (*exchange*) nominano il quaderno *name*.

    Confronto largo di proposito: senza accenti né maiuscole, e senza i segni
    che un nome di cartella ha e una frase no («stato d'animo» nomina
    ``stato-danimo``). Un nome di una o due lettere non si cerca: comparirebbe
    dentro qualunque parola.
    """
    key = _squeeze(name)
    return len(key) >= 3 and key in _squeeze(exchange)


def _squeeze(text: str) -> str:
    return "".join(ch for ch in fold(text) if ch.isalnum())


@tool_parameters(_PARAMETERS)
class NoteTool(Tool):
    """Keep one fact: in this place, about the user, or as a rule."""

    # Nello scope dell'orchestratore di proposito, come lo era
    # ``journal_append``: tenere una cosa non deve costare un aiutante. Non nello
    # scope ``notebook``, che l'aiutante dei quaderni carica **insieme** a
    # ``subagent``: una classe in tutti e due farebbe collidere il nome.
    _scopes = {"core", "orchestrator", "subagent"}

    def __init__(
        self,
        *,
        workspace: str | Path | None = None,
        memory_store: Any = None,
        timezone: str | None = None,
        now: Any = None,
    ) -> None:
        self._workspace = Path(workspace) if workspace else None
        self._memory = memory_store
        # Il fuso in cui il modello legge l'ora: la riga porta l'ora in cui il
        # fatto è stato detto, non quella di sistema.
        self._timezone = timezone
        self._now = now

    def follow_timezone(self, name: str | None) -> None:
        self._timezone = name

    @classmethod
    def enabled(cls, ctx: Any) -> bool:
        return True

    @classmethod
    def create(cls, ctx: Any) -> Tool:
        return cls(
            workspace=getattr(ctx, "workspace", None),
            memory_store=getattr(ctx, "memory_store", None),
            timezone=getattr(ctx, "timezone", None),
        )

    aliases = NOTE_ALIASES

    @property
    def name(self) -> str:
        return "note"

    @property
    def description(self) -> str:
        return (
            "Keep one fact, the moment it is said and before you answer: a constraint, a "
            "decision, a preference, a name, a date, something done. One line, added by the "
            "code: it never rewrites anything, so it is always safe to call. about='here' "
            "keeps it in this place (name the `page` it belongs on and it also appears at "
            "the bottom of that page); about='user' keeps a fact about the person, from "
            "anywhere; about='rules' keeps how they want you to work here."
        )

    # ── Ingresso ─────────────────────────────────────────────────────────────

    async def execute(
        self,
        text: str = "",
        about: str = "",
        page: str = "",
        notebook: str = "",
        attribution: str = "",
        replaces: str = "",
        **_: Any,
    ) -> str:
        fact = " ".join((text or "").split())
        if not fact:
            return "Nothing to note: `text` was empty."
        if len(fact) > _MAX_TEXT_CHARS:
            return (
                f"Too long for a note ({len(fact)} characters, max {_MAX_TEXT_CHARS}). "
                "A note is one fact: split it, or it is page material."
            )
        where = (about or "here").strip().lower()
        if where not in _ABOUT:
            return f"Unknown `about` {about!r}: pass 'here', 'user' or 'rules'."
        choice, remark = self._attribution(attribution)
        if current_turn_is_readonly():
            return READONLY_TOOL_REFUSAL

        in_helper = current_subagent_policy() is not None
        if where != "here" and in_helper:
            return (
                "A helper keeps notes only in the place it works in. Nothing was written: "
                "put the fact in your result, and Jenny will keep it."
            )
        if where == "user":
            result = await asyncio.to_thread(self._about_user, fact, replaces.strip(), choice)
        elif where == "rules":
            result = await asyncio.to_thread(self._about_rules, fact)
        else:
            result = await self._about_here(
                fact, choice, page.strip(), notebook.strip(), in_helper=in_helper)
        if result.startswith(_KEPT_PREFIXES) and choice == "said":
            remark = "\n\n".join(x for x in (remark, _left_out(fact)) if x)
        return f"{result}\n\n{remark}" if remark else result

    def _attribution(self, raw: str) -> tuple[str, str]:
        """L'attribuzione che si scrive, e che cosa dirne al modello.

        Un valore mancante o sbagliato ripiega su ``inferred`` — il lato che non
        certifica niente — e si dice, perché un ripiego silenzioso è come si
        perde un fatto davvero detto. ``said`` fuori da un turno dell'utente, o
        dentro un aiutante, è la stessa cosa: nessuno lì ha sentito l'utente.
        """
        choice = (raw or "").strip().lower()
        if choice not in _ATTRIBUTIONS:
            wrong = choice or ""
            return _DEFAULT_ATTRIBUTION, (
                f"Note: attribution {wrong!r} is not 'said' or 'inferred', so this was kept "
                "as 'inferred'. If the user stated it themselves, note it again with "
                "attribution='said'." if wrong else ""
            )
        if choice == "said" and (
            not current_turn_facts().by_user or current_subagent_policy() is not None
        ):
            return "inferred", (
                "Note: kept as 'inferred'. Only a turn the user opened with their own "
                "message can record something as said by them."
            )
        return choice, ""

    def _stamp(self) -> datetime:
        return self._now() if self._now is not None else local_now(self._timezone)

    def _root(self) -> Path | None:
        if self._workspace is not None:
            return self._workspace
        workspace = getattr(self._memory, "workspace", None)
        return Path(workspace) if workspace else None

    # ── about="here" ─────────────────────────────────────────────────────────

    async def _about_here(
        self, fact: str, choice: str, page: str, notebook: str, *, in_helper: bool
    ) -> str:
        place = current_place()
        workspace = place.workspace if place is not None else self._root()
        if workspace is None:
            return "No place to keep this in: nothing was written."
        target, on_page, refusal = self._target(place, workspace, notebook, in_helper=in_helper)
        if refusal:
            return refusal
        stamp = self._stamp()
        line = f"{_ATTRIBUTIONS[choice]} {fact}"
        if target.is_notebook:
            try:
                journal, lineno = await asyncio.to_thread(
                    append_journal_line, target.root, stamp, line)
            except OSError as exc:
                logger.warning("note: journal of {} failed: {}", target.name, exc)
                return f"Could not keep the note: {exc}"
            ref = f"{_rel(journal, workspace)}:{lineno}"
        else:
            ref = ""
        filed, miss = "", ""
        if page and on_page:
            filed, miss = await asyncio.to_thread(
                self._on_page, target, page, format_note(stamp, line))
        elif page:
            miss = (
                f"It was not put on a page of '{target.name}': the user did not name that "
                "notebook in this exchange. It is in its journal, where that notebook will "
                "find it."
            )
        await self._ledger(fact, choice, target, ref=ref, page=filed)
        where = f"'{target.name}'" if target.is_notebook else "your diary"
        head = f"Noted in {where}"
        if filed:
            head += f", on [[{page_title(target.root, target.root / filed)}]]"
        # Dove è finita, detto: una nota in un quaderno **è** una riga del suo
        # diario. Senza saperlo, un modello che ha in mano una skill di prima
        # («scrivi la riga in raw/journal/») la riscriveva a mano, e per farlo
        # lanciava un aiutante (banco del 27/11/2026, 3 giri su 3).
        journal = (f"\n\nIt is line {ref.rpartition(':')[2]} of the journal "
                   f"(`{ref.rpartition(':')[0]}`): do not write it there again.") if ref else ""
        return f"{head}: {fact}" + journal + (f"\n\n{miss}" if miss else "")

    def _target(
        self, place: Place | None, workspace: Path, notebook: str, *, in_helper: bool
    ) -> tuple[Place, bool, str]:
        """Dove va la riga: ``(posto, si può scrivere sulle sue pagine, rifiuto)``."""
        here = place or main_place(workspace)
        if not notebook or (here.is_notebook and notebook == here.name):
            return here, True, ""
        if in_helper:
            return here, False, (
                "A helper keeps notes only in the place it works in. Nothing was written: "
                "put the fact in your result, and Jenny will keep it."
            )
        roots = notebook_roots(workspace)
        other = notebook_place(workspace, notebook) if notebook in roots else None
        if other is None:
            known = ", ".join(sorted(roots)) or "none"
            return here, False, (
                f"No notebook named '{notebook}' (existing: {known}). Nothing was written. "
                "Never create a notebook on your own: leave `notebook` empty to keep it "
                "here, or ask the user whether to open one."
            )
        facts = current_turn_facts()
        named = facts.by_user and facts.live and user_named(notebook, exchange=facts.exchange())
        return other, named or facts.plan_step, ""

    def _on_page(self, target: Place, name: str, note: str) -> tuple[str, str]:
        """Aggiunge *note* in fondo alla pagina *name*: ``(percorso, perché no)``."""
        found, near = find_page(target.root, name)
        if found is None:
            listed = ", ".join(f"[[{title}]]" for title in near)
            return "", (
                f"No page named '{name}'"
                + (f" (closest: {listed})" if listed else "")
                + ". The note is kept; name one of those to put it on a page too."
            )
        try:
            text = found.read_text(encoding="utf-8")
            write_page(target.root, found, add_note(text, note))
        except PermissionError as exc:
            # Un quaderno tenuto da un piano, un recinto: la nota resta nel
            # diario, e la pagina la riceverà quando si potrà scriverla.
            logger.info("note: page {} not written: {}", found.name, exc)
            return "", (
                f"The page '{name}' cannot be written right now, so the line is not on it. "
                "The note is kept."
            )
        except (OSError, UnicodeDecodeError) as exc:
            logger.warning("note: page {} failed: {}", found.name, exc)
            return "", f"The page '{name}' could not be written ({exc}). The note is kept."
        return found.relative_to(target.root).as_posix(), ""

    async def _ledger(
        self, fact: str, choice: str, target: Place, *, ref: str = "", page: str = ""
    ) -> None:
        """La riga nel registro unico, col posto e col turno che l'ha scritta.

        Un fallimento qui non tocca ciò che è già scritto: in un quaderno il
        diario è la fonte, e la riga c'è.
        """
        store = self._memory
        if store is None:
            return
        request = current_request_context()
        session_key = (request.session_key if request is not None else None) or (
            target.session_key if target.is_notebook else UNIFIED_SESSION_KEY)
        try:
            await asyncio.to_thread(
                store.append_history, fact,
                session_key=session_key, kind=choice,
                about=target.name or None, ref=ref or None, page=page or None,
                turn=turn_work.current_turn(), untrusted=bool(current_turn_taint()),
            )
        except Exception as exc:  # noqa: BLE001 — v. la docstring
            logger.warning("note: ledger row not written: {}", exc)

    # ── about="user" ─────────────────────────────────────────────────────────

    def _about_user(self, fact: str, replaces: str, choice: str) -> str:
        # Prima di tutto, bozza compresa: da un quaderno privato non esce niente
        # verso ``USER.md``. Lo decide il segno nel file, non il modello.
        if is_private_notebook(current_place()):
            return PRIVATE_NOTEBOOK_REFUSAL
        workspace = self._root()
        if workspace is None:
            return "No memory to keep this in: nothing was written."
        if self._needs_draft(fact):
            op = {"kind": "memory_entry", "action": "replace" if replaces else "add",
                  "text": fact, "replaces": replaces}
            return self._draft(workspace, _USER_FILE, fact, op)
        from jenny.agent.memory_locks import MemoryLocks
        from jenny.agent.tools.memory_entries import (
            ENTRIES_LOCK,
            MemoryEntryTool,
            make_entry_archiver,
        )

        # Una correzione detta dall'utente in questo turno vince anche su una
        # voce che aveva già corretto a mano: il lucchetto segue la voce nuova.
        facts = current_turn_facts()
        yields = facts.by_user and facts.live
        locks = MemoryLocks(workspace)
        engine = MemoryEntryTool(
            workspace,
            entry_archiver=make_entry_archiver(workspace, locks=locks, yield_locks=yields),
            allowed_targets={"user"},
            locks=locks,
            yield_locks=yields,
        )
        args: dict[str, Any] = {"file": "user", "text": fact}
        # Dalla lettura al commit sotto la serratura delle voci, come ``execute``.
        with ENTRIES_LOCK:
            if replaces:
                outcome = engine._run("replace", "user", {**args, "target": replaces})
            else:
                outcome = engine._run("add", "user", args)
        headline = outcome.split("\n\n", 1)[0].strip()
        if engine.entries_replaced:
            self._ledger_user(fact, choice)
            return f"Corrected in what you know about the user: {fact}"
        if engine.entries_added:
            self._ledger_user(fact, choice)
            return f"Noted about the user: {fact}"
        if engine.entries_already_present:
            return "Already known about the user: nothing to add."
        return headline or "Nothing was written."

    def _ledger_user(self, fact: str, choice: str) -> None:
        store = self._memory
        if store is None:
            return
        request = current_request_context()
        with suppress(Exception):
            store.append_history(
                fact,
                session_key=(request.session_key if request is not None else None)
                or UNIFIED_SESSION_KEY,
                kind=choice, ref=_USER_FILE, turn=turn_work.current_turn(),
                untrusted=bool(current_turn_taint()),
            )

    # ── about="rules" ────────────────────────────────────────────────────────

    def _about_rules(self, fact: str) -> str:
        place = current_place()
        workspace = place.workspace if place is not None else self._root()
        if workspace is None:
            return "No place to keep this rule in: nothing was written."
        here = place or main_place(workspace)
        path = here.instructions
        rel = _rel(path, workspace)
        if self._needs_draft(fact):
            return self._draft(workspace, rel, fact, {"kind": "rule", "text": fact})
        try:
            before = path.read_text(encoding="utf-8") if path.is_file() else ""
            after = add_rule(before, fact)
            if after == before:
                return "That rule is already there: nothing to add."
            # ``add_rule`` scrive in coda e non tocca la frontmatter: il recinto
            # c'è lo stesso, perché è lo stesso degli strumenti dei file.
            if private_flag_at_risk(path, after):
                return private_flag_refusal(path)
            journal_touch(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(path, after)
        except (OSError, UnicodeDecodeError) as exc:
            logger.warning("note: rules of {} failed: {}", here.id, exc)
            return f"Could not keep the rule: {exc}"
        where = f"'{here.name}'" if here.is_notebook else "everywhere"
        return f"Kept as a rule for {where}: {fact}"

    # ── Bozze ────────────────────────────────────────────────────────────────

    def _needs_draft(self, fact: str) -> bool:
        """Se questa riga, diretta a un file che Jenny carica da sola, va in bozza.

        Solo con contenuto non fidato in vista. E non quando i nomi e i numeri
        della riga stanno nelle parole dell'utente: quello che ha scritto lui non
        è arrivato da una pagina, e chiedergli di approvare le proprie parole
        sarebbe un cancello che non protegge niente.
        """
        if not current_turn_taint():
            return False
        facts = current_turn_facts()
        if not facts.by_user:
            return True
        return not said_by_the_user(fact, facts.said())

    def _draft(self, workspace: Path, target_rel: str, fact: str, op: dict[str, Any]) -> str:
        from jenny.agent.staged_writes import StagingFullError, stage

        if target_rel == _USER_FILE and is_private_notebook(current_place()):
            return PRIVATE_NOTEBOOK_REFUSAL
        turn = current_turn_id() or "turn"
        digest = hashlib.sha1(f"{target_rel}\n{fact}".encode()).hexdigest()[:8]
        try:
            stage(
                workspace, target_rel, (fact + "\n").encode("utf-8"),
                sources=current_turn_taint(), task_id=f"turn:{turn}:{digest}", op=op,
            )
        except StagingFullError as exc:
            return f"Not kept: {exc}"
        return (
            f"Saved as a draft for {target_rel}, not written yet: this conversation has "
            "content from outside the user in view, so the user approves it in the app. "
            "Tell them a draft is waiting; do not try another way to write it."
        )


# Quanta parte delle parole di una riga deve stare nel messaggio dell'utente
# perché valga come sua. Una parafrasi cambia qualche parola («preferisco» →
# «preferisce»: le radici la reggono), non il contenuto.
_OWN_WORDS_SHARE = 0.6


# Come comincia la risposta di una nota riuscita (anche in bozza).
_KEPT_PREFIXES = ("Noted ", "Kept ", "Saved as a draft")
_LEFT_OUT_SHOWN = 6


def _left_out(fact: str) -> str:
    """I nomi e i numeri detti dall'utente che nessuna nota del turno tiene ancora.

    Una nota riassume, e riassumendo perde il dettaglio che fa ritrovare il
    fatto: «confermato dalla dottoressa» senza il nome che l'utente aveva
    scritto (banco del 27/11/2026, 2 giri su 3). Qui non si rifiuta e non si
    riscrive: si dice una volta cosa è rimasto fuori, e decide il modello — un
    nome detto per scherzo si può lasciare. Lo stesso principio di ``page``,
    che avvisa di quel che una riscrittura ha perso.

    Si guarda a tutte le note del turno, non a questa sola: un messaggio con due
    fatti ne fa due, e il nome del secondo non manca al primo.
    """
    from jenny.agent import anchors

    facts = current_turn_facts()
    facts.noted_words |= anchors.words(fact)
    if not (facts.by_user and facts.live):
        return ""
    said = facts.said()
    missing = anchors.extract(said) - facts.noted_words - facts.told_missing
    if not missing:
        return ""
    facts.told_missing |= missing
    forms = anchors.surface_forms([said])
    shown = sorted(forms.get(key, key) for key in missing)
    listed = ", ".join(shown[:_LEFT_OUT_SHOWN])
    if len(shown) > _LEFT_OUT_SHOWN:
        listed += f" and {len(shown) - _LEFT_OUT_SHOWN} more"
    return (f"Their message also has: {listed} — in no note of this turn yet. If one belongs "
            "to a fact worth keeping, keep it; a name or a number is what finds the fact again.")


def said_by_the_user(fact: str, said: str) -> bool:
    """Se *fact* è, a meno di una parafrasi, ciò che l'utente ha scritto in *said*.

    Tutti i nomi e i numeri della riga devono esserci, e la maggior parte delle
    sue parole. Non decide se una cosa è **vera**: decide se viene dall'utente o
    da altro che il turno ha in vista, che è la sola domanda di una bozza.
    """
    from jenny.agent import anchors
    from jenny.agent.memory_search import stems

    if not said.strip():
        return False
    # ``words`` e non ``extract`` sulle parole dell'utente: un nome a inizio
    # frase non è un'ancora, ma è stato scritto.
    if not anchors.extract(fact) <= anchors.words(said):
        return False
    wanted = set(stems(fact))
    if not wanted:
        return True
    return len(wanted & set(stems(said))) / len(wanted) >= _OWN_WORDS_SHARE


def add_rule(text: str, rule: str) -> str:
    """*text* con *rule* aggiunta al blocco delle regole (che nasce in fondo)."""
    line = f"- {' '.join(rule.split())}"
    head, marker, tail = text.partition(RULES_MARKER)
    if not marker:
        body = text.rstrip("\n")
        return (f"{body}\n\n" if body.strip() else "") + f"{RULES_MARKER}\n{line}\n"
    rules = [row.rstrip() for row in tail.splitlines() if row.strip()]
    if any(fold(row) == fold(line) for row in rules):
        return text
    return f"{head}{RULES_MARKER}\n" + "\n".join([*rules, line]) + "\n"


def _rel(path: Path, workspace: Path) -> str:
    try:
        return path.resolve(strict=False).relative_to(workspace.resolve(strict=False)).as_posix()
    except ValueError:
        return path.as_posix()


TOOLS = [NoteTool]
