"""La porta dei segreti: la schermata di un'app consegna un segreto, e non lo rilegge.

Due lati, col codice vero in node:

- **l'SDK** (``apps/jenny-sdk.js``, ``jenny.secrets``): il messaggio parte solo verso
  l'origine del gateway, e una risposta da un frame che non è il guscio non vale;
- **la casa** (``shared/apps-actions.js::_onAppSecret``): gira la richiesta agli RPC
  ``apps.secret.*`` con lo slug **dell'app aperta**, non con quello scritto nel
  messaggio; risponde solo a quel frame; non risponde a un frame che non è quello
  aperto, né a una vista esterna.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import textwrap
from pathlib import Path

from support.js_harness import ASSETS, requires_node, run_js, run_module

pytestmark = requires_node

SDK = (ASSETS / "apps" / "jenny-sdk.js").read_text(encoding="utf-8")


# ── l'SDK ───────────────────────────────────────────────────────────────────


def _sdk(body: str) -> dict:
    out = run_js(
        f"""
globalThis.location = {{
  search: '?token=t&overlay=1', pathname: '/apps/posta/index.html',
  href: 'http://127.0.0.1:8080/apps/posta/index.html?token=t&overlay=1',
}};
const root = {{ style: {{ setProperty() {{}} }}, setAttribute() {{}}, lang: '' }};
globalThis.document = {{ documentElement: root, addEventListener() {{}}, querySelectorAll: () => [] }};
globalThis.MutationObserver = class {{ observe() {{}} }};
globalThis.window = globalThis;
const listeners = [];
globalThis.addEventListener = (type, fn) => {{ if (type === 'message') listeners.push(fn); }};
globalThis.dispatchEvent = () => {{}};
globalThis.CustomEvent = class {{ constructor(t, o) {{ this.type = t; this.detail = o?.detail; }} }};
const posted = [];
const shell = {{ postMessage: (m, target) => posted.push({{ m, target }}) }};
globalThis.parent = shell;
const stranger = {{ postMessage() {{}} }};
{SDK}
await new Promise((r) => setTimeout(r, 0));
posted.length = 0;
const deliver = (source, data) => {{ for (const fn of listeners) fn({{ source, data }}); }};
const result = {{}};
{body}
console.log(JSON.stringify(result));
"""
    )
    return json.loads(out.strip().splitlines()[-1])


def test_the_sdk_hands_a_secret_only_to_the_gateway_origin() -> None:
    got = _sdk(
        """
const done = jenny.secrets.set('MAILBOX', 'pw-1', { address: 'a@example.com', host: 'imap.example.com' });
const sent = posted.filter((p) => p.m.type === 'jenny:secret');
result.sent = sent.map((p) => ({ ...p.m, req: typeof p.m.req }));
result.target = sent[0].target;
deliver(shell, { type: 'jenny:secret-result', req: sent[0].m.req, ok: true,
                 secrets: [{ name: 'MAILBOX', set: true }] });
result.answer = await done;
"""
    )
    assert got["target"] == "http://127.0.0.1:8080", "mai '*': solo verso il gateway"
    assert got["sent"] == [{
        "type": "jenny:secret", "op": "set", "req": "string", "name": "MAILBOX",
        "value": "pw-1", "fields": {"address": "a@example.com", "host": "imap.example.com"},
    }]
    assert got["answer"] == [{"name": "MAILBOX", "set": True}]


def test_an_answer_from_another_frame_does_not_count() -> None:
    got = _sdk(
        """
const done = jenny.secrets.list();
const req = posted.find((p) => p.m.type === 'jenny:secret').m.req;
deliver(stranger, { type: 'jenny:secret-result', req, ok: true, secrets: [{ name: 'FINTO' }] });
deliver(shell, { type: 'jenny:secret-result', req, ok: false, code: 'forbidden', error: 'no' });
try { await done; result.ok = true; } catch (err) { result.error = [err.code, err.message]; }
"""
    )
    assert got == {"error": ["forbidden", "no"]}


# ── la casa ─────────────────────────────────────────────────────────────────

_NEIGHBORS = {
    "api-client.js": (
        "export const api = { getSecret() { return 's'; }, async appToken(slug) {"
        " return 'app-' + slug; }, async isRemote() { return false; } };\n"
    ),
    "utils.js": (
        "export function escapeHtml(s) { return String(s); }\n"
        "export function showToast() {}\nexport function showUndo() { return () => {}; }\n"
    ),
    "rpc-client.js": (
        "export const rpc = { calls: [], async apps(m, p) { this.calls.push([m, p]);"
        " if (globalThis.refuse) { const e = new Error('the server refused the login');"
        " e.code = 'forbidden'; throw e; }"
        " return { ok: true, secrets: [{ name: 'MAILBOX', set: true }] }; } };\n"
    ),
    "dialog.js": (
        "export async function confirmDialog() { return true; }\n"
        "export async function promptDialog() { return null; }\n"
        "export async function detailDialog() { return null; }\n"
    ),
    "i18n.js": "export const i18n = { t: (k) => k, locale: 'it' };\n",
    "theme.js": (
        "export function currentTheme() { return { scheme: 'dark', accent: '#000' }; }\n"
        "export function themeTokens() { return ''; }\n"
    ),
}

_PRELUDE = """
import assert from 'node:assert/strict';
const handlers = {};
globalThis.window = { addEventListener(t, fn) { (handlers[t] ||= []).push(fn); } };
globalThis.requestAnimationFrame = (fn) => fn();
globalThis.MutationObserver = class { observe() {} };
globalThis.document = { documentElement: { lang: 'it' }, body: { appendChild() {} },
                        createElement: () => ({}) };
const { AppsActions } = await import('./shared/apps-actions.js');
const { rpc } = await import('./shared/rpc-client.js');
let reloads = 0;
const source = { onAppDataChanged() {}, jennyApps: [], loadJennyApps() { reloads += 1; } };
const actions = new AppsActions(source, {});
const frame = { posted: [], postMessage(m, t) { this.posted.push([m, t]); } };
const other = { posted: [], postMessage(m, t) { this.posted.push([m, t]); } };
actions._openApp = { slug: 'posta', iframe: { contentWindow: frame }, depth: 1 };
const send = async (source, data) => {
  for (const fn of handlers.message || []) fn({ source, data });
  await new Promise((r) => setTimeout(r, 0));
};
"""


def _home(body: str) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "shared").mkdir()
        for name in ("apps-actions.js", "sheet.js", "dom.js"):
            shutil.copy(ASSETS / "shared" / name, root / "shared" / name)
        for name, text in _NEIGHBORS.items():
            (root / "shared" / name).write_text(text, encoding="utf-8")
        entry = root / "prova.mjs"
        entry.write_text(_PRELUDE + textwrap.dedent(body), encoding="utf-8")
        run_module(entry)


def test_the_home_uses_the_open_apps_slug_and_answers_only_its_frame() -> None:
    _home(
        """
        await send(frame, { type: 'jenny:secret', op: 'set', req: 'r1', slug: 'altra',
                            name: 'MAILBOX', value: 'pw-1',
                            fields: { address: 'a@example.com', host: 'imap.example.com',
                                      slug: 'altra', name: 'ALTRO', extra: 'x' } });
        assert.deepEqual(rpc.calls, [['secret.set', {
          address: 'a@example.com', host: 'imap.example.com',
          slug: 'posta', name: 'MAILBOX', value: 'pw-1' }]]);
        assert.deepEqual(frame.posted, [[{ type: 'jenny:secret-result', req: 'r1', ok: true,
                                           secrets: [{ name: 'MAILBOX', set: true }] }, '*']]);
        assert.ok(!JSON.stringify(frame.posted).includes('pw-1'), 'il valore non torna mai');
        assert.equal(reloads, 1);

        await send(frame, { type: 'jenny:secret', op: 'remove', req: 'r2', name: 'MAILBOX', id: 'ab12cd34' });
        assert.deepEqual(rpc.calls[1], ['secret.clear', { slug: 'posta', name: 'MAILBOX', id: 'ab12cd34' }]);
        await send(frame, { type: 'jenny:secret', op: 'list', req: 'r3' });
        assert.deepEqual(rpc.calls[2], ['secret.status', { slug: 'posta' }]);
        assert.equal(reloads, 2, 'una lista non ricarica niente');
        """
    )


def test_a_frame_that_is_not_the_open_app_gets_nothing() -> None:
    _home(
        """
        await send(other, { type: 'jenny:secret', op: 'list', req: 'r1' });
        assert.deepEqual(rpc.calls, []);
        assert.deepEqual(other.posted, []);
        assert.deepEqual(frame.posted, []);
        """
    )


def test_an_external_view_does_not_reach_the_secrets() -> None:
    _home(
        """
        actions._openApp.external = true;
        await send(frame, { type: 'jenny:secret', op: 'set', req: 'r1', name: 'MAILBOX', value: 'pw' });
        assert.deepEqual(rpc.calls, []);
        assert.equal(frame.posted[0][0].ok, false);
        assert.equal(frame.posted[0][0].code, 'forbidden');
        """
    )


def test_a_refusal_comes_back_with_its_code() -> None:
    _home(
        """
        globalThis.refuse = true;
        await send(frame, { type: 'jenny:secret', op: 'set', req: 'r1', name: 'MAILBOX', value: 'pw' });
        assert.deepEqual(frame.posted[0][0], { type: 'jenny:secret-result', req: 'r1', ok: false,
                                               code: 'forbidden',
                                               error: 'the server refused the login' });
        assert.equal(reloads, 0);
        """
    )
