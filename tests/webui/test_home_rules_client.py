"""«Sempre permesso» in casa: la riga di Impostazioni e la stanza delle regole.

Si guida la casa intera (``support.home_dom``): conta il legame fra la riga, la
stanza e i comandi ``moderator.rules.list`` / ``moderator.rules.remove``.
Regole inventate: il repo è pubblico.
"""

from __future__ import annotations

from support.home_dom import requires_jsdom, run_home

pytestmark = requires_jsdom

_HEAD = """
import assert from 'node:assert/strict';
import { boot, tick, until, rpcAnswers, rpcFailed, sent, toasts, $ } from './boot.mjs';
const NOW = Date.now();
let rules = [
  { id: 'r1', kind: 'web', label: 'Web: 203.0.113.20', rule: 'https://203.0.113.20/*',
    origin: 'Dalla chat', made_at: NOW - 86400000 * 3, used_at: NOW - 7200000, uses: 4 },
  { id: 'r2', kind: 'ssh', label: 'SSH: nodo-prova', rule: 'ssh nodo-prova',
    origin: 'Dal quaderno Spesa', made_at: NOW - 86400000, used_at: null, uses: 0 },
];
rpcAnswers['moderator.rules.list'] = () => ({ rules });
const rows = () => [...$('home-always-body').querySelectorAll('.home-always-row')];
"""


def test_the_row_counts_the_rules_and_the_room_lists_them() -> None:
    run_home(_HEAD + """
const app = await boot();
await app._openSettings();
await until(() => $('home-always-value').textContent, { msg: 'la riga non dice niente' });
assert.match($('home-always-value').textContent, /2/);
app.openRules();
await until(() => rows().length, { msg: 'la stanza e\\u2019 vuota' });
assert.equal(app.view, 'rules');
assert.deepEqual(rows().map((r) => r.dataset.rule), ['r1', 'r2']);
assert.ok(rows()[0].querySelector('.ti-world'));
assert.ok(rows()[1].querySelector('.ti-terminal-2'));
assert.equal(rows()[0].querySelector('.home-always-label').textContent, 'Web: 203.0.113.20');
assert.equal(rows()[0].querySelector('code').textContent, 'https://203.0.113.20/*');
assert.match(rows()[1].querySelector('.home-always-meta').textContent, /mai usata|never used/);
assert.ok($('home-always-body').querySelector('.home-always-note'));
""")


def test_removing_a_rule_drops_its_row_and_gone_is_not_an_error() -> None:
    run_home(_HEAD + """
rpcAnswers['moderator.rules.remove'] = ({ id }) => {
  if (id === 'r2') return rpcFailed('gone', 'nope');
  rules = rules.filter((r) => r.id !== id);
  return { ok: true };
};
const app = await boot();
app.openRules();
await until(() => rows().length === 2);
rows()[0].querySelector('.home-always-drop').click();
assert.equal(rows()[0].querySelector('.home-always-drop').disabled, true);
await until(() => rows().length === 1);
assert.deepEqual(sent.filter((s) => s.method === 'moderator.rules.remove').map((s) => s.params), [{ id: 'r1' }]);
await until(() => /^1 /.test($('home-always-value').textContent));
assert.match($('home-always-value').textContent, /^1 (regola|rule)$/);
rows()[0].querySelector('.home-always-drop').click();
await until(() => rows().length === 0);
assert.equal(toasts().length, 0);
assert.ok($('home-always-body').querySelector('.home-always-empty'));
assert.match($('home-always-value').textContent, /nessuna|none/);
""")


def test_a_failed_removal_keeps_the_row_and_toasts() -> None:
    run_home(_HEAD + """
rpcAnswers['moderator.rules.remove'] = () => rpcFailed('unavailable', 'nope');
const app = await boot();
app.openRules();
await until(() => rows().length === 2);
rows()[0].querySelector('.home-always-drop').click();
await until(() => toasts().length);
assert.equal(rows().length, 2);
assert.equal(rows()[0].querySelector('.home-always-drop').disabled, false);
""")


def test_no_rules_shows_the_empty_state() -> None:
    run_home(_HEAD + """
rules = [];
const app = await boot();
app.openRules();
await until(() => $('home-always-body').querySelector('.home-always-empty'));
assert.equal(rows().length, 0);
""")
