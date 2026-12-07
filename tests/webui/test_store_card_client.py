"""La scheda della Bottega in chat (``shared/store-card.js``).

Jenny propone un pezzo con ``jenny://store/<id>`` da solo su un paragrafo; la
chat lo disegna come la scheda dello scaffale. Qui: un corso che corre già in un
quaderno ma ha una parte vecchia offre «Aggiorna» lì; dopo l'aggiornamento la
scheda se ne va e resta «Aggiornamento fatto». «C'è in German» lo dice solo fuori
da German: nella sua chat è un'informazione che hai già.
"""

from __future__ import annotations

import json

from support.home_dom import requires_jsdom, run_home
from support.js_harness import ASSETS

_VENDOR = ASSETS / "vendor"

pytestmark = requires_jsdom

_HOME = f"""
import assert from 'node:assert/strict';
import {{ createRequire }} from 'node:module';
import {{ boot, tick, frame, sent, rpcAnswers, locales }} from './boot.mjs';
const require = createRequire(import.meta.url);
globalThis.DOMPurify = require({json.dumps(str(_VENDOR / "dompurify@3" / "purify.min.js"))})(window);
globalThis.marked = require({json.dumps(str(_VENDOR / "marked@15.0.7" / "marked.min.js"))});
window.DOMPurify = globalThis.DOMPurify;
window.marked = globalThis.marked;
const S = locales.en.home.store;
const app = await boot();
const answer = async (text, chat_id = 'default') => {{
  frame({{ event: 'stream_end', chat_id, turn_id: 't1', text }});
  await tick(20);
  const blocks = document.querySelectorAll('#home-thread .home-block');
  return blocks[blocks.length - 1];
}};
const rpcs = (m) => sent.filter((x) => x.type === 'rpc' && x.method === m);
const keys = (card) => [...card.querySelectorAll('.store-card-keys > *')]
  .map((n) => n.textContent.replace(/\\s+/g, ' ').trim());
"""


def test_a_running_course_with_an_old_part_updates_from_the_chat_card() -> None:
    run_home(_HOME + """
let state = 'update';
rpcAnswers['store.get'] = () => ({ ok: true, item: {
  id: 'jenny.corso-tedesco', kind: 'app', lives: 'notebook', ready: true, title: 'German course', summary: 'Ten minutes a day',
  state, price: null, notebooks: [{ name: 'German', has: true }] } });
rpcAnswers['store.update'] = () => { state = 'installed'; return { ok: true, updated: ['jenny.tedesco'] }; };

const block = await answer('Here it is:\\n\\n[German course](jenny://store/jenny.corso-tedesco)');
await tick(20);
const card = block.querySelector('.store-card');
assert.ok(card, block.innerHTML);
assert.deepEqual(keys(card), [S.card.here.replace('{name}', 'German'), S.update, S.card.look]);
const update = [...card.querySelectorAll('button')].find((b) => b.textContent === S.update);
assert.ok(update.classList.contains('is-main'));

update.click();
await tick(20);
assert.deepEqual(rpcs('store.update').map((m) => m.params), [{ id: 'jenny.corso-tedesco' }]);
assert.equal(block.querySelector('.store-card'), null, 'la scheda resta dopo l\u2019aggiornamento');
assert.equal(block.querySelector('.store-card-done').textContent.trim(), S.card.updated);
""")


def test_a_ready_notebook_shows_its_wide_cover_and_a_tool_its_icon() -> None:
    run_home(_HOME + """
const piece = (id, extra) => ({ ok: true, item: {
  id, kind: 'app', title: id, summary: 's', state: 'available', price: null, notebooks: [],
  cover: 'data:image/svg+xml,cover', icon_image: 'data:image/svg+xml,icon', ...extra } });
const cardOf = async (id, extra) => {
  rpcAnswers['store.get'] = () => piece(id, extra);
  const block = await answer(`[x](jenny://store/${id})`);
  await tick(20);
  return block.querySelector('.store-card');
};
const trip = await cardOf('jenny.trip', { lives: 'notebook', ready: true });
assert.ok(trip.classList.contains('is-ready'), trip.className);
assert.deepEqual([...trip.querySelectorAll('.store-card-art img')].map((i) => i.src),
  ['data:image/svg+xml,cover']);
const notes = await cardOf('jenny.notes', {});
assert.ok(notes.classList.contains('is-app'), notes.className);
assert.deepEqual([...notes.querySelectorAll('.store-card-art img')].map((i) => i.className),
  ['is-blur', 'is-icon']);
""")


def test_inside_its_own_notebook_the_card_does_not_say_where_it_is() -> None:
    run_home(_HOME + """
rpcAnswers['store.get'] = () => ({ ok: true, item: {
  id: 'jenny.corso-tedesco', kind: 'app', lives: 'notebook', ready: true, title: 'German course', summary: 'Ten minutes a day',
  state: 'installed', price: null, notebooks: [{ name: 'German', has: true }] } });
await app.showConversation('project:German');
await tick(20);
const block = await answer('[German course](jenny://store/jenny.corso-tedesco)', 'project:German');
await tick(20);
const card = block.querySelector('.store-card');
assert.ok(card, block.innerHTML);
assert.deepEqual(keys(card), [S.card.look]);
""")


def test_only_an_exact_store_link_survives_and_a_quoted_one_opens_the_shop() -> None:
    markdown = (ASSETS / "shared" / "markdown.js").as_uri()
    run_home(_HOME + f"const {{ renderMarkdown }} = await import('{markdown}');\n" + """
const kept = (href) => {
  const html = renderMarkdown(`[x](${href})`);
  const box = document.createElement('div');
  box.innerHTML = html;
  return box.querySelector('a')?.getAttribute('href') ?? null;
};
assert.equal(kept('jenny://store/jenny.corso-tedesco'), 'jenny://store/jenny.corso-tedesco');
assert.equal(kept('jenny://store/jenny.corso-tedesco?x=1'), null);
assert.equal(kept('jenny://pair?code=1'), null);
assert.equal(kept('jenny://store/../etc'), null);
assert.equal(kept('javascript:alert(1)'), null);

rpcAnswers['store.get'] = () => ({ ok: true, item: null });
const opened = [];
window.addEventListener('jenny:store-open', (e) => opened.push(e.detail.id));
const block = await answer('Try the [German course](jenny://store/jenny.corso-tedesco) tonight.');
await tick(20);
assert.equal(block.querySelector('.store-card'), null, 'dentro una frase resta un link');
const link = block.querySelector('a[href="jenny://store/jenny.corso-tedesco"]');
assert.ok(link, block.innerHTML);
link.click();
assert.deepEqual(opened, ['jenny.corso-tedesco']);
""")
