"""Il giro di cancellazione di un progetto (``shared/project-delete.js``), col modulo vero.

Dal 25/09/2026 il gateway rifiuta ``project.delete`` con
``conflict`` mentre qualcuno sta ancora scrivendo in quel quaderno (un turno, un
subagent, una passata del giardiniere). È una condizione attesa, e va detta com'è
— «sto ancora lavorando lì» — invece del fallimento generico «non ho potuto
eliminare». Chi chiama passa le sue parole; chi non ha la frase ricade su quella di sempre.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import pytest
from support.js_harness import ASSETS, requires_node, run_module

SHARED = ASSETS / "shared"

pytestmark = requires_node

_NEIGHBORS = {
    "api-client.js": "export const api = { describeProject: async () => ({}) };\n",
    "i18n.js": "export const i18n = { t: (k, p) => k + ':' + (p && p.name) };\n",
    "utils.js": "export const toasts = []; export function showToast(t, kind) { toasts.push([t, kind]); }\n",
    "dialog.js": "export async function confirmDialog() { return true; }\n",
}


def _run(code: str | None, words: str) -> None:
    refusal = "null" if code is None else json.dumps(code)
    script = f"""
import assert from 'node:assert/strict';
const {{ deleteProjectFlow, NOTEBOOK_DELETE_WORDS }} = await import('./project-delete.js');
const {{ toasts }} = await import('./utils.js');
globalThis.__refusal = {refusal};
const words = {words};
const outcome = await deleteProjectFlow('viaggio', words);
globalThis.__outcome = {{ outcome, toasts }};
console.log(JSON.stringify(globalThis.__outcome));
"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        shutil.copy(SHARED / "project-delete.js", root / "project-delete.js")
        for name, text in _NEIGHBORS.items():
            (root / name).write_text(text, encoding="utf-8")
        (root / "rpc-client.js").write_text(
            "export const rpc = { async deleteProject() {"
            " const c = globalThis.__refusal; if (c === null) return {};"
            " const e = new Error('refused'); if (c) e.code = c; throw e; } };\n",
            encoding="utf-8",
        )
        (root / "prova.mjs").write_text(script + _EXPECTED[(code, words)], encoding="utf-8")
        run_module(root / "prova.mjs")


_NB = "{ confirm: 'c', confirmWithChat: 'cc', failed: 'nb.failed', busy: 'nb.busy' }"
_WITHOUT_BUSY = "{ confirm: 'c', confirmWithChat: 'cc', failed: 'nb.failed' }"
_EXPECTED = {
    ("conflict", "NOTEBOOK_DELETE_WORDS"):
        "assert.equal(outcome, false);\n"
        "assert.deepEqual(toasts, [['workspace.deleteProjectBusy:viaggio', 'error']]);\n",
    ("conflict", _NB):
        "assert.deepEqual(toasts, [['nb.busy:viaggio', 'error']]);\n",
    ("bad_request", _NB):
        "assert.deepEqual(toasts, [['nb.failed:viaggio', 'error']]);\n",
    ("conflict", _WITHOUT_BUSY):
        "assert.deepEqual(toasts, [['nb.failed:viaggio', 'error']]);\n",
    (None, _NB):
        "assert.equal(outcome, true);\nassert.deepEqual(toasts, []);\n",
}


@pytest.mark.parametrize(("code", "words"), list(_EXPECTED), ids=[
    "predefinite-conflict", "casa-conflict", "casa-altro-errore", "senza-frase-busy", "riuscita",
])
def test_the_refusal_says_what_happened(code, words) -> None:
    _run(code, words)


_ASKED = """
import assert from 'node:assert/strict';
const { deleteProjectFlow } = await import('./project-delete.js');
const { asked } = await import('./dialog.js');
for (const described of [
  { conversation: { messages: 0 }, app_data: 0, skills: 0 },
  { conversation: { messages: 0 }, app_data: 4, skills: 0 },
  { conversation: { messages: 0 }, app_data: 4, skills: 1 },
]) {
  globalThis.__described = described;
  await deleteProjectFlow('viaggio');
}
assert.deepEqual(asked, [
  'workspace.deleteProjectConfirm:viaggio',
  'workspace.deleteProjectConfirm:viaggio workspace.deleteProjectAlsoApps:undefined',
  'workspace.deleteProjectConfirm:viaggio workspace.deleteProjectAlsoBoth:undefined',
]);
"""


def test_the_question_says_what_goes_with_the_notebook() -> None:
    """Quel che è del quaderno va via con lui, e la domanda lo dice: i progressi delle
    sue app e le capacità di Jenny che vivono lì (``describe_project``)."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        shutil.copy(SHARED / "project-delete.js", root / "project-delete.js")
        neighbors = {**_NEIGHBORS,
                     "api-client.js": "export const api = { describeProject: async () =>"
                                      " globalThis.__described };\n",
                     "dialog.js": "export const asked = [];"
                                  " export async function confirmDialog(q) { asked.push(q); return false; }\n",
                     "rpc-client.js": "export const rpc = {};\n"}
        for name, text in neighbors.items():
            (root / name).write_text(text, encoding="utf-8")
        (root / "prova.mjs").write_text(_ASKED, encoding="utf-8")
        run_module(root / "prova.mjs")
