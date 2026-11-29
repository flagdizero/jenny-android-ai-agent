"""Una bacheca vuota in un quaderno che ha già pagine le mostra (``HomeBoard._emptyPages``).

Un quaderno arrivato dalla 2.0.0 ha pagine e nessuna scheda: la bacheca diceva
«La bacheca è vuota» come per un quaderno nuovo, e alle pagine si arrivava solo
dalla lente (prova di rilascio del 29/11/2026). Ora il vuoto dice quante sono,
mostra le più collegate da aprire, e l'esempio chiede la bacheca fatta con quelle.
"""

from __future__ import annotations

import json

from support.home_dom import requires_jsdom, run_home
from support.js_harness import requires_node

pytestmark = requires_node

EMPTY_BOARD = {
    "exists": True, "skeleton": [], "cards": [], "notes": [], "postits": [], "postitRows": 0,
    "connections": [], "since": [], "offboard": 6, "pages": 6, "lastSeen": "",
    "pageOwners": {}, "full": False,
}


def _graph(n: int) -> dict:
    nodes = [{"id": "index", "label": "index", "path": "index.md", "group": "", "degree": 9,
              "title": "Indice"}]
    for i in range(n):
        nodes.append({"id": f"p{i}", "label": f"p{i}", "path": f"pagina-{i}.md", "group": "",
                      "degree": i, "title": f"Pagina {i}"})
    return {"nodes": nodes, "edges": [], "search": {}}


def _run(graph: dict, script: str) -> None:
    run_home(
        """
import assert from 'node:assert/strict';
import { boot, tick, until, routes, sent, $ } from './boot.mjs';
routes['/api/board'] = __BOARD__;
routes['/api/graph'] = __GRAPH__;
routes['/api/page'] = { wiki: 'orto', page: 'pagina-5.md', title: 'Pagina 5',
  html: '<p>Sei piante.</p>', raw: 'Sei piante.', board: null };
const app = await boot();
await app.switchConversation('project:orto');
await tick(30);
""".replace("__BOARD__", json.dumps(EMPTY_BOARD)).replace("__GRAPH__", json.dumps(graph))
        + script
    )


@requires_jsdom
def test_the_empty_board_lists_the_pages_it_has() -> None:
    _run(_graph(6), """
      await until(() => document.querySelector('.home-board-empty-page'));
      const empty = $('home-board-empty');
      assert.equal(empty.hidden, false);
      const rows = [...empty.querySelectorAll('.home-board-empty-page')];
      // Le cinque piu' collegate, l'indice escluso.
      assert.deepEqual(rows.map((r) => r.textContent), ['Pagina 5', 'Pagina 4', 'Pagina 3', 'Pagina 2', 'Pagina 1']);
      assert.match(empty.querySelector('.home-board-empty-hint').textContent, /6/);
      assert.ok(empty.querySelector('.home-board-empty-more'), 'e un\\'altra: dalla lente');
      const example = empty.querySelectorAll('.home-board-empty-example');
      assert.equal(example.length, 1);
      assert.doesNotMatch(example[0].textContent, /questo quaderno|this notebook/);
      // Il tocco su una pagina apre la sua anteprima, con «La voglio sulla bacheca».
      rows[0].click();
      await until(() => document.querySelector('.home-board-btn.is-primary'));
    """)


@requires_jsdom
def test_an_empty_notebook_keeps_the_first_steps() -> None:
    _run(_graph(0), """
      await until(() => !$('home-board-empty').hidden);
      await tick(30);
      const empty = $('home-board-empty');
      assert.equal(empty.querySelector('.home-board-empty-page'), null);
      assert.equal(empty.querySelectorAll('.home-board-empty-example').length, 1);
    """)
