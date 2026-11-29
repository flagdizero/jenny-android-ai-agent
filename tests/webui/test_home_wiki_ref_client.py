"""Un rimando ``[[pagina]]`` toccato nella chat di un quaderno apre la pagina, e Indietro torna li'.

La pagina la trova il server dal titolo (``/api/page`` passa da
``resolve_wikilink``) e si apre nel lettore. Aperta dalla chat sopra la bacheca,
Indietro riporta alla bacheca **con la chat aperta**: senza, la chat da cui
venivi spariva (prova sull'emulatore del 29/11/2026). Una pagina che non c'e'
piu' lo dice.
"""

from __future__ import annotations

import json

from support.home_dom import requires_jsdom, run_home
from support.js_harness import requires_node

pytestmark = requires_node

BOARD = {
    "exists": True, "skeleton": [], "cards": [], "notes": [], "postits": [], "postitRows": 0,
    "connections": [], "since": [], "offboard": 1, "pages": 1, "lastSeen": "",
    "pageOwners": {}, "full": False,
}


@requires_jsdom
def test_a_ref_opens_the_page_and_back_returns_to_the_chat() -> None:
    run_home(
        """
import assert from 'node:assert/strict';
import { boot, tick, until, routes, hooks, $ } from './boot.mjs';
routes['/api/board'] = __BOARD__;
routes['/api/graph'] = { nodes: [], edges: [], search: {} };
const asked = [];
const reply = (status, body) => ({ ok: status < 400, status, json: async () => body,
  text: async () => JSON.stringify(body) });
hooks.fetch = (u) => {
  if (u.pathname !== '/api/page') return undefined;
  const page = u.searchParams.get('page');
  asked.push(page);
  if (page === 'Diario orto' || page === 'diario-orto.md') {
    return reply(200, { wiki: 'orto', page: 'diario-orto.md', title: 'Diario orto',
                        html: '<p>Fiori gialli.</p>', raw: 'Fiori gialli.', board: null });
  }
  return reply(404, { error: 'file not found' });
};
const app = await boot();
await app.switchConversation('project:orto');
await tick(30);
app.openChatOver();
await tick(20);
assert.equal(app.chatOver, true);

window.dispatchEvent(new CustomEvent('jenny:wiki-ref', { detail: { target: 'Diario orto', label: 'Diario orto' } }));
await until(() => app.view === 'reader');
assert.equal(asked[0], 'Diario orto');
assert.equal(app.reader.path, 'diario-orto.md');

app.goBackOneRoom();
await until(() => app.view === 'board' && app.chatOver);
assert.equal(app.currentKey(), 'project:orto');
""".replace("__BOARD__", json.dumps(BOARD))
    )
