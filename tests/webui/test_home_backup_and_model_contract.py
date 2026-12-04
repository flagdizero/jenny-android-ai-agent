"""Quel che l'officina aveva e la casa tiene: backup, modello, quaderni.

L'officina era un secondo documento coi suoi quattro cassetti; e' stata tolta il
04/12/2026, dopo che la casa aveva preso tutto quel che solo lei offriva. Questo
banco tiene ferme le tre cose che un taglio cosi' puo' perdere in silenzio: il
backup cifrato e la storia locale, la scelta del modello in una scrittura sola,
e i tre pezzi del quaderno.
"""

from __future__ import annotations

import json

from support.js_harness import ASSETS, requires_node, run_js


def _home(name: str) -> str:
    return (ASSETS / name).read_text(encoding="utf-8")


def test_the_encrypted_backup_and_the_local_history_live_in_the_house() -> None:
    """Esportare e ripristinare da file sono in casa, da «Backup», insieme alla
    storia locale: sfogliarla, ripristinarla, crearne una voce a mano e dire
    per quanto tenerla."""
    home = _home("home-backup.js")
    assert "runExportFlow" in home and "runImportFlow" in home, (
        "la casa non ha piu' il backup cifrato: non c'e' un altro posto che l'abbia"
    )
    for piece in ("runSnapshotRestore", "createSnapshot", "updateSnapshotRetention"):
        assert piece in home, f"la casa ha perso {piece} della storia locale"


def test_choosing_the_model_saves_model_and_brand_together() -> None:
    """Un tocco salva `model` e `default_provider` **in una chiamata sola**. Due
    chiamate lascerebbero per un attimo un modello di una marca attivo con
    un'altra come provider — una config che non risponde."""
    switch = _home("shared/model-catalog.js")
    switch = switch[switch.index("export async function switchModel(") :]
    assert "api.updateSettings({ model, default_provider: provider })" in switch, (
        "la scelta non salva piu' modello e marca insieme"
    )
    assert switch.count("api.updateSettings(") == 1, (
        "modello e marca in due chiamate: fra l'una e l'altra la config non risponde"
    )
    home = _home("home-model.js")
    assert "rpc.providerModels(" in home, "la casa non chiede piu' l'elenco dei modelli"
    assert "switchModel(this.viewing, model)" in home, (
        "la casa non salva piu' modello e marca insieme"
    )
    # L'anagrafica di una marca (indirizzo, file CA) si corregge dalla stessa stanza.
    assert "rpc.updateProvider(" in home


def test_the_notebook_did_not_disappear_with_it() -> None:
    """La wiki dell'officina e' **uscita**, non cancellata: e' la differenza
    fra spostare una stanza e demolirla.

    La casa ne ha tre pezzi — la bacheca, il cassetto di una scheda e il
    lettore — e le route del server che li nutrono.
    """
    for name in ("home-board.js", "home-board-drawer.js", "home-reader.js"):
        assert (ASSETS / name).exists(), f"{name} manca: il quaderno non si apre da nessuna parte"
    home = (ASSETS.parent / "index.html").read_text(encoding="utf-8")
    for node in ('id="home-board"', 'id="home-board-drawer"', 'id="home-reader"'):
        assert node in home, f"{node} manca dalla casa"


@requires_node
def test_the_client_rule_for_the_base_url_is_the_servers() -> None:
    """Il client la dice nella sua lingua, il server la riapplica: due copie
    della stessa regola, e qui si tiene che dicano lo stesso."""
    from jenny.webui.settings_api import WebUISettingsError, normalize_api_base

    cases = ["", "Http://10.0.2.2:8765/v1", "HTTPS://api.example.test/v1", "${BASE}",
             "Http:/10.0.2.2:8765/v1", "ftp://files.example.test", "api.example.test/v1", "https://"]
    expected = []
    for case in cases:
        try:
            expected.append(normalize_api_base(case) or "")
        except WebUISettingsError:
            expected.append(None)
    run_js(
        "import assert from 'node:assert/strict';\n"
        f"const {{ normalizeApiBase }} = await import('{(ASSETS / 'shared' / 'api-base.js').as_uri()}');\n"
        f"const cases = {json.dumps(cases)};\n"
        f"const expected = {json.dumps(expected)};\n"
        "const got = cases.map((c) => { const r = normalizeApiBase(c); return r.error ? null : r.value; });\n"
        "assert.deepEqual(got, expected);\n"
    )
