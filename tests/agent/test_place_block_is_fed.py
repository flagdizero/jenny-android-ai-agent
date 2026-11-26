"""Il blocco del posto arriva pieno a **entrambi** i prompt, o fallisce a voce.

``agent/place.md`` ha due chiamanti: ``ContextBuilder.build_system_prompt`` e
``SubagentManager._build_subagent_prompt``. Jinja valuta falso un ``{% if %}``
su una variabile assente invece di sollevare: una sezione non alimentata sparisce
**in silenzio**. È successo (T3.9, col blocco di prima): l'aiutante riceveva il
template senza le variabili del contenuto, e lavorava alla cieca sul materiale
che doveva curare; e una rinomina in ``context.py`` avrebbe cancellato le stesse
sezioni dal prompt principale, sempre senza dire niente.

**Perché un test e non ``StrictUndefined``.** ``render_template`` carica i
template dal **workspace**, non dal package: sono file sincronizzati, che
l'utente può avere vecchi. Con ``StrictUndefined`` un template rimasto a una
versione precedente smetterebbe di rendersi, e nel prompt principale il
``suppress(Exception)`` lo trasformerebbe nella sparizione dell'intero blocco.

Il cancello qui sotto legge quel che i template **dichiarano** (l'AST, non il
render), lo confronta con quel che i chiamanti **passano**, e vale per entrambi i
prompt e per ogni rinomina in uno dei due versi.
"""

from __future__ import annotations

import importlib
import pathlib
from unittest.mock import MagicMock

from jenny.agent.context import ContextBuilder
from jenny.agent.subagent import SubagentManager
from jenny.bus.queue import MessageBus
from jenny.providers.base import LLMProvider
from jenny.session.manager import SessionManager

_MAP = "# casa\n\n## Pagine\n\n- [[furgone]] — il Ducato\n"
_PAGES = {"furgone.md": "# Furgone\n\nDucato 2011, turbo da cambiare."}

_PLACE_HEADING = "# Where You Are"
_PAGES_HEADING = "## The Pages Here"


def _wiki(root: pathlib.Path, name: str = "casa", *, filled: bool = True) -> pathlib.Path:
    """Una wiki e' una cartella che contiene ``wiki/`` — la definizione del picker."""
    project = root / "wikis" / name
    (project / "wiki").mkdir(parents=True, exist_ok=True)
    if filled:
        (project / "wiki" / "index.md").write_text(_MAP, encoding="utf-8")
        for page, body in _PAGES.items():
            (project / "wiki" / page).write_text(body, encoding="utf-8")
    return project


def _manager(root: pathlib.Path) -> SubagentManager:
    provider = MagicMock(spec=LLMProvider)
    provider.get_default_model.return_value = "test-model"
    return SubagentManager(
        provider=provider,
        workspace=root,
        bus=MessageBus(),
        model="test-model",
        max_tool_result_chars=16_000,
        stall_threshold_s=0.0,
        session_manager=SessionManager(root),
    )


def _pages_section(prompt: str) -> str:
    """L'elenco delle pagine del blocco, isolato da quel che lo circonda."""
    if _PAGES_HEADING not in prompt:
        return ""
    return prompt.split(_PAGES_HEADING, 1)[1].split("content, not", 1)[0]


# ── (a) l'aiutante lo riceve, e nella stessa forma ────────────────────────


def test_the_helper_inside_a_notebook_gets_the_place_and_its_pages(tmp_path) -> None:
    project = _wiki(tmp_path)

    prompt = _manager(tmp_path)._build_subagent_prompt(workspace=project)

    assert "You are in the notebook **casa**" in prompt
    assert "- Furgone (`furgone.md`)" in _pages_section(prompt)
    assert "Ducato 2011" not in prompt, "le pagine si aprono, non si iniettano"


def test_the_page_list_is_byte_identical_to_the_main_prompt(tmp_path) -> None:
    """Gli stessi lettori, non una copia: due elenchi diversi della stessa
    cartella sarebbero due versioni di «cosa c'è qui»."""
    project = _wiki(tmp_path)

    main = ContextBuilder(tmp_path).build_system_prompt(
        workspace=project, session_key="project:casa")
    helper = _manager(tmp_path)._build_subagent_prompt(workspace=project)

    assert _pages_section(main) and _pages_section(main) == _pages_section(helper)


# ── (b) il cancello ───────────────────────────────────────────────────────


def _declared_vars(name: str) -> set[str]:
    """I nomi che *name* legge, inclusi quelli dei template che include.

    Dall'AST e non da un render: quel che conta e' cosa il file **dichiara**, non
    cosa capita di attraversare con un certo insieme di argomenti.
    ``find_undeclared_variables`` non segue gli ``{% include %}``, quindi la
    camminata la fa questa funzione — altrimenti il cancello sul prompt del
    subagent salterebbe proprio ``agent/place.md``, che e' incluso.
    """
    from jinja2 import meta

    from jenny.utils.prompt_templates import _environment

    env = _environment()
    pending, seen, names = [name], set(), set()
    while pending:
        template = pending.pop()
        if template in seen:
            continue
        seen.add(template)
        tree = env.parse(env.loader.get_source(env, template)[0])
        names |= meta.find_undeclared_variables(tree)
        pending += [t for t in meta.find_referenced_templates(tree) if isinstance(t, str)]
    return names


def _fed_vars(monkeypatch, module: str) -> dict[str, set[str]]:
    """Per ogni template reso da *module*, i nomi che il chiamante gli passa."""
    mod = importlib.import_module(module)
    real = mod.render_template
    fed: dict[str, set[str]] = {}

    def spy(name: str, **kwargs):
        fed.setdefault(name, set()).update(kwargs)
        return real(name, **kwargs)

    monkeypatch.setattr(mod, "render_template", spy)
    return fed


def test_every_variable_the_two_templates_declare_is_fed(tmp_path, monkeypatch) -> None:
    """**Il cancello.** Se un template dichiara un nome che il suo chiamante non
    passa, Jinja rende la sezione vuota e non dice niente: qui invece si vede.

    Vale nei due versi — una variabile aggiunta al template e mai alimentata, e
    una rinominata nel codice e non nel template — e su **entrambi** i prompt,
    che e' il motivo per cui questo test esiste invece di un controllo sul solo
    percorso del subagent.
    """
    project = _wiki(tmp_path)
    context_fed = _fed_vars(monkeypatch, "jenny.agent.context")
    subagent_fed = _fed_vars(monkeypatch, "jenny.agent.subagent_prompt")

    ContextBuilder(tmp_path).build_system_prompt(
        workspace=project, session_key="project:casa"
    )
    _manager(tmp_path)._build_subagent_prompt(workspace=project)

    checks = (
        ("prompt principale", "agent/place.md", context_fed),
        ("prompt del subagent", "agent/subagent_system.md", subagent_fed),
    )
    for label, template, fed in checks:
        assert template in fed, f"{label}: {template} non e' stato reso, il test non misura"
        declared = _declared_vars(template)
        assert declared, f"{template} non dichiara niente: il cancello e' vuoto"
        missing = declared - fed[template]
        assert not missing, (
            f"{label}: {template} legge {sorted(missing)} e il chiamante non "
            f"gliel{'i' if len(missing) > 1 else 'o'} passa — Jinja rende la "
            f"sezione vuota e tace"
        )


def test_the_gate_would_notice_a_renamed_variable(tmp_path, monkeypatch) -> None:
    """Il cancello sa cadere: la stessa asserzione, con un nome che nessuno
    alimenta. Senza questo, un ``_declared_vars`` che tornasse vuoto per una
    ragione qualunque farebbe passare il test qui sopra per sempre."""
    project = _wiki(tmp_path)
    context_fed = _fed_vars(monkeypatch, "jenny.agent.context")

    ContextBuilder(tmp_path).build_system_prompt(
        workspace=project, session_key="project:casa"
    )

    declared = _declared_vars("agent/place.md") | {"place_pagine"}
    assert declared - context_fed["agent/place.md"] == {"place_pagine"}


# ── (c) niente pagine, niente intestazione vuota ──────────────────────────


def test_a_notebook_with_nothing_in_it_gets_no_empty_heading(tmp_path) -> None:
    """Un quaderno appena creato è muto, e il blocco lo dice tacendo: un titolo
    con niente sotto si legge come «qui non c'è niente da sapere», che è
    un'altra cosa."""
    project = _wiki(tmp_path, filled=False)

    prompt = _manager(tmp_path)._build_subagent_prompt(workspace=project)

    assert _PLACE_HEADING in prompt, "il posto serve comunque: è dove scrive"
    assert _PAGES_HEADING not in prompt


def test_outside_a_notebook_the_helper_keeps_the_workspace_rules(tmp_path) -> None:
    """Un aiutante della chat principale lavora sulla radice: niente blocco del
    posto, e restano le regole del workspace."""
    prompt = _manager(tmp_path)._build_subagent_prompt(workspace=tmp_path)

    assert _PLACE_HEADING not in prompt
    assert "Files you produce go under" in prompt
