"""``/tidy`` riordina il quaderno **in questa conversazione**, con le misure in mano.

Il caso che l'ha chiesto, il 26/08/2026: l'utente ha detto «sistema un po' la
wiki, se necessario spezza i concetti», e il turno ha spezzato una pagina **a
occhio** — 5.870 caratteri, cioè *sotto* la soglia. Buon giudizio, zero misura.

Da cui le due cose che questo file tiene.

**``/tidy`` espande, non lancia.** È la forma di ``/init``
(``dataclasses.replace`` sul messaggio in arrivo): il riordino resta nel turno,
con l'utente presente a decidere una contraddizione.

**Le misure le porta il codice.** La mappa contro il suo tetto e le pagine
contro la soglia oltre cui sono lunghe da leggere, da ``board/notebook_ops.py``.

Dal 27/11/2026 il prompt è corto e non manda più a un manuale: spostare parola
per parola è la regola intera, e una pagina sola la divide Jenny con ``page``.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from support.agent import make_loop

from jenny.agent.loop import PROJECT_TIDY_COMMAND, AgentLoop
from jenny.bus.events import InboundMessage


def _loop(tmp_path: Path) -> AgentLoop:
    return make_loop(tmp_path, context_window_tokens=None, bare=True)


def _msg(content: str = PROJECT_TIDY_COMMAND) -> InboundMessage:
    return InboundMessage(
        channel="websocket", chat_id="default", sender_id="u", content=content
    )


def _wiki(root: Path, name: str = "sartoria", *, map_text: str = "# Sartoria\n\n## Pages\n") -> Path:
    project = root / "wikis" / name
    (project / "wiki").mkdir(parents=True, exist_ok=True)
    (project / "wiki" / "index.md").write_text(map_text, encoding="utf-8")
    return project


def _flat(text: str) -> str:
    """Il prompt con gli spazi normalizzati.

    Il template è prosa incolonnata a mano: una frase di cinque parole può
    finire a cavallo di due righe, e un ``in`` cadrebbe alla prima
    riformattazione invece che alla prima regola rimossa. Quel che si sorveglia è
    la frase, non dove finisce la riga.
    """
    return re.sub(r"\s+", " ", text)


async def _prompt(loop: AgentLoop, key: str = "project:sartoria") -> str:
    expanded = await loop._expand_project_tidy(_msg(), key)
    assert expanded is not None
    return _flat(expanded.content)


def _page(project: Path, rel: str, chars: int) -> Path:
    path = project / "wiki" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("---\nstate: open\n---\n\n# P\n\n" + "x" * chars, encoding="utf-8")
    return path


# ── Espande, e resta in questa conversazione ─────────────────────────────────


async def test_it_rewrites_the_turn_instead_of_launching_a_pass(tmp_path: Path) -> None:
    """**La proprietà che distingue ``/tidy`` da ``/gardener``.**

    Non basta che torni un prompt: deve tornare *questo* messaggio con un altro
    contenuto, così il turno eredita lo scope, il confine di scrittura, il blocco
    di progetto e la cronologia della conversazione. Un giorno in cui qualcuno lo
    trasformasse in un run interno — la strada che sembra più pulita — questo test
    è l'unico che se ne accorgerebbe.
    """
    loop = _loop(tmp_path)
    _wiki(tmp_path)
    original = _msg()

    expanded = await loop._expand_project_tidy(original, "project:sartoria")

    assert expanded is not None
    assert expanded.content != original.content, "il comando deve diventare un prompt"
    assert expanded.channel == original.channel
    assert expanded.chat_id == original.chat_id
    assert expanded.sender_id == original.sender_id


async def test_outside_a_project_it_says_where_to_go(tmp_path: Path) -> None:
    """Un rifiuto che dice **dove**, non solo che qui non si può.

    Stessa forma del rifiuto di ``/init`` e di ``journal_append``: il progetto si
    sceglie dal chip sopra il campo del messaggio, e chi non lo sa non lo indovina
    da «non funziona qui».

    Dal 31/08/2026 la frase **è** quella di :mod:`jenny.command.scope`, la stessa
    che il router dà a un comando fuori dal suo scope: era scritta a mano qui, un
    secondo rifiuto a mano in ``cmd_gardener``, e una terza copia della regola nel
    client. Il test confronta con quella funzione invece di ricopiarne il testo —
    così cambiarla non richiede di ricordarsi di questo file.
    """
    from jenny.command.scope import refusal, spec_for_line

    loop = _loop(tmp_path)
    published: list = []
    loop.bus.publish_outbound = _capture(published)

    expanded = await loop._expand_project_tidy(_msg(), "websocket:default")

    assert expanded is None, "None = ha già risposto, il turno non parte"
    assert len(published) == 1
    spec = spec_for_line("/tidy")
    assert spec is not None
    assert published[0].content == refusal(spec)
    assert "not a notebook" in published[0].content
    assert "from Notebooks" in published[0].content


def _capture(sink: list):
    async def _publish(message) -> None:
        sink.append(message)

    return _publish


# ── Le misure ────────────────────────────────────────────────────────────────



# ── Il puntatore alla ricetta ────────────────────────────────────────────────



# ── Il contorno ──────────────────────────────────────────────────────────────


def test_it_is_not_a_router_command(tmp_path: Path) -> None:
    """Due proprietari sarebbero due comportamenti da tenere allineati.

    Un handler del router *risponde* e basta: non fa girare l'agente, che qui è
    tutto il punto. Se qualcuno lo registrasse, il router intercetterebbe `/tidy`
    **prima** dell'espansione e tornerebbe a essere una frase.
    """
    loop = _loop(tmp_path)

    assert not loop.commands.is_dispatchable_command(PROJECT_TIDY_COMMAND)
    assert not loop.commands.is_priority(PROJECT_TIDY_COMMAND)


def test_the_prompt_is_a_system_template_so_a_correction_arrives() -> None:
    """``agent/**`` si riscrive a ogni avvio; un file dell'utente si crea una volta.

    Fuori da quella lista una correzione a questo prompt non arriverebbe mai su un
    telefono aggiornato da mesi — e il modo peggiore di sbagliare, perché un file
    *nuovo* arriva e uno *corretto* no.
    """
    from jenny.utils.android_assets import _SYSTEM_PROMPT_TEMPLATES

    assert "agent/tidy.md" in _SYSTEM_PROMPT_TEMPLATES


def test_help_lists_it() -> None:
    from jenny.command.builtin import build_help_text

    assert PROJECT_TIDY_COMMAND in build_help_text()


def test_the_expansion_is_wired_into_the_consume_loop() -> None:
    """L'unico punto di questo file che guarda il **codice** e non il comportamento.

    Il ramo che chiama l'espansione vive nel corpo del ciclo di ``run()``, che per
    esercitarlo vorrebbe un loop vero con bus, provider e sessioni. Senza
    nessuna asserzione, però, togliere quel ramo lascia tutto verde e `/tidy`
    arriva al modello **come testo**: lo interpreterebbe a caso e ristrutturerebbe
    comunque, senza nessuna delle misure che sono il senso del comando. Il
    controllo è grossolano di proposito — dice che il ramo c'è, non che funzioni —
    ed è il complemento del resto del file, che dice che funziona ma non che è
    collegato.
    """
    from pathlib import Path as _Path

    source = (_Path(__file__).resolve().parents[2] / "jenny" / "agent" / "loop.py").read_text(
        encoding="utf-8"
    )

    assert "_expand_project_tidy(msg, effective_key)" in source
    assert "raw == PROJECT_TIDY_COMMAND" in source


# ── I due layout ─────────────────────────────────────────────────────────────
#
# Il difetto trovato **misurando i progetti veri** prima di provare il comando: su
# nove wiki del telefono la maggioranza è in layout ricerca (`concepts/`,
# `entities/`, `summaries/`), e il prompt mandava tutte alla sezione *notebook*.
# Sarebbe stato lo stesso difetto che questo comando esiste per chiudere — mandare
# il turno alla metà sbagliata del manuale — ripetuto un livello più in su. E non
# è accademico: su una wiki di ricerca un `sources:` a lista è la forma **giusta**,
# e una fusione è permessa dopo conferma.



# ── La forma del testo, misurata come la rende la produzione ──────────────────


@pytest.mark.parametrize(
    ("kind", "pages", "map_text"),
    [
        ("taccuino, tutto a posto", ["camminata.md"], "# X\n\n## Pages\n"),
        ("taccuino, mappa oltre", ["camminata.md"], "# X\n\n" + "y" * 2600),
        ("ricerca, pagine oltre", ["concepts/grossa.md"], "# X\n\n## Pages\n"),
    ],
)
async def test_no_heading_or_bullet_is_glued_to_the_line_before_it(
    tmp_path: Path, kind: str, pages: list[str], map_text: str
) -> None:
    """**Il difetto visto sul telefono, e la ragione per cui va misurato qui.**

    Il 26/08 il prompt è arrivato al modello con ``2,000. It fits.- **The pages**``
    e ``thing to do here.## What you have``. L'avevo guardato renderizzato e mi
    sembrava a posto: l'avevo renderizzato con un ``Environment`` costruito a
    mano, **senza i flag della produzione** — ``jenny/utils/prompt_templates.py``
    monta ``trim_blocks=True``, che mangia il newline subito dopo un tag di
    blocco. È la stessa forma del difetto del 25/08 (``capture=True`` mancante):
    un prompt misurato con argomenti — qui con un *ambiente* — diverso da quello
    che la produzione usa davvero.

    Da cui la regola di questo test: passa da ``_expand_project_tidy``, cioè dal
    ``render_template`` vero, e guarda il testo **non normalizzato** — è l'unica
    asserzione del file a cui gli spazi interessano.
    """
    loop = _loop(tmp_path)
    project = _wiki(tmp_path, map_text=map_text)
    for rel in pages:
        _page(project, rel, 7000)

    expanded = await loop._expand_project_tidy(_msg(), "project:sartoria")

    assert expanded is not None
    glued = [
        line for line in expanded.content.splitlines()
        if ".## " in line or ".- **" in line or ".- `" in line
    ]
    assert not glued, f"{kind}: righe incollate da trim_blocks: {glued}"
    # E ogni titolo ha una riga vuota davanti, che è come si legge un titolo.
    lines = expanded.content.splitlines()
    orphans = [
        line for i, line in enumerate(lines)
        if line.startswith("## ") and i > 0 and lines[i - 1].strip()
    ]
    assert not orphans, f"{kind}: titoli senza riga vuota davanti: {orphans}"


# ── L'orchestratore non ha gli strumenti del prompt ──────────────────────────


# ── Quel che il prompt dice, e a chi ───────────────────────────────────────


async def test_an_oversized_page_is_named_with_its_size(tmp_path: Path) -> None:
    """Il difetto del 26/08, all'incontrario: qui il numero non si indovina."""
    loop = _loop(tmp_path)
    project = _wiki(tmp_path)
    _page(project, "grossa.md", 7000)
    _page(project, "piccola.md", 100)

    prompt = await _prompt(loop)

    assert "`grossa.md`" in prompt and "longer than 6,000 characters" in prompt
    assert "`piccola.md`" not in prompt, (
        "l'elenco è delle pagine oltre la soglia: nominarle tutte è l'elenco che c'è già"
    )


async def test_with_no_oversized_page_it_says_so_and_does_not_call_it_done(
    tmp_path: Path,
) -> None:
    """«Nessuna è oltre» non vuol dire «niente da dividere»: il 26/08 la pagina
    da spezzare era sotto la soglia, e parlava di due cose."""
    loop = _loop(tmp_path)
    project = _wiki(tmp_path)
    _page(project, "piccola.md", 100)

    prompt = await _prompt(loop)

    assert "None is longer than 6,000 characters" in prompt
    assert "A page can still be about two things" in prompt


@pytest.mark.parametrize(
    ("map_chars", "over"),
    [(120, False), (2600, True)],
    ids=["mappa dentro il tetto", "mappa oltre il tetto"],
)
async def test_the_prune_paragraph_only_appears_when_the_map_is_over(
    tmp_path: Path, map_chars: int, over: bool
) -> None:
    """Su una mappa che sta nel suo tetto un ordine di potare è un invito a
    potare per niente — e potare muove prosa dentro le pagine, non è gratis."""
    loop = _loop(tmp_path)
    _wiki(tmp_path, map_text="# Sartoria\n\n" + "y" * map_chars)

    prompt = await _prompt(loop)

    assert ("**It is over**" in prompt) is over
    assert ("Prune prose, never entries" in prompt) is over
    assert ("It fits." in prompt) is not over


async def test_the_numbers_come_from_the_notebook_check(tmp_path: Path) -> None:
    """Le due soglie nel prompt sono quelle del controllo del quaderno: un
    letterale nel template direbbe al modello un numero e ``notebook
    action=check`` ne applicherebbe un altro."""
    from jenny.board.notebook_ops import MAP_TARGET_CHARS, PAGE_CEILING_CHARS

    loop = _loop(tmp_path)
    _wiki(tmp_path)

    prompt = await _prompt(loop)

    assert f"against {MAP_TARGET_CHARS:,}" in prompt
    assert f"longer than {PAGE_CEILING_CHARS:,} characters" in prompt


async def test_it_moves_and_never_rewrites_and_asks_what_only_the_user_can_settle(
    tmp_path: Path,
) -> None:
    """La regola intera, e le due cose che valgono perché l'utente è nel turno:
    le pagine si aprono, e una contraddizione si chiede."""
    loop = _loop(tmp_path)
    _wiki(tmp_path)

    prompt = await _prompt(loop)

    assert "moving text to where it belongs, word for word" in prompt
    assert "Nothing is re-worded, merged or dropped" in prompt
    assert "ask instead of choosing" in prompt
    assert "Pages are not in front of you" in prompt


async def test_a_tidy_that_moves_nothing_is_allowed(tmp_path: Path) -> None:
    """Il rischio proprio di un comando: fa *sembrare* dovuto un lavoro. Qui
    l'ha chiesto una persona, il che rende «non c'era niente da fare» una
    risposta che costa qualcosa da dare."""
    loop = _loop(tmp_path)
    _wiki(tmp_path)

    prompt = await _prompt(loop)

    assert "A tidy that moves nothing is a correct outcome" in prompt


@pytest.mark.parametrize("rel", ["concepts/x.md", "entities/y.md", "summaries/z.md"])
async def test_a_notebook_kept_in_folders_is_told_to_follow_them(
    tmp_path: Path, rel: str
) -> None:
    loop = _loop(tmp_path)
    project = _wiki(tmp_path)
    _page(project, rel, 100)

    prompt = await _prompt(loop)

    assert "follow the structure you find" in prompt


async def test_a_flat_notebook_is_not_told_about_folders(tmp_path: Path) -> None:
    loop = _loop(tmp_path)
    project = _wiki(tmp_path)
    _page(project, "camminata.md", 100)

    assert "follow the structure you find" not in await _prompt(loop)


@pytest.mark.parametrize("orchestrator", [False, True])
async def test_the_prompt_orders_only_tools_the_chat_has(
    tmp_path: Path, orchestrator: bool
) -> None:
    """Una pagina la divide Jenny con ``page``; riordinarne molte è di un
    ``notebook-editor``. Nessuno dei due lancia più un lint col codice."""
    loop = _loop(tmp_path)
    loop.orchestrator_mode = orchestrator
    _wiki(tmp_path)

    prompt = await _prompt(loop)

    assert "python_exec" not in prompt and "lint" not in prompt
    assert ("`notebook-editor`" in prompt) is orchestrator
    assert ("page action=split" in prompt) is orchestrator
    assert "notebook action=check" in prompt
