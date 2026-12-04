"""«Guarda»: i passi di un'aiutante, in un cassetto aperto dalla sua bolla.

Fino al 04/12/2026 il lavoro di un'aiutante passo per passo si vedeva in una
finestra dell'officina; tolta l'officina, dalla casa restava la bolla («sta
lavorando da 4 min») e nient'altro. Il filo c'era ancora tutto: mancava chi lo
chiedesse.

Si gira l'``index.html`` vero con ``home-app.js`` vero (``support.home_dom``).
Le regole dell'accumulo (unione per ``seq``, buchi, coppie inizio/fine) sono di
``shared/subagent-policy.js`` e hanno le loro prove in
``test_subagent_activity_client.py``: qui si prova quel che e' del cassetto —
quando dice al gateway che guarda e che ha smesso, cosa disegna, e che un buco
dichiarato lo rilegge.
"""

from __future__ import annotations

from support.home_dom import requires_jsdom, run_home

pytestmark = requires_jsdom

_HEAD = """
import assert from 'node:assert/strict';
import { boot, tick, until, frame, sent, hooks, ok, locales, $ } from './boot.mjs';
const W = locales.en.home.work;
const activity = [];
let refill = null;
hooks.fetch = (u) => {
  if (u.pathname === '/api/subagents') return ok({ running: [], recent: [] });
  const m = /^[/]api[/]subagents[/]([^/]+)[/]activity$/.exec(u.pathname);
  if (m) {
    activity.push({ id: m[1], since: u.searchParams.get('since') });
    return ok(refill);
  }
  return undefined;
};
const worker = (over = {}) => ({ task_id: 't1', label: 'plant cards', state: 'running',
                                 elapsed_s: 30, idle_s: 1, last_tool: 'read_file', ...over });
const ev = (seq, kind, extra = {}) => ({
  seq, ts: 1785841300 + seq, kind, name: null, call_id: null, status: null,
  summary: `${kind} ${seq}`, duration_ms: null, ...extra,
});
const win = (events, extra = {}) => ({
  events,
  since_seq: events.length ? events[0].seq - 1 : 0,
  first_seq: events.length ? events[0].seq : 0,
  last_seq: events.length ? events[events.length - 1].seq : 0,
  latest_seq: events.length ? events[events.length - 1].seq : 0,
  dropped: 0, gap: false, ...extra,
});
const steps = (events, extra = {}) => frame({
  event: 'subagent_activity', chat_id: 'project:orto', task_id: 't1', ...win(events, extra),
});
const wire = (type) => sent.filter((m) => m.type === type);
const sheet = () => $('home-watch-sheet');
const rows = () => [...sheet().querySelectorAll('.home-watch-step')]
  .map((li) => li.textContent.replace(/\\s+/g, ' ').trim());
const key = (label) => [...document.querySelectorAll('#home-thread .home-work button')]
  .find((b) => !b.hidden && b.textContent.trim() === label);
async function working(running = [worker()]) {
  const app = await boot();
  await app.showConversation('project:orto');
  await tick(20);
  frame({ event: 'subagent_status', chat_id: 'project:orto', running, recent: [] });
  await tick(10);
  return app;
}
"""


def test_the_key_on_the_bubble_opens_the_drawer_and_tells_the_gateway() -> None:
    run_home(_HEAD + """
await working();
assert.equal(wire('subagent_watch').length, 0, 'guarda prima che qualcuno lo chieda');
key(W.watch.key).click();
await tick(10);
assert.ok(sheet().open, 'il cassetto non si apre');
assert.deepEqual(wire('subagent_watch').map((m) => [m.task_id, m.since]), [['t1', 0]]);
assert.match(sheet().textContent, /plant cards/);
assert.match(sheet().textContent, new RegExp(W.watch.waiting));
""")


def test_each_step_is_a_line_and_the_last_one_is_what_she_is_doing_now() -> None:
    run_home(_HEAD + """
await working();
key(W.watch.key).click();
await tick(10);
steps([
  ev(1, 'iteration'),
  ev(2, 'tool_start', { name: 'web_search', call_id: 'a', summary: 'web_search "ficus light"' }),
  ev(3, 'tool_end', { name: 'web_search', call_id: 'a', status: 'ok',
                      summary: '6 results', duration_ms: 1400 }),
  ev(4, 'tool_start', { name: 'web_fetch', call_id: 'b', summary: 'web_fetch example.org/ficus' }),
], { initial: true });
await tick(10);
const lines = rows();
assert.equal(lines.length, 2, `un giro del modello non e' un passo: ${JSON.stringify(lines)}`);
assert.match(lines[0], /web_search "ficus light"/);
assert.match(lines[0], /6 results/);
assert.match(lines[0], /1[.]4 s/);
assert.match(lines[1], /web_fetch example[.]org[/]ficus/);
assert.match(lines[1], new RegExp(`${W.watch.now}$`));
const last = sheet().querySelectorAll('.home-watch-step')[1];
assert.ok(last.classList.contains('is-now'));

// La fine arriva: la stessa riga si chiude, non se ne aggiunge un'altra.
steps([ev(5, 'tool_end', { name: 'web_fetch', call_id: 'b', status: 'error',
                           summary: 'timeout', duration_ms: 15000 })]);
await tick(10);
assert.equal(rows().length, 2);
const closed = sheet().querySelectorAll('.home-watch-step')[1];
assert.ok(closed.classList.contains('is-bad') && !closed.classList.contains('is-now'));
assert.match(rows()[1], /timeout/);

// Un passo istantaneo non porta «0.0 s».
steps([ev(6, 'tool_start', { name: 'read_file', call_id: 'c', summary: 'read_file a.md' }),
       ev(7, 'tool_end', { name: 'read_file', call_id: 'c', status: 'ok', summary: '3 lines', duration_ms: 4 })]);
await tick(10);
assert.match(rows()[2], /3 lines$/);
""")


def test_closing_the_drawer_stops_the_stream() -> None:
    run_home(_HEAD + """
await working();
key(W.watch.key).click();
await tick(10);
sheet().querySelector('.oc-sheet-close, [data-sheet-close]')?.click();
if (sheet().open) sheet().close();
await tick(10);
assert.deepEqual(wire('subagent_unwatch').map((m) => m.task_id), ['t1']);
// Un frame in ritardo non riapre niente e non rompe.
steps([ev(1, 'thinking')]);
await tick(10);
assert.ok(!sheet().open);
""")


def test_leaving_the_conversation_closes_it() -> None:
    run_home(_HEAD + """
const app = await working();
key(W.watch.key).click();
await tick(10);
await app.showConversation('default');
await tick(20);
assert.ok(!sheet().open, 'il cassetto resta aperto su un altra conversazione');
assert.equal(wire('subagent_unwatch').length, 1);
""")


def test_a_declared_gap_is_read_again_once_and_shown_until_then() -> None:
    run_home(_HEAD + """
await working();
key(W.watch.key).click();
await tick(10);
steps([ev(1, 'thinking'), ev(2, 'thinking')], { initial: true });
await tick(10);
refill = win([ev(3, 'tool_start', { name: 'read_file', call_id: 'c', summary: 'read_file notes.md' }),
              ev(4, 'tool_end', { name: 'read_file', call_id: 'c', status: 'ok',
                                  summary: '40 lines', duration_ms: 300 }),
              ev(5, 'thinking'), ev(6, 'thinking')]);
steps([ev(6, 'thinking')], { since_seq: 2, first_seq: 6, dropped: 3, gap: true });
await until(() => activity.length === 1, { msg: 'il buco non viene riletto' });
assert.deepEqual(activity, [{ id: 't1', since: '2' }]);
await until(() => rows().some((r) => /read_file notes[.]md/.test(r)), { msg: 'la rilettura non arriva a schermo' });
assert.equal(sheet().querySelector('.home-watch-gap'), null, 'il buco tappato si vede ancora');
""")


def test_with_several_helpers_you_pick_which_one() -> None:
    run_home(_HEAD + """
await working([worker(), worker({ task_id: 't2', label: 'prices' })]);
key(W.watch.key).click();
await tick(10);
const names = [...sheet().querySelectorAll('[data-watch-who]')];
assert.deepEqual(names.map((b) => [b.dataset.watchWho, b.getAttribute('aria-pressed')]),
                 [['t1', 'true'], ['t2', 'false']]);
names[1].click();
await tick(10);
assert.deepEqual(wire('subagent_unwatch').map((m) => m.task_id), ['t1']);
assert.deepEqual(wire('subagent_watch').map((m) => m.task_id), ['t1', 't2']);
assert.equal(sheet().querySelector('[data-watch-who][aria-pressed="true"]').dataset.watchWho, 't2');
// I passi della prima non finiscono nell'elenco della seconda.
steps([ev(1, 'thinking')]);
await tick(10);
assert.equal(rows().length, 0);
""")


def test_when_she_ends_the_steps_stay_and_the_stop_key_goes() -> None:
    run_home(_HEAD + """
await working();
key(W.watch.key).click();
await tick(10);
steps([ev(1, 'thinking', { summary: 'comparing the two sources' })], { initial: true });
await tick(10);
assert.ok(sheet().querySelector('[data-watch="stop"]'), 'manca Fermala');
frame({ event: 'subagent_status', chat_id: 'project:orto', running: [],
        recent: [worker({ state: 'completed' })] });
await tick(10);
assert.ok(sheet().open, 'il cassetto si chiude sotto gli occhi');
assert.equal(sheet().querySelector('[data-watch="stop"]'), null);
assert.match(sheet().textContent, new RegExp(W.watch.ended));
assert.match(rows().join(' '), /comparing the two sources/);
assert.equal(sheet().querySelector('.home-watch-step.is-now'), null, 'ha finito, ma un passo e ancora acceso');
""")


def test_the_stop_key_opens_the_same_sheet_as_the_bubble() -> None:
    run_home(_HEAD + """
await working();
key(W.watch.key).click();
await tick(10);
sheet().querySelector('[data-watch="stop"]').click();
await tick(10);
assert.ok($('home-work-sheet').open, 'Fermala non apre il suo foglio');
""")
