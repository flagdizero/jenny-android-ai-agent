"""I rimandi ``[[pagina]]`` di una risposta diventano collegamenti (``shared/wiki-refs.js``).

Il prompt chiede a Jenny di nominare le pagine come ``[[Titolo]]``, e la chat le
mostrava con le parentesi (prova di rilascio del 29/11/2026). La lettura dei
rimandi gira col solo node; la trasformazione del DOM usa jsdom, e si salta
senza (``NODE_PATH`` lo porta).
"""

from __future__ import annotations

from support.home_dom import requires_jsdom
from support.js_harness import ASSETS, requires_node, run_js

WIKI_REFS_JS = ASSETS / "shared" / "wiki-refs.js"

pytestmark = requires_node


def test_a_ref_gives_its_target_and_what_to_show() -> None:
    run_js(
        "import assert from 'node:assert/strict';\n"
        f"const {{ parseWikiRef }} = await import('{WIKI_REFS_JS.as_uri()}');\n"
        """
      assert.deepEqual(parseWikiRef('Diario orto'), { target: 'Diario orto', label: 'Diario orto' });
      assert.deepEqual(parseWikiRef(' piante/basilico.md#Acqua '),
                       { target: 'piante/basilico.md#Acqua', label: 'basilico' });
      assert.deepEqual(parseWikiRef('pomodori-san-marzano|i pomodori'),
                       { target: 'pomodori-san-marzano', label: 'i pomodori' });
      assert.equal(parseWikiRef('   '), null);
      assert.equal(parseWikiRef('|solo etichetta'), null);
    """
    )


@requires_jsdom
def test_refs_become_links_and_code_stays_as_written() -> None:
    run_js(
        "import assert from 'node:assert/strict';\n"
        "import { createRequire } from 'node:module';\n"
        "const require = createRequire(import.meta.url);\n"
        "const { JSDOM } = require('jsdom');\n"
        "const dom = new JSDOM('<div id=\"r\"></div>');\n"
        "globalThis.window = dom.window; globalThis.document = dom.window.document;\n"
        "globalThis.CustomEvent = dom.window.CustomEvent;\n"
        f"const {{ renderWikiRefsIn }} = await import('{WIKI_REFS_JS.as_uri()}');\n"
        """
      const root = document.getElementById('r');
      root.innerHTML = '<p>Li ho segnati in [[Diario orto]] e in <b>[[pomodori-san-marzano|Pomodori]]</b>.</p>'
        + '<p><code>[[non-toccare]]</code></p><pre>[[neanche]]</pre>'
        + '<p>[[<img src=x onerror=alert(1)>]]</p>';
      renderWikiRefsIn(root);
      renderWikiRefsIn(root);
      const refs = [...root.querySelectorAll('button.wiki-ref')];
      assert.deepEqual(refs.map((b) => [b.dataset.wikiRef, b.textContent]),
                       [['Diario orto', 'Diario orto'], ['pomodori-san-marzano', 'Pomodori']]);
      assert.equal(root.querySelector('p').textContent,
                   'Li ho segnati in Diario orto e in Pomodori.');
      assert.equal(root.querySelector('code').textContent, '[[non-toccare]]');
      assert.equal(root.querySelector('pre').textContent, '[[neanche]]');
      assert.equal(refs[0].type, 'button');

      const seen = [];
      window.addEventListener('jenny:wiki-ref', (e) => seen.push(e.detail));
      refs[1].click();
      assert.deepEqual(seen, [{ target: 'pomodori-san-marzano', label: 'Pomodori' }]);
      root.querySelector('code').click();
      assert.equal(seen.length, 1);
    """
    )
