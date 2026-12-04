/** «Come pensa», nella stanza dell'officina: il motore, gli aiutanti, il consumo.
 *
 *  Tre pagine di `home-workshop.js`, tenute qui perche' quel file ha gia' i
 *  collegamenti e il telefono. Ogni funzione riceve la stanza (`room`) e
 *  restituisce i nodi della pagina: i dati sono `room.data`, cioe' il payload
 *  di `/api/settings`, e ogni salvataggio lo riceve indietro fresco.
 *
 *  - **Motore** e' solo Jenny: quanto tiene a mente, quanto ragiona, quanti
 *    passi fa in una risposta. Il modello si sceglie in «Chi risponde».
 *  - **Aiutanti**: la regola per tutti, quanti insieme, e i mestieri uno per
 *    uno. Un mestiere senza scelte sue dice «come tutti».
 *  - **Consumo**: tre numeri e il mese disegnato giorno per giorno.
 *
 *  Le scelte sono pastiglie (`.home-seg`) e non menu': sono tre o quattro, e si
 *  leggono tutte senza aprire niente.
 */

import { api } from './shared/api-client.js';
import { button, el, icon } from './shared/dom.js';
import { i18n } from './shared/i18n.js';
import { rpc } from './shared/rpc-client.js';
import { closeActionSheet, openActionSheet, sheetHead, sheetRow } from './shared/sheet.js';
import { showToast } from './shared/utils.js';
import { shortDate } from './shared/when.js';

const t = (key, params) => i18n.t(`home.workshopRoom.${key}`, params);
const ts = (key, params) => i18n.t(`settings.${key}`, params);

const EFFORTS = ['low', 'medium', 'high'];
const FIELDS = ['model', 'reasoning_effort', 'context_window_tokens', 'max_iterations'];
const JENNY_STEPS = [50, 100, 200];
const TOGETHER = [1, 2, 3];

/** L'icona di ogni mestiere; uno che non e' qui (un mestiere nuovo) prende
 *  quella del tuttofare. */
const HELPER_GLYPHS = {
  researcher: 'ti-world-search',
  writer: 'ti-pencil',
  coder: 'ti-code',
  analyst: 'ti-chart-dots',
  sysadmin: 'ti-server-cog',
  'app-builder': 'ti-apps',
  'notebook-editor': 'ti-notebook',
  debugger: 'ti-bug',
  operator: 'ti-tool',
};

/* ── A parole ──────────────────────────────────────────────────────────── */

/** «131k» per 131072: le migliaia, come le scrive chi vende i modelli. */
export function windowText(tokens) {
  return `${Math.floor((Number(tokens) || 0) / 1000)}k`;
}

/** «1,8 M», «212 mila», «840»: un numero di token che si legge a colpo. */
export function tokensText(n) {
  const v = Number(n) || 0;
  const fmt = (x, digits) => new Intl.NumberFormat(i18n.locale, { maximumFractionDigits: digits }).format(x);
  if (v >= 1e6) return t('usage.millions', { n: fmt(v / 1e6, 1) });
  if (v >= 1e3) return t('usage.thousands', { n: fmt(Math.round(v / 1e3), 0) });
  return fmt(v, 0);
}

/** La riga dell'indice per il motore: «131k · ragiona poco». */
export function engineSummary(agent) {
  if (!agent) return '';
  const parts = [windowText(agent.context_window_tokens)];
  if (EFFORTS.includes(agent.main_reasoning_effort)) {
    parts.push(t(`engine.effortShort.${agent.main_reasoning_effort}`));
  }
  return parts.join(' · ');
}

function hasOwn(type) {
  return FIELDS.some((f) => type?.chosen?.[f]);
}

/** La riga dell'indice per gli aiutanti: quanti hanno una scelta loro. */
export function helpersSummary(helpers, name = 'Jenny') {
  if (!helpers) return '';
  const own = (helpers.types || []).filter(hasOwn).length;
  if (own) return t(own === 1 ? 'helpers.ownOne' : 'helpers.ownMany', { count: own });
  return helpers.all?.model ? helpers.all.model : t('helpers.allSame', { name });
}

/** La riga dell'indice per il consumo. */
export function usageSummary(usage) {
  if (!usage) return '';
  if (!usage.total_tokens_30d) return t('usage.none');
  return t('usage.in30', { n: tokensText(usage.total_tokens_30d) });
}

function helperName(name) {
  return i18n.tOr(`home.workshopRoom.helpers.type.${name}.name`, name);
}

/** Quel che un mestiere ha di suo, in una riga; «come tutti» se niente. */
export function helperLine(type) {
  const c = type?.chosen || {};
  const parts = [];
  if (c.model) parts.push(c.model);
  if (EFFORTS.includes(c.reasoning_effort)) parts.push(t(`helpers.effort.${c.reasoning_effort}`).toLowerCase());
  if (c.context_window_tokens) parts.push(windowText(c.context_window_tokens));
  if (c.max_iterations) parts.push(t('helpers.steps', { count: c.max_iterations }));
  return parts.length ? parts.join(' · ') : t('helpers.likeAllLine');
}

/** I passi da offrire per un mestiere: il suo solito, una via di mezzo, il
 *  tetto. Un tuttofare non ha tetto, e prende tre misure tonde. */
export function stepChoices(type) {
  const cap = type?.cap;
  if (!cap) return [25, 50, 100];
  const round5 = (v) => Math.max(5, Math.round(v / 5) * 5);
  const low = type.default_iterations || round5(cap * 0.4);
  return [...new Set([low, round5(cap * 0.67), cap])].sort((a, b) => a - b);
}

/* ── I pezzi ───────────────────────────────────────────────────────────── */

/** Una scelta a pastiglie in una scheda: la domanda, le risposte, e sotto la
 *  conseguenza. Un valore in uso che non e' fra le risposte (scritto a mano
 *  nel file) entra come pastiglia in piu', o nessuna sarebbe accesa. */
function stack({ name, label, options, current, note = '', onPick, extra = null }) {
  const list = [...options];
  if (extra && current != null && current !== '' && !list.some((o) => o.value === current)) {
    /* Un numero va al suo posto fra i numeri; il resto in coda. */
    const after = typeof current === 'number'
      ? list.findIndex((o) => typeof o.value === 'number' && o.value > current) : -1;
    list.splice(after < 0 ? list.length : after, 0, { value: current, label: extra(current) });
  }
  const card = el('div', 'home-card home-workshop-stack');
  card.appendChild(el('div', 'home-workshop-stack-label', label));
  const seg = el('div', 'home-seg home-workshop-seg');
  seg.setAttribute('role', 'radiogroup');
  seg.setAttribute('aria-label', label);
  seg.dataset.stack = name;
  for (const o of list) {
    const on = o.value === current;
    const b = button(`home-seg-btn${on ? ' is-on' : ''}`, o.label, () => { if (!on) onPick(o.value); });
    b.setAttribute('role', 'radio');
    b.setAttribute('aria-checked', on ? 'true' : 'false');
    b.dataset.value = o.value == null ? '' : String(o.value);
    seg.appendChild(b);
  }
  card.appendChild(seg);
  if (note) card.appendChild(el('p', 'home-card-note', note));
  return card;
}

/** Salva, e ridisegna con quel che il server rimanda (la stessa forma di
 *  `/api/settings`). Un rifiuto lascia la pagina com'era, e lo dice. */
async function save(room, call) {
  try {
    const payload = await call();
    if (payload?.agent) room.data = payload;
    showToast(ts('saved'));
  } catch {
    showToast(ts('saveError'), 'error');
  }
  room.render();
}

const saveAgent = (room, params) => save(room, () => api.updateSettings(params));
const saveHelper = (room, params) => save(room, () => api.updateHelperSettings(params));

/** Il foglio dei modelli: «come Jenny» (o «come tutti») in cima, poi quelli
 *  della marca che risponde. Un aiutante parla con lo stesso provider di
 *  Jenny, quindi l'elenco e' il suo. */
function pickModel(room, { title, sameLabel, current, onPick }) {
  const sheet = document.getElementById('home-workshop-sheet');
  if (!sheet) return;
  const close = () => closeActionSheet(sheet);
  const choose = (value) => { close(); if (value !== (current || '')) onPick(value); };
  const row = (id, label) => sheetRow((current || '') === id ? 'ti-check' : 'ti-message-2', label, '',
    'home-workshop-model', () => choose(id), { workshopModel: id });
  const draw = (models, note = '') => openActionSheet(sheet, {
    closeLabel: i18n.t('common.close'),
    onClose: close,
    children: [
      ...sheetHead(title, t('helpers.modelSub')),
      row('', sameLabel),
      /* Quello in uso c'e' sempre, anche se l'elenco non lo porta (scritto a
         mano, o l'elenco non e' arrivato). */
      ...[...new Set([current, ...models].filter(Boolean))].map((id) => row(id, id)),
      note ? el('p', 'home-plan-sheet-sub', note) : null,
    ],
  });
  draw([], t('helpers.modelsLoading'));
  const provider = room.data?.default_provider;
  /* Il gateway manda oggetti (`{ id, … }`), come li legge `model-catalog.js`:
     presi per stringhe, ogni riga diceva «[object Object]» (04/12/2026). */
  rpc.providerModels({ provider }).then(
    (res) => {
      const ids = (res?.models || []).map((m) => m?.id || m).filter((m) => typeof m === 'string');
      if (sheet.open) draw(ids, ids.length ? '' : t('helpers.modelsNone'));
    },
    () => { if (sheet.open) draw([], t('helpers.modelsNone')); },
  );
}

function modelRow(room, { value, onOpen }) {
  const menu = el('div', 'home-rows home-peers-menu home-workshop-menu');
  const row = button('home-row is-slim', null, onOpen);
  row.dataset.workshop = 'helper-model';
  const tile = el('span', 'home-peers-tile is-plain');
  tile.appendChild(icon('ti-message-2'));
  row.append(tile, el('span', 'home-row-label', t('helpers.model')),
    el('span', 'home-row-value', value), icon('ti-chevron-right', 'home-row-go'));
  menu.appendChild(row);
  return menu;
}

/* ── Web ───────────────────────────────────────────────────────────────── */

/* Le tre lunghezze di una pagina letta e i tre tetti dei risultati. Quel che
   c'e' oggi sta in mezzo alla prima e in cima alla seconda: dei risultati si
   puo' solo scendere, perche' otto e' gia' quasi il massimo che il motore da'. */
const PAGE_CHARS = [['short', 6000], ['normal', 12000], ['long', 24000]];
const RESULTS = [2, 4, 8];

const saveWeb = (room, params) => save(room, () => api.updateWebSearch(params));

/** «Jenny va sul web»: l'interruttore e le due scelte. Il tempo di attesa
 *  resta nel file: viene da una misura, e uno sbagliato ferma le ricerche. A
 *  web spento le scelte restano a schermo, ferme. */
export function webPage(room) {
  const web = room.data?.web_search;
  if (!web) return [room._note(ts('loading'))];
  const on = web.enabled !== false;
  const cards = [
    stack({
      name: 'page', label: t('web.page'), note: t('web.pageNote'),
      options: PAGE_CHARS.map(([key, value]) => ({ value, label: t(`web.length.${key}`) })),
      /* Un numero scritto a mano nel file: corto, o sfonda la riga (50.000 → «50k»). */
      current: web.fetch_max_chars, extra: (v) => (v >= 1000 ? `${Math.round(v / 1000)}k` : String(v)),
      onPick: (v) => saveWeb(room, { fetch_max_chars: v }),
    }),
    stack({
      name: 'results', label: t('web.results'), note: t('web.resultsNote', { name: room.botName() }),
      options: RESULTS.map((v) => ({ value: v, label: String(v) })),
      current: web.max_results, extra: String,
      onPick: (v) => saveWeb(room, { max_results: v }),
    }),
  ];
  if (!on) {
    for (const card of cards) {
      card.classList.add('is-off');
      card.querySelectorAll('button').forEach((b) => { b.disabled = true; });
    }
  }
  return [
    room._menu([room._row({
      glyph: 'ti-world-search', label: ts('webAccess.enable', { name: room.botName() }),
      sub: t('web.sub'), action: 'web-switch', on, toggle: (next) => room._setWeb(next),
    })]),
    ...cards,
  ];
}

/* ── Motore ────────────────────────────────────────────────────────────── */

export function enginePage(room) {
  const agent = room.data?.agent;
  if (!agent) return [room._note(ts('loading'))];
  const windows = (agent.context_window_options || []).map((v) => ({ value: v, label: windowText(v) }));
  const everyoneOff = !agent.reasoning_effort || agent.reasoning_effort === 'none';
  return [
    stack({
      name: 'window', label: t('engine.window'), options: windows,
      current: agent.context_window_tokens, note: t('engine.windowNote'), extra: windowText,
      onPick: (v) => saveAgent(room, { context_window_tokens: v }),
    }),
    stack({
      name: 'effort', label: t('engine.effort'),
      options: EFFORTS.map((v) => ({ value: v, label: t(`helpers.effort.${v}`) })),
      current: agent.main_reasoning_effort, extra: String,
      note: t(everyoneOff ? 'engine.effortOff' : 'engine.effortNote'),
      onPick: (v) => saveAgent(room, { main_reasoning_effort: v }),
    }),
    stack({
      name: 'steps', label: t('engine.steps'),
      options: JENNY_STEPS.map((v) => ({ value: v, label: String(v) })),
      current: agent.max_tool_iterations, note: t('engine.stepsNote'), extra: String,
      onPick: (v) => saveAgent(room, { max_tool_iterations: v }),
    }),
    room._note(t('engine.modelNote')),
  ];
}

/* ── Aiutanti ──────────────────────────────────────────────────────────── */

export function helpersPage(room) {
  const agent = room.data?.agent;
  const helpers = agent?.helpers;
  if (!helpers) return [room._note(ts('loading'))];
  const all = helpers.all || {};
  const windows = (agent.context_window_options || []).map((v) => ({ value: v, label: windowText(v) }));
  const rows = (helpers.types || []).map((type) => {
    const row = room._row({
      glyph: HELPER_GLYPHS[type.name] || 'ti-tool', label: helperName(type.name), sub: helperLine(type),
      run: () => room.openHelper(type.name),
    });
    row.dataset.helper = type.name;
    if (hasOwn(type)) row.insertBefore(el('span', 'home-workshop-pill', t('helpers.own')), row.lastChild);
    return row;
  });
  return [
    room._sec(t('helpers.all')),
    modelRow(room, {
      value: all.model || t('helpers.likeJenny', { name: room.botName() }),
      onOpen: () => pickModel(room, {
        title: t('helpers.allModelTitle'), sameLabel: t('helpers.likeJenny', { name: room.botName() }),
        current: all.model,
        onPick: (model) => saveHelper(room, { model }),
      }),
    }),
    stack({
      name: 'all-window', label: t('helpers.window'),
      options: [{ value: null, label: t('helpers.noWindow') }, ...windows],
      current: all.context_window_tokens || null, note: t('helpers.windowNote'), extra: windowText,
      onPick: (v) => saveHelper(room, { context_window_tokens: v ?? '' }),
    }),
    stack({
      name: 'together', label: t('helpers.together'),
      options: TOGETHER.map((v) => ({ value: v, label: String(v) })),
      current: agent.max_concurrent_subagents, note: t('helpers.togetherNote'), extra: String,
      onPick: (v) => saveAgent(room, { max_concurrent_subagents: v }),
    }),
    room._sec(t('helpers.each')),
    room._menu(rows),
  ];
}

/** La pagina di un mestiere: le sue quattro scelte, tutte da «come tutti». */
export function helperPage(room, name) {
  const agent = room.data?.agent;
  const type = (agent?.helpers?.types || []).find((x) => x.name === name);
  if (!type) return [room._note(ts('loading'))];
  const c = type.chosen || {};
  const like = { value: null, label: t('helpers.likeAll') };
  const windows = (agent.context_window_options || []).map((v) => ({ value: v, label: windowText(v) }));
  const set = (field) => (v) => saveHelper(room, { type: name, [field]: v ?? '' });
  const nodes = [
    room._note(i18n.tOr(`home.workshopRoom.helpers.type.${name}.about`, '')),
    modelRow(room, {
      value: c.model || t('helpers.likeAllLine'),
      onOpen: () => pickModel(room, {
        title: helperName(name), sameLabel: t('helpers.likeAll'), current: c.model, onPick: set('model'),
      }),
    }),
    stack({
      name: 'effort', label: t('engine.effort'),
      options: [like, ...EFFORTS.map((v) => ({ value: v, label: t(`helpers.effort.${v}`) }))],
      current: c.reasoning_effort || null, extra: String, onPick: set('reasoning_effort'),
    }),
    stack({
      name: 'window', label: t('engine.window'), options: [like, ...windows],
      current: c.context_window_tokens || null, extra: windowText, onPick: set('context_window_tokens'),
    }),
    stack({
      name: 'steps', label: t('helpers.stepsTitle'),
      options: [like, ...stepChoices(type).map((v) => ({ value: v, label: String(v) }))],
      current: c.max_iterations || null, extra: String,
      note: type.cap ? t('helpers.stepsCap', { cap: type.cap }) : '',
      onPick: set('max_iterations'),
    }),
  ];
  if (hasOwn(type)) {
    const reset = button('home-peers-big home-workshop-reset', t('helpers.reset'), () => saveHelper(room, {
      type: name, model: '', reasoning_effort: '', context_window_tokens: '', max_iterations: '',
    }));
    reset.dataset.workshop = 'helper-reset';
    nodes.push(reset);
  }
  return nodes;
}

export { helperName };

/* ── Consumo ───────────────────────────────────────────────────────────── */

function dayMs(iso) {
  const [y, m, d] = String(iso).split('-').map(Number);
  return new Date(y, (m || 1) - 1, d || 1).getTime();
}

export function usagePage(room) {
  const usage = room.data?.usage;
  if (!usage) return [room._note(ts('loading'))];
  if (!usage.total_tokens) return [room._note(t('usage.empty'))];

  const nums = el('div', 'home-card home-workshop-nums');
  for (const [value, label] of [
    [usage.total_tokens_30d, t('usage.last30')],
    [usage.total_tokens_365d, t('usage.lastYear')],
    [usage.total_tokens, t('usage.ever')],
  ]) {
    const cell = el('div', 'home-workshop-num');
    cell.append(el('b', null, tokensText(value)), el('span', null, label));
    nums.appendChild(cell);
  }

  const nodes = [nums];
  const days = usage.days_30 || [];
  const peak = days.reduce((best, d) => (d.total_tokens > (best?.total_tokens || 0) ? d : best), null);
  if (days.length && peak) {
    const card = el('div', 'home-card home-workshop-month');
    card.appendChild(el('div', 'home-workshop-stack-label', t('usage.daily')));
    const bars = el('div', 'home-workshop-bars');
    bars.setAttribute('role', 'img');
    bars.setAttribute('aria-label', t('usage.peak', {
      day: shortDate(dayMs(peak.date)), n: tokensText(peak.total_tokens),
    }));
    for (const d of days) {
      const bar = el('i', d === peak ? 'is-peak' : '');
      bar.style.height = `${Math.round((d.total_tokens / peak.total_tokens) * 100)}%`;
      bar.dataset.day = d.date;
      bars.appendChild(bar);
    }
    const axis = el('div', 'home-workshop-axis');
    axis.append(el('span', null, shortDate(dayMs(days[0].date))), el('span', null, t('usage.today')));
    card.append(bars, axis, el('p', 'home-card-note', bars.getAttribute('aria-label')));
    nodes.push(card);
  }

  const facts = el('div', 'home-rows home-peers-menu home-workshop-menu');
  for (const [label, value] of [
    [t('usage.requests'), new Intl.NumberFormat(i18n.locale).format(usage.requests_30d || 0)],
    [t('usage.activeDays'), t('usage.outOf30', { count: usage.active_days_30d || 0 })],
  ]) {
    const row = el('div', 'home-row is-slim');
    row.append(el('span', 'home-row-label', label), el('span', 'home-row-value', value));
    facts.appendChild(row);
  }
  nodes.push(facts);
  return nodes;
}
