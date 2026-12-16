"""La scheda di una fermata del moderatore (``shared/unlock-card.js``), nella casa vera.

Il tasto «Sblocca e rifai» è vivo solo sull'ultima cosa del filo e prima della
scadenza; la pressione chiama ``moderator.unlock`` e basta (il turno nuovo lo
apre il server). Voci inventate: il repo è pubblico.
"""

from __future__ import annotations

from support.home_dom import requires_jsdom, run_home

from jenny.webui.transcript_replay import replay_transcript_to_ui_messages

_HEAD = """
import assert from 'node:assert/strict';
import { boot, tick, frame, threads, rpcAnswers, rpcFailed, sent, toasts } from './boot.mjs';
const CARD = (over = {}) => ({ token: 'tk1', kind: 'stopped', what: ['aprire 203.0.113.20:443'],
  expires: Date.now() + 600000, ...over });
const rpcs = (m) => sent.filter((s) => s.type === 'rpc' && s.method === m);
const cards = () => [...document.querySelectorAll('#home-thread .home-unlock')];
const btn = (n) => n.querySelector('.home-unlock-btn');
const live = async (card, text = 'Mi sono fermata.') => {
  frame({ event: 'message', chat_id: 'default', turn_id: 't1', text,
          agent_ui: { moderator_stop: card } });
  await tick(30);
};
"""


def test_the_replay_hands_the_stop_card_to_the_house() -> None:
    card = {"token": "tk1", "kind": "stopped", "what": ["x"], "expires": 1}
    lines = [{"event": "message", "chat_id": "default", "text": "Mi sono fermata.",
              "agent_ui": {"moderator_stop": card}, "turn_id": "t1", "turn_phase": "answer"}]
    messages = replay_transcript_to_ui_messages(lines)
    assert messages[-1]["moderatorStop"] == card
    assert messages[-1]["content"] == "Mi sono fermata."
    assert "peerAnswer" not in messages[-1] and "dreamLost" not in messages[-1]


@requires_jsdom
def test_a_live_card_replaces_the_sentence_and_unlocks_once() -> None:
    run_home(_HEAD + """
rpcAnswers['moderator.unlock'] = () => ({ ok: true });
const app = await boot();
await tick(20);
await live(CARD());
assert.equal(cards().length, 1, document.getElementById('home-thread').innerHTML);
assert.equal(document.querySelectorAll('#home-thread .home-block').length, 0);
const node = cards()[0];
assert.match(node.querySelector('.home-unlock-title').textContent, /aprire 203\\.0\\.113\\.20:443/);
assert.ok(btn(node).classList.contains('is-main'));
btn(node).click();
assert.equal(btn(node).disabled, true);
await tick(30);
assert.deepEqual(rpcs('moderator.unlock').map((s) => s.params), [{ token: 'tk1' }]);
assert.equal(btn(node), null);
assert.ok(node.querySelector('.home-unlock-done'));
// Il turno lo apre il server: il client non scrive niente in chat.
assert.equal(sent.filter((s) => s.type === 'message').length, 0);
""")


@requires_jsdom
def test_many_items_make_a_list_and_a_new_message_takes_the_button_away() -> None:
    run_home(_HEAD + """
const app = await boot();
await tick(20);
await live(CARD({ kind: 'silent', what: ['uno 1', 'due 2'] }));
const node = cards()[0];
assert.match(node.querySelector('.home-unlock-title').textContent, /haven't done 2 things yet/);
assert.equal(node.querySelectorAll('.home-unlock-list li').length, 2);
assert.ok(node.querySelector('.ti-shield-question'));
assert.ok(btn(node));
app.chat.appendOwn('e adesso?');
await tick(10);
assert.equal(btn(node), null);
assert.ok(node.querySelector('.home-unlock-kicker.is-muted'));
""")


@requires_jsdom
def test_an_expired_card_and_a_gone_answer_show_the_dead_button() -> None:
    run_home(_HEAD + """
rpcAnswers['moderator.unlock'] = () => rpcFailed('gone', 'used');
const app = await boot();
await tick(20);
await live(CARD({ expires: Date.now() - 1000 }));
let node = cards()[0];
assert.equal(btn(node).disabled, true);
assert.ok(node.querySelector('.home-unlock-note'));
await live(CARD({ token: 'tk2' }), 'Di nuovo.');
node = cards()[1];
btn(node).click();
await tick(30);
assert.equal(btn(node).disabled, true);
assert.ok(node.querySelector('.home-unlock-note'));
assert.equal(toasts().length, 0);
""")


@requires_jsdom
def test_any_other_error_enables_the_button_again() -> None:
    run_home(_HEAD + """
rpcAnswers['moderator.unlock'] = () => rpcFailed('unavailable', 'nope');
const app = await boot();
await tick(20);
await live(CARD());
const node = cards()[0];
btn(node).click();
await tick(30);
assert.equal(btn(node).disabled, false);
assert.equal(toasts().length, 1);
""")


@requires_jsdom
def test_after_a_reload_only_the_last_card_keeps_its_button() -> None:
    run_home(_HEAD + """
threads['websocket:default'] = { messages: [
  { role: 'user', text: 'ciao', turnId: 't0' },
  { role: 'assistant', text: 'Stop 1', turnId: 't1', moderatorStop: CARD({ token: 'a1' }) },
  { role: 'user', text: 'e poi', turnId: 't2' },
  { role: 'assistant', text: 'Stop 2', turnId: 't3', moderatorStop: CARD({ token: 'b2' }) },
] };
const app = await boot();
await tick(40);
const all = cards();
assert.equal(all.length, 2);
assert.equal(btn(all[0]), null);
assert.ok(btn(all[1]));
""")


@requires_jsdom
def test_after_a_reload_the_reply_is_still_above_the_card() -> None:
    """La scheda è un messaggio a sé dello stesso turno: riaprendo la chat la
    risposta di Jenny resta sopra, non viene sostituita dalla scheda (provato sul
    banco il 16/12/2026: restava solo la scheda)."""
    run_home(_HEAD + """
threads['websocket:default'] = { messages: [
  { role: 'user', text: 'ciao', turnId: 't0' },
  { role: 'assistant', text: 'Volevo aprire il listino, ma non è partito.', turnId: 't0' },
  { role: 'assistant', text: 'Mi sono fermata prima di: aprire x.', turnId: 't0',
    moderatorStop: CARD({ token: 'a1' }) },
] };
const app = await boot();
await tick(40);
assert.equal(cards().length, 1);
const turn = cards()[0].closest('.home-msg-jenny');
assert.match(turn.querySelector('.home-block').textContent, /Volevo aprire il listino/);
assert.doesNotMatch(turn.textContent, /Mi sono fermata prima di/);
""")
