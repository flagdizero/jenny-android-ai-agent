"""Dream alla chiusura: un passaggio su un posto, visibile e annullabile.

Il passaggio gira davvero — un ``AgentLoop`` vero, col suo scope, il suo
registro di annullamento e i suoi strumenti — e al posto del modello c'è un
copione di chiamate. Quel che si prova è il confine che il codice mette intorno
al modello: cosa gli arriva, cosa può toccare, dove finisce quel che scrive, e
che i segnalibri avanzano solo su quel che è stato letto.

Dati inventati: un quaderno «piante» con un ficus.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from jenny.agent import dream, dream_card, turn_work
from jenny.agent.journal_cursor import read_cursor, read_journal_delta
from jenny.agent.loop import AgentLoop
from jenny.bus.queue import MessageBus
from jenny.config import paths as paths_mod
from jenny.providers.base import LLMResponse, ToolCallRequest
from jenny.runtime.context import get_runtime_context
from jenny.session.manager import CLOSED_UNTIL_METADATA_KEY
from jenny.session.places import main_place, notebook_place
from jenny.utils.helpers import sync_workspace_templates
from jenny.utils.page_notes import NOTES_MARKER, pending_notes

FICUS = """# Ficus benjamina

Sta in salotto, vicino alla finestra a est.

## Cure

Annaffiare ogni dieci giorni. Concime azotato a marzo, comprato da Verdello.
"""

SAID = "Ieri ho rinvasato il ficus nel vaso da 30 cm, con terriccio nuovo."


@pytest.fixture
def workspace(tmp_path: Path) -> Iterator[Path]:
    previous = get_runtime_context().workspace_dir
    root = tmp_path / "workspace"
    root.mkdir()
    paths_mod.set_workspace_dir(str(root))
    sync_workspace_templates(root, silent=True)
    pages = root / "wikis" / "piante" / "wiki"
    pages.mkdir(parents=True)
    (pages / "ficus.md").write_text(FICUS, encoding="utf-8")
    try:
        yield root
    finally:
        dream._IN_FLIGHT.clear()
        dream._FAILURES.clear()
        dream._RECENT_PASSES.clear()
        paths_mod.set_workspace_dir(str(previous) if previous else "")


def _call(name: str, **arguments: Any) -> LLMResponse:
    return LLMResponse(
        content=None,
        tool_calls=[ToolCallRequest(id=f"c{id(arguments)}", name=name, arguments=arguments)],
    )


def _loop(workspace: Path, *script: LLMResponse) -> tuple[AgentLoop, list[dict[str, Any]]]:
    """Un loop vero il cui modello recita *script*, poi dice ``DONE``."""
    requests: list[dict[str, Any]] = []
    left = list(script)

    async def chat(**kwargs: Any) -> LLMResponse:
        requests.append({**kwargs, "messages": list(kwargs["messages"])})
        return left.pop(0) if left else LLMResponse(content="DONE", tool_calls=[])

    provider = MagicMock()
    provider.get_default_model.return_value = "test-model"
    provider.generation.max_tokens = 1024
    provider.chat_with_retry = chat
    provider.chat_stream_with_retry = chat
    loop = AgentLoop(bus=MessageBus(), provider=provider, workspace=workspace, model="test-model")
    return loop, requests


def _talk(loop: AgentLoop, key: str, *exchange: tuple[str, str]) -> None:
    session = loop.sessions.get_or_create(key)
    for role, text in exchange:
        session.add_message(role, text)
    loop.sessions.save(session)


def _note_on_ficus(workspace: Path, *notes: str) -> Path:
    page = workspace / "wikis" / "piante" / "wiki" / "ficus.md"
    block = "\n".join([NOTES_MARKER, *notes])
    page.write_text(f"{FICUS}\n{block}\n", encoding="utf-8")
    return page


def _prompt(requests: list[dict[str, Any]]) -> str:
    """Il messaggio con cui il passaggio è partito: quel che il modello legge."""
    return next(m["content"] for m in reversed(requests[0]["messages"])
                if m.get("role") == "user")


def _tool_results(requests: list[dict[str, Any]]) -> list[str]:
    return [m["content"] for m in requests[-1]["messages"] if m.get("role") == "tool"]


# ── il passaggio ───────────────────────────────────────────────────────────


async def test_a_waiting_note_is_written_into_its_page_and_the_bookmarks_advance(
    workspace: Path,
) -> None:
    page = _note_on_ficus(workspace, "- 2026-11-26 18:02 — [said] Rinvasato nel vaso da 30 cm")
    loop, requests = _loop(workspace, _call(
        "page", action="replace_section", page="Ficus benjamina", heading="Cure",
        text="Annaffiare ogni dieci giorni. Concime azotato a marzo, comprato da Verdello. "
             "Rinvasato nel vaso da 30 cm il 25/11/2026.",
        settles=[1]))
    _talk(loop, "project:piante", ("user", SAID), ("assistant", "Segnato."))
    place = notebook_place(workspace, "piante")
    said: list[Any] = []

    async def say(where: Any, outcome: Any) -> None:
        said.append((where.id, outcome))

    outcome = await dream.run_dream(loop, place, say=say)

    assert outcome.status == "done" and outcome.pages == ("Ficus benjamina",)
    text = page.read_text(encoding="utf-8")
    assert "Rinvasato nel vaso da 30 cm il 25/11/2026." in text and not pending_notes(text)
    # Il prompt porta le parole dell'utente e la nota in attesa, numerata.
    prompt = _prompt(requests)
    assert f"User: {SAID}" in prompt and "1. [said] Rinvasato nel vaso da 30 cm" in prompt
    # Fin dove ha letto: nella sessione, e non rilegge.
    session = loop.sessions.get_or_create("project:piante")
    assert session.metadata[CLOSED_UNTIL_METADATA_KEY] == 2
    assert dream.due(loop, place) is False
    # Un riordino senza perdite non scrive in chat; il lavoro resta disfacibile,
    # e il testo di prima è dove Jenny lo ritrova. Chi ha chiesto `/dream` legge tutto.
    assert said == []
    assert turn_work.read_row(workspace, outcome.turn) is not None
    kept = next((place.root / "raw" / "replaced").glob("*.md")).read_text(encoding="utf-8")
    assert "## Ficus benjamina — before" in kept and "[said] Rinvasato nel vaso da 30 cm" in kept
    assert "[[Ficus benjamina]]" in dream.describe(outcome)
    assert dream.describe(outcome, asked=False) == ""


async def test_the_pass_can_be_taken_back_like_any_turn(workspace: Path) -> None:
    """«Torna a prima» del passaggio rimette la pagina com'era, nota compresa."""
    from jenny.agent.write_journal import journal_for, undo_set

    page = _note_on_ficus(workspace, "- 2026-11-26 18:02 — [said] Rinvasato nel vaso da 30 cm")
    before = page.read_text(encoding="utf-8")
    loop, _ = _loop(workspace, _call(
        "page", action="replace_section", page="Ficus benjamina", heading="Cure",
        text="Annaffiare ogni dieci giorni. Concime azotato a marzo, comprato da Verdello. "
             "Rinvasato nel vaso da 30 cm.", settles=[1]))
    _talk(loop, "project:piante", ("user", SAID))

    outcome = await dream.run_dream(loop, notebook_place(workspace, "piante"))
    assert page.read_text(encoding="utf-8") != before

    undo_set([journal_for(workspace, turn_work.turn_journal_key(outcome.turn))])

    assert page.read_text(encoding="utf-8") == before


async def test_the_pass_knows_where_it_is(workspace: Path) -> None:
    """Il posto sta nella chiave della sessione del passaggio: da lì vengono lo
    scope, e nel prompt il blocco del posto come in una sua conversazione."""
    loop, requests = _loop(workspace)
    _talk(loop, "project:piante", ("user", SAID))

    await dream.run_dream(loop, notebook_place(workspace, "piante"))

    system = requests[0]["messages"][0]["content"]
    assert "You are in the notebook **piante**" in system
    assert "- Ficus benjamina (`ficus.md`)" in system


async def test_the_toolbox_is_closed(workspace: Path) -> None:
    """Niente aiutanti, web, codice o strumenti che scrivono file: la cascata
    del 25/11 (venti aiutanti da dodici messaggi) qui non ha una strada."""
    loop, requests = _loop(workspace)
    _talk(loop, "project:piante", ("user", SAID))

    await dream.run_dream(loop, notebook_place(workspace, "piante"))

    offered = {d.get("function", d).get("name") for d in requests[0]["tools"]}
    assert offered == {"read_file", "list_dir", "grep", "note", "page"}


async def test_what_the_user_said_is_kept_as_said_and_does_not_start_another_pass(
    workspace: Path,
) -> None:
    """Dream gira dopo, ma lavora sulle parole dell'utente: la riga è «detta da
    te». E la riga che scrive lui non deve far ripartire un passaggio a vuoto."""
    loop, _ = _loop(workspace, _call(
        "note", text="Ficus rinvasato nel vaso da 30 cm", attribution="said",
        page="Ficus benjamina"))
    _talk(loop, "project:piante", ("user", SAID), ("assistant", "Bene!"))
    place = notebook_place(workspace, "piante")

    outcome = await dream.run_dream(loop, place)

    journal = next((workspace / "wikis" / "piante" / "raw" / "journal").glob("*.md"))
    assert "[said] Ficus rinvasato nel vaso da 30 cm" in journal.read_text(encoding="utf-8")
    assert outcome.notes == 1
    rows = [e for e in loop.context.memory.read_unprocessed_history(0)
            if e.get("turn") == outcome.turn]
    assert len(rows) == 1 and rows[0]["kind"] == "said"
    # Il cursore è passato anche sopra la riga scritta dal passaggio stesso.
    assert read_journal_delta(place.root, read_cursor(place.root)).is_empty
    # La nota aspetta in fondo alla pagina, ma non c'è una riga nuova a chiamare.
    assert dream.due(loop, place) is False


async def test_nothing_new_costs_no_model_call(workspace: Path) -> None:
    loop, requests = _loop(workspace)
    _talk(loop, "project:piante", ("user", "ok grazie"), ("assistant", "Figurati."))

    outcome = await dream.run_dream(loop, notebook_place(workspace, "piante"))

    assert outcome.status == "nothing" and outcome.closed and not requests


async def test_it_yields_when_the_user_comes_back(workspace: Path) -> None:
    """Il segno non avanza: quel che non ha finito lo rilegge alla chiusura dopo."""
    page = _note_on_ficus(workspace, "- 2026-11-26 18:02 — [said] Rinvasato nel vaso da 30 cm")
    loop, requests = _loop(workspace, _call(
        "page", action="replace_section", page="Ficus benjamina", heading="Cure",
        text="Tutto riscritto.", settles=[1]))
    _talk(loop, "project:piante", ("user", SAID))
    place = notebook_place(workspace, "piante")
    before = page.read_text(encoding="utf-8")
    calls = {"n": 0}

    def active() -> tuple[str, ...]:
        calls["n"] += 1
        # Libero alla partenza, occupato quando arriva la prima scrittura.
        return () if calls["n"] == 1 else ("project:piante",)

    loop.active_session_keys = active  # type: ignore[method-assign]

    outcome = await dream.run_dream(loop, place)

    assert outcome.status == "yielded" and not outcome.closed
    assert page.read_text(encoding="utf-8") == before
    assert "The user is writing here again" in _tool_results(requests)[0]
    session = loop.sessions.get_or_create("project:piante")
    assert CLOSED_UNTIL_METADATA_KEY not in session.metadata


async def test_a_page_no_note_asks_about_is_not_rewritten(workspace: Path) -> None:
    """Il difetto del 25/11 era questo: 33 pagine ritoccate senza che nessuna
    nota lo chiedesse."""
    loop, requests = _loop(workspace, _call(
        "page", action="replace_section", page="Ficus benjamina", heading="Cure",
        text="Riscritta meglio."))
    _talk(loop, "project:piante", ("user", SAID))
    page = workspace / "wikis" / "piante" / "wiki" / "ficus.md"

    await dream.run_dream(loop, notebook_place(workspace, "piante"))

    assert page.read_text(encoding="utf-8") == FICUS
    assert "No note waits on that page" in _tool_results(requests)[0]


PROTOCOL = """# Diario del ficus

## Protocollo

Due settimane, una foto al giorno.

### 1. Foto

Alle 9, dalla finestra a est, con la luce spenta.

### 2. Misura

Altezza in cm, dal bordo del vaso da 30 cm.
"""


async def test_rewriting_the_opening_of_a_section_keeps_its_blocks(workspace: Path) -> None:
    """Il passaggio del 30/11/2026 sul Titan: scrisse la nota nell'apertura di
    «Il protocollo» e i cinque blocchi sotto sparirono, col messaggio di nomi
    e numeri caduti."""
    page = workspace / "wikis" / "piante" / "wiki" / "diario.md"
    page.write_text(f"{PROTOCOL}\n{NOTES_MARKER}\n- 2026-11-30 15:57 — [said] "
                    "Primo giorno: due foto\n", encoding="utf-8")
    loop, _ = _loop(workspace, _call(
        "page", action="replace_section", page="Diario del ficus", heading="Protocollo",
        text="Due settimane, una foto al giorno. Primo giorno: due foto.", settles=[1]))
    _talk(loop, "project:piante", ("user", "Oggi ho fatto due foto al ficus."))
    said: list[Any] = []

    async def say(where: Any, outcome: Any) -> None:
        said.append(outcome)

    outcome = await dream.run_dream(loop, notebook_place(workspace, "piante"), say=say)

    after = page.read_text(encoding="utf-8")
    assert "Primo giorno: due foto." in after and not pending_notes(after)
    assert "### 1. Foto" in after and "dal bordo del vaso da 30 cm" in after
    assert outcome.lost == {} and said == []


async def test_the_pass_may_put_back_what_its_own_rewrite_dropped(workspace: Path) -> None:
    """Chiusa la nota, la riscrittura che ripara era rifiutata («No note waits»):
    sul Titan due passaggi si inventarono una nota per poterla fare."""
    _note_on_ficus(workspace, "- 2026-11-26 18:02 — [said] Rinvasato nel vaso da 30 cm")
    whole = "Annaffiare ogni dieci giorni. Concime azotato a marzo, comprato da Verdello. " \
            "Rinvasato nel vaso da 30 cm."
    loop, requests = _loop(
        workspace,
        _call("page", action="replace_section", page="Ficus benjamina", heading="Cure",
              text="Annaffiare ogni dieci giorni. Rinvasato nel vaso da 30 cm.", settles=[1]),
        _call("page", action="replace_section", page="Ficus benjamina", heading="Cure",
              text=whole),
    )
    _talk(loop, "project:piante", ("user", SAID))

    outcome = await dream.run_dream(loop, notebook_place(workspace, "piante"))

    assert "rewritten" in _tool_results(requests)[-1]
    assert whole in (workspace / "wikis" / "piante" / "wiki" / "ficus.md").read_text("utf-8")
    assert outcome.lost == {}


async def test_the_pass_stays_in_its_place(workspace: Path) -> None:
    (workspace / "wikis" / "orto" / "wiki").mkdir(parents=True)
    loop, requests = _loop(workspace, _call(
        "note", text="Pomodori trapiantati", notebook="orto", attribution="said"))
    _talk(loop, "project:piante", ("user", "Nel quaderno orto segna che ho trapiantato i pomodori."))

    await dream.run_dream(loop, notebook_place(workspace, "piante"))

    assert "works only in the place it was started for" in _tool_results(requests)[0]
    assert not (workspace / "wikis" / "orto" / "raw").exists()


async def test_a_private_notebook_pass_keeps_nothing_about_the_user(workspace: Path) -> None:
    """Un quaderno privato (``private: true``): il prompt non chiede i fatti
    sulla persona, e se il modello ci prova lo stesso il recinto rifiuta e
    ``USER.md`` resta identico, byte per byte."""
    from jenny.agent.tools.note import PRIVATE_NOTEBOOK_REFUSAL

    (workspace / "wikis" / "piante" / "AGENTS.md").write_text(
        "---\nid: 0123456789ab\nsummary: piante\nprivate: true\n---\n# Piante\n",
        encoding="utf-8")
    user_md = workspace / "USER.md"
    before = user_md.read_bytes() if user_md.exists() else None
    loop, requests = _loop(workspace, _call(
        "note", text="Allergico al polline", about="user", attribution="said"))
    _talk(loop, "project:piante", ("user", "Sono allergico al polline, quindi niente fiori."))

    await dream.run_dream(loop, notebook_place(workspace, "piante"))

    prompt = _prompt(requests)
    assert "Keep what was said and nobody kept" in prompt
    assert 'about="user"' not in prompt and "replaces" not in prompt
    # Nel quaderno privato «Come sto» (prova del 02/12/2026) Dream scriveva alla
    # persona «si stanno accumulando note su studio e possibile ADHD senza una
    # pagina»: le pagine non sono affar suo, e il TELL non le propone.
    assert "has no page" not in prompt and "never tell them about organising" in prompt
    assert _tool_results(requests)[0].startswith(PRIVATE_NOTEBOOK_REFUSAL)
    assert (user_md.read_bytes() if user_md.exists() else None) == before


async def test_a_notebook_that_is_not_private_still_asks_for_facts_about_the_user(
    workspace: Path,
) -> None:
    loop, requests = _loop(workspace)
    _talk(loop, "project:piante", ("user", SAID))

    await dream.run_dream(loop, notebook_place(workspace, "piante"))

    prompt = _prompt(requests)
    assert 'about="user"' in prompt
    assert "has no page" in prompt and "never as a report on the notebook" in prompt


def test_the_limits_refuse_about_user_in_a_private_notebook(workspace: Path) -> None:
    """Il recinto da solo, senza il modello: ``note about=user`` rifiutata nel
    quaderno privato, ``about=here`` no; nel quaderno non privato, nessuna."""
    from jenny.agent.tools.note import PRIVATE_NOTEBOOK_REFUSAL

    place = notebook_place(workspace, "piante")
    material = dream.Material(place=place)
    assert dream._Limits(material, None).refusal(
        "note", {"text": "x", "about": "user"}) is None
    (place.root / "AGENTS.md").write_text("---\nprivate: yes\n---\n", encoding="utf-8")
    limits = dream._Limits(material, None)
    assert limits.refusal("note", {"text": "x", "about": "User"}) == PRIVATE_NOTEBOOK_REFUSAL
    assert limits.refusal("note", {"text": "x", "about": "here"}) is None


async def test_a_dropped_name_is_told_and_the_old_text_is_kept(workspace: Path) -> None:
    _note_on_ficus(workspace, "- 2026-11-26 18:02 — [said] Rinvasato nel vaso da 30 cm")
    loop, _ = _loop(workspace, _call(
        "page", action="replace_section", page="Ficus benjamina", heading="Cure",
        text="Annaffiare ogni dieci giorni. Rinvasato nel vaso da 30 cm.", settles=[1]))
    _talk(loop, "project:piante", ("user", SAID))
    place = notebook_place(workspace, "piante")
    said: list[Any] = []

    async def say(where: Any, outcome: Any) -> None:
        said.append((where.id, outcome))

    outcome = await dream.run_dream(loop, place, say=say)

    assert outcome.lost == {"Ficus benjamina": ("Verdello",)}
    kept = next((place.root / "raw" / "replaced").glob("*.md")).read_text(encoding="utf-8")
    assert "comprato da Verdello" in kept
    # È il caso in cui serve l'utente: detto nella chat del posto, col turno da
    # disfare, e solo la perdita — non il conto delle pagine.
    assert said == [("nb:piante", outcome)] and said[0][1].turn == outcome.turn
    told = dream.describe(outcome, asked=False)
    assert "Verdello" in told and "page updated" not in told and "pagin" not in told
    assert "Verdello" in dream.describe(outcome)
    # La parte sparita con le sue parole, non il nome staccato dal suo posto.
    assert outcome.parts["Ficus benjamina"] == {"items": [{
        "kind": "text",
        "head": "Annaffiare ogni dieci giorni. Concime azotato a marzo, comprato da Verdello."}],
        "more": 0}
    assert "«Annaffiare ogni dieci giorni." in told
    found = dream_card.card(place.id, outcome.turn, outcome.lost, outcome.parts)
    assert found is not None and found["turn"] == outcome.turn and found["place"] == "nb:piante"
    assert [p["title"] for p in found["pages"]] == ["Ficus benjamina"]
    # «Prima e dopo» viene dal registro del turno: la frase com'era, segnata.
    compared = dream_card.compare(workspace, outcome.turn)
    assert [p["title"] for p in compared] == ["Ficus benjamina"]
    gone = [r["text"] for r in compared[0]["rows"] if r.get("gone")]
    assert gone == ["Annaffiare ogni dieci giorni. Concime azotato a marzo, comprato da Verdello."]


def test_the_text_from_before_is_kept_for_a_month(workspace: Path) -> None:
    place = notebook_place(workspace, "piante")
    folder = place.root / "raw" / "replaced"
    folder.mkdir(parents=True)
    old = datetime.now() - timedelta(days=dream.REPLACED_KEPT_DAYS + 1)
    (folder / f"{old:%Y%m%d}.md").write_text("## Ficus — before 10:00\n\nvecchio\n", "utf-8")
    (folder / "appunti.md").write_text("miei\n", "utf-8")

    dream._keep_replaced(place, "Ficus benjamina", "testo di prima")

    assert sorted(p.name for p in folder.iterdir()) == sorted(
        ["appunti.md", f"{datetime.now():%Y%m%d}.md"])


async def test_it_stands_back_while_a_helper_works_there(workspace: Path) -> None:
    loop, requests = _loop(workspace)
    _talk(loop, "project:piante", ("user", SAID))
    loop.subagents.active_origin_session_keys = lambda: ("project:piante",)  # type: ignore[method-assign]

    outcome = await dream.run_dream(loop, notebook_place(workspace, "piante"))

    assert outcome.status == "held" and not outcome.closed and not requests


async def test_the_daily_cap_holds_a_place_that_keeps_restarting(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dream, "_settings", lambda: (True, 1))
    loop, requests = _loop(workspace)
    place = notebook_place(workspace, "piante")
    _talk(loop, "project:piante", ("user", SAID))
    assert (await dream.run_dream(loop, place)).status == "done"
    _talk(loop, "project:piante", ("user", "E oggi gli ho dato il concime azotato di marzo."))

    outcome = await dream.run_dream(loop, place)

    assert outcome.status == "held" and len(requests) == 1
    # Chiesto a mano non conta sul tetto.
    assert (await dream.run_dream(loop, place, manual=True)).status == "done"


async def test_a_backlog_is_worked_off_a_few_places_an_hour_and_one_at_a_time(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Il primo avvio su un telefono con molti quaderni trova un arretrato in
    ognuno: senza un tetto partirebbero tutti al primo giro. Il passaggio
    chiesto a mano non conta e non aspetta."""
    monkeypatch.setattr(dream, "MAX_PASSES_PER_HOUR", 2)
    loop, requests = _loop(workspace)
    names = ["piante", "orto", "casa", "auto"]
    for name in names:
        (workspace / "wikis" / name / "wiki").mkdir(parents=True, exist_ok=True)
        _talk(loop, f"project:{name}", ("user", SAID))

    outcomes = [(await dream.run_dream(loop, notebook_place(workspace, name))).status
                for name in names]

    assert outcomes == ["done", "done", "held", "held"] and len(requests) == 2
    assert (await dream.run_dream(loop, notebook_place(workspace, "casa"), manual=True)
            ).status == "done"
    # Mentre un posto è in lavorazione, un altro aspetta il suo turno.
    dream._RECENT_PASSES.clear()
    dream._IN_FLIGHT.add("nb:orto")
    held = await dream.run_dream(loop, notebook_place(workspace, "auto"))
    assert (held.status, held.detail) == ("held", "another place is being put in order")


async def test_three_failures_in_a_row_are_told_once(workspace: Path) -> None:
    loop, _ = _loop(workspace)

    async def broken(**_kwargs: Any) -> LLMResponse:
        raise RuntimeError("provider down")

    loop.process_direct = broken  # type: ignore[method-assign]
    _talk(loop, "project:piante", ("user", SAID))
    place = notebook_place(workspace, "piante")
    told: list[str] = []

    async def say(_where: Any, outcome: Any) -> None:
        told.append(outcome.status)

    for _ in range(4):
        assert (await dream.run_dream(loop, place, manual=False, say=say)).status == "failed"

    assert told == ["failed"]


# ── la chat principale ───────────────────────────────────────────────────


async def test_the_main_chat_reads_its_notes_from_the_ledger(workspace: Path) -> None:
    loop, requests = _loop(workspace)
    memory = loop.context.memory
    memory.append_history("Il dentista è il dottor Bassi", session_key="unified:default",
                          kind="said")
    memory.append_history("Nota di un quaderno", session_key="project:piante", kind="said",
                          about="piante")
    memory.append_history("Non mangia funghi", session_key="unified:default", kind="said",
                          ref="USER.md")
    place = main_place(workspace)

    outcome = await dream.run_dream(loop, place)

    prompt = _prompt(requests)
    assert "Il dentista è il dottor Bassi" in prompt and "Nota di un quaderno" not in prompt
    # Un fatto su di te sta già in ``USER.md``: non è una nota da sistemare.
    assert "Non mangia funghi" not in prompt
    assert outcome.status == "done"
    assert memory.get_last_dream_cursor() == memory.current_history_cursor()
    assert dream.due(loop, place) is False


async def test_a_summary_written_after_the_switch_is_not_read_again(workspace: Path) -> None:
    """Il riassunto di una conversazione che Dream ha già letto prima che si
    compattasse non è materia nuova. Quelli rimasti dal Dream a orario sì, una
    volta."""
    loop, requests = _loop(workspace)
    memory = loop.context.memory
    memory.append_history("[durable] Arretrato del vecchio Dream", session_key="unified:default")
    place = main_place(workspace)
    await dream.run_dream(loop, place)
    assert "Arretrato del vecchio Dream" in _prompt(requests)

    memory.append_history("[durable] Riassunto di oggi", session_key="unified:default")
    outcome = await dream.run_dream(loop, place)

    assert outcome.status == "nothing" and len(requests) == 1
    assert dream.due(loop, place) is False


# ── quel che sa di te, in mano ───────────────────────────────────────────


async def test_the_close_moves_what_does_not_fit_in_hand_without_a_message(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Senza chiamare il modello: chi esce lo decide il codice
    (``memory_service.shelve_over_budget``). Non lo dice nella chat del posto
    che si è chiuso per primo: le frasi uscite si leggono nella pagina Memoria."""
    (workspace / "USER.md").write_text(
        "# User\n\n- Name: Alex Doe\n- Does not eat mushrooms\n"
        "- The boiler is a Calidus K24, serviced by Ditta Brambilla in 2025\n",
        encoding="utf-8")
    monkeypatch.setattr(dream, "_in_hand_budget", lambda: 40)
    loop, requests = _loop(workspace)
    told: list[Any] = []

    async def say(_where: Any, outcome: Any) -> None:
        told.append(outcome)

    outcome = await dream.run_dream(loop, notebook_place(workspace, "piante"), say=say)

    assert not requests and outcome.status == "nothing"
    assert outcome.shelved == (
        "The boiler is a Calidus K24, serviced by Ditta Brambilla in 2025",)
    assert told == []
    assert "Calidus K24" in dream.describe(outcome)
    assert "Does not eat mushrooms" in (workspace / "USER.md").read_text(encoding="utf-8")


# ── /new ────────────────────────────────────────────────────────────────────


async def test_new_closes_the_conversation_before_throwing_it_away(workspace: Path) -> None:
    loop, requests = _loop(workspace, _call(
        "note", text="Ficus rinvasato nel vaso da 30 cm", attribution="said"))
    _talk(loop, "project:piante", ("user", SAID), ("assistant", "Bene!"))

    material = loop.dream_material("project:piante")
    session = loop.sessions.get_or_create("project:piante")
    session.clear()
    loop.sessions.save(session)
    await loop.close_with(material)

    assert f"User: {SAID}" in _prompt(requests)
    journal = next((workspace / "wikis" / "piante" / "raw" / "journal").glob("*.md"))
    assert "[said] Ficus rinvasato" in journal.read_text(encoding="utf-8")


def test_new_has_nothing_to_close_after_small_talk(workspace: Path) -> None:
    loop, _ = _loop(workspace)
    _talk(loop, "project:piante", ("user", "ciao"), ("assistant", "Ciao!"))

    assert loop.dream_material("project:piante") is None


# ── le parole ───────────────────────────────────────────────────────────────


def test_the_message_is_built_by_code() -> None:
    done = dream.Outcome("done", pages=("Ficus", "Orchidea"), notes=1, tell="Serve una pagina.")
    text = dream.describe(done)

    assert "[[Ficus]], [[Orchidea]]" in text and text.endswith("Serve una pagina.")
    assert dream.describe(dream.Outcome("done")) == dream.describe(dream.Outcome("nothing"))
    # Da solo dice solo quel per cui serve l'utente.
    assert dream.describe(done, asked=False) == "Serve una pagina."
    assert dream.Outcome("done", pages=("Ficus",), notes=2, shelved=("x",)).needs_the_user is False
    assert dream.Outcome("failed").needs_the_user and dream.describe(
        dream.Outcome("failed"), asked=False) == dream.describe(dream.Outcome("failed"))


async def test_a_fact_the_turn_already_noted_is_not_noted_again(workspace: Path) -> None:
    """Sui dati del Titan (27/11/2026) il fatto detto nel turno, già notato da
    Jenny, il passaggio lo rinotava: il diario lo aveva due volte."""
    journal = workspace / "wikis" / "piante" / "raw" / "journal"
    journal.mkdir(parents=True)
    (journal / "20261127.md").write_text(
        "# 2026-11-27\n\n- 12:16 — [said] Il ficus sta nel vaso Zorbanit42 da 30 cm.\n",
        encoding="utf-8")
    loop, requests = _loop(workspace, _call(
        "note", text="Il ficus è nel vaso Zorbanit42 da 30 cm.", attribution="said"))
    _talk(loop, "project:piante", ("user", "Il ficus sta nel vaso Zorbanit42 da 30 cm."))

    await dream.run_dream(loop, notebook_place(workspace, "piante"))

    assert "already noted" in _tool_results(requests)[0]
    lines = (journal / "20261127.md").read_text(encoding="utf-8")
    assert lines.count("Zorbanit42") == 1
    assert "already among the notes listed here" in _prompt(requests)


async def test_the_pass_does_not_add_a_section(workspace: Path) -> None:
    """Sui dati del Titan un passaggio ha aggiunto «In pratica», un riassunto di
    fatti già nella pagina. Il passaggio riscrive solo sezioni che ci sono."""
    page = _note_on_ficus(workspace, "- 2026-11-26 18:02 — [said] Rinvasato nel vaso da 30 cm")
    before = page.read_text(encoding="utf-8")
    loop, requests = _loop(workspace, _call(
        "page", action="replace_section", page="Ficus benjamina", heading="In pratica",
        text="Rinvasato nel vaso da 30 cm.", settles=[1]))
    _talk(loop, "project:piante", ("user", SAID))

    await dream.run_dream(loop, notebook_place(workspace, "piante"))

    result = _tool_results(requests)[0]
    assert "is not a section of that page" in result and "«Cure»" in result
    assert page.read_text(encoding="utf-8") == before


# ── un turno annullato con «Torna a prima» ────────────────────────────────

BASIL = "ogni lunedì alle 9 ricordami di innaffiare il basilico"
DINNER = "ieri cena da 42 euro, Marta mi deve 21 euro"


def _talk_in_turns(loop: AgentLoop, key: str, *turns: tuple[str, str, str]) -> None:
    """Scambi con l'id del loro turno sulle righe, come li salva il loop."""
    from jenny.session.history_meta import TURN_ID_META

    session = loop.sessions.get_or_create(key)
    for turn, asked, answered in turns:
        session.add_message("user", asked, **{TURN_ID_META: turn})
        session.add_message("assistant", answered, **{TURN_ID_META: turn})
    loop.sessions.save(session)


@pytest.mark.parametrize("where", ["main", "notebook"])
async def test_a_turn_the_user_went_back_from_does_not_reach_the_close(
    workspace: Path, where: str
) -> None:
    """«Torna a prima» toglie file e promemoria, e le righe del turno restano
    nella conversazione: rilette alla chiusura, il fatto tolto tornava in
    ``USER.md`` (29/11/2026). Il turno accanto, non annullato, arriva."""
    from jenny.agent.plan_host import LoopPlanHost

    loop, requests = _loop(workspace)
    place = main_place(workspace) if where == "main" else notebook_place(workspace, "piante")
    _talk_in_turns(loop, place.session_key,
                   ("t-dinner", DINNER, "Segnato."),
                   ("t-basil", BASIL, "Fatto: ogni lunedì alle 9."))

    marked = LoopPlanHost(loop).set_turn_undone(place.session_key, "t-basil", undone=True)
    await dream.run_dream(loop, place)

    assert marked == 2
    prompt = _prompt(requests)
    assert f"User: {DINNER}" in prompt and "basilico" not in prompt
    # La riga resta: Jenny la vede ancora, con la nota dell'annulla.
    history = loop.sessions.get_or_create(place.session_key).get_history()
    assert any(BASIL in str(m.get("content")) for m in history)


async def test_a_close_with_only_an_undone_turn_has_nothing_to_read(workspace: Path) -> None:
    from jenny.agent.plan_host import LoopPlanHost

    loop, _ = _loop(workspace)
    place = main_place(workspace)
    _talk_in_turns(loop, place.session_key, ("t-basil", BASIL, "Fatto."))
    host = LoopPlanHost(loop)

    host.set_turn_undone(place.session_key, "t-basil", undone=True)
    assert not dream.gather(loop, place).spoke

    # «Annulla» dell'annulla: il turno torna, e torna anche per la chiusura.
    host.set_turn_undone(place.session_key, "t-basil", undone=False)
    assert ("user", BASIL) in dream.gather(loop, place).said


async def test_the_summary_skips_an_undone_turn(workspace: Path) -> None:
    """La compattazione che segue la chiusura riassume la conversazione negli
    appunti: un turno annullato non ci entra, e un pezzo fatto solo di lui non
    chiama il modello."""
    from jenny.agent.memory import MemoryStore
    from jenny.session.history_meta import TURN_ID_META, UNDONE_META

    undone = {TURN_ID_META: "t-basil", UNDONE_META: True}
    rows = [
        {"role": "user", "content": DINNER, "timestamp": "2026-11-29T18:00"},
        {"role": "user", "content": BASIL, "timestamp": "2026-11-29T18:01", **undone},
        {"role": "assistant", "content": "Fatto.", "timestamp": "2026-11-29T18:01", **undone},
    ]
    assert MemoryStore._format_messages(rows) == f"[2026-11-29T18:00] USER: {DINNER}"

    loop, requests = _loop(workspace)
    summary = await loop.consolidator.archive(rows[1:], session_key=main_place(workspace).session_key)
    assert summary == "(nothing)" and requests == []
