"""I costumi della mascotte: un elenco solo di pose, e ogni posa al suo posto.

Un costume porta **solo i corpi**: le facce restano di Jenny, e una posa che il
costume non ha si prende da Jenny. L'elenco delle pose sta in due posti che non
si possono leggere a vicenda — il generatore (``COSTUME_POSES`` in
``android/image_source/gen_pose_webp.py``) e il client (``COSTUME_POSES`` in
``shared/mascot.js``) — piu' il manifest che le porta sul telefono. Qui si
tiene fermo che dicano la stessa cosa, che ogni file ci sia, e che nessuna
faccia entri mai nella cartella di un costume (il Kotlin, che cerca prima li',
la prenderebbe al posto di quella di Jenny).

``wearing`` si importa **davvero** in node: e' la funzione che decide il path di
ogni img della mascotte.
"""

from __future__ import annotations

import importlib.util
import json
import re

import pytest
from support.js_harness import ASSETS, ROOT, requires_node, run_js
from support.kotlin_source import read_source

from jenny.utils.android_assets import _UI_MANIFEST

SRC = ROOT / "android" / "image_source"
MASCOT_JS = ASSETS / "shared" / "mascot.js"
OVERLAY_KT = (
    ROOT / "android" / "app" / "src" / "main" / "java" / "com" / "flagdizero" / "jenny"
    / "FloatingOverlayController.kt"
)


def _generator():
    spec = importlib.util.spec_from_file_location("gen_pose_webp", SRC / "gen_pose_webp.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _client_poses() -> list[str]:
    source = MASCOT_JS.read_text(encoding="utf-8")
    m = re.search(r"const COSTUME_POSES = \[(.*?)\];", source, re.S)
    assert m, "COSTUME_POSES non trovata in shared/mascot.js"
    return re.findall(r"'([a-z0-9-]+)'", m.group(1))


def _client_costumes() -> list[str]:
    source = MASCOT_JS.read_text(encoding="utf-8")
    m = re.search(r"export const COSTUMES = \[(.*?)\];", source, re.S)
    assert m, "COSTUMES non trovata in shared/mascot.js"
    return re.findall(r"id: '([a-z0-9-]+)'", m.group(1))


def test_generator_and_client_list_the_same_poses() -> None:
    gen = _generator()
    assert sorted(gen.COSTUME_POSES) == sorted(_client_poses())
    assert ["jenny", *gen.COSTUMES] == _client_costumes()


def test_every_costume_pose_replaces_a_pose_jenny_has() -> None:
    """Un costume sostituisce, non aggiunge: un nome che Jenny non ha non lo
    chiederebbe mai nessuno, e marcirebbe."""
    for pose in _client_poses():
        assert (ASSETS / f"jenny-{pose}.webp").is_file(), f"{pose}: Jenny non ha questa posa"
        assert f"assets/jenny-{pose}.webp" in _UI_MANIFEST, pose


def test_no_face_lives_in_a_costume() -> None:
    assert not [p for p in _client_poses() if p.startswith("face-")]


def test_every_costume_file_is_on_disk_and_in_the_manifest() -> None:
    gen = _generator()
    expected = {
        f"assets/costumes/{costume}/jenny-{pose}.webp"
        for costume in gen.COSTUMES
        for pose in gen.COSTUME_POSES
    }
    listed = {e for e in _UI_MANIFEST if e.startswith("assets/costumes/")}
    assert listed == expected, f"manifest e COSTUME_POSES divergono: {sorted(listed ^ expected)}"
    on_disk = {
        f"assets/{p.relative_to(ASSETS).as_posix()}" for p in (ASSETS / "costumes").rglob("*.webp")
    }
    assert on_disk == expected, f"file in piu' o in meno: {sorted(on_disk ^ expected)}"


def test_every_costume_source_is_there_and_square() -> None:
    pil = pytest.importorskip("PIL.Image", reason="Pillow non è una dipendenza del progetto")
    gen = _generator()
    for costume in gen.COSTUMES:
        for body, face, _offset in gen.COSTUME_POSES.values():
            path = SRC / "costumes" / costume / f"{body}.PNG"
            assert path.is_file(), f"{costume}: manca {path.name}"
            im = pil.open(path)
            assert im.width == im.height, f"{costume}/{path.name}: {im.size}"
            assert not face or face.startswith(("face_", "side:")), face
    for costume in gen.COSTUMES:
        for pose in gen.COSTUME_POSES:
            im = pil.open(ASSETS / "costumes" / costume / f"jenny-{pose}.webp")
            assert im.size == (gen.SIZE, gen.SIZE), f"{costume}/{pose}: {im.size}"


def test_the_floating_window_looks_in_the_costume_first_and_checks_the_name() -> None:
    """Il nome del costume arriva dalla WebView: diventa un pezzo di path solo
    se e' un nome, mai `..` o una barra."""
    kt = read_source(OVERLAY_KT)
    assert 'Regex("[a-z0-9-]{1,32}")' in kt
    assert '"workspace/ui/assets/costumes/$it/$name.webp"' in kt
    assert "COSTUME_ID.matches(it)" in kt


@requires_node
def test_wearing_maps_only_the_costume_poses() -> None:
    run_js(f"""
import assert from 'node:assert/strict';
const store = new Map();
globalThis.localStorage = {{
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k),
}};
const native = [];
globalThis.window = {{
  dispatchEvent() {{}},
  JennyNative: {{ setMascotCostume: (id) => native.push(id) }},
}};
globalThis.CustomEvent = class {{ constructor(t, o) {{ this.type = t; this.detail = o?.detail; }} }};
globalThis.document = {{ documentElement: {{ style: {{ setProperty() {{}} }} }} }};
const m = await import({json.dumps(MASCOT_JS.as_uri())});
const base = '/html-mobile/assets/';

assert.equal(m.mascotCostume(), 'jenny');
assert.equal(m.wearing(base + 'jenny-idle.webp'), base + 'jenny-idle.webp');

assert.equal(m.setMascotCostume('jennilla'), 'jennilla');
assert.deepEqual(native, ['jennilla']);
assert.equal(m.wearing(base + 'jenny-idle.webp'), base + 'costumes/jennilla/jenny-idle.webp');
assert.equal(m.wearing(base + 'jenny-hang.webp'), base + 'costumes/jennilla/jenny-hang.webp');
// Le facce restano di Jenny.
assert.equal(m.wearing(base + 'jenny-face-front-happy.webp'), base + 'jenny-face-front-happy.webp');
// Un path che non e' arte di Jenny non si tocca.
assert.equal(m.wearing('/x/jenny-idle.webp'), '/x/jenny-idle.webp');
// Col costume esplicito vince quello.
assert.equal(m.wearing(base + 'jenny-idle.webp', 'jenny'), base + 'jenny-idle.webp');

// Un nome sconosciuto torna Jenny, anche se arriva dallo storage.
assert.equal(m.setMascotCostume('../etc'), 'jenny');
store.set('jenny-mascot-costume', 'nessuno');
assert.equal(m.mascotCostume(), 'jenny');
""")
