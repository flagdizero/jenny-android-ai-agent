"""La preferenza «vista home» non c'e' piu', nemmeno come file.

Di questo banco restava l'igiene della history dell'officina (lo stack che
cala, la posizione di lettura): tolta l'officina il 04/12/2026, resta la sola
guardia che riguarda tutti i file. La history della casa ha i suoi banchi in
``test_back_navigation_contract.py``.
"""

from __future__ import annotations

from support.js_harness import ASSETS


def test_the_home_view_preference_is_gone_from_the_product() -> None:
    """Non basta che `goHome` non la legga: finche' il modulo esiste, il valore
    resta scritto nel `localStorage` di chi l'aveva cambiato e la prossima
    persona che lo trova crede che la preferenza esista ancora da qualche
    parte. Il file se n'e' andato, e con lui la sua riga di manifesto — un file
    elencato e non presente e' un 404 silenzioso sul telefono, che in locale
    non si vede.
    """
    from jenny.utils.android_assets import _UI_MANIFEST

    module = ASSETS / "shared" / "home-view.js"
    assert not module.exists(), "il modulo della vista home e' tornato"
    assert "assets/shared/home-view.js" not in _UI_MANIFEST, (
        "il manifesto elenca ancora un file che non esiste"
    )
    # Solo gli `import`, non la parola: il commento di `goHome` nomina il
    # modulo apposta, per dire dove la preferenza viveva prima di sparire.
    for js in sorted(ASSETS.rglob("*.js")):
        if "vendor" in js.parts:
            continue
        for row in js.read_text(encoding="utf-8").splitlines():
            assert not (row.lstrip().startswith("import") and "home-view" in row), (
                f"{js.name} importa ancora la preferenza della vista home"
            )
