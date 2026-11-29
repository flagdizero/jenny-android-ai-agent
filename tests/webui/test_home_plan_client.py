"""Il piano a lista nella casa vera: tasto, scheda, fogli, lucchetto, bollino.

Il piano lo muove il codice del gateway; la casa ne mostra lo stato e manda i
tocchi dell'utente come RPC ``plan.*``. Qui si fissa il contratto fra le due
parti, col gateway finto: che il tasto Piano viaggi nel messaggio e resti
acceso finche' il gateway pianifica, che Approva mandi la versione vista e i
passi tolti,
che un ``conflict`` rilegga invece di insistere, che in corsa la chat sia
spenta e il quaderno chiuso, e che il ritorno indietro mandi i gruppi tenuti.
"""

from __future__ import annotations

from support.home_dom import requires_jsdom, run_home
from support.js_harness import ASSETS

pytestmark = requires_jsdom

_HEAD = """
import assert from 'node:assert/strict';
import { boot, tick, until, frame, sent, rpcAnswers, rpcFailed, toasts, locales, routes, thread as shown, $ } from './boot.mjs';
const P = locales.en.home.plan;
const step = (id, title, over = {}) => ({ id, title, detail: `detail of ${title}`, kind: 'research',
  status: 'pending', tag: null, started_at: null, ended_at: null, note: null, ...over });
const plan = (over = {}) => ({
  id: 'p1', notebook: 'orto', session_key: 'project:orto', version: 1, status: 'proposed',
  title: 'Rebuild the wiki',
  steps: [step('s1', 'Search maple'), step('s2', 'Throw away old pages', { kind: 'delete' }),
    step('s3', 'Check links', { kind: 'check', tag: 'new' })],
  dropped: [], photos: { start: null, end: null, before_rollback: null, after_rollback: null },
  blocked: null, history: [], created_at: '2026-10-23T10:00:00Z', updated_at: '2026-10-23T10:00:00Z',
  done: 0, total: 3, current_step_id: null, can_rollback: false, can_undo_rollback: false, ...over,
});
let current = null;
/* La pianificazione del gateway (`plan.get` → `drafting`): c'e' anche senza un piano. */
let drafting = null;
const DRAFTING = { since: '2026-10-23T10:00:00Z', revise: null, reads: 0 };
rpcAnswers['plan.get'] = () => ({ ok: true, plan: current, drafting });
let open = [];
rpcAnswers['plan.list'] = () => ({ ok: true, plans: open });
/* Nel filo, al suo posto: non piu' nel posto vivo, dove stava fino al 26/10. */
const card = () => document.querySelector('#home-thread > .home-plan');
const rpcs = (m) => sent.filter((x) => x.type === 'rpc' && x.method === m);
const messages = () => sent.filter((x) => x.type === 'message');
const text = (node) => node.textContent.replace(/\\s+/g, ' ').trim();
const action = (name) => card().querySelector(`[data-plan-action="${name}"]`);
const sheet = () => $('home-plan-sheet');
const row = (name) => sheet().querySelector(`[data-plan-action="${name}"]`);
const app = await boot();
const toNotebook = async () => {
  await app.switchConversation('project:orto');
  await tick(40);
};
"""


_VENDOR = ASSETS / "vendor"
# DOMPurify e marked veri: senza, `md()` esce col testo scappato e i backtick restano.
_MARKDOWN_BOOT = f"""
import {{ createRequire }} from 'node:module';
const require = createRequire(import.meta.url);
globalThis.DOMPurify = require({str(_VENDOR / "dompurify@3" / "purify.min.js")!r})(window);
window.DOMPurify = globalThis.DOMPurify;
globalThis.marked = require({str(_VENDOR / "marked@15.0.7" / "marked.min.js")!r});
window.marked = globalThis.marked;
"""


def test_the_plan_toggle_travels_in_the_message() -> None:
    run_home(_HEAD + """
await tick(30);
const toggle = document.querySelector('.home-plan-toggle');
assert.ok(toggle, 'il tasto c\\'e\\'');
assert.equal(toggle.hidden, true, 'nella chat di sempre il tasto non c\\'e\\'');
await toNotebook();
assert.equal(toggle.hidden, false, 'nella chat di un quaderno si');
// Spento: il messaggio parte normale.
$('home-input').value = 'hello';
$('home-send').click();
assert.equal(messages().at(-1).plan, undefined);
toggle.click();
assert.ok(document.querySelector('.home-field').classList.contains('is-plan'));
assert.equal($('home-input').placeholder, P.placeholder);
assert.match(text(document.querySelector('.home-plan-hint')), /touches nothing/);
$('home-input').value = 'rebuild the wiki';
$('home-send').click();
const msg = messages().at(-1);
assert.equal(msg.content, 'rebuild the wiki');
assert.equal(msg.plan, true);
assert.equal(msg.plan_revise, undefined, 'senza Rivedi non c\\'e\\' revisione');
// Partito il messaggio il tasto resta acceso: la pianificazione e' una
// conversazione, e finisce con la proposta.
assert.equal(toggle.getAttribute('aria-pressed'), 'true', 'dopo l\\'invio il tasto resta acceso');
// Una rilettura prima che il gateway cominci («niente») non lo spegne.
frame({ event: 'plan_changed', notebook: 'orto', plan_id: '' });
await tick(40);
assert.equal(toggle.getAttribute('aria-pressed'), 'true');
// Il gateway pianifica: il campo dice a chi rispondi, e c'e' l'uscita.
drafting = { ...DRAFTING };
frame({ event: 'plan_changed', notebook: 'orto', plan_id: '' });
await tick(40);
assert.equal($('home-input').placeholder, P.placeholderDrafting);
assert.match(text(document.querySelector('.home-plan-hint')), /touches nothing/, 'la riga resta');
assert.equal(text(document.querySelector('[data-plan-action="cancel-drafting"]')), P.cancelDrafting);
assert.equal(toggle.getAttribute('aria-label'), P.toggleDrafting);
// Jenny fa una domanda, tu rispondi: e' ancora pianificazione.
$('home-input').value = 'keep the camellia';
$('home-send').click();
assert.equal(messages().at(-1).plan, true, 'la risposta resta in sola lettura');
assert.equal(toggle.getAttribute('aria-pressed'), 'true');
// La proposta chiude la pianificazione: il tasto si spegne da solo.
drafting = null;
current = plan();
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(toggle.getAttribute('aria-pressed'), 'false', 'finita la pianificazione il tasto e\\' spento');
assert.equal(document.querySelector('.home-field').classList.contains('is-plan'), false);
assert.notEqual($('home-input').placeholder, P.placeholder);
assert.notEqual($('home-input').placeholder, P.placeholderDrafting);
assert.equal(document.querySelector('.home-plan-hint').hidden, true);
$('home-input').value = 'and how long will it take?';
$('home-send').click();
assert.equal(messages().at(-1).plan, undefined, 'la domanda dopo e\\' chiacchiera, non un piano');
// Chi manda senza il composer non porta il tasto: `/stop` non diventa un piano,
// e non spegne il tasto acceso per il messaggio vero.
toggle.click();
$('home-input').value = '/stop';
$('home-send').click();
assert.equal(messages().at(-1).content, '/stop');
assert.equal(messages().at(-1).plan, undefined, '/stop non e\\' un turno di pianificazione');
assert.equal(toggle.getAttribute('aria-pressed'), 'true', '/stop non consuma il tasto');
$('home-input').value = 'now plan it';
$('home-send').click();
assert.equal(messages().at(-1).plan, true);
// Spento subito dopo l'invio, prima che arrivi il `plan_changed`: il gateway
// forse pianifica gia', quindi glielo si dice (e la rilettura non lo riaccende).
rpcAnswers['plan.cancel_drafting'] = () => ({ ok: true, cancelled: false });
toggle.click();
await tick(40);
assert.equal(rpcs('plan.cancel_drafting').length, 1);
assert.equal(toggle.getAttribute('aria-pressed'), 'false');
// Acceso e rispento senza aver mandato niente: non c'e' niente da annullare.
toggle.click();
toggle.click();
assert.equal(rpcs('plan.cancel_drafting').length, 1);
// Cambiando conversazione il tasto torna spento.
toggle.click();
await app.switchConversation('unified:default');
await tick(30);
await toNotebook();
assert.equal(document.querySelector('.home-field').classList.contains('is-plan'), false);
""")


def test_drafting_is_cancelled_from_the_hint_or_the_toggle() -> None:
    run_home(_HEAD + """
// Rientrando in un quaderno dove Jenny pianifica (o dopo un riavvio), il
// tasto si riaccende da solo: lo stato e' del gateway.
drafting = { ...DRAFTING, reads: 3 };
await toNotebook();
const toggle = document.querySelector('.home-plan-toggle');
assert.equal(toggle.getAttribute('aria-pressed'), 'true');
assert.equal($('home-input').placeholder, P.placeholderDrafting);
rpcAnswers['plan.cancel_drafting'] = () => { drafting = null; return { ok: true, cancelled: true }; };
document.querySelector('[data-plan-action="cancel-drafting"]').click();
await tick(40);
assert.deepEqual(rpcs('plan.cancel_drafting')[0].params, { place: 'nb:orto' });
assert.equal(toggle.getAttribute('aria-pressed'), 'false');
assert.equal(document.querySelector('.home-plan-hint').hidden, true);
// Spegnere il tasto mentre pianifica e' annullare.
drafting = { ...DRAFTING };
frame({ event: 'plan_changed', notebook: 'orto', plan_id: '' });
await tick(40);
assert.equal(toggle.getAttribute('aria-pressed'), 'true');
toggle.click();
await tick(40);
assert.equal(rpcs('plan.cancel_drafting').length, 2);
assert.equal(toggle.getAttribute('aria-pressed'), 'false');
// Un annullamento rifiutato lo dice, e il tasto resta com'e' il gateway.
drafting = { ...DRAFTING };
frame({ event: 'plan_changed', notebook: 'orto', plan_id: '' });
await tick(40);
rpcAnswers['plan.cancel_drafting'] = () => rpcFailed('unavailable', 'x');
toggle.click();
await tick(40);
assert.ok(toasts().includes(P.error.failed), toasts());
assert.equal(toggle.getAttribute('aria-pressed'), 'true');
""")


def test_a_proposal_ends_planning_even_if_its_start_was_never_seen() -> None:
    run_home(_HEAD + """
await toNotebook();
const toggle = document.querySelector('.home-plan-toggle');
toggle.click();
$('home-input').value = 'rebuild the wiki';
$('home-send').click();
// L'inizio della pianificazione si perde: arriva direttamente la proposta.
current = plan();
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(toggle.getAttribute('aria-pressed'), 'false', 'una proposta nuova chiude il tasto');
// Riacceso sopra quella proposta, la stessa proposta non lo spegne.
toggle.click();
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(toggle.getAttribute('aria-pressed'), 'true');
// Una versione nuova si'.
current = plan({ version: 2 });
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(toggle.getAttribute('aria-pressed'), 'false');
""")


def test_revise_during_a_plain_drafting_still_reaches_the_gateway() -> None:
    run_home(_HEAD + """
current = plan();
drafting = { ...DRAFTING };
await toNotebook();
// Jenny pianifica senza revisione, e tu tocchi Rivedi sulla proposta di prima.
action('revise').click();
$('home-input').value = 'drop step 2';
$('home-send').click();
assert.equal(messages().at(-1).plan, true);
assert.equal(messages().at(-1).plan_revise, 'p1', 'la revisione va al gateway che non la sa');
drafting = { ...DRAFTING, revise: 'p1' };
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
$('home-input').value = 'and keep the photos';
$('home-send').click();
assert.equal(messages().at(-1).plan, true);
assert.equal(messages().at(-1).plan_revise, undefined, 'quando la sa, non si ripete');
""")


def test_a_proposed_plan_cuts_steps_and_approves_what_it_showed() -> None:
    run_home(_HEAD + """
current = plan({ version: 2 });
await toNotebook();
assert.ok(card(), 'la scheda compare nel posto vivo');
assert.match(text(card()), /Rebuild the wiki/);
assert.match(text(card()), new RegExp(P.tag.trash), 'un passo che cancella porta il cestino');
assert.match(text(card()), new RegExp(P.tag.new), 'il tag della versione nuova');
assert.match(text(card()), new RegExp(P.startWord), 'il punto di partenza e\\' una riga, non un passo');
assert.equal(card().querySelectorAll('.home-plan-item').length, 3);
// Tolgo il passo 2: barrato, e l'Approva conta i passi rimasti.
card().querySelector('[data-step-id="s2"] .home-plan-box').click();
assert.ok(card().querySelector('[data-step-id="s2"]').classList.contains('is-off'));
assert.equal(text(action('approve')), P.approveSome.replace('{count}', '2'));
rpcAnswers['plan.approve'] = () => ({ ok: true });
action('approve').click();
await tick(30);
assert.deepEqual(rpcs('plan.approve')[0].params, { id: 'p1', version: 2, cut: ['s2'] });
""")


def test_a_conflict_says_so_and_rereads_the_new_version() -> None:
    run_home(_HEAD + """
current = plan();
await toNotebook();
card().querySelector('[data-step-id="s1"] .home-plan-box').click();
rpcAnswers['plan.approve'] = () => { current = plan({ version: 3 }); return rpcFailed('conflict', 'newer'); };
action('approve').click();
// Si aspetta l'effetto, non un tempo. Dopo il tocco i giri sono due: il rifiuto
// di `plan.approve`, poi la risposta alla rilettura (`plan.get`). Sotto carico
// i 40 ms di un `tick` scadevano mentre node era fermo, e il suo timer partiva
// nello stesso giro del rifiuto, prima della seconda risposta: l'avviso c'era
// gia', la scheda mostrava ancora la v1 (rosso sulla CI l'11/11/2026).
await until(() => { assert.match(text(card().querySelector('.home-plan-ver')), /v3/); return true; });
assert.ok(toasts().includes(P.error.conflict), toasts());
assert.equal(card().querySelectorAll('.is-off').length, 0, 'la versione nuova ha la sua lista');
assert.equal(text(action('approve')), P.approve);
""")


def test_revise_marks_the_next_message_with_the_plan_id() -> None:
    run_home(_HEAD + """
current = plan();
await toNotebook();
action('revise').click();
assert.ok(card().classList.contains('is-review'));
assert.equal(action('approve'), null, 'in revisione la scheda aspetta il messaggio');
assert.match(text(document.querySelector('.home-plan-hint')), /revising plan v1/);
$('home-input').value = 'leave the substrate alone';
$('home-send').click();
await tick(10);
const msg = messages().at(-1);
assert.equal(msg.plan, true);
assert.equal(msg.plan_revise, 'p1');
// Il gateway rivede: la scheda resta in revisione, e la revisione la ricorda
// lui, quindi il messaggio dopo non la ripete.
drafting = { ...DRAFTING, revise: 'p1' };
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.ok(card().classList.contains('is-review'), 'in revisione finche\\' Jenny rivede');
$('home-input').value = 'and one more thing';
$('home-send').click();
assert.equal(messages().at(-1).plan, true);
assert.equal(messages().at(-1).plan_revise, undefined);
// La versione nuova chiude la pianificazione.
drafting = null;
current = plan({ version: 2 });
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(card().classList.contains('is-review'), false);
assert.ok(action('approve'));
$('home-input').value = 'thanks';
$('home-send').click();
assert.equal(messages().at(-1).plan, undefined, 'dopo la revisione il messaggio dopo e\\' normale');
assert.equal(document.querySelector('.home-plan-toggle').getAttribute('aria-pressed'), 'false');
""")


def test_a_running_plan_ticks_and_turns_the_composer_off() -> None:
    run_home(_HEAD + """
current = plan({ status: 'running', version: 2, done: 1, total: 3, current_step_id: 's2',
  history: [{ at: '2026-10-23T10:58:00Z', event: 'approved', version: 2 }],
  steps: [step('s1', 'Search maple', { status: 'done', ended_at: '2026-10-23T11:09:00Z', note: '12 sources' }),
    step('s2', 'Throw away old pages', { kind: 'delete', status: 'now', started_at: new Date().toISOString() }),
    step('s3', 'Check links', { kind: 'check' })] });
open = [{ id: 'p1', notebook: 'orto', status: 'running', title: 'Rebuild the wiki', done: 1, total: 3 }];
await toNotebook();
assert.ok(card().classList.contains('is-running'));
assert.ok(card().querySelector('[data-step-id="s1"]').classList.contains('is-done'));
assert.match(text(card().querySelector('[data-step-id="s1"]')), /12 sources/);
assert.ok(card().querySelector('[data-step-id="s2"]').classList.contains('is-now'));
assert.match(text(card().querySelector('.home-plan-ver')), /2 of 3/);
assert.equal(card().querySelectorAll('.home-work-seg.is-past').length, 1);
// In corsa: solo Pausa e Ferma, e la chat e' spenta.
assert.deepEqual([...card().querySelectorAll('[data-plan-action]')].map((b) => b.dataset.planAction),
  ['pause', 'stop']);
assert.equal($('home-input').disabled, true);
assert.equal($('home-send').disabled, true);
assert.equal(document.querySelector('.home-plan-toggle').hidden, true);
assert.match(text(document.querySelector('.home-plan-hint')), /Pause to talk/);
// Il passo dopo: un frame, una rilettura.
current = { ...current, done: 2, current_step_id: 's3', steps: [current.steps[0],
  { ...current.steps[1], status: 'done', ended_at: '2026-10-23T11:20:00Z' },
  { ...current.steps[2], status: 'now', started_at: new Date().toISOString() }] };
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.ok(card().querySelector('[data-step-id="s2"]').classList.contains('is-done'));
assert.ok(card().querySelector('[data-step-id="s3"]').classList.contains('is-now'));
rpcAnswers['plan.pause'] = () => ({ ok: true });
action('pause').click();
await tick(30);
assert.deepEqual(rpcs('plan.pause')[0].params, { id: 'p1' });
// In pausa la chat si riaccende.
current = { ...current, status: 'paused' };
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal($('home-input').disabled, false);
assert.ok(action('resume'));
""")


def test_a_running_plan_stays_in_the_thread_and_jenny_writes_below() -> None:
    """Fino al 26/10 un piano vivo stava nel posto vivo in fondo, e i resoconti di
    Jenny gli finivano sopra: sul Titan la scheda di un piano fermo e' piu' alta
    dello schermo, e venti messaggi non si sono visti. Ora resta nel filo, dove e'
    stato approvato, e quel che arriva dopo gli va sotto — anche finito."""
    run_home(_HEAD + """
const approved = new Date(Date.now() - 60000).toISOString();
current = plan({ status: 'running', done: 1, total: 3, current_step_id: 's2',
  history: [{ at: '2026-10-23T10:00:00Z', event: 'proposed', version: 1 },
            { at: approved, event: 'approved', from: 'proposed', version: 1 }],
  steps: [step('s1', 'A', { status: 'done' }),
    step('s2', 'B', { status: 'now', started_at: new Date().toISOString() }), step('s3', 'C')] });
open = [{ id: 'p1', notebook: 'orto', status: 'running', title: 'Rebuild the wiki', done: 1, total: 3 }];
await toNotebook();
const thread = document.getElementById('home-thread');
const live = thread.querySelector(':scope > .home-live');
assert.equal(card().parentNode, thread, 'in corsa: nel filo, non nel posto vivo');
assert.equal(card().nextElementSibling, live, 'appena approvato: in fondo');
// Jenny scrive il resoconto del passo: va sotto la scheda.
frame({ event: 'delta', chat_id: 'project:orto', turn_id: 't9', text: 'Step 2 closed: three pages' });
await tick(20);
const jenny = [...thread.querySelectorAll(':scope > .home-msg-jenny')].at(-1);
assert.match(text(jenny), /Step 2 closed/);
assert.ok(card().compareDocumentPosition(jenny) & Node.DOCUMENT_POSITION_FOLLOWING,
  'il resoconto sta dopo la scheda');
// Il piano si muove (un frame, una rilettura): la scheda non scavalca il messaggio.
current = { ...current, done: 2, current_step_id: 's3' };
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.ok(card().compareDocumentPosition(jenny) & Node.DOCUMENT_POSITION_FOLLOWING);
// Finisce: resta dov'e', e un messaggio dopo gli va sotto.
current = { ...current, status: 'done', done: 3, current_step_id: null,
  updated_at: new Date(Date.now() - 1000).toISOString(),
  steps: current.steps.map((s) => ({ ...s, status: 'done' })) };
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(card().parentNode, thread, 'finito: nel filo');
$('home-input').value = 'che bel lavorone';
$('home-send').click();
await tick(20);
const mine = [...thread.querySelectorAll(':scope > .home-msg-user')].at(-1);
assert.match(text(mine), /che bel lavorone/);
assert.ok(card().compareDocumentPosition(mine) & Node.DOCUMENT_POSITION_FOLLOWING,
  'il messaggio nuovo sta dopo la scheda');
""")


def test_a_finished_plan_waits_for_the_page_it_ended_in() -> None:
    """Un piano finito giorni fa non sale in cima alla pagina a schermo, e non
    scende in fondo a una chat azzerata da ``/new``: aspetta la pagina in cui e'
    finito. Sul Titan (25/11/2026) dopo un ``/new`` in un quaderno la scheda di
    un piano chiuso riempiva lo schermo, e a ogni pagina caricata compariva in
    cima per un attimo."""
    run_home(_HEAD + """
import { threads, hooks } from './boot.mjs';
const ended = Date.parse('2026-10-23T12:00:00Z');
current = plan({ status: 'done', done: 3, total: 3, updated_at: '2026-10-23T12:00:00Z',
  steps: [step('s1', 'A', { status: 'done' }), step('s2', 'B', { status: 'done' }),
    step('s3', 'C', { status: 'done' })] });
open = [];
// La pagina a schermo e' tutta di dopo, e sopra c'e' altra storia.
threads['project:orto'] = {
  messages: [{ role: 'user', content: 'oggi', sentAt: ended + 5000 },
    { role: 'assistant', content: 'eccomi', turnId: 't2', sentAt: ended + 6000 }],
  page: { before_cursor: 'c1', has_more_before: true },
};
// La pagina prima: quella in cui il piano e' finito, ed e' l'ultima.
hooks.fetch = (u) => (u.pathname.endsWith('/webui-thread') && u.searchParams.get('before') === 'c1'
  ? { ok: true, status: 200, text: async () => '', json: async () => ({
      messages: [{ role: 'user', content: 'fai il piano', sentAt: ended - 9000 },
        { role: 'assistant', content: 'fatto', turnId: 't1', sentAt: ended - 1000 }],
      page: { before_cursor: null, has_more_before: false } }) }
  : undefined);
await toNotebook();
const thread = document.getElementById('home-thread');
assert.equal(thread.querySelectorAll(':scope > .home-msg').length, 2);
assert.equal(card(), null, 'il suo posto non sta a schermo: niente scheda');
// Il piano si rilegge: resta fuori.
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(card(), null);
// Arriva la sua pagina: entra fra il messaggio di prima e quello di dopo.
await app.chat.pager.loadMore();
await tick(20);
const msgs = [...thread.querySelectorAll(':scope > .home-msg')];
assert.equal(msgs.length, 4);
assert.ok(card(), 'con la sua pagina la scheda entra');
assert.equal(card().previousElementSibling, msgs[1], 'dopo gli ultimi messaggi di prima');
assert.equal(card().nextElementSibling, msgs[2], 'prima del primo di dopo');
""")


def test_a_finished_plan_shows_when_nothing_older_is_left() -> None:
    """Senza altra storia sopra non c'e' una pagina da aspettare: la scheda si
    vede, in cima a quel che c'e' (o da sola, in un filo vuoto)."""
    run_home(_HEAD + """
import { threads } from './boot.mjs';
const ended = Date.parse('2026-10-23T12:00:00Z');
current = plan({ status: 'done', done: 3, total: 3, updated_at: '2026-10-23T12:00:00Z' });
open = [];
threads['project:orto'] = {
  messages: [{ role: 'user', content: 'oggi', sentAt: ended + 5000 }],
  page: { before_cursor: null, has_more_before: false },
};
await toNotebook();
const thread = document.getElementById('home-thread');
assert.ok(card(), 'niente sopra: la scheda si vede');
assert.equal(card().nextElementSibling, thread.querySelector(':scope > .home-msg'));
""")


def test_a_plan_without_a_time_goes_to_the_bottom_not_the_top() -> None:
    """Senza un'ora nella storia non si sa dove ancorarla: in fondo, mai in cima."""
    run_home(_HEAD + """
current = plan({ status: 'proposed', history: [], created_at: '' });
await toNotebook();
frame({ event: 'delta', chat_id: 'project:orto', turn_id: 't9', text: 'Here is the plan' });
await tick(20);
current = { ...current, version: 2 };
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
const thread = document.getElementById('home-thread');
assert.equal(card().nextElementSibling, thread.querySelector(':scope > .home-live'));
""")


def test_the_question_is_markdown_whole_and_the_strip_says_it_plain() -> None:
    """La domanda era testo crudo: gli asterischi di `**` si vedevano. E' markdown,
    come il resto della scheda; la striscia ne dice la prima riga, pulita."""
    run_home(_MARKDOWN_BOOT + _HEAD + """
const question = '**Delete the 69 old pages**, camellia included?\\n\\n'
  + '1. Keep `raw/notes` as it is\\n2. And the phrase about 2.8 m: drop it or keep it?';
current = plan({ status: 'blocked', done: 6, total: 8, current_step_id: 's2',
  steps: [step('s1', 'A', { status: 'done' }), step('s2', 'B', { status: 'blocked' }), step('s3', 'C')],
  blocked: { step: 's2', question, reason: 'question', kind: 'question', drafts: [] } });
open = [{ id: 'p1', notebook: 'orto', status: 'blocked', title: 'Rebuild the wiki', done: 1, total: 3 }];
await toNotebook();
const box = card().querySelector('.home-plan-question');
assert.equal(box.querySelector('strong').textContent, 'Delete the 69 old pages');
assert.ok(!text(box).includes('**'), text(box));
assert.equal(box.querySelectorAll('li').length, 2, 'la seconda domanda c\\'e\\'');
assert.match(text(box), /2\\.8 m/);
// La striscia: fuori vista, la prima riga senza markdown.
{
  const p = app.plan;
  p.cardOutOfView = () => true;
  p._cardAbove = () => true;
  p._syncStrip();
  const strip = document.querySelector('.home-plan-strip');
  assert.equal(strip.hidden, false);
  assert.match(text(strip), /Delete the 69 old pages, camellia included\\?/);
  assert.ok(!text(strip).includes('**'));
  assert.ok(strip.querySelector('.home-plan-strip-btn .ti-arrow-up'), 'la scheda e\\' sopra');
}
""")


def test_a_long_question_opens_with_show_all() -> None:
    """Una domanda lunga si chiude su dieci righe con «Mostra tutto»: se ci sta lo
    dice la misura, e l'apertura sopravvive ai ridisegni."""
    run_home(_HEAD + """
// jsdom non misura: la domanda «non ci sta» finche' e' chiusa.
Object.defineProperty(window.HTMLElement.prototype, 'clientHeight', { configurable: true,
  get() { return this.classList?.contains('home-plan-question') ? 200 : 0; } });
Object.defineProperty(window.HTMLElement.prototype, 'scrollHeight', { configurable: true,
  get() { return this.classList?.contains('home-plan-question') ? 900 : 0; } });
const blocked = (question) => ({ status: 'blocked', current_step_id: 's1',
  steps: [step('s1', 'A', { status: 'blocked' }), step('s2', 'B'), step('s3', 'C')],
  blocked: { step: 's1', question, reason: 'question', kind: 'question', drafts: [] } });
current = plan(blocked('a long question '.repeat(120)));
await toNotebook();
const more = () => card().querySelector('.home-plan-question-more');
const box = () => card().querySelector('.home-plan-question');
assert.equal(more().hidden, false);
assert.equal(more().textContent, P.questionMore);
assert.ok(box().classList.contains('is-clamped') && box().classList.contains('is-cut'));
more().click();
assert.equal(box().classList.contains('is-clamped'), false, 'aperta: intera');
assert.equal(more().textContent, P.questionLess);
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(box().classList.contains('is-clamped'), false, 'il ridisegno la lascia aperta');
more().click();
assert.ok(box().classList.contains('is-clamped'));
// Una domanda che ci sta non ha il tasto.
Object.defineProperty(window.HTMLElement.prototype, 'scrollHeight', { configurable: true,
  get() { return this.classList?.contains('home-plan-question') ? 120 : 0; } });
current = plan({ ...blocked('Which maple?'), version: 2 });
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(more().hidden, true);
assert.equal(box().classList.contains('is-cut'), false);
""")


def test_revision_tags_stay_on_the_proposal_only() -> None:
    """«new / moved / changed» dicono cosa cambia dalla versione di prima: servono a
    decidere sulla proposta, non mentre il piano corre o quando è finito."""
    run_home(_HEAD + """
current = plan({ status: 'running', version: 2, done: 1, total: 3, current_step_id: 's2',
  steps: [step('s1', 'Search maple', { status: 'done', tag: 'changed' }),
    step('s2', 'Throw away old pages', { kind: 'delete', status: 'now', tag: 'moved',
      started_at: new Date().toISOString() }),
    step('s3', 'Check links', { kind: 'check', tag: 'new' })] });
open = [{ id: 'p1', notebook: 'orto', status: 'running', title: 'Rebuild the wiki', done: 1, total: 3 }];
await toNotebook();
assert.equal(card().querySelectorAll('.home-plan-tag.is-new, .home-plan-tag.is-moved, .home-plan-tag.is-changed').length, 0);
assert.match(text(card()), new RegExp(P.tag.trash), 'il cestino resta: dice cosa fa il passo');
current = { ...current, status: 'done', done: 3, current_step_id: null };
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(card().querySelectorAll('.home-plan-tag.is-changed').length, 0, 'nemmeno a fine piano');
""")


def test_the_check_step_shows_the_automatic_check() -> None:
    """Il passo di controllo lo fa il codice: la scheda dice com'è andato, nella
    lingua dell'utente, anche quando il passo si è chiuso senza una nota di Jenny."""
    run_home(_HEAD + """
const done = (over) => step('s3', 'Check', { kind: 'check', status: 'done',
  ended_at: '2026-10-23T12:00:00Z', ...over });
current = plan({ status: 'done', done: 3, steps: [
  step('s1', 'Search maple', { status: 'done' }), step('s2', 'Write', { kind: 'write', status: 'done' }),
  done({ machine_check: { final: true, left: 0, pages: 85 } })] });
open = [];
await toNotebook();
const sub = () => text(card().querySelector('[data-step-id="s3"] .home-plan-sub'));
assert.equal(sub(), P.machineClean.replace('{pages}', '85'));
current = plan({ ...current, steps: [current.steps[0], current.steps[1],
  done({ note: 'Repaired 8 pages', machine_check: { final: true, left: 2, pages: 85,
    left_items: ['wiki/a.md: left to search', 'wiki/a.md: no links', 'wiki/b.md: empty'] } })] });
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(sub(), 'Repaired 8 pages · ' + P.machineLeft.replace('{n}', '2'));
// I fatti persi contano: «tutto a posto» con due fatti persi era quel che si
// leggeva su s22 (26/10, T3). Da soli, insieme a quel che resta, e al singolare.
const check = (machine_check) => {
  current = plan({ ...current, steps: [current.steps[0], current.steps[1], done({ machine_check })] });
  frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
};
check({ final: true, left: 0, pages: 1, lost_left: 2 });
await tick(40);
assert.equal(sub(), P.machineLost.replace('{n}', '2'));
check({ final: true, left: 2, pages: 1, lost_left: 1, left_items: ['wiki/a.md: x', 'wiki/b.md: y'] });
await tick(40);
assert.equal(sub(), P.machineLeft.replace('{n}', '2') + ' · ' + P.lostFactOne);
check({ final: true, left: 0, pages: 1, lost_left: 0 });
await tick(40);
assert.equal(sub(), P.machineCleanOne);
check({ final: true, left: 2, pages: 85, left_items: ['wiki/a.md: left to search', 'wiki/a.md: no links', 'wiki/b.md: empty'] });
await tick(40);
rpcAnswers['plan.step_files'] = () => ({ ok: true, added: [], changed: ['wiki/a.md'], removed: [] });
card().querySelector('[data-step-id="s3"]').click();
await tick(30);
assert.match(text(sheet()), new RegExp(P.machineLeftPages.replace('{pages}', 'wiki/a.md, wiki/b.md')));
""")


def test_a_done_step_shows_what_it_did() -> None:
    run_home(_HEAD + """
current = plan({ status: 'running', done: 1, steps: [
  step('s1', 'Search maple', { status: 'done', ended_at: '2026-10-23T11:09:00Z' }),
  step('s2', 'Write', { kind: 'write', status: 'now' }), step('s3', 'Check', { kind: 'check' })] });
await toNotebook();
rpcAnswers['plan.step_files'] = () => ({ ok: true, added: ['raw/research/maple.md'], changed: [], removed: [] });
card().querySelector('[data-step-id="s1"]').click();
await tick(30);
assert.deepEqual(rpcs('plan.step_files')[0].params, { id: 'p1', step: 's1' });
assert.ok(sheet().open);
assert.match(text(sheet()), /Step 1 · Search maple/);
assert.match(text(sheet()), /raw\\/research\\/maple\\.md/);
// Un passo da fare non si tocca.
card().querySelector('[data-step-id="s3"]').click();
await tick(20);
assert.equal(rpcs('plan.step_files').length, 1);
""")


def test_a_blocked_plan_takes_an_answer() -> None:
    run_home(_HEAD + """
current = plan({ status: 'blocked', done: 1, current_step_id: 's2',
  blocked: { question: 'Sun or half shade?', step: 's2', at: '2026-10-23T11:25:00Z' },
  steps: [step('s1', 'Search', { status: 'done' }), step('s2', 'Compare', { status: 'blocked' }),
    step('s3', 'Write', { kind: 'write' })] });
await toNotebook();
assert.ok(card().classList.contains('is-blocked'));
assert.match(text(card()), /Sun or half shade\\?/);
assert.equal($('home-input').disabled, false, 'bloccata, la chat si riaccende');
const field = card().querySelector('.home-plan-answer');
assert.equal(card().querySelector('.home-plan-answer-send').disabled, true);
field.focus();
field.value = 'my note';
field.dispatchEvent(new Event('input'));
field.setSelectionRange(2, 2);
// Un frame qualunque ridisegna la scheda: la risposta a meta' resta, e resta
// lo stesso campo, col fuoco e il cursore dov'erano (una composizione IME in
// corso vive nel nodo: rifarlo la spezzava).
frame({ event: 'goal_status', status: 'running' });
frame({ event: 'goal_status', status: 'idle' });
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(card().querySelector('.home-plan-answer'), field, 'lo stesso nodo');
assert.equal(document.activeElement, field, 'col fuoco');
assert.equal(field.selectionStart, 2, 'il cursore non salta in fondo');
assert.equal(card().querySelector('.home-plan-answer').value, 'my note');
const send = card().querySelector('.home-plan-answer-send');
assert.equal(send.disabled, false);
rpcAnswers['plan.answer'] = () => ({ ok: true });
send.click();
// La bolla arriva dopo la risposta dell'RPC: si aspetta lei, non 30 ms (su un
// runner carico non bastavano).
await until(() => shown().at(-1) === 'you: my note', { msg: 'la bolla della risposta' });
assert.deepEqual(rpcs('plan.answer')[0].params, { id: 'p1', text: 'my note' });
// La risposta non passa dal registro della chat: la bolla la disegna la casa.
assert.equal(shown().at(-1), 'you: my note');
assert.deepEqual([...card().querySelectorAll('[data-plan-action]')].map((b) => b.dataset.planAction),
  ['stop']);
""")


def test_stop_offers_three_choices() -> None:
    run_home(_HEAD + """
current = plan({ status: 'running', done: 1, steps: [step('s1', 'A', { status: 'done' }),
  step('s2', 'B', { status: 'now' }), step('s3', 'C')] });
await toNotebook();
rpcAnswers['plan.stop'] = () => ({ ok: true });
action('stop').click();
assert.ok(sheet().open);
assert.match(text(sheet()), /1 of 3 steps done/);
row('continue').click();
assert.equal(sheet().open, false);
assert.equal(rpcs('plan.stop').length, 0, 'Continua non fa niente');
action('stop').click();
row('keep').click();
await tick(30);
assert.deepEqual(rpcs('plan.stop')[0].params, { id: 'p1', then: 'keep' });
action('stop').click();
row('back').click();
await tick(30);
assert.deepEqual(rpcs('plan.stop')[1].params, { id: 'p1', then: 'rollback' });
""")


def test_rollback_counts_first_and_keeps_the_groups_you_tick() -> None:
    run_home(_HEAD + """
current = plan({ status: 'done', done: 3, can_rollback: true,
  steps: [step('s1', 'A', { status: 'done' }), step('s2', 'B', { status: 'done' }),
    step('s3', 'C', { status: 'done' })] });
rpcAnswers['plan.changes'] = () => ({ ok: true, added: ['wiki/new.md', 'raw/research/x.md'],
  changed: ['wiki/index.md'], removed: ['wiki/old.md'],
  groups: { 'wiki/new.md': 'pages', 'raw/research/x.md': 'sources', 'wiki/index.md': 'pages',
    'wiki/old.md': 'pages' } });
rpcAnswers['plan.rollback_preview'] = () => ({ ok: true, expect_end: 'B1', report: {
  restored: ['wiki/old.md', 'wiki/index.md'], removed: ['wiki/new.md', 'raw/research/x.md'],
  left: ['wiki/acero.md'], kept: [], already: [], excluded: [],
  counts: { restored: 2, removed: 2, left: 1, kept: 0, already: 0, excluded: 0 },
  group_of: { 'wiki/old.md': 'pages', 'wiki/index.md': 'pages', 'wiki/new.md': 'pages',
    'raw/research/x.md': 'sources', 'wiki/acero.md': 'pages' },
  keepable: ['pages', 'sources'] } });
rpcAnswers['plan.rollback'] = () => ({ ok: true, report: { counts: { restored: 2, removed: 1 } } });
await toNotebook();
await tick(30);
assert.ok(card().classList.contains('is-done'));
const cells = [...card().querySelectorAll('.home-plan-sum b')].map((b) => b.textContent);
assert.deepEqual(cells, ['1', '1', '1', '1'], 'i conti vengono dal confronto delle foto');
action('rollback').click();
await tick(30);
assert.ok(sheet().open);
assert.match(text(sheet()), /2 files come back/);
assert.match(text(sheet()), /2 new files go away/);
assert.match(text(sheet()), /acero/);
const boxes = [...sheet().querySelectorAll('.home-plan-keep input')].map((c) => c.dataset.group);
assert.deepEqual(boxes, ['pages', 'sources']);
const sources = sheet().querySelector('.home-plan-keep input[data-group="sources"]');
sources.checked = true;
sources.dispatchEvent(new Event('change'));
assert.match(text(sheet()), /1 new file goes away/, 'al singolare (s22, 26/10: «1 new files»)');
row('confirm').click();
await tick(40);
assert.deepEqual(rpcs('plan.rollback')[0].params, { id: 'p1', keep: ['sources'], expect_end: 'B1' });
""")


def test_rolled_back_offers_redo_and_undo() -> None:
    run_home(_HEAD + """
current = plan({ status: 'rolled_back', can_undo_rollback: true,
  steps: [step('s1', 'A', { status: 'done' }), step('s2', 'B', { status: 'done' })] });
await toNotebook();
assert.ok(card().querySelector('[data-step-id="s1"]').classList.contains('is-undone'));
rpcAnswers['plan.undo_rollback'] = () => ({ ok: true, report: {} });
action('undo').click();
await tick(30);
assert.deepEqual(rpcs('plan.undo_rollback')[0].params, { id: 'p1' });
action('redo').click();
const msg = messages().at(-1);
assert.equal(msg.plan, true);
assert.match(msg.content, /Rebuild the wiki/);
""")


def test_an_open_plan_locks_the_notebook_for_the_user() -> None:
    run_home(_HEAD + """
routes['/api/board'] = { exists: true, cards: [], notes: [], postits: [], connections: [],
  suggestions: [], since: [], offboard: 0, pages: 0, lastSeen: '', pageOwners: {}, full: false };
routes['/api/page'] = { wiki: 'orto', page: 'a.md', title: 'a', html: '<p>a</p>', raw: 'a' };
rpcAnswers['board.seen'] = () => ({ ok: true });
open = [{ id: 'p1', notebook: 'orto', status: 'proposed', title: 'x', done: 0, total: 3 }];
await toNotebook();
assert.equal(app.view, 'board');
assert.equal($('home-board-lock').hidden, true, 'una proposta non chiude niente');
open = [{ id: 'p1', notebook: 'orto', status: 'running', title: 'x', done: 1, total: 3 }];
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal($('home-board-lock').hidden, false);
assert.equal(text($('home-board-lock')), P.lock);
assert.equal($('home-board-add').hidden, true, 'il + sparisce');
app.board.openNewCard();
assert.ok(toasts().includes(P.lock));
await app.openPage('a.md', 'a');
await tick(30);
assert.equal(app.view, 'reader');
assert.equal($('home-reader-lock').hidden, false);
assert.equal($('home-edit').hidden, true, 'Modifica sparisce');
assert.equal(app.reader.startEdit(), false);
// Finito il piano, si riapre.
open = [];
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal($('home-reader-lock').hidden, true);
assert.equal($('home-edit').hidden, false);
""")


def test_the_notebook_cover_carries_the_plan_badge() -> None:
    run_home(_HEAD + """
open = [{ id: 'p1', notebook: 'orto', status: 'running', title: 'x', done: 2, total: 8 }];
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(30);
await app.who.show();
await tick(30);
const cover = document.querySelector('.home-who-cover[data-name="orto"]');
assert.ok(cover, 'la copertina c\\'e\\'');
const badge = cover.querySelector('.home-plan-badge');
assert.ok(badge);
assert.equal(text(badge), P.badge.replace('{done}', '2').replace('{total}', '8'));
assert.match(cover.getAttribute('aria-label'), /Plan 2\\/8/);
open = [];
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(document.querySelector('.home-who-cover[data-name="orto"] .home-plan-badge'), null);
""")


def test_the_strip_shows_when_the_card_scrolls_away() -> None:
    run_home(_HEAD + """
current = plan({ status: 'running', done: 1, current_step_id: 's2', steps: [
  step('s1', 'A', { status: 'done' }), step('s2', 'Search fig', { status: 'now' }), step('s3', 'C')] });
await toNotebook();
const thread = $('home-thread');
thread.getBoundingClientRect = () => ({ top: 0, bottom: 500, height: 500, left: 0, right: 400, width: 400 });
card().getBoundingClientRect = () => ({ top: 100, bottom: 400, height: 300, left: 0, right: 400, width: 400 });
thread.dispatchEvent(new Event('scroll'));
const strip = () => document.querySelector('#home-chat > .home-plan-strip');
assert.ok(!strip() || strip().hidden, 'la scheda si vede: niente striscia');
card().getBoundingClientRect = () => ({ top: -400, bottom: -20, height: 380, left: 0, right: 400, width: 400 });
thread.dispatchEvent(new Event('scroll'));
assert.equal(strip().hidden, false);
assert.match(text(strip()), /Step 2 · Search fig/);
rpcAnswers['plan.pause'] = () => ({ ok: true });
strip().querySelector('.home-plan-strip-btn').click();
await tick(30);
assert.equal(rpcs('plan.pause').length, 1);
""")


def test_the_card_and_the_strip_say_what_the_step_is_doing() -> None:
    """Sul Titan (26/10) un passo in corso diceva «da 47 min» e basta, e un giro
    di ricerca sembrava un guasto. Ora la sotto-riga dice le mini-me al lavoro
    per il passo (dallo snapshot `subagent_status`, per `plan_step`), il giro di
    ricerca aperto e le lacune ancora aperte; la striscia ripete la stessa riga."""
    run_home(_HEAD + """
const helper = (id, plan_step, over = {}) => ({ task_id: id, lineage_id: `L${id}`, label: `editor ${id}`,
  state: 'running', elapsed_s: 30, idle_s: 1, plan_id: 'p1', plan_step, ...over });
current = plan({ status: 'running', done: 1, total: 3, current_step_id: 's2', rounds_max: 2,
  research_rounds: 1, rounds_left: 1,
  steps: [step('s1', 'A', { status: 'done' }),
    step('s2', 'Write oregano', { kind: 'write', status: 'now', started_at: new Date().toISOString(),
      research_round: 1, gaps_open: 2 }),
    step('s3', 'Check', { kind: 'check' })] });
await toNotebook();
const sub = () => text(card().querySelector('[data-step-id="s2"] .home-plan-sub'));
// Senza mini-me: il giro e le lacune, dal piano.
assert.equal(sub(), [P.nowJustStarted, P.doing.round.replace('{n}', '1').replace('{total}', '2'),
  P.doing.gaps.replace('{count}', '2')].join(' · '));
// Lo snapshot: tre per questo passo, una di un altro passo, una senza passo.
frame({ event: 'subagent_status', chat_id: 'project:orto', recent: [],
  running: [helper('t1', 's2'), helper('t2', 's2'), helper('t3', 's2'), helper('t4', 's1'),
    helper('t5', null, { plan_id: null })] });
await tick(20);
assert.equal(sub(), [P.nowJustStarted, P.doing.helpers.replace('{count}', '3'),
  P.doing.round.replace('{n}', '1').replace('{total}', '2'), P.doing.gaps.replace('{count}', '2')].join(' · '));
// La striscia, quando la scheda e' fuori vista, dice la stessa riga.
const thread = $('home-thread');
thread.getBoundingClientRect = () => ({ top: 0, bottom: 500, height: 500, left: 0, right: 400, width: 400 });
card().getBoundingClientRect = () => ({ top: -400, bottom: -20, height: 380, left: 0, right: 400, width: 400 });
thread.dispatchEvent(new Event('scroll'));
const strip = document.querySelector('#home-chat > .home-plan-strip');
assert.equal(strip.hidden, false);
assert.match(text(strip), /Step 2 · Write oregano · 3 mini-mes · research round 1 of 2 · 2 gaps open/);
// Una mini-me sola, una lacuna sola: al singolare. Il piano cambia con un frame suo.
current = { ...current, steps: [current.steps[0], { ...current.steps[1], gaps_open: 1 }, current.steps[2]] };
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
frame({ event: 'subagent_status', chat_id: 'project:orto', recent: [], running: [helper('t1', 's2')] });
await tick(20);
assert.equal(sub(), [P.nowJustStarted, P.doing.helperOne,
  P.doing.round.replace('{n}', '1').replace('{total}', '2'), P.doing.gapOne].join(' · '));
// Finite le mini-me e colmate le lacune: resta il giro, che il passo ha aperto.
current = { ...current, steps: [current.steps[0], { ...current.steps[1], gaps_open: 0 }, current.steps[2]] };
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
frame({ event: 'subagent_status', chat_id: 'project:orto', recent: [], running: [] });
await tick(20);
assert.equal(sub(), [P.nowJustStarted, P.doing.round.replace('{n}', '1').replace('{total}', '2')].join(' · '));
// Un passo senza niente da dire: solo il tempo, come prima.
current = { ...current, done: 2, current_step_id: 's3', steps: [current.steps[0],
  { ...current.steps[1], status: 'done', ended_at: new Date().toISOString() },
  { ...current.steps[2], status: 'now', started_at: new Date().toISOString(), research_round: null, gaps_open: 0 }] };
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(text(card().querySelector('[data-step-id="s3"] .home-plan-sub')), P.nowJustStarted);
""")


def test_a_closed_plan_counts_what_is_left_to_look_up() -> None:
    """A piano chiuso la scheda dice quante cose sono rimaste da cercare (la somma
    dei `gaps_listed` dei passi) e dove sta la lista; il passo che le ha lasciate
    lo dice nella sua riga. Sulla prova del 26/10 Jenny non l'ha nominata in chat."""
    run_home(_HEAD + """
const ended = '2026-10-23T12:00:00Z';
current = plan({ status: 'done', done: 3, total: 3, updated_at: ended, steps: [
  step('s1', 'Write oregano', { kind: 'write', status: 'done', ended_at: ended, note: 'written',
    gaps_listed: 3 }),
  step('s2', 'Write parsley', { kind: 'write', status: 'done', ended_at: ended, gaps_listed: 0 }),
  step('s3', 'Check', { kind: 'check', status: 'done', ended_at: ended, gaps_listed: 1 })] });
open = [];
await toNotebook();
const note = () => card().querySelector('.home-plan-gaps');
assert.ok(note(), 'la riga delle lacune c\\'e\\'');
assert.equal(text(note()), P.gapsNote.replace('{count}', '4').replace('{bold}', 'raw/notes/open-gaps.md'));
assert.equal(note().querySelector('b').textContent, 'raw/notes/open-gaps.md');
assert.equal(text(card().querySelector('[data-step-id="s1"] .home-plan-sub')),
  'written · ' + P.gapsListed.replace('{count}', '3'));
assert.equal(card().querySelector('[data-step-id="s2"] .home-plan-sub'), null, 'niente da dire: niente riga');
// Una sola: al singolare. Nessuna: niente riga.
current = plan({ ...current, steps: current.steps.map((s) => ({ ...s, gaps_listed: s.id === 's3' ? 1 : 0 })) });
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(text(note()), P.gapsNoteOne.replace('{bold}', 'raw/notes/open-gaps.md'));
assert.equal(text(card().querySelector('[data-step-id="s3"] .home-plan-sub')), P.gapsListedOne);
// Non la stessa parola del chip «N da cercare» di un passo di ricerca (s22, T1).
assert.notEqual(P.gapsListed, P.tag.covers);
current = plan({ ...current, steps: current.steps.map((s) => ({ ...s, gaps_listed: 0 })) });
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(note(), null);
""")


def test_the_full_plan_is_a_read_only_sheet() -> None:
    run_home(_HEAD + """
current = plan();
await toNotebook();
rpcAnswers['plan.full'] = () => ({ ok: true, title: 'Rebuild the wiki', steps: current.steps });
card().querySelector('.home-plan-open').click();
await tick(30);
assert.ok(sheet().open);
assert.match(text(sheet()), /detail of Search maple/);
assert.equal(sheet().querySelector('textarea, [contenteditable]'), null, 'si legge e basta');
""")


def test_approve_waits_for_the_turn_and_retries_once_after_busy() -> None:
    run_home(_HEAD + """
current = plan();
await toNotebook();
frame({ event: 'goal_status', status: 'running' });
await tick(10);
assert.equal(action('approve').disabled, true, 'mentre Jenny scrive il piano, Approva aspetta');
frame({ event: 'goal_status', status: 'idle' });
await tick(10);
assert.equal(action('approve').disabled, false);
let calls = 0;
rpcAnswers['plan.approve'] = () => (++calls === 1 ? rpcFailed('busy', 'turn') : { ok: true });
action('approve').click();
await tick(30);
assert.ok(toasts().includes(P.waitTurn), toasts());
assert.equal(calls, 1);
frame({ event: 'goal_status', status: 'running' });
frame({ event: 'goal_status', status: 'idle' });
await tick(40);
assert.equal(calls, 2, 'a fine turno si rifa una volta');
assert.deepEqual(rpcs('plan.approve')[1].params, rpcs('plan.approve')[0].params);
frame({ event: 'goal_status', status: 'running' });
frame({ event: 'goal_status', status: 'idle' });
await tick(40);
assert.equal(calls, 2, 'una volta sola');
""")


def test_stop_and_go_back_says_when_the_rollback_was_refused() -> None:
    run_home(_HEAD + """
current = plan({ status: 'running', done: 1, steps: [step('s1', 'A', { status: 'done' }),
  step('s2', 'B', { status: 'now' }), step('s3', 'C')] });
await toNotebook();
rpcAnswers['plan.stop'] = () => {
  current = { ...current, status: 'stopped' };
  return { ok: true, rollback_error: { code: 'conflict', message: 'changed' } };
};
action('stop').click();
row('back').click();
// Si aspetta la nota, non un tempo: fra il tocco e la nota ci sono la risposta
// di `plan.stop` e la rilettura del piano (rosso sulla CI il 27/11/2026).
await until(() => {
  assert.equal(text(card().querySelector('.home-plan-note.is-error')), P.stopRollbackConflict);
  return true;
});
assert.ok(card().classList.contains('is-stopped'));
""")


def test_a_failed_read_keeps_the_running_plan_and_retries() -> None:
    run_home(_HEAD + """
app.plan.retryDelay = 0;
current = plan({ status: 'running', done: 1, current_step_id: 's2', steps: [
  step('s1', 'A', { status: 'done' }), step('s2', 'B', { status: 'now' }), step('s3', 'C')] });
open = [{ id: 'p1', notebook: 'orto', status: 'running', title: 'x', done: 1, total: 3 }];
await toNotebook();
assert.ok(card());
assert.equal($('home-input').disabled, true);
rpcAnswers['plan.get'] = () => rpcFailed('unavailable', 'x');
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
// Non sapere com'e' il piano non vuol dire che non c'e'.
assert.ok(card(), 'la scheda resta');
assert.equal($('home-input').disabled, true, 'la chat resta spenta');
assert.equal(document.querySelector('.home-plan-toggle').hidden, true, 'niente tasto sopra un piano aperto');
// Si rilegge al frame dopo.
current = { ...current, status: 'paused' };
rpcAnswers['plan.get'] = () => ({ ok: true, plan: current });
const before = rpcs('plan.get').length;
frame({ event: 'goal_status', status: 'idle' });
await tick(40);
assert.ok(rpcs('plan.get').length > before, 'la lettura fallita si rifa');
assert.ok(card().classList.contains('is-paused'));
assert.equal($('home-input').disabled, false);
// Entrando in un quaderno la cui lettura fallisce, l'elenco fa da riserva:
// la chat non si riaccende sotto un piano che corre.
await app.switchConversation('unified:default');
await tick(30);
current = { ...current, status: 'running' };
rpcAnswers['plan.get'] = () => rpcFailed('unavailable', 'x');
await toNotebook();
assert.equal($('home-input').disabled, true);
assert.equal(document.querySelector('.home-plan-toggle').hidden, true);
""")


def test_a_failed_list_retries_and_releases_the_lock() -> None:
    run_home(_HEAD + """
app.plan.retryDelay = 20;
routes['/api/board'] = { exists: true, cards: [], notes: [], postits: [], connections: [],
  suggestions: [], since: [], offboard: 0, pages: 0, lastSeen: '', pageOwners: {}, full: false };
rpcAnswers['board.seen'] = () => ({ ok: true });
open = [{ id: 'p1', notebook: 'orto', status: 'running', title: 'x', done: 1, total: 3 }];
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await toNotebook();
assert.equal($('home-board-lock').hidden, false);
// L'ultimo `plan_changed` (il piano e' finito), e la rilettura dell'elenco fallisce.
open = [];
// Due giri falliti: quello del frame e quello che segue la rilettura del piano.
let fails = 2;
rpcAnswers['plan.list'] = () => (fails-- > 0 ? rpcFailed('unavailable', 'x') : { ok: true, plans: open });
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
// Si aspettano i due rifiuti, non 10 ms: il giro dopo parte 20 ms piu' tardi, e
// su un runner fermo piu' di cosi' la prova guardava il lucchetto gia' riaperto
// (rosso sulla CI il 29/11/2026). Il rifiuto si conta quando la domanda parte,
// quindi qui il nuovo giro non puo' essere ancora cominciato.
await until(() => fails <= 0, { msg: 'le due letture non sono partite' });
assert.equal($('home-board-lock').hidden, false, 'le letture sono fallite');
await until(() => $('home-board-lock').hidden, { msg: 'il secondo giro riapre il quaderno' });
""")


def test_a_running_redraw_keeps_the_focused_button() -> None:
    run_home(_HEAD + """
current = plan({ status: 'running', done: 1, current_step_id: 's2', steps: [
  step('s1', 'A', { status: 'done' }), step('s2', 'B', { status: 'now', started_at: new Date().toISOString() }),
  step('s3', 'C')] });
await toNotebook();
const pause = action('pause');
pause.focus();
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
frame({ event: 'goal_status', status: 'idle' });
await tick(40);
assert.equal(action('pause'), pause, 'lo stesso bottone');
assert.equal(document.activeElement, pause, 'il fuoco resta');
// Un passo dopo cambia la lista, ma non i bottoni.
current = { ...current, done: 2, current_step_id: 's3', steps: [current.steps[0],
  { ...current.steps[1], status: 'done' }, { ...current.steps[2], status: 'now' }] };
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.ok(card().querySelector('[data-step-id="s2"]').classList.contains('is-done'));
assert.equal(document.activeElement, action('pause'));
""")


def test_the_hint_row_is_measured_with_the_composer() -> None:
    head = _HEAD.replace("const app = await boot();", """
const observed = [];
window.ResizeObserver = globalThis.ResizeObserver = class {
  constructor(cb) { this.cb = cb; }
  observe(node) { observed.push(node); }
  disconnect() {}
};
const app = await boot();
""")
    run_home(head + """
const hint = document.querySelector('.home-plan-hint');
assert.ok(hint);
assert.ok(observed.includes(hint), 'la riga del piano sposta il fondo del filo: va osservata');
""")


def test_the_sheets_close_from_the_x_and_the_backdrop() -> None:
    run_home(_HEAD + """
current = plan();
await toNotebook();
rpcAnswers['plan.full'] = () => ({ ok: true, title: 'Rebuild the wiki', steps: current.steps });
card().querySelector('.home-plan-open').click();
await tick(30);
assert.ok(sheet().open);
row('sheet-close').click();
assert.equal(sheet().open, false, 'la X chiude');
card().querySelector('.home-plan-open').click();
await tick(30);
assert.ok(sheet().open);
// Il tocco sintetico subito dopo l'apertura non chiude (come gli altri fogli).
sheet().dispatchEvent(new MouseEvent('click', { bubbles: true }));
assert.ok(sheet().open);
app.plan._sheetOpenedAt = 0;
sheet().querySelector('.home-plan-full').dispatchEvent(new MouseEvent('click', { bubbles: true }));
assert.ok(sheet().open, 'un tocco dentro il foglio non lo chiude');
sheet().dispatchEvent(new MouseEvent('click', { bubbles: true }));
assert.equal(sheet().open, false, 'il velo chiude');
""")


def test_a_rollback_stopped_halfway_says_so_and_offers_to_retry() -> None:
    run_home(_HEAD + """
current = plan({ status: 'done', done: 3, can_rollback: true,
  rollback_failed: { at: '2026-10-23T12:00:00Z', kind: 'rollback', error: 'disk', applied: 3, total: 8 },
  steps: [step('s1', 'A', { status: 'done' }), step('s2', 'B', { status: 'done' }),
    step('s3', 'C', { status: 'done' })] });
rpcAnswers['plan.changes'] = () => ({ ok: true, added: [], changed: [], removed: [], groups: {} });
await toNotebook();
const half = card().querySelector('.home-plan-half');
assert.ok(half, 'la scheda dice che il quaderno e\\' a meta\\'');
assert.equal(text(half), P.rollbackHalf.replace('{applied}', '3').replace('{total}', '8'));
assert.equal(text(action('rollback')), P.rollbackRetry);
assert.equal(card().querySelector('.home-plan-close'), null, 'non si toglie finche\\' e\\' a meta\\'');
// Riprovare passa dal conto, e un nuovo arresto a meta' ha le sue parole.
rpcAnswers['plan.rollback_preview'] = () => ({ ok: true, expect_end: 'C1', report: {
  restored: ['wiki/a.md'], removed: [], left: [], kept: [], already: [], excluded: [], counts: {} } });
rpcAnswers['plan.rollback'] = () => rpcFailed('rollback_failed', 'stopped after 4 of 8');
action('rollback').click();
await tick(30);
row('confirm').click();
await tick(40);
assert.ok(toasts().includes(P.error.rollbackFailed), toasts());
// L'annullamento a meta', idem; e un piano piu' nuovo che tiene il quaderno.
current = plan({ status: 'rolled_back', can_undo_rollback: true,
  rollback_failed: { at: '2026-10-23T12:00:00Z', kind: 'undo', error: 'disk' },
  steps: [step('s1', 'A', { status: 'done' })] });
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(text(card().querySelector('.home-plan-half')), P.undoHalfNoCount);
assert.equal(text(action('undo')), P.undoRetry);
rpcAnswers['plan.undo_rollback'] = () => rpcFailed('plan_running', 'held');
action('undo').click();
await tick(40);
assert.ok(toasts().includes(P.error.planRunning), toasts());
""")


def test_the_strip_resume_waits_for_the_turn() -> None:
    run_home(_HEAD + """
current = plan({ status: 'paused', done: 1, steps: [step('s1', 'A', { status: 'done' }),
  step('s2', 'B'), step('s3', 'C')] });
await toNotebook();
const thread = $('home-thread');
thread.getBoundingClientRect = () => ({ top: 0, bottom: 500, height: 500, left: 0, right: 400, width: 400 });
card().getBoundingClientRect = () => ({ top: -400, bottom: -20, height: 380, left: 0, right: 400, width: 400 });
thread.dispatchEvent(new Event('scroll'));
const btn = () => document.querySelector('#home-chat > .home-plan-strip .home-plan-strip-btn');
frame({ event: 'goal_status', status: 'running' });
await tick(10);
assert.equal(btn().disabled, true, 'mentre Jenny parla, Riprendi aspetta');
frame({ event: 'goal_status', status: 'idle' });
await tick(10);
assert.equal(btn().disabled, false);
let calls = 0;
rpcAnswers['plan.resume'] = () => (++calls === 1 ? rpcFailed('busy', 'turn') : { ok: true });
btn().click();
await tick(30);
assert.ok(toasts().includes(P.waitTurn), toasts());
frame({ event: 'goal_status', status: 'running' });
frame({ event: 'goal_status', status: 'idle' });
await tick(40);
assert.equal(calls, 2, 'il busy si rifa a fine turno, come dalla scheda');
""")


def test_the_drawer_is_read_only_while_a_plan_holds_the_notebook() -> None:
    run_home(_HEAD + """
routes['/api/board'] = { exists: true, cards: [{ id: 'acero', title: 'Acero', glyph: '',
  pos: { x: 5, y: 6, by: 'user' }, pinned: false, pages: 1, signal: null }], notes: [], postits: [],
  connections: [], suggestions: [], since: [], offboard: 0, pages: 1, lastSeen: '', pageOwners: {}, full: false };
routes['/api/board/card'] = { id: 'acero', title: 'Acero', glyph: 'leaf',
  pages: [{ path: 'a.md', title: 'a' }], generated: '2026-10-04T04:12:00+02:00', brief: 'Fine.',
  sections: [{ title: 'Pot', text: 'Pot 20.', fresh: false,
    sources: [{ path: 'a.md', title: 'a', exists: true }] }],
  reminders: [{ id: 'r1', card: 'acero', text: 'Repot', when: { kind: 'date', date: '2027-03-01', precision: 'month' } }],
  userSections: [], connections: [{ to: 'fig', title: 'Fig', label: 'same pot', by: 'jenny' }],
  corrections: [], skeleton: ['Pot'] };
rpcAnswers['board.seen'] = () => ({ ok: true });
open = [{ id: 'p1', notebook: 'orto', status: 'running', title: 'x', done: 1, total: 3 }];
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await toNotebook();
await app.openCard('acero', 'Acero');
await tick(40);
assert.equal(app.view, 'drawer');
const drawer = $('home-board-drawer');
assert.match(text(drawer), new RegExp(P.lock), 'il cassetto dice che e\\' in sola lettura');
document.querySelector('.home-drawer-fold').click();
const fix = drawer.querySelector('.home-drawer-link.is-fix');
assert.ok(fix && fix.disabled, 'Correggi e\\' spento');
assert.ok(drawer.querySelector('.home-drawer-link.is-cut').disabled, 'il filo non si taglia');
assert.ok(drawer.querySelector('.home-drawer-cal-done').disabled, 'Fatto e\\' spento');
assert.ok([...drawer.querySelectorAll('.home-drawer-own .home-drawer-link')].every((b) => b.disabled));
assert.equal(drawer.querySelector('.home-drawer-chip').disabled, false, 'le pagine si aprono');
assert.equal(document.querySelector('.home-drawer-fab').hidden, true, 'il + sparisce');
// Finito il piano, il cassetto si riapre.
open = [];
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(drawer.querySelector('.home-drawer-link.is-fix').disabled, false);
assert.equal(document.querySelector('.home-drawer-fab').hidden, false);
""")


def test_a_rollback_conflict_counts_again() -> None:
    run_home(_HEAD + """
current = plan({ status: 'done', done: 2, can_rollback: true,
  steps: [step('s1', 'A', { status: 'done' }), step('s2', 'B', { status: 'done' })] });
rpcAnswers['plan.changes'] = () => ({ ok: true, added: [], changed: [], removed: [], groups: {} });
let previews = 0;
rpcAnswers['plan.rollback_preview'] = () => {
  previews += 1;
  return { ok: true, expect_end: `P${previews}`, report: {
    restored: previews === 1 ? ['wiki/a.md', 'wiki/b.md'] : ['wiki/a.md'], removed: [], left: [],
    kept: [], already: [], excluded: [], counts: {} } };
};
rpcAnswers['plan.rollback'] = (p) => (p.expect_end === 'P1' ? rpcFailed('conflict', 'changed') : { ok: true, report: { counts: { restored: 1 } } });
await toNotebook();
action('rollback').click();
// Qui si aspettano gli effetti, non i tempi: dopo la conferma i giri sono tre
// (il rifiuto di `plan.rollback`, il conto nuovo, il foglio che si riapre), e
// 60 ms su un runner carico non bastavano (rosso sulla CI il 26/11/2026).
await until(() => { assert.match(text(sheet()), /2 files come back/); return true; });
row('confirm').click();
// Il quaderno e' cambiato dopo il conto: si rifa' il conto e si rimostra.
await until(() => {
  assert.ok(sheet().open, 'il foglio torna coi numeri nuovi');
  assert.match(text(sheet()), /1 file comes back/);
  return true;
});
assert.ok(toasts().includes(P.error.conflict), toasts());
assert.equal(previews, 2, 'un conto nuovo');
row('confirm').click();
await until(() => {
  assert.equal(rpcs('plan.rollback').at(-1).params.expect_end, 'P2', 'si conferma il conto nuovo');
  return true;
});
""")


def test_a_proposal_shows_its_coverage_and_its_assumptions() -> None:
    run_home(_MARKDOWN_BOOT + _HEAD + """
current = plan({
  steps: [step('s1', 'Search maple', { covers: ['c1', 'c5'] }), step('s2', 'Throw away old pages', { kind: 'delete' }),
    step('s3', 'Check links', { kind: 'check', tag: 'new' })],
  coverage: [
    { id: 'c1', item: 'Acero', have: '3 notes', missing: '', strategy: 'notebook', why: '' },
    { item: 'Ginkgo', have: 'a page', missing: '', strategy: 'notebook', why: '' },
    { item: 'Fico', have: 'raw notes', missing: '', strategy: 'notebook', why: '' },
    { item: 'Pino', have: 'a page', missing: '', strategy: 'notebook', why: '' },
    { id: 'c5', item: 'Glicine', have: '', missing: 'the `substrate` mix', strategy: 'web',
      why: 'raw has nothing' },
    { item: 'Camelia', have: '', missing: 'everything', strategy: 'leave', why: 'not your plant' },
  ],
  assumptions: ['Old concept pages go', 'Numbers only with a source'],
});
await toNotebook();
// Sotto il titolo: cosa so gia', cosa vado a cercare, cosa resta scoperto.
assert.ok(card().children[1].classList.contains('home-plan-cover'), 'la copertura sta sotto il titolo');
const line = (s) => text(card().querySelector(`.home-plan-cover-line.is-${s}`));
assert.equal(line('notebook'), `${P.cover.have.replace('{count}', '4')} Acero, Ginkgo, Fico ${P.cover.more.replace('{count}', '1')}`);
assert.equal(line('web'), `${P.cover.search.replace('{count}', '1')} Glicine`);
assert.match(line('leave'), /Camelia/);
// Il resto voce per voce, a richiesta.
assert.equal(card().querySelector('.home-plan-cover-list'), null, 'le voci partono chiuse');
action('fold-cover-more').click();
assert.match(text(card().querySelector('.home-plan-cover-list')), /substrate mix/);
assert.match(text(card().querySelector('.home-plan-cover-list')), /not your plant/);
// Il markdown della voce e' reso come nel foglio: niente backtick crudi.
const sub = [...card().querySelectorAll('.home-plan-cover-sub')].find((n) => /substrate/.test(text(n)));
assert.equal(sub.querySelector('code')?.textContent, 'substrate');
assert.ok(!text(sub).includes('`'), 'backtick crudi nella copertura della scheda');
assert.equal(text(sub), `${P.cover.missingLabel}: the substrate mix`);
// Il passo di ricerca dice quante voci va a cercare: solo le `web` (c1 e' notebook).
const searchRow = card().querySelector('[data-step-id="s1"]');
assert.equal(text(searchRow.querySelector('.home-plan-tag.is-covers')), P.tag.covers.replace('{count}', '1'));
assert.equal(card().querySelector('[data-step-id="s2"] .is-covers'), null);
// «Decido io»: chiuso di default, e apribile.
const fold = action('fold-assume-more');
assert.equal(text(fold), P.assume.title.replace('{count}', '2'));
assert.equal(fold.getAttribute('aria-expanded'), 'false');
assert.equal(card().querySelector('.home-plan-assume-list'), null);
fold.click();
assert.deepEqual([...card().querySelectorAll('.home-plan-assume-list li')].map(text),
  ['Old concept pages go', 'Numbers only with a source']);
// Un ridisegno non richiude quel che hai aperto.
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.ok(card().querySelector('.home-plan-assume-list'));
// Un piano vecchio, senza copertura, non ha il blocco.
current = plan({ id: 'p0' });
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p0' });
await tick(40);
assert.equal(card().querySelector('.home-plan-cover'), null);
assert.equal(card().querySelector('.home-plan-assume'), null);
""")


def test_the_full_plan_renders_markdown_safely_with_coverage_and_done_when() -> None:
    run_home(_MARKDOWN_BOOT + _HEAD + """
current = plan();
await toNotebook();
rpcAnswers['plan.full'] = () => ({ ok: true, title: 'Rebuild the wiki',
  coverage: [{ id: 'c1', item: 'Glicine', have: '', missing: 'the `substrate` mix', strategy: 'web',
                why: 'raw is empty' },
             { id: 'c2', item: 'Acero', have: 'a page', missing: '', strategy: 'notebook', why: '' }],
  assumptions: ['Delete `concepts/` pages'],
  steps: [step('s1', 'Search maple', { covers: ['c1', 'c2'],
    detail: 'Read `raw/acero.md` first.\\n\\n<img src=x onerror="globalThis.pwned=1"> and **bold**',
    done_when: 'every page has **3** sourced facts, see [the rules](workshop.html) and [here](#nowhere)' })] });
card().querySelector('.home-plan-open').click();
await tick(40);
const s = sheet();
assert.ok(s.open);
// Il markdown e' reso: i backtick diventano codice, non restano crudi.
const detail = s.querySelector('.home-plan-full-detail');
assert.equal(detail.querySelector('code')?.textContent, 'raw/acero.md');
assert.ok(!text(detail).includes('`'), 'niente backtick crudi');
assert.equal(detail.querySelector('strong')?.textContent, 'bold');
// ...e sanificato: l'HTML del modello non passa.
assert.equal(s.querySelector('[onerror]'), null, 'nessun attributo evento');
assert.equal(globalThis.pwned, undefined);
// Il «fatto quando» di ogni passo, la copertura e le assunzioni.
const done = s.querySelector('.home-plan-full-done');
assert.match(text(done), new RegExp(P.fullSheet.doneWhen));
assert.equal(done.querySelector('strong')?.textContent, '3');
assert.match(text(s), new RegExp(P.fullSheet.coverage));
assert.equal(s.querySelector('.home-plan-full-cover code')?.textContent, 'substrate');
assert.match(text(s), new RegExp(P.fullSheet.assumptions));
assert.equal(s.querySelector('.home-plan-full-assume code')?.textContent, 'concepts/');
// Il passo di ricerca nomina le voci che cerca (per nome, non per id).
const covers = s.querySelector('.home-plan-full-covers');
assert.equal(text(covers.querySelector('.home-plan-full-label')), P.fullSheet.covers);
assert.equal(text(covers.querySelector('.home-plan-full-text')), 'Glicine');
// Un link del modello non naviga la WebView: si instrada come in chat.
const link = s.querySelector('.home-plan-full-done a[href="workshop.html"]');
assert.ok(link, 'il link e\\' reso');
const tap = new MouseEvent('click', { bubbles: true, cancelable: true });
link.dispatchEvent(tap);
assert.equal(tap.defaultPrevented, true, 'niente navigazione del frame');
assert.ok(toasts().includes(locales.en.common.linkNotOpenable), toasts());
const hashBefore = location.hash;
const hashTap = new MouseEvent('click', { bubbles: true, cancelable: true });
s.querySelector('a[href="#nowhere"]').dispatchEvent(hashTap);
assert.equal(hashTap.defaultPrevented, true, 'un #ancora non riscrive l\\'hash del guscio');
assert.equal(location.hash, hashBefore);
""")


_DRAFTS = """
const S = locales.en.home.staged;
const draftItem = (over = {}) => ({ id: 'd1', target: 'wikis/orto/AGENTS.md',
  sources: ['web_fetch:a.example', 'file:wikis/orto/.jenny/tool-results/call_1.txt',
    'web_search:b', 'web_fetch:c.example', 'web_fetch:d.example'],
  created_ms: 1, new_file: false, target_sha256: 'abc', diff: '--- a\\n+++ b\\n+one folder per plant\\n',
  truncated: false, ...over });
let pending = [draftItem()];
rpcAnswers['staged.list'] = () => ({ ok: true, staged: pending });
const blockedOnDrafts = (drafts = [{ id: 'd1', target: 'wikis/orto/AGENTS.md' }]) => plan({
  status: 'blocked', done: 1, current_step_id: 's2',
  blocked: { step: 's2', question: 'FALLBACK the change waits', reason: 'drafts',
    at: '2026-10-23T11:25:00Z', kind: 'drafts', drafts },
  steps: [step('s1', 'Rules', { status: 'done' }), step('s2', 'Write', { kind: 'write', status: 'blocked' }),
    step('s3', 'Check', { kind: 'check' })] });
const stagedCard = () => document.querySelector('#home-thread > .home-live > .home-staged');
"""


def test_a_step_blocked_on_drafts_shows_them_in_the_plan_card() -> None:
    run_home(_HEAD + _DRAFTS + """
current = blockedOnDrafts();
await toNotebook();
await tick(40);
const box = card().querySelector('.home-plan-drafts');
assert.ok(box, 'le bozze stanno nella scheda del piano');
assert.equal(text(box.querySelector('.home-plan-question')), P.drafts.questionOne.replace('{file}', 'AGENTS.md'));
assert.ok(!text(card()).includes('FALLBACK'), 'la domanda inglese del gateway e\\'  solo un ripiego');
assert.equal(card().querySelector('.home-plan-answer'), null, 'non e\\' una domanda da scrivere');
assert.equal(text(card().querySelector('.home-plan-note')), P.drafts.note);
// Le fonti: le prime tre, senza i file interni, e il resto contato.
const why = text(box.querySelector('.home-plan-draft-why'));
assert.match(why, /a\\.example, web_search:b, web_fetch:c\\.example and 1 more/);
assert.ok(!why.includes('tool-results'));
// La scheda delle bozze non la ripete mentre questa e' a schermo.
assert.equal(stagedCard(), null);
// La diff, a richiesta.
action('draft-diff-d1').click();
assert.match(card().querySelector('.home-staged-diff').textContent, /one folder per plant/);
// Installa: lo sha mostrato, e niente RPC del piano.
rpcAnswers['staged.install'] = () => { pending = []; return { ok: true }; };
action('draft-install-d1').click();
await tick(40);
assert.deepEqual(rpcs('staged.install')[0].params, { id: 'd1', target_sha256: 'abc' });
assert.ok(toasts().includes(S.installed.replace('{path}', 'AGENTS.md')), toasts());
assert.equal(rpcs('plan.answer').length, 0);
// Il gateway chiude il passo e riparte da solo.
current = plan({ status: 'running', done: 2, current_step_id: 's3', steps: [step('s1', 'Rules', { status: 'done' }),
  step('s2', 'Write', { kind: 'write', status: 'done' }), step('s3', 'Check', { kind: 'check', status: 'now' })] });
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.ok(card().classList.contains('is-running'));
assert.equal(card().querySelector('.home-plan-drafts'), null);
""")


def test_a_draft_conflict_says_so_and_the_other_chats_still_see_the_draft() -> None:
    run_home(_HEAD + _DRAFTS + """
current = blockedOnDrafts();
await toNotebook();
await tick(40);
const lists = rpcs('staged.list').length;
rpcAnswers['staged.install'] = () => { pending = [draftItem({ target_sha256: 'new', diff: '+changed again' })]; return rpcFailed('conflict', 'x'); };
action('draft-install-d1').click();
// Si aspetta l'effetto, non un tempo: sul runner della CI, sotto carico, 40-60
// ms non bastavano alla rilettura dell'elenco, e la scheda mostrava ancora la
// bozza di prima (rosso solo su 3.12, il 04/11 e il 10/11/2026).
await until(() => action('draft-install-d1')?.dataset.sha === 'new',
  { msg: 'il bottone porta lo sha nuovo' });
assert.ok(toasts().includes(S.conflict), toasts());
assert.ok(rpcs('staged.list').length > lists, 'si rilegge la diff nuova');
assert.ok(card().querySelector('.home-plan-drafts'), 'la bozza resta da decidere');
// Scarta.
rpcAnswers['staged.discard'] = () => { pending = []; return { ok: true }; };
action('draft-discard-d1').click();
// Una bozza che l'elenco non ha piu': gia' decisa.
await until(() => text(card().querySelector('.home-plan-draft-why')) === P.drafts.gone,
  { msg: 'la bozza scartata si dice gia\\' decisa' });
assert.deepEqual(rpcs('staged.discard')[0].params, { id: 'd1' });
// Fuori dalla chat del quaderno la scheda del piano non c'e': la bozza torna
// nella scheda delle bozze, dove si puo' decidere lo stesso.
pending = [draftItem()];
await app.staged.refresh();
await app.switchConversation('unified:default');
await until(() => stagedCard(), { msg: 'nelle altre chat la bozza resta visibile' });
assert.match(text(stagedCard()), /AGENTS\\.md/);
""")


def test_a_failed_drafts_read_offers_a_retry_instead_of_already_decided() -> None:
    run_home(_HEAD + _DRAFTS + """
rpcAnswers['staged.list'] = () => rpcFailed('unavailable', 'x');
current = blockedOnDrafts();
await toNotebook();
await tick(60);
const why = () => text(card().querySelector('.home-plan-draft-why'));
assert.equal(why(), P.drafts.failed, 'una lettura fallita non e\\' «gia\\' decisa»');
const asked = rpcs('staged.list').length;
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(60);
assert.equal(rpcs('staged.list').length, asked, 'niente riletture a vuoto a ogni ridisegno');
rpcAnswers['staged.list'] = () => ({ ok: true, staged: pending });
action('draft-retry-d1').click();
await tick(60);
assert.ok(action('draft-install-d1'), 'riletta, la bozza si decide');
""")


def test_a_running_plan_between_steps_says_what_it_is_doing() -> None:
    run_home(_HEAD + """
current = plan({ status: 'running', done: 1, current_step_id: null, steps: [
  step('s1', 'A', { status: 'done' }), step('s2', 'B'), step('s3', 'C')] });
await toNotebook();
assert.equal(text(card().querySelector('.home-plan-closing')), P.closingStep);
current = { ...current, done: 3, steps: current.steps.map((x) => ({ ...x, status: 'done' })) };
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(text(card().querySelector('.home-plan-closing')), P.closingPlan);
current = { ...current, done: 0, steps: current.steps.map((x) => ({ ...x, status: 'pending' })) };
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(text(card().querySelector('.home-plan-closing')), P.startingPlan);
// Con un passo in corso, niente riga.
current = { ...current, current_step_id: 's1', steps: [{ ...current.steps[0], status: 'now' }, ...current.steps.slice(1)] };
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(card().querySelector('.home-plan-closing'), null);
""")


def test_the_plan_sheets_close_when_the_chat_goes() -> None:
    run_home(_HEAD + """
current = plan();
rpcAnswers['plan.full'] = () => ({ ok: true, title: 'Rebuild the wiki', steps: current.steps });
await toNotebook();
card().querySelector('.home-plan-open').click();
await tick(30);
assert.ok(sheet().open);
await app.switchConversation('unified:default');
await tick(30);
assert.equal(sheet().open, false, 'cambiata conversazione, il foglio del piano di prima si chiude');
// La chat sopra la pagina che scende si porta via il foglio.
assert.ok(app.openChatOver({ key: 'project:orto' }));
await tick(60);
card().querySelector('.home-plan-open').click();
await tick(30);
assert.ok(sheet().open);
app.closeChatOver();
assert.equal(sheet().open, false, 'chiusa la chat, il foglio non resta sopra la bacheca');
""")


def test_the_changes_sheet_names_pages_by_their_path_in_the_group() -> None:
    run_home(_HEAD + """
current = plan({ status: 'done', done: 3, steps: [step('s1', 'A', { status: 'done' })] });
rpcAnswers['plan.changes'] = () => ({ ok: true,
  groups: { 'wiki/entities/Acero/substrato.md': 'pages', 'wiki/entities/Fico/substrato.md': 'pages',
    'raw/research/2026-10-23-acero.md': 'sources', 'wiki/index.md': 'pages',
    'wiki/entities/Acero/index.md': 'pages' },
  added: ['wiki/entities/Acero/substrato.md', 'wiki/entities/Fico/substrato.md', 'raw/research/2026-10-23-acero.md'],
  changed: ['wiki/index.md', 'wiki/entities/Acero/index.md'], removed: [] });
await toNotebook();
await tick(30);
action('changes').click();
await tick(30);
const added = text(sheet().querySelector('[data-kind="added"]'));
assert.match(added, /entities\\/Acero\\/substrato, entities\\/Fico\\/substrato/);
const changed = text(sheet().querySelector('[data-kind="changed"]'));
assert.match(changed, /index, entities\\/Acero\\/index/, 'due index si distinguono');
assert.match(text(sheet()), /research\\/2026-10-23-acero/);
""")


def test_the_thread_keeps_its_bottom_when_the_keyboard_opens() -> None:
    head = _HEAD.replace("const app = await boot();", """
const observed = [];
const observers = [];
window.ResizeObserver = globalThis.ResizeObserver = class {
  constructor(cb) { this.cb = cb; observers.push(this); }
  observe(node) { observed.push(node); (this.nodes ||= []).push(node); }
  disconnect() {}
};
window.visualViewport = new window.EventTarget();
const app = await boot();
""")
    run_home(head + """
// La tastiera accorcia il filo senza toccare niente di quel che gli sta
// sotto: si osserva anche lui.
assert.ok(observed.includes($('home-thread')), 'il filo e\\' osservato');
let kept = 0;
const bottom = app.chat.scrollToBottom.bind(app.chat);
app.chat.scrollToBottom = () => { kept += 1; bottom(); };
window.visualViewport.dispatchEvent(new Event('resize'));
assert.equal(kept, 1, 'il visualViewport che cambia riaggancia il fondo');
const floor = observers.find((o) => o.nodes?.includes(document.querySelector('#home-chat .home-composer')));
floor.cb([{ target: $('home-thread') }]);
assert.equal(kept, 2, 'e cosi\\' il filo che si accorcia');
// Chi e' risalito a rileggere resta dov'e', e il «↓» non dice «nuovo».
app.chat._stick = false;
floor.cb([{ target: $('home-thread') }]);
assert.equal(kept, 2);
assert.equal(app.chat.fab.classList.contains('has-new'), false);
app.chat._stick = true;
// La riga del piano entra nel conto del «↓»: la sua altezza in un token.
await toNotebook();
assert.ok(app.openChatOver({ key: 'project:orto' }));
await tick(60);
const hint = document.querySelector('.home-plan-hint');
Object.defineProperty(hint, 'offsetHeight', { configurable: true, get: () => 34 });
document.querySelector('.home-plan-toggle').click();
floor.cb([{ target: hint }]);
assert.equal(document.documentElement.style.getPropertyValue('--home-plan-hint-h'), '34px');
document.querySelector('.home-plan-toggle').click();
floor.cb([{ target: hint }]);
assert.equal(document.documentElement.style.getPropertyValue('--home-plan-hint-h'), '0px');
""")


def test_the_composer_lets_go_of_the_keyboard_when_the_plan_turns_it_off() -> None:
    run_home(_HEAD + """
current = plan();
await toNotebook();
const input = $('home-input');
// Il tasto porta il fuoco al campo senza far scorrere la pagina.
const calls = [];
const focus = input.focus.bind(input);
input.focus = (opts) => { calls.push(opts); focus(opts); };
document.querySelector('.home-plan-toggle').click();
assert.deepEqual(calls.at(-1), { preventScroll: true });
document.querySelector('.home-plan-toggle').click();
input.focus();
assert.equal(document.activeElement, input);
// Approvato, il piano corre e il campo si spegne: prima lascia il fuoco.
current = plan({ status: 'running', done: 0, current_step_id: 's1', steps: [
  step('s1', 'A', { status: 'now' }), step('s2', 'B'), step('s3', 'C')] });
frame({ event: 'plan_changed', notebook: 'orto', plan_id: 'p1' });
await tick(40);
assert.equal(input.disabled, true);
assert.notEqual(document.activeElement, input, 'un campo spento non tiene la tastiera');
""")


def test_the_plan_toggle_is_not_copied_into_the_chat_photo() -> None:
    run_home(_HEAD + """
await toNotebook();
document.querySelector('.home-plan-toggle').click();
// La chat sale sopra la pagina: dove era resta la sua foto.
assert.ok(app.openChatOver({ key: 'project:orto' }));
await tick(60);
assert.ok(document.querySelector('.home-snapshot'), 'c\\'e\\' una foto della chat');
assert.equal(document.querySelectorAll('.home-plan-toggle').length, 1, 'un tasto solo nel documento');
assert.equal(document.querySelectorAll('.home-plan-hint').length, 1);
assert.equal(document.querySelector('.home-snapshot .is-plan'), null, 'la foto non dice «Piano acceso»');
""")


def test_a_plan_sheet_takes_the_focus_off_the_field_without_a_keyboard() -> None:
    """Chiudendo un foglio il browser rida' il fuoco al campo, e senza tastiera
    fisica si alzava la tastiera a schermo sopra la scheda (prova 2)."""
    run_home(_HEAD + """
current = plan();
await toNotebook();
rpcAnswers['plan.full'] = () => ({ ok: true, title: 'Rebuild the wiki', steps: current.steps });
const input = $('home-input');
app.plan.keyboard = () => false;
input.focus();
assert.equal(document.activeElement, input);
card().querySelector('.home-plan-open').click();
await tick(40);
assert.ok(sheet().open);
assert.notEqual(document.activeElement, input, 'il campo tiene il fuoco sotto il foglio');
app.plan.closeSheet();
assert.notEqual(document.activeElement, input, 'chiuso il foglio, il fuoco torna al campo');
// Con la tastiera fisica il campo lo tiene: li' il fuoco e' dove vanno i tasti.
app.plan.keyboard = () => true;
input.focus();
card().querySelector('.home-plan-open').click();
await tick(40);
assert.ok(sheet().open);
assert.equal(document.activeElement, input);
""")


def test_block_markdown_in_a_coverage_line_flows_inline() -> None:
    """La riga «Manca: …» e' in linea: un elenco o un titolo del modello dentro la
    voce non deve aprire blocchi (ne' un titolo grande) nella scheda."""
    css = (_VENDOR.parent / "home-style.css").read_text(encoding="utf-8")
    rule = css.split(".home-plan-cover-sub .home-plan-md,", 1)[1].split("}", 1)[0]
    for tag in ("p", "ul", "ol", "li", "h1", "h3", "pre"):
        assert tag in rule.split("{", 1)[0], tag
    assert "display: inline" in rule and "font-size: inherit" in rule


def test_the_personal_chat_has_the_plan_toggle_only_when_the_gateway_allows_it() -> None:
    """Il piano nella chat principale c'è solo con l'orchestratore (`plan.get` →
    `enabled`). Lì un piano che corre non spegne la chat: non tiene niente, e la
    mascotte e le notifiche ci scrivono comunque."""
    run_home(_HEAD + """
let enabled = false;
rpcAnswers['plan.get'] = () => ({ ok: true, plan: current, drafting, enabled });
const toggle = () => document.querySelector('.home-plan-toggle');
await app.plan.refresh();
await tick(20);
assert.equal(toggle().hidden, true, 'senza permesso il tasto non c\\'e\\'');
assert.deepEqual(rpcs('plan.get').at(-1).params, { place: 'personal' });
enabled = true;
await app.plan.refresh();
await tick(20);
assert.equal(toggle().hidden, false, 'col permesso il tasto c\\'e\\'');
current = plan({ id: 'pp', notebook: '', place: 'personal', session_key: 'unified:default',
  status: 'running', current_step_id: 's1',
  steps: [step('s1', 'Tidy the recipes', { status: 'now' }), step('s2', 'Sort the apps')] });
await app.plan.refresh();
await tick(20);
assert.ok(card(), 'la scheda del piano personale');
assert.equal($('home-input').disabled, false, 'la chat resta accesa');
assert.ok(!document.querySelector('.home-field').classList.contains('is-plan-off'));
""")
