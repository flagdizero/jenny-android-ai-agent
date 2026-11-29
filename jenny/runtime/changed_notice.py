"""Il passaggio a «una sola Jenny»: l'utente lo viene a sapere, una volta.

Dal 27/11/2026 il giardiniere, la passata della bacheca e il Dream a orario non
ci sono più, e con loro la busta delle proposte. Un'installazione che si aggiorna
ha però mesi di abitudini fatte su quelle cose: un quaderno che «si sistemava di
notte», una busta con dentro proposte a cui non ha ancora risposto. Senza questo
modulo smetterebbero in silenzio, come stava per succedere ai controlli di
``HEARTBEAT.md`` (``cron/retired_heartbeat.py``).

**Chi è da avvisare.** Solo chi viene da prima: il segno è il ritiro dei due
lavori di sistema ``dream`` e ``gardener`` dal registro dei promemoria
(``GatewayContainer._retire_orphan_system_jobs`` → :func:`note_retired`), che
un'installazione nuova non ha mai avuto. Il segno sta in ``cron_meta``, dentro
``state.sqlite``: un backup di prima del passaggio, ripristinato sotto questa
build, riporta i due lavori e quindi l'avviso — ed è giusto, perché riporta anche
la busta.

**Cosa si dice, e dove.** Niente modello: sono frasi del codice
(``runtime/user_text.py``), consegnate come il messaggio di Dream — nella chat,
senza notifica e senza Telegram (``ChannelDeliverer.say_in_chat``).

- nella chat principale, cosa è cambiato;
- nella chat di ogni quaderno che ha ancora proposte nella busta, quante e quali:
  ``board.json`` le conserva (``normalize_board`` non butta niente), ma nessuna
  schermata le mostra più.

Ogni messaggio riuscito si segna prima di passare al successivo, così un arresto
a metà non ripete quelli già detti.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from loguru import logger

META_KEY = "one_jenny_notice"
DONE = "done"
# I lavori di sistema che solo le build di prima registravano.
RETIRED_WORKERS = frozenset({"dream", "gardener"})
MAIN = "personal"
_MAX_SUBJECTS = 6

# Gli strumenti, i comandi e gli script che non ci sono più. Una skill scritta
# dall'utente (o da Jenny per lui) mesi fa li nomina ancora, e il modello la
# segue: sul banco del 27/11/2026 una skill che insegnava ``journal_append`` ha
# fatto lanciare un aiutante per scrivere una riga di diario. **Chi ritira uno
# strumento o un comando lo aggiunge qui**: è l'unico elenco.
GONE_NAMES = (
    "journal_append", "/gardener", "lint_wiki", "audit_review", "scaffold.py",
    "wiki_lint", "wiki_audit", "wiki_scaffold",
)
_SKILL_FILE_MAX = 200_000


def note_retired(cron: Any, job_id: str) -> None:
    """Un lavoro di sistema è stato ritirato: se era di prima, c'è da avvisare."""
    if job_id in RETIRED_WORKERS:
        cron.set_meta(META_KEY, _told([]))


def _told(done: list[str]) -> str:
    return json.dumps({"told": done})


def _read(cron: Any) -> list[str] | None:
    """A chi si è già detto, o ``None`` se non c'è niente da dire."""
    raw = cron.meta(META_KEY)
    if not raw or raw == DONE:
        return None
    try:
        told = json.loads(raw).get("told")
    except (ValueError, AttributeError):
        return None
    return [str(x) for x in told] if isinstance(told, list) else None


def leftover_proposals(notebook_root: Path) -> list[str]:
    """I titoli delle proposte rimaste nella busta di un quaderno (``""`` senza titolo)."""
    from jenny.board.store import read_board

    try:
        board = read_board(notebook_root)
    except (OSError, ValueError):
        return []
    return [str(s.get("subject") or "") for s in (board or {}).get("suggestions") or []]


def stale_skills(workspace: Path) -> list[str]:
    """Le skill dell'utente che nominano qualcosa di :data:`GONE_NAMES`.

    Solo quelle che il pacchetto non spedisce: le nostre si riscrivono a ogni
    avvio. Si legge ogni ``.md`` della skill (le guide in ``references/``
    comprese), non il codice: è il testo che il modello segue.
    """
    import jenny.skills as bundled

    ours = {p.name for p in Path(bundled.__file__).parent.iterdir() if p.is_dir()}
    root = Path(workspace) / "skills"
    found: list[str] = []
    try:
        folders = sorted(p for p in root.iterdir() if p.is_dir() and p.name not in ours)
    except OSError:
        return []
    for folder in folders:
        for page in sorted(folder.rglob("*.md")):
            try:
                if page.stat().st_size > _SKILL_FILE_MAX:
                    continue
                text = page.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if any(name in text for name in GONE_NAMES):
                found.append(folder.name)
                break
    return found


def envelope_text(subjects: list[str], language: str | None = None) -> str:
    from jenny.runtime.user_text import say

    named = [s for s in subjects if s.strip()]
    shown = ", ".join(f"«{s}»" for s in named[:_MAX_SUBJECTS])
    if shown and len(named) > _MAX_SUBJECTS:
        shown += say("changed.envelope_more", language, count=len(named) - _MAX_SUBJECTS)
    key = "changed.envelope_one" if len(subjects) == 1 else "changed.envelope_many"
    return say(key, language, count=len(subjects), subjects=f": {shown}" if shown else "")


async def announce_what_changed(agent: Any, workspace: Path, cron: Any) -> int:
    """Dice cosa è cambiato, e cosa è rimasto nelle buste. Torna quanti messaggi.

    Senza il segno non fa niente. Se la consegna solleva, quel che è già stato
    detto resta segnato e il resto si riprova al prossimo avvio.
    """
    told = _read(cron)
    say_in_chat = getattr(agent, "say_in_chat", None)
    if told is None or say_in_chat is None:
        return 0
    from jenny.agent.tools.journal import notebook_roots
    from jenny.runtime.user_text import say
    from jenny.session.places import main_place, notebook_place

    todo: list[tuple[str, str, str]] = []
    if MAIN not in told:
        text = say("changed.notice")
        stale = stale_skills(workspace)
        if stale:
            text += "\n\n" + say("changed.skills", skills=", ".join(f"`{s}`" for s in stale))
        todo.append((MAIN, main_place(workspace).chat_id, text))
    for name, root in sorted(notebook_roots(workspace).items()):
        place = notebook_place(workspace, name)
        subjects = leftover_proposals(root)
        if place is not None and subjects and place.id not in told:
            todo.append((place.id, place.chat_id, envelope_text(subjects)))

    for place_id, chat_id, text in todo:
        await say_in_chat(chat_id, text)
        told.append(place_id)
        cron.set_meta(META_KEY, _told(told))
    cron.set_meta(META_KEY, DONE)
    logger.info("one-jenny: change notice delivered ({} messages)", len(todo))
    return len(todo)
