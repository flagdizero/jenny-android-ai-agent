"""I fatti di piattaforma stanno nei template, non nella memoria di un device.

Una misura sul Titan 2 ha trovato 3.144 caratteri di documentazione del *nostro
codice* dentro ``SOUL.md``: il confine dello workspace, l'allowlist di
``python_exec``, cosa ``apply_patch`` non sa fare. Nessuno di quei caratteri
veniva dal template — l'agente aveva fatto reverse engineering dell'app in cui
gira e se l'era annotato, install per install, a proprie spese.

L'argomento decisivo non è il costo, è la *portata*: la riga sull'exec del
subagent ``operator`` è un consiglio **per il subagent operator**, che
``SOUL.md`` non lo vede mai. Spostarla non la rende solo più economica, la fa
arrivare.

Questi test tengono i fatti dove arrivano, e tengono chiusa la strada per cui
si riaccumulano:

* i fatti sono nel template il cui pubblico li usa;
* ``platform-notes`` — dove sui telefoni sono finite le righe di piattaforma
  senza gemello a monte — **non** è una skill bundlata. Le skill bundlate si
  riestraggono a ogni boot senza ``skip_existing``: scriverci dentro è perdita
  di dati garantita al riavvio successivo.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from jenny.utils.android_assets import _SKILLS_MANIFEST, _SYSTEM_PROMPT_TEMPLATES
from jenny.utils.helpers import load_bundled_template

_JENNY = Path(__file__).resolve().parents[2] / "jenny"


def _template(name: str) -> str:
    text = load_bundled_template(name)
    assert text is not None, f"template bundlato mancante: {name}"
    return text


# ---------------------------------------------------------------------------
# 1. I fatti di piattaforma stanno nel template del loro pubblico
# ---------------------------------------------------------------------------

# (template, etichetta del fatto, regex che deve trovarlo).
# Le regex sono volutamente lasche sulla formulazione e strette sul *contenuto*:
# devono sopravvivere a una riscrittura in prosa e cadere se il fatto sparisce.
_PLATFORM_FACTS: list[tuple[str, str, str]] = [
    # --- platform_policy.md: confine e ambiente ---
    (
        "agent/platform_policy.md",
        "il confine dello workspace rifiuta anche l'ENUMERAZIONE",
        r"os\.listdir.*os\.scandir.*glob|enumerat",
    ),
    (
        "agent/platform_policy.md",
        "l'esenzione Chaquopy è automatica, l'agente non deve nominarla",
        r"Chaquopy runtime extract root",
    ),
    (
        "agent/platform_policy.md",
        "solo stdlib, niente pip, niente install a runtime",
        r"[Ss]tandard library only",
    ),
    (
        "agent/platform_policy.md",
        "niente pip: un pacchetto terzo non si installa",
        r"no pip",
    ),
    (
        "agent/platform_policy.md",
        "le macchine remote si raggiungono solo con i tool SSH",
        r"SSH tools",
    ),
    # --- tool_contract.md: il contratto dei tool, per l'agente principale ---
    (
        "agent/tool_contract.md",
        "l'allowlist di python_exec è una allowlist vera",
        r"allowlist",
    ),
    (
        "agent/tool_contract.md",
        "i moduli rifiutati, per nome",
        r"`subprocess`.*`urllib`",
    ),
    (
        "agent/tool_contract.md",
        "`sys` è disponibile, ma come proxy con `.modules` filtrato",
        r"`sys`.*proxy.*`\.modules`|proxy whose `\.modules`",
    ),
    (
        "agent/tool_contract.md",
        "working_dir è un argomento della CHIAMATA, os.chdir è rifiutato",
        r"os\.chdir` is refused",
    ),
    (
        "agent/tool_contract.md",
        "os.getcwd() riporta working_dir e i path relativi si risolvono di lì",
        r"os\.getcwd\(\)` reports it",
    ),
    (
        "agent/tool_contract.md",
        "un modulo importato da working_dir si scarica a fine chiamata",
        r"unloaded when the call ends",
    ),
    (
        "agent/tool_contract.md",
        "apply_patch fa solo replace/add: cancellare richiede python_exec",
        r"`replace` and `add` only",
    ),
    (
        "agent/tool_contract.md",
        "web_fetch dà un documento solo per le pagine HTML: i plain-text tornano vuoti",
        r"returns a document only for HTML pages",
    ),
    (
        "agent/tool_contract.md",
        "per un URL non-HTML si usa http_get dentro python_exec",
        r"`http_get` builtin inside `python_exec`",
    ),
    (
        "agent/tool_contract.md",
        "l'output di web_fetch è troncato e marcato untrusted",
        r'"truncated": true.*"untrusted": true',
    ),
    (
        "agent/tool_contract.md",
        "ripetere la stessa lookup esterna viene bloccato",
        r"repeated external lookup blocked",
    ),
    (
        "agent/tool_contract.md",
        # Era «four or five» pagine: un tetto che i ricercatori trattavano come quota, e
        # che nei piani lasciava pagine scritte dagli snippet. Una risposta rapida resta
        # breve; un lavoro di ricerca legge quel che serve e cita le pagine lette.
        "una ricerca legge quel che serve e cita le pagine, non gli snippet",
        r"reads what the question needs, and cites the pages it read, not snippets",
    ),
    (
        "agent/tool_contract.md",
        "il sorgente di jenny si legge con get_source a path puntato",
        r"`get_source` by dotted path",
    ),
    # --- types/operator.md: consiglio PER il subagent operator ---
    (
        "agent/types/operator.md",
        "l'exec dell'operator ha visto lo workspace read-only",
        r"os\.unlink` failed",
    ),
    # --- subagent_system.md: dove la lettura-prima-della-creazione morde ---
    (
        "agent/subagent_system.md",
        "non leggere un file che stai per creare",
        r"[Dd]o not read a file you are about to create",
    ),
    (
        "agent/subagent_system.md",
        "il budget di errori tool di un subagent è piccolo",
        r"tool-error budget",
    ),
]


@pytest.mark.parametrize(
    ("template", "label", "pattern"),
    _PLATFORM_FACTS,
    ids=[f"{t.split('/')[-1]}::{lab}" for t, lab, _ in _PLATFORM_FACTS],
)
def test_platform_fact_is_in_its_template(template: str, label: str, pattern: str) -> None:
    text = _template(template)
    assert re.search(pattern, text, re.DOTALL), (
        f"{template} non contiene più il fatto di piattaforma «{label}». "
        "Se è stato spostato, spostalo in un altro template model-facing e "
        "aggiorna questa riga — non cancellarlo: torna nel SOUL.md di ogni device."
    )


def test_platform_fact_templates_are_extracted_on_device() -> None:
    """Un template non nel manifest non arriva mai sul telefono."""
    targets = sorted({t for t, _, _ in _PLATFORM_FACTS})
    missing = [t for t in targets if t not in _SYSTEM_PROMPT_TEMPLATES]
    assert not missing, (
        f"template con fatti di piattaforma fuori da _SYSTEM_PROMPT_TEMPLATES: {missing}"
    )


def test_untrusted_httpx_claim_is_not_reintroduced() -> None:
    """``httpx`` NON è importabile in ``python_exec``: non offrirlo come fallback.

    Il vecchio testo di ``platform_policy.md`` diceva «fall back to ... or
    ``httpx`` in ``python_exec``». È falso contro
    ``PythonExecConfig.allowed_modules`` (httpx e urllib sono deliberatamente
    fuori dall'allowlist per SSRF/LFI) e mandava il modello a sbattere.
    """
    from jenny.config.tool_schemas import PythonExecConfig

    allowed = set(PythonExecConfig().allowed_modules)
    assert "httpx" not in allowed and "urllib" not in allowed
    # Il fatto sta in ``tool_contract.md``, accanto alla regola che lo usa:
    # ``platform_policy.md`` ripeteva la stessa riga nello stesso prompt.
    contract = _template("agent/tool_contract.md")
    assert "not importable there" in contract


# ---------------------------------------------------------------------------
# 2. ``platform-notes`` non deve MAI essere una skill bundlata
# ---------------------------------------------------------------------------

_PLATFORM_NOTES = "platform-notes"


def test_platform_notes_is_not_a_bundled_skill() -> None:
    """Quel che sui telefoni sta in ``skills/platform-notes/`` deve sopravvivere
    al riavvio.

    ``sync_workspace_templates`` chiama ``extract_package_dir("jenny.skills",
    …)`` **senza** ``skip_existing``: ogni file di una skill bundlata viene
    riscritto dal package a ogni boot. È voluto (le skill bundlate sono
    contenuto di sistema) e non va cambiato — ma significa che tutto ciò che è
    stato scritto dentro una di esse è distrutto al riavvio successivo. Perciò
    ``skills/platform-notes/`` deve restare una directory dell'utente, mai
    bundlata.
    """
    bundled = [entry for entry in _SKILLS_MANIFEST if entry.split("/")[0] == _PLATFORM_NOTES]
    assert not bundled, (
        f"'{_PLATFORM_NOTES}' è finita in _SKILLS_MANIFEST ({bundled}): da quel momento "
        "viene riestratta a ogni boot e tutto ciò che sul telefono ci è stato scritto "
        "dentro sparisce al riavvio successivo."
    )
    on_disk = (_JENNY / "skills" / _PLATFORM_NOTES)
    assert not on_disk.exists(), (
        f"jenny/skills/{_PLATFORM_NOTES}/ esiste nel package: una cartella che sui "
        "telefoni è dell'utente non può essere contenuto di sistema."
    )

