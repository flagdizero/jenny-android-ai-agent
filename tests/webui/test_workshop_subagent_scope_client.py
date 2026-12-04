"""Gli aiutanti che si mostrano sono quelli della conversazione aperta.

Un pannello li mostrava da due strade che non si accordavano: il frame ``subagent_status``,
già filtrato sulla sessione che ha lanciato i subagent, e un poll ogni 5 s su
``GET /api/subagents`` **senza** ``session_key`` — cioè i subagent di tutte le
sessioni, cron, Dream, giardiniere e gli altri quaderni compresi. Il pannello
oscillava fra le due viste, e un subagent estraneo che finiva lasciava il suo
blocco «cosa ha fatto davvero» nella chat aperta, dentro una bolla vuota creata
apposta (il ripiego di ``_appendSubagentDigest``).

Qui si eseguono in node i metodi veri, ritagliati dal sorgente, su un ``this``
finto: ``_refreshSubagents`` (quale chiave chiede, e cosa fa di una risposta
arrivata dopo un cambio di chat) e ``_resetSubagentPanel`` (cosa resta del
pannello quando la conversazione cambia). ``subagentUrl`` di ``api-client.js``
è la funzione che trasforma la chiave in query string per tutte e cinque le
chiamate.
"""

from __future__ import annotations

from support.js_harness import ASSETS, function, requires_node, run_js

pytestmark = requires_node

API_JS = ASSETS / "shared" / "api-client.js"


def test_the_session_key_becomes_a_query_parameter() -> None:
    source = API_JS.read_text(encoding="utf-8")
    run_js(f"""
      import assert from 'node:assert/strict';
      {function(source, "subagentUrl")}

      // Senza chiave: byte per byte la chiamata di prima.
      assert.equal(subagentUrl(''), '/api/subagents');
      assert.equal(subagentUrl('/abc/cancel', {{}}), '/api/subagents/abc/cancel');
      assert.equal(subagentUrl('/abc/activity', {{ since: '0' }}),
                   '/api/subagents/abc/activity?since=0');

      // Con la chiave, nelle due forme che i gusci mandano.
      assert.equal(subagentUrl('', {{ sessionKey: 'project:piante' }}),
                   '/api/subagents?session_key=project%3Apiante');
      assert.equal(subagentUrl('/abc/activity', {{ since: '7', sessionKey: 'websocket:default' }}),
                   '/api/subagents/abc/activity?since=7&session_key=websocket%3Adefault');

      // Una chiave vuota non è una chiave.
      assert.equal(subagentUrl('/abc/digest', {{ sessionKey: '' }}), '/api/subagents/abc/digest');
    """)
