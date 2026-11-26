"""Il prompt dice dove si è — in un quaderno o nella chat principale — nello stesso modo.

Fino al 26/11/2026 questo file era il contratto di ``agent/project.md``: il
blocco che riceveva solo un quaderno, con dentro la mappa e fino a seimila
caratteri di pagine a ogni turno. Da lì venivano il tetto per pagina, la regola
di divisione, la mappa da potare — e una Jenny che dentro un quaderno aveva un
altro prompt da quella della chat personale. Ora ogni posto riceve
``agent/place.md``: dove sei, cosa tenere di ciò che l'utente dice, come si
aprono e si cambiano le pagine, e l'indice di ciò che c'è (una riga per scheda,
o i titoli delle pagine). Le pagine si aprono quando servono.

Restano vere tre cose misurate prima, e questo file le tiene:

1. ``agent/identity.md`` nomina ``memory/`` e ``skills/`` alla radice
   dell'installazione, mai nella cartella del turno;
2. dentro un quaderno le regole dei file del workspace (``output/``, i documenti
   alla radice) non si rendono: è da lì che il 21/08 un file di prova è finito
   in ``wikis/<nome>/output/``;
3. ``MEMORY.md`` non entra in un quaderno.

Un quaderno si riconosce dalla **cartella** del turno, perché la stessa risposta
serve a un aiutante, che la chiave di sessione non ce l'ha; la chat principale
dalla **sessione** (v. ``ContextBuilder._turn_place``).
"""

from __future__ import annotations

import pathlib
from datetime import datetime, timedelta

import pytest

from jenny.agent.context import ContextBuilder
from jenny.agent.frozen_view import REFREEZE_AFTER_IDLE
from jenny.agent.memory import MemoryStore

SRC = pathlib.Path(__file__).resolve().parents[2] / "jenny"

WORKSPACE_FILE_RULES = ("## Where Produced Files Go", "## Which File a Fact Belongs In")

# Titoli di sezione. Anche l'argomento di ``split()``: cambiarli è un rename.
PLACE_BLOCK = "# Where You Are"
PROJECT_BLOCK = PLACE_BLOCK
WIKIS = "## Wikis"
BOARD_SECTION = "## The Board, As It Stands"
PAGES_SECTION = "## The Pages Here"
CAPTURE_SECTION = "## Keep What They Tell You"
PRODUCED_FILES_RULE = "Files you produce go under"

# Le regole che ``agent/place.md`` deve dire, e la frase con cui oggi le dice.
# (nome della regola, perché esiste, come è scritta oggi). Chi riscrive il
# template cambia la terza colonna; chi toglie una riga sta togliendo una regola.
_PLACE_MD_RULES: tuple[tuple[str, str, str], ...] = (
    (
        "le app si creano anche da un quaderno",
        "il 06/10/2026 sul telefono, in «piante»: l'utente chiede un'app e Jenny risponde "
        "che «va chiesta dalla chat personale». A fermarla era la riga «write only inside "
        "this folder», perché le app stanno in ``workspace/apps``",
        "are still made from here",
    ),
    (
        "il criterio per tenere una cosa è verificabile da chi lo legge",
        "il difetto del 22/08: nessuno aveva mai detto all'agente che la conversazione è una "
        "fonte, e la sua versione era «finché ci muoviamo a sensazione non scrivo niente». "
        "«Sarà ancora vero la settimana prossima?» si risponde; «è importante?» no",
        "true next",
    ),
    (
        "una subordinata che nomina una cosa è una cosa",
        "il caso del 25/08: «Ferrara come tappa perché ci vive l'amico X» è finita in **una** "
        "riga, con la persona sepolta dentro come subordinata",
        "names a thing is a thing",
    ),
    (
        "un fatto su di te ha una casa da ogni posto",
        "fino al 26/11/2026 detto in un quaderno non aveva dove andare subito: restava nel "
        "diario del quaderno, e a ``USER.md`` arrivava Dream, ore dopo",
        'note about="user"',
    ),
    (
        "detto da te o dedotto",
        "il 24/08 la cattura registrò come scelta dell'utente l'opzione di una domanda di "
        "Jenny («il telescopio resta a casa»)",
        "only picked or rejected one of your options",
    ),
    (
        "tenere una nota non si annuncia",
        "l'utente vede già il segno sotto la risposta; «ho annotato» a ogni turno è rumore",
        "never say that you noted or saved something",
    ),
    (
        "le pagine non sono davanti: si aprono",
        "dal 26/11/2026 non entrano più nel prompt: un modello che non lo sa risponde dal "
        "niente",
        "Pages are not in front of you",
    ),
    (
        "la risposta dice su quali pagine poggia",
        "una risposta che non cita niente è il segno visibile che non si è guardato",
        "name those you used",
    ),
    (
        "una pagina si cambia una sezione alla volta",
        "riscrivere una pagina intera è come una pagina decade: un modello piccolo la "
        "rimpasta",
        "one section at a time",
    ),
    (
        "segui la pianta che trovi",
        "i quaderni nati prima hanno altre cartelle sotto ``wiki/``, e nessun flag le "
        "distingue: vanno seguite, non migrate",
        "follow the structure you find",
    ),
)


def _wiki(root: pathlib.Path, name: str) -> pathlib.Path:
    """Una wiki è una cartella che contiene ``wiki/`` — la definizione del picker."""
    project = root / "wikis" / name
    (project / "wiki").mkdir(parents=True, exist_ok=True)
    return project


def _prompts(root: pathlib.Path) -> tuple[str, str]:
    """``(prompt di progetto, prompt personale)`` sullo stesso workspace."""
    project = _wiki(root, "etna-guide")
    builder = ContextBuilder(root)
    return (
        builder.build_system_prompt(workspace=project, session_key="project:etna-guide"),
        builder.build_system_prompt(session_key="unified:default"),
    )


# ── 2.1 — il blocco, e le tre affermazioni che diventavano false ──────────


def test_the_block_only_renders_for_a_folder_that_really_is_a_wiki(tmp_path) -> None:
    """Legata a una cartella senza ``wiki/`` dentro, la pianta non c'è: non si detta.

    È il caso del passo 6 (cartella sparita o mai scaffoldata) e la risposta qui
    è tacere, non descrivere cartelle che non ci sono.
    """
    root = tmp_path
    empty = root / "wikis" / "mai-scaffoldata"
    empty.mkdir(parents=True, exist_ok=True)
    prompt = ContextBuilder(root).build_system_prompt(
        workspace=empty, session_key="project:mai-scaffoldata"
    )
    assert PROJECT_BLOCK not in prompt


# ── T2: la conversazione è una fonte ─────────────────────────────────────────


def _project_prompt(tmp_path) -> str:
    project = _wiki(tmp_path, "viaggio")
    return ContextBuilder(tmp_path).build_system_prompt(
        workspace=project, session_key="project:viaggio"
    )


@pytest.mark.parametrize(
    ("rule", "why", "phrase"), _PLACE_MD_RULES, ids=[r[0] for r in _PLACE_MD_RULES]
)
def test_the_block_states_every_rule_it_has_to_state(tmp_path, rule, why, phrase) -> None:
    """Le regole del blocco, una per riga di ``_PLACE_MD_RULES``.

    Va letto sapendo cos'è: un ``in`` su un prompt renderizzato. Dice che la frase
    c'è, non che il modello si comporti di conseguenza — quello lo dice solo una
    sessione vera sul telefono. Il prompt però lo costruisce
    ``ContextBuilder.build_system_prompt`` per davvero, quindi una regola che
    smettesse di **arrivare** dentro un progetto — flag, condizione, ordine dei
    blocchi — cade qui e non solo nel template.
    """
    assert phrase in _project_prompt(tmp_path), f"{rule}: {why}"


def test_the_gesture_is_a_tool_call_and_not_a_file_instruction(tmp_path) -> None:
    """Il nome del tool è un identificatore, non una parola da riscrivere.

    Il collaudo del 22/08: ``orchestrator_mode`` toglie la scrittura all'agente
    principale, quindi «appendi una riga» si traduceva in uno spawn di subagent —
    una corsa intera per una riga, a ogni turno con un fatto dentro.
    ``note`` (``journal_append`` fino al 26/11/2026) la rende una chiamata, e il prompt deve nominarla
    con il nome che il registry le dà. Le due frasi che *spiegano* perché non è
    uno spawn stanno in ``_PLACE_MD_RULES``.
    """
    assert "`note`" in _project_prompt(tmp_path)


def test_the_two_callers_pass_the_flag_explicitly() -> None:
    """Jinja2 valuta falsa una variabile assente invece di sollevare: un errore di
    battitura nel nome spegnerebbe la cattura **in silenzio**, che è esattamente
    il difetto del 22/08 tornato per un'altra strada. Quindi i due chiamanti si
    pinnano qui: se qualcuno rinomina il flag, questo test lo dice.

    Il turno vero lo lega alla **scrivibilità** e non a `True`: in sola lettura
    la regola non si rende (v. ``test_readonly_prompt_contract``). Il subagent lo
    lega a `False` sempre: non ha un utente da cui catturare.
    """
    # Il turno vero lo provano dal vivo, nei due versi,
    # ``test_readonly_prompt_contract::test_read_only_removes_the_capture_rule``
    # e ``::test_a_writable_turn_has_the_capture_rule_and_no_read_only_block``.
    for module, expected in (("subagent_prompt.py", "capture=False"),):
        src = (SRC / "agent" / module).read_text(encoding="utf-8")
        assert expected in src, f"{module}: manca {expected}"


def test_the_orchestrator_block_names_the_one_write_it_may_do() -> None:
    """Misurato sul telefono il 22/08, e per la terza volta in un giorno ha deciso
    **la posizione**: ``agent/orchestrator.md`` si rende *dopo*
    ``agent/project.md``, e dice a chiare lettere «non puoi scrivere file» e
    «delega la scrittura di file». Con `note` fra i tool registrati e
    l'istruzione di usarlo scritta più su, l'agente ha comunque spawnato un
    subagent — che è la prosa più in basso che vince, non un capriccio.

    Quindi l'eccezione va detta **dove sta la regola**, non dove sta il desiderio:
    un solo proprietario per regola, come per le due sezioni di
    ``tool_contract.md`` che il passo 2 spegne dentro un progetto invece di
    riscriverle altrove.
    """
    text = (SRC / "templates" / "agent" / "orchestrator.md").read_text(encoding="utf-8")
    assert "`note`" in text
    # E la regola generale resta: l'eccezione è una riga, non una porta aperta.
    assert "still a spawn" in text


def test_memory_and_skills_are_named_at_the_installation_not_at_the_project(tmp_path) -> None:
    """Il difetto n. 1: tre percorsi inesistenti nelle prime dieci righe."""
    root = tmp_path
    project = _wiki(root, "etna-guide")
    prompt = ContextBuilder(root).build_system_prompt(
        workspace=project, session_key="project:etna-guide"
    )
    for tail in ("memory/MEMORY.md", "memory/history.jsonl", "skills/"):
        assert f"{project}/{tail}" not in prompt, (
            f"il prompt promette {tail} dentro la cartella del progetto, dove non c'è"
        )
        assert f"{root.resolve()}/{tail}" in prompt, (
            f"{tail} sta nell'installazione, e il prompt deve dire quel percorso"
        )
    # La cartella di lavoro resta quella del turno: è vera, ed è l'unica delle
    # quattro affermazioni che non andava toccata.
    assert f"Your workspace is at: {project.resolve()}" in prompt


def test_the_workspace_file_rules_step_aside_inside_a_project(tmp_path) -> None:
    """Il difetto n. 2. Si spengono invece di essere riscritte: un proprietario per regola."""
    project, personal = _prompts(tmp_path)
    for section in WORKSPACE_FILE_RULES:
        assert section not in project, (
            f"{section} descrive il workspace, e dentro una wiki dice il falso: "
            "la pianta la detta `agent/project.md`"
        )
        assert section in personal, "fuori da un progetto quelle due regole valgono ancora"
    assert "/output" not in project.replace("/outputs", ""), (
        "`output/` non esiste in una wiki, e nominarlo è come il file di prova è finito lì"
    )


# ── 2.2 — la rubrica ──────────────────────────────────────────────────────


def _with_directory(root: pathlib.Path) -> pathlib.Path:
    """Due altre wiki con uno scope riconoscibile: e' quel che il blocco elenca."""
    (root / "memory").mkdir(exist_ok=True)
    for name, scope in (("palestra-schede", "il canale e i suoi post"),
                        ("andes-trek", "sentieri andini, Ficus Benjamina a parte")):
        project = _wiki(root, name)
        (project / "AGENTS.md").write_text(
            f"---\nsummary: {scope}\n---\n\n# {name}\n", encoding="utf-8"
        )
    return root


def test_the_personal_chat_keeps_the_directory(tmp_path) -> None:
    """Lì è portante: un indice che nessuno sa esistere non viene mai aperto."""
    root = _with_directory(tmp_path)
    prompt = ContextBuilder(root).build_system_prompt(session_key="unified:default")
    assert WIKIS in prompt
    assert "palestra-schede" in prompt


def test_long_term_memory_does_not_travel_into_a_project(tmp_path) -> None:
    """``MEMORY.md`` **non** entra in un progetto, e al suo posto entra un puntatore.

    Correzione del 24/08 alla decisione dell'1.2. Quella diceva «chi sei viaggia,
    dove altro lavori no» e metteva questo file sul lato «chi sei»: la riga di
    confine non è cambiata, era la **classificazione** a essere sbagliata.
    Contate una per una, le voci di ``MEMORY.md`` servono ognuna a **un** progetto
    — un server a una wiki, un agente interno a un'altra, il repo a una terza —
    cioè sono «dove altro lavori», e un fatto che serve a un progetto ha già una
    casa: la wiki di quel progetto.

    «Jenny non è più Jenny» — la ragione con cui questa asserzione stava al
    contrario — resta vera e resta coperta: sono ``SOUL.md`` e ``USER.md``, che
    passano da ``_IDENTITY_FILES`` e questo cancello non li tocca
    (``test_project_boundary_end_to_end.py``).

    Il puntatore c'è per la stessa ragione della riga dell'archivio: un file che
    il modello non sa esistere non viene mai aperto, quindi dal suo punto di vista
    non è «non iniettato», è cancellato. E ``recall`` non copre il buco — legge
    l'archivio, il tier freddo, non il file vivo.
    """
    root = _with_directory(tmp_path)
    (root / "memory" / "MEMORY.md").write_text(
        "# Memoria\n\n- Il gatto si chiama Pixel.\n", encoding="utf-8"
    )
    prompt = ContextBuilder(root).build_system_prompt(
        workspace=_wiki(root, "etna-guide"), session_key="project:etna-guide"
    )

    assert "Pixel" not in prompt, "il contenuto di MEMORY.md non entra in un progetto"
    assert MemoryStore(root).get_memory_pointer_context() in prompt, (
        "ma il puntatore sì: senza, il file è irraggiungibile in pratica"
    )


def test_the_personal_chat_still_gets_the_whole_long_term_memory(tmp_path) -> None:
    """Il verso che non deve muoversi: è un restringimento, non uno spostamento."""
    root = _with_directory(tmp_path)
    (root / "memory" / "MEMORY.md").write_text(
        "# Memoria\n\n- Il gatto si chiama Pixel.\n", encoding="utf-8"
    )

    prompt = ContextBuilder(root).build_system_prompt(session_key="unified:default")

    assert "Pixel" in prompt
    assert MemoryStore(root).get_memory_pointer_context() not in prompt, (
        "il puntatore è il sostituto, non un'aggiunta: chi ha il file non lo vuole"
    )


# ── Il subagent riceve lo stesso file, non una copia ──────────────────────


def test_the_subagent_outside_a_wiki_keeps_the_workspace_rules(tmp_path) -> None:
    from jenny.utils.prompt_templates import render_template

    root = tmp_path
    prompt = render_template(
        "agent/subagent_system.md",
        time_ctx="",
        workspace=str(root),
        output_dir=str(root / "output"),
        project=False,
        project_path=str(root),
        skills_summary="",
        role_section="",
    )
    assert PRODUCED_FILES_RULE in prompt
    assert PROJECT_BLOCK not in prompt


# ── Un proprietario solo per la pianta ────────────────────────────────────


def test_no_other_system_prompt_describes_the_wiki_layout() -> None:
    """Stessa guardia di ``test_no_other_system_prompt_teaches_scheduling``.

    Una seconda copia della pianta è una copia che non si aggiorna insieme —
    ed è esattamente il guasto che questo passo sta riparando, visto che
    ``tool_contract.md`` e ``subagent_system.md`` portavano la stessa frase
    sull'``output/`` parola per parola.
    """
    from jenny.utils.android_assets import _SYSTEM_PROMPT_TEMPLATES
    from jenny.utils.helpers import load_bundled_template

    layout = ("wiki/concepts/", "raw/refs/", "outputs/queries/", "audit/resolved/")
    for name in _SYSTEM_PROMPT_TEMPLATES:
        if name == "agent/project.md":
            continue
        body = (load_bundled_template(name) or "").lower()
        for folder in layout:
            assert folder not in body, (
                f"{name} descrive la pianta di una wiki ({folder!r}). Quella ha una casa "
                "sola nel prompt di sistema, `agent/project.md`, che `subagent_system.md` "
                "include invece di ricopiare."
            )


# ── 2.3 — le sette wiki di prima continuano a parlare ─────────────────────


def test_a_wiki_still_on_the_old_filename_is_mute_until_the_migration(tmp_path) -> None:
    """**Il 2.3 al contrario, e voluto** (passo 7.5).

    Il ripiego su ``CLAUDE.md`` esisteva perché quattro wiki vere lo avevano
    scritto a mano e il passo 2 non voleva toccare cartelle vere. Il passo 7 le
    migra a ogni avvio, quindi il ripiego è stato tolto: due nomi per lo stesso
    file sono due nomi da tenere allineati in ognuno dei quattro lettori.

    Il prezzo, dichiarato: una wiki copiata da un'installazione vecchia *mentre
    Jenny gira* ha le sue istruzioni invisibili fino al riavvio successivo — che
    è quando la migrazione la rinomina. Piccola, e si chiude da sé.
    """
    root = tmp_path
    project = _wiki(root, "andes-trek")
    (project / "CLAUDE.md").write_text(
        "# Android ROM\n\n## Scope\n\nWhat this wiki deliberately excludes:\n"
        "- enterprise MDM/Knox deployment\n",
        encoding="utf-8",
    )
    prompt = ContextBuilder(root).build_system_prompt(
        workspace=project, session_key="project:andes-trek"
    )

    assert "enterprise MDM/Knox deployment" not in prompt
    assert "## CLAUDE.md" not in prompt


def test_the_migration_makes_that_same_wiki_speak(tmp_path) -> None:
    """La controprova, ed è la ragione per cui il test sopra è accettabile.

    Senza questa, il 7.5 avrebbe solo tolto una capacità.
    """
    from jenny.utils.wiki_migration import migrate_wikis

    root = tmp_path
    project = _wiki(root, "andes-trek")
    (project / "CLAUDE.md").write_text(
        "# Android ROM\n\n## Scope\n\nWhat this wiki deliberately excludes:\n"
        "- enterprise MDM/Knox deployment\n",
        encoding="utf-8",
    )

    migrate_wikis(root / "wikis")
    prompt = ContextBuilder(root).build_system_prompt(
        workspace=project, session_key="project:andes-trek"
    )

    assert "enterprise MDM/Knox deployment" in prompt
    assert "## AGENTS.md" in prompt


def test_the_heading_carries_the_name_the_file_really_has(tmp_path) -> None:
    """Sotto un nome che sul disco non c'è, ogni `edit` manca il bersaglio.

    Ora il nome è uno solo, ma l'intestazione continua a venire dal file **letto**
    e non da una costante nel template: è la riga che ha fatto rispondere
    correttamente «da quale file l'hai preso?» il 22/08.
    """
    root = tmp_path
    project = _wiki(root, "andes-trek")
    (project / "AGENTS.md").write_text("# Android ROM\n", encoding="utf-8")
    prompt = ContextBuilder(root).build_system_prompt(
        workspace=project, session_key="project:andes-trek"
    )

    assert "## AGENTS.md" in prompt
    assert "## CLAUDE.md" not in prompt


def test_with_both_files_only_agents_md_is_read(tmp_path) -> None:
    root = tmp_path
    project = _wiki(root, "prova")
    (project / "AGENTS.md").write_text("# Nuovo\n\nRIGA-NUOVA\n", encoding="utf-8")
    (project / "CLAUDE.md").write_text("# Vecchio\n\nRIGA-VECCHIA\n", encoding="utf-8")
    prompt = ContextBuilder(root).build_system_prompt(
        workspace=project, session_key="project:prova"
    )

    assert "RIGA-NUOVA" in prompt
    assert "RIGA-VECCHIA" not in prompt, "un ripiego che legge tutti e due direbbe due cose"
    assert "## AGENTS.md" in prompt


def test_the_installation_root_never_looks_for_the_old_name(tmp_path) -> None:
    """Il ripiego vale dentro una wiki, non ovunque.

    Alla radice dell'installazione un `CLAUDE.md` è il file di *un altro
    progetto* — questo repo ne ha uno — e non ha niente a che fare con le
    istruzioni del workspace.
    """
    root = tmp_path
    (root / "CLAUDE.md").write_text("istruzioni di un repo, non di Jenny\n", encoding="utf-8")
    prompt = ContextBuilder(root).build_system_prompt(session_key="unified:default")

    assert "istruzioni di un repo" not in prompt


def test_a_restricted_folder_that_is_not_a_wiki_gets_no_fallback(tmp_path) -> None:
    root = tmp_path
    narrowed = root / "apps" / "qualcosa"
    narrowed.mkdir(parents=True)
    (narrowed / "CLAUDE.md").write_text("roba di un'app\n", encoding="utf-8")
    prompt = ContextBuilder(root).build_system_prompt(workspace=narrowed)

    assert "roba di un'app" not in prompt


# ── Il blocco del posto: uguale in un quaderno e nella chat principale ────────


def _block(prompt: str) -> str:
    """Il blocco del posto, isolato dal resto del prompt."""
    assert PLACE_BLOCK in prompt
    return prompt.split(PLACE_BLOCK, 1)[1].split("\n\n---\n\n", 1)[0]


def _page(project: pathlib.Path, rel: str, body: str) -> pathlib.Path:
    page = project / "wiki" / rel
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(body, encoding="utf-8")
    return page


def test_every_place_of_the_user_gets_the_block(tmp_path) -> None:
    """Fino al 26/11/2026 lo aveva solo un quaderno: la chat principale aveva un
    altro prompt, ed è da lì che «dentro» si comportava diverso da «fuori»."""
    notebook, main = _prompts(tmp_path)

    assert "You are in the notebook **etna-guide**" in _block(notebook)
    assert "You are in the main chat" in _block(main)


@pytest.mark.parametrize("session_key", ["cron:meteo", "dream:20261126", "gardener:x-1", None])
def test_internal_work_on_the_root_has_no_place(tmp_path, session_key) -> None:
    """Un promemoria personale o un passaggio interno lavorano sulla radice senza
    essere la chat principale: niente blocco, come prima."""
    prompt = ContextBuilder(tmp_path).build_system_prompt(session_key=session_key)

    assert PLACE_BLOCK not in prompt


def test_the_block_is_the_same_text_in_both_places_where_it_can_be(tmp_path) -> None:
    """La regola per tenere ciò che l'utente dice è una, non due versioni."""
    notebook, main = _prompts(tmp_path)

    in_notebook = _block(notebook).split(CAPTURE_SECTION, 1)[1].split("## Pages", 1)[0]
    in_main = _block(main).split(CAPTURE_SECTION, 1)[1].split("## Pages", 1)[0]
    assert in_notebook == in_main


def test_the_block_stays_small(tmp_path) -> None:
    """Il blocco di prima erano 10.495 caratteri di regole, più la mappa (2.000) e
    le pagine (6.000) a ogni turno."""
    notebook, main = _prompts(tmp_path)

    assert len(_block(notebook)) < 3_800
    assert len(_block(main)) < 2_600


def test_the_pages_are_listed_by_title_and_never_by_content(tmp_path) -> None:
    project = _wiki(tmp_path, "piante")
    _page(project, "ficus.md", "---\ntitle: Ficus benjamina\n---\n# Ficus\n\nCORPO-DELLA-PAGINA\n")
    _page(project, "index.md", "# Mappa\n\nPROSA-DELLA-MAPPA\n")

    prompt = ContextBuilder(tmp_path).build_system_prompt(
        workspace=project, session_key="project:piante")

    section = prompt.split(PAGES_SECTION, 1)[1]
    assert "- Ficus benjamina (`ficus.md`)" in section
    assert "CORPO-DELLA-PAGINA" not in prompt, "le pagine si aprono, non si iniettano"
    assert "PROSA-DELLA-MAPPA" not in prompt, "la mappa non è più in mano"
    assert "index.md" not in section, "la mappa non è una pagina dell'elenco"


def test_the_most_recently_changed_page_comes_first(tmp_path) -> None:
    import os

    project = _wiki(tmp_path, "piante")
    old = _page(project, "acero.md", "# Acero\n")
    new = _page(project, "zenzero.md", "# Zenzero\n")
    os.utime(old, (1_700_000_000, 1_700_000_000))
    os.utime(new, (1_800_000_000, 1_800_000_000))

    section = ContextBuilder(tmp_path).build_system_prompt(
        workspace=project, session_key="project:piante").split(PAGES_SECTION, 1)[1]

    assert section.index("Zenzero") < section.index("Acero")


def test_a_long_list_of_pages_is_cut_at_whole_lines_and_says_how_many_are_left(tmp_path) -> None:
    project = _wiki(tmp_path, "grande")
    for i in range(200):
        _page(project, f"pagina-{i:03d}.md", f"# Pagina numero {i:03d} con un titolo lungo\n")

    section = ContextBuilder(tmp_path).build_system_prompt(
        workspace=project, session_key="project:grande").split(PAGES_SECTION, 1)[1]
    section = section.split("\n\n---\n\n", 1)[0]
    listed = [line for line in section.splitlines() if line.startswith("- ")]

    assert 0 < len(listed) < 200
    assert all(line.endswith(".md`)") for line in listed), "nessuna riga tagliata a metà"
    assert f"and {200 - len(listed)} more" in section
    assert sum(len(line) + 1 for line in listed) <= 2_000


def test_a_notebook_with_no_pages_has_no_list(tmp_path) -> None:
    project = _wiki(tmp_path, "vuoto")

    prompt = ContextBuilder(tmp_path).build_system_prompt(
        workspace=project, session_key="project:vuoto")

    assert PAGES_SECTION not in prompt and BOARD_SECTION not in prompt
    assert "There are no pages here yet" in prompt


def test_a_place_with_no_pages_says_so(tmp_path) -> None:
    """Senza la frase il modello va a cercarle: sull'emulatore (27/11/2026) alla
    domanda «quali pagine ho qui?» nella chat principale, che non ne aveva, ha
    fatto 20 ``list_dir`` per 348 mila token prima di rispondere."""
    prompt = ContextBuilder(tmp_path).build_system_prompt(session_key="unified:default")

    assert "There are no pages here yet, so there is nothing to look for." in prompt
    assert PAGES_SECTION not in prompt


def test_the_board_takes_the_place_of_the_page_list(tmp_path) -> None:
    from jenny.board.store import mutate_board

    project = _wiki(tmp_path, "piante")
    _page(project, "ficus.md", "# Ficus\n")
    mutate_board(project, lambda board: board["cards"].append(
        {"id": "c1", "title": "Piante di casa", "pages": ["ficus.md"],
         "pos": {"x": 1, "y": 1, "by": "user"}}))

    prompt = ContextBuilder(tmp_path).build_system_prompt(
        workspace=project, session_key="project:piante")

    assert "Piante di casa" in prompt.split(BOARD_SECTION, 1)[1]
    assert PAGES_SECTION not in prompt


def test_the_main_chat_lists_its_own_pages(tmp_path) -> None:
    (tmp_path / "memory" / "wiki").mkdir(parents=True)
    (tmp_path / "memory" / "wiki" / "abitudini.md").write_text("# Abitudini\n\nCORPO\n")

    prompt = ContextBuilder(tmp_path).build_system_prompt(session_key="unified:default")

    assert "- Abitudini (`abitudini.md`)" in prompt.split(PAGES_SECTION, 1)[1]
    assert "CORPO" not in prompt
    assert "There are no pages here yet" not in prompt


def test_an_unreadable_page_does_not_break_the_turn(tmp_path) -> None:
    project = _wiki(tmp_path, "piante")
    _page(project, "ok.md", "# Ok\n")
    (project / "wiki" / "rotta.md").write_bytes(b"\xff\xfe\x00 non utf8")

    prompt = ContextBuilder(tmp_path).build_system_prompt(
        workspace=project, session_key="project:piante")

    assert "- Ok (`ok.md`)" in prompt


def test_no_date_is_baked_into_the_block(tmp_path) -> None:
    """Il prompt di sistema è il prefisso in cache: niente orologio."""
    project = _wiki(tmp_path, "piante")
    _page(project, "ficus.md", "# Ficus\n")
    builder = ContextBuilder(tmp_path)

    first = builder.build_system_prompt(workspace=project, session_key="project:piante")
    second = builder.build_system_prompt(workspace=project, session_key="project:piante")

    assert first == second
    assert str(datetime.now().year) not in _block(first)


def test_the_block_does_not_vary_with_the_user_message(tmp_path) -> None:
    project = _wiki(tmp_path, "piante")
    _page(project, "ficus.md", "# Ficus\n")
    builder = ContextBuilder(tmp_path)

    def system(message: str) -> str:
        return builder.build_messages(
            history=[], current_message=message, workspace=project,
            session_key="project:piante")[0]["content"]

    assert system("parlami del ficus") == system("che ore sono?")


# ── Le istruzioni: generali più quelle del quaderno ──────────────────────────


def test_a_notebook_gets_the_general_instructions_and_its_own_after_them(tmp_path) -> None:
    """Prima quelle del quaderno *sostituivano* le generali: una preferenza
    scritta per tutto non valeva più appena si entrava in un quaderno."""
    project = _wiki(tmp_path, "piante")
    (tmp_path / "AGENTS.md").write_text("Dammi sempre del tu.\n", encoding="utf-8")
    (project / "AGENTS.md").write_text("Qui rispondi con un elenco.\n", encoding="utf-8")

    prompt = ContextBuilder(tmp_path).build_system_prompt(
        workspace=project, session_key="project:piante")

    assert "Dammi sempre del tu." in prompt and "Qui rispondi con un elenco." in prompt
    assert prompt.index("Dammi sempre del tu.") < prompt.index("Qui rispondi con un elenco.")
    assert "this wins" in prompt, "dove si contraddicono vince il quaderno, e va detto"


def test_the_main_chat_gets_the_general_instructions_once(tmp_path) -> None:
    (tmp_path / "AGENTS.md").write_text("Dammi sempre del tu.\n", encoding="utf-8")

    prompt = ContextBuilder(tmp_path).build_system_prompt(session_key="unified:default")

    assert prompt.count("Dammi sempre del tu.") == 1
    assert "this wins" not in prompt


def test_a_notebook_sees_the_other_notebooks_by_name(tmp_path) -> None:
    """Una riga per quaderno, ovunque: da un quaderno si può nominarne un altro."""
    root = _with_directory(tmp_path)
    project = _wiki(root, "etna-guide")

    prompt = ContextBuilder(root).build_system_prompt(
        workspace=project, session_key="project:etna-guide")

    assert WIKIS in prompt and "palestra-schede" in prompt


# ── Ferme per la conversazione ───────────────────────────────────────────────


def _system(builder: ContextBuilder, metadata: dict, **kw) -> str:
    return builder.build_messages(
        history=[], current_message="ciao", session_metadata=metadata, **kw)[0]["content"]


def test_a_note_about_the_user_does_not_move_the_prompt_of_its_conversation(tmp_path) -> None:
    """``USER.md`` sta nel prefisso in cache: una voce aggiunta in questo turno
    ripagherebbe tutta la conversazione che l'ha aggiunta."""
    (tmp_path / "USER.md").write_text("- Vive a Torino\n", encoding="utf-8")
    builder = ContextBuilder(tmp_path)
    metadata: dict = {}

    before = _system(builder, metadata, session_key="unified:default")
    (tmp_path / "USER.md").write_text("- Vive a Torino\n- Allergico al polline\n", encoding="utf-8")
    after = _system(builder, metadata, session_key="unified:default")

    assert "Allergico al polline" not in after
    assert before == after


def test_another_conversation_reads_the_user_file_as_it_is_now(tmp_path) -> None:
    (tmp_path / "USER.md").write_text("- Vive a Torino\n", encoding="utf-8")
    builder = ContextBuilder(tmp_path)
    _system(builder, {}, session_key="unified:default")
    (tmp_path / "USER.md").write_text("- Vive a Torino\n- Allergico al polline\n", encoding="utf-8")

    fresh = _system(builder, {}, session_key="unified:default")

    assert "Allergico al polline" in fresh


def test_after_a_long_pause_the_views_are_read_again(tmp_path) -> None:
    from jenny.agent.frozen_view import FROZEN_VIEWS_KEY

    (tmp_path / "USER.md").write_text("- Vive a Torino\n", encoding="utf-8")
    builder = ContextBuilder(tmp_path)
    metadata: dict = {}
    _system(builder, metadata, session_key="unified:default")
    (tmp_path / "USER.md").write_text("- Vive a Milano\n", encoding="utf-8")
    long_ago = (datetime.now() - REFREEZE_AFTER_IDLE - timedelta(minutes=5)).strftime(
        "%Y-%m-%d %H:%M")
    for view in metadata[FROZEN_VIEWS_KEY].values():
        view["seen"] = long_ago

    assert "Vive a Milano" in _system(builder, metadata, session_key="unified:default")


def test_a_page_created_in_the_conversation_does_not_move_its_prompt(tmp_path) -> None:
    project = _wiki(tmp_path, "piante")
    _page(project, "ficus.md", "# Ficus\n")
    builder = ContextBuilder(tmp_path)
    metadata: dict = {}

    before = _system(builder, metadata, workspace=project, session_key="project:piante")
    _page(project, "orchidea.md", "# Orchidea\n")
    after = _system(builder, metadata, workspace=project, session_key="project:piante")

    assert before == after and "Orchidea" not in after


# ── Un aiutante riceve lo stesso file ────────────────────────────────────────


def _helper_prompt(tmp_path, root: pathlib.Path, tools: list[str] | None = None) -> str:
    from unittest.mock import MagicMock

    from jenny.agent.subagent import SubagentManager
    from jenny.bus.queue import MessageBus

    manager = SubagentManager(
        provider=MagicMock(), workspace=tmp_path, bus=MessageBus(), max_tool_result_chars=4096,
        model="test-model",
    )
    return manager._build_subagent_prompt(workspace=root, tool_names=tools)


def test_a_helper_in_a_notebook_gets_the_place_without_the_rule_to_keep_notes(tmp_path) -> None:
    """Non ha un utente da cui tenere note: la sua materia prima è il compito."""
    project = _wiki(tmp_path, "piante")
    _page(project, "ficus.md", "# Ficus\n")

    prompt = _helper_prompt(tmp_path, project)

    assert "You are in the notebook **piante**" in prompt
    assert CAPTURE_SECTION not in prompt
    assert "- Ficus (`ficus.md`)" in prompt
    assert PRODUCED_FILES_RULE not in prompt
