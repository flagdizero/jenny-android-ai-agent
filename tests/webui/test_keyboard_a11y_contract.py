"""Tastiera fisica e TalkBack: niente tappe cieche, niente nodi fantasma.

Sul Titan 2 la tastiera QWERTY è sempre sotto le dita, quindi Tab è un mezzo di
navigazione primario e non un caso di nicchia. Quattro difetti nascevano tutti
dallo stesso equivoco — "fuori dalla vista" scritto con proprietà che non
tolgono l'elemento né dalla tab order né dall'albero di accessibilità:

* lo scrim della minichat è un ``<button>`` a schermo intero con ``aria-label``,
  nascosto con ``opacity: 0`` + ``pointer-events: none``: una tappa Tab cieca
  (l'anello di fuoco è invisibile) e un "Chiudi minichat, pulsante" letto da
  TalkBack su OGNI schermata. Che il problema fosse noto lo dimostra il
  ``tabindex="-1"`` messo sul ``.jenny-duo`` accanto, che è lo stesso tipo di
  elemento;
* i ``.drawer`` sono fuori schermo per solo ``transform``, e il loro markup è
  statico in tutte le sezioni (sono apribili solo nella wiki): da chiusi
  restavano tabbabili e leggibili ovunque, da aperti non rendevano inerte
  niente;
* le celle della griglia App sono ``<div>`` senza ``tabindex`` né gestione di
  Invio/Spazio: la sezione App non era utilizzabile da tastiera per nulla — ed è
  il prerequisito perché il ritorno del fuoco dopo un overlay abbia un senso;
* il long-press del Workspace conservava la copia pre-estrazione dell'helper
  ``shared/longpress.js`` (nessuna soglia di movimento: il micro-tremore del
  dito durante i 600 ms annullava), senza il guard che consuma il flag e senza
  la finestra di grazia sul backdrop degli sheet.

Asserzioni sul sorgente, nello stile di ``test_back_navigation_contract.py``: la
WebUI non ha un runner JS con DOM.
"""

from __future__ import annotations

import re
from pathlib import Path

from support.js_harness import ASSETS


def _read(*parts: str) -> str:
    return ASSETS.joinpath(*parts).read_text(encoding="utf-8")


def _first_party_js() -> list[Path]:
    return [p for p in sorted(ASSETS.rglob("*.js")) if "vendor" not in p.parts]


# ── N13 · drawer ──────────────────────────────────────────────────────────────


def test_the_lightbox_takes_the_focus_and_gives_it_back() -> None:
    """La lightbox copre tutto ma non rende inerte ciò che sta sotto: senza
    portare il fuoco sulla chiusura, Tab proseguiva nella pagina coperta."""
    source = _read("shared", "image-lightbox.js")
    assert "const previousFocus = document.activeElement;" in source
    assert "closeBtn.focus();" in source
    assert source.index("document.body.appendChild(overlay);") < source.index("closeBtn.focus();"), (
        "il fuoco si può dare solo a un elemento già nel documento"
    )
    assert "previousFocus.isConnected" in source, (
        "al ritorno l'invocante può non esserci più: in quel caso non si sposta niente"
    )


# ── N3 · un solo long-press, e chi lo chiama lo consuma ───────────────────────


def test_no_asset_outside_shared_implements_its_own_long_press() -> None:
    """``shared/longpress.js`` dichiara in testa di essere stato estratto dal
    Workspace, che però conservava la copia pre-estrazione — priva della soglia
    di movimento, quindi annullata da qualunque ``pointermove``: il micro-tremore
    del dito durante i 600 ms bastava."""
    owner = ASSETS / "shared" / "longpress.js"
    assert "MOVE_THRESHOLD" in owner.read_text(encoding="utf-8"), (
        "la soglia di movimento è la ragione per cui la copia locale era sbagliata"
    )

    for path in _first_party_js():
        if path == owner:
            continue
        source = path.read_text(encoding="utf-8")
        assert "dataset.longpress = " not in source, (
            f"{path.name} posa il flag da sé: il long-press è di shared/longpress.js"
        )
        assert not re.search(r"_?setupLongPress\s*\([^)]*\)\s*\{", source), (
            f"{path.name} definisce un proprio long-press"
        )


def test_every_long_press_caller_consumes_the_flag() -> None:
    """Il flag lo posava il long-press e non lo leggeva nessuno: il tap
    sintetico che segue la pressione navigava nella cartella (o apriva il file)
    *sotto* lo sheet appena comparso."""
    callers = 0
    for path in _first_party_js():
        if path.name == "longpress.js":
            continue
        source = path.read_text(encoding="utf-8")
        calls = len(re.findall(r"\bsetupLongPress\(", source))
        if not calls:
            continue
        callers += 1
        assert "import { setupLongPress }" in source, f"{path.name} non importa l'helper condiviso"
        # `[\w.]+` e non `\w+`: la guardia puo' stare su un campo dell'oggetto
        # (`this.door.dataset.longpress`) e non solo su una variabile locale.
        guards = len(re.findall(r"if \([\w.]+\.dataset\.longpress\)", source))
        assert guards == calls, (
            f"{path.name}: {calls} long-press ma {guards} guardie nei click handler"
        )
    assert callers >= 2, "i chiamanti attesi sono almeno la sezione App e il Workspace"
