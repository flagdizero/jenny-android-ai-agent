/* Il ripasso del corso: quali carte oggi, come cambia una parola dopo una risposta,
   a che punto è ogni unità. Niente DOM e niente rete: lo usano lo schermo e i test.
   Le stesse regole, in Python, stanno nel lettore (run.py): se ne cambi una, cambia
   anche l'altra.

   Una parola ha due scatole: rb (riconoscerla: tedesco → italiano) e pb (produrla:
   italiano → tedesco), da 0 a 6, ognuna con la sua scadenza (rd, pd: "AAAA-MM-GG").
   Giusta quando scade: sale di una scatola e torna fra 1, 2, 4, 8, 16, 32 giorni.
   Sbagliata: torna alla scatola 1 e resta da fare oggi. Riconosciuta = rb ≥ 2,
   usata = pb ≥ 2: giusta almeno due volte, in due giorni diversi. `seen` è il giorno in
   cui l'hai studiata, `at` l'ultimo giorno in cui hai risposto.

   Una lezione (un'unità) ha quattro passi: Jenny te la presenta (`opened`), le parole
   nuove studiate una volta (hanno uno stato), le letture, la scena con Jenny (`trials`
   ok). È fatta quando ci sono tutti e quattro: si va avanti quanto si vuole, e a tenere
   in testa le parole ci pensa il ripasso di ogni giorno, non un muro di giorni. */
(function (root) {
  'use strict';

  const INTERVALS = [0, 1, 2, 4, 8, 16, 32];
  const TOP = INTERVALS.length - 1;
  const STEPS = ['incontro', 'parole', 'lettura', 'scena'];
  const DEFAULTS = { newPerDay: 8, reviewsPerDay: 60 };

  function pad(n) { return String(n).padStart(2, '0'); }
  function today(now) {
    const d = now || new Date();
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  }
  function addDays(day, n) {
    const [y, m, d] = day.split('-').map(Number);
    const t = new Date(Date.UTC(y, m - 1, d + n));
    return `${t.getUTCFullYear()}-${pad(t.getUTCMonth() + 1)}-${pad(t.getUTCDate())}`;
  }
  function dayNumber(day) {
    const [y, m, d] = day.split('-').map(Number);
    return Math.round(Date.UTC(y, m - 1, d) / 86400000);
  }
  /** Un numero fisso per una stringa: lo stesso qui e in run.py. */
  function hash(text) {
    let h = 0;
    for (const ch of String(text)) h = (h * 31 + ch.codePointAt(0)) % 1000003;
    return h;
  }
  /** La lista mescolata, sempre nello stesso modo per lo stesso *seed* (Fisher–Yates con un
   *  generatore lineare). Ordinare per `hash(seed:i)` non mescolava: con indici in fila
   *  l'hash cresce con l'indice, e la risposta giusta restava sempre la prima. */
  function shuffled(list, seed) {
    const out = list.slice();
    let state = (hash(seed) * 2654435761) % 4294967296 || 1;
    for (let i = out.length - 1; i > 0; i--) {
      state = (state * 1664525 + 1013904223) % 4294967296;
      const j = Math.floor((state / 4294967296) * (i + 1));
      [out[i], out[j]] = [out[j], out[i]];
    }
    return out;
  }

  /* ── le risposte scritte ───────────────────────────────────────────────── */

  function norm(text) {
    return String(text || '').toLowerCase()
      .replace(/ä/g, 'ae').replace(/ö/g, 'oe').replace(/ü/g, 'ue').replace(/ß/g, 'ss')
      .replace(/[^a-z0-9 ]+/g, ' ').replace(/\s+/g, ' ').trim();
  }
  function distance(a, b) {
    const row = Array.from({ length: b.length + 1 }, (_, i) => i);
    for (let i = 1; i <= a.length; i++) {
      let prev = row[0];
      row[0] = i;
      for (let j = 1; j <= b.length; j++) {
        const cur = row[j];
        row[j] = Math.min(row[j] + 1, row[j - 1] + 1, prev + (a[i - 1] === b[j - 1] ? 0 : 1));
        prev = cur;
      }
    }
    return row[b.length];
  }
  /** La forma da scrivere di una parola: «der Name» senza il plurale. */
  function answerOf(word) { return String(word.de || '').split(',')[0].trim(); }
  /** "ok", "almost" (un errore di battitura: vale, ma si mostra la forma giusta) o "no". */
  function checkTyped(given, expected) {
    const a = norm(given), b = norm(expected);
    if (!a) return 'no';
    if (a === b) return 'ok';
    if (b.length >= 5 && distance(a, b) === 1 && a.split(' ')[0] === b.split(' ')[0]) return 'almost';
    return 'no';
  }

  /* ── lo stato di una parola ────────────────────────────────────────────── */

  function learn(id, day) {
    return { id, rb: 0, rd: day, pb: 0, pd: addDays(day, 1), lapses: 0, seen: day };
  }
  /** La parola dopo una risposta. *kind*: 'r' riconoscere, 'p' produrre. */
  function answer(prog, kind, correct, day) {
    const p = Object.assign({}, prog, { at: day });
    const box = kind === 'r' ? 'rb' : 'pb', due = kind === 'r' ? 'rd' : 'pd';
    const wasDue = !p[due] || p[due] <= day;
    if (correct) {
      if (wasDue) {
        p[box] = Math.min(TOP, (p[box] || 0) + 1);
        p[due] = addDays(day, INTERVALS[p[box]]);
      }
    } else {
      p[box] = Math.min(p[box] || 0, 1);
      p[due] = day;
      p.lapses = (p.lapses || 0) + 1;
    }
    return p;
  }

  /* ── tutto lo stato, dai dati dell'app ─────────────────────────────────── */

  function placedUpto(db) {
    return (db.placement || []).reduce((m, r) => Math.max(m, Number(r.upto) || 0), -1);
  }

  /** Le parole di un'unità superata con la prova d'ingresso: sapute, e rimesse in giro
   *  piano piano nel primo mese, senza scriverle una per una. */
  function virtual(word, db) {
    const at = (db.placement || []).map((r) => String(r.ts || '').slice(0, 10)).sort().pop() || '2026-01-01';
    const off = 4 + (hash(word.id) % 28);
    return { id: word.id, rb: 3, rd: addDays(at, off), pb: 3, pd: addDays(at, off + 2), lapses: 0, virtual: true };
  }

  function compute(db, day) {
    const words = db.words || [];
    const units = (db.units || []).slice().sort((a, b) => a.n - b.n);
    const prefs = Object.assign({}, DEFAULTS, (db.prefs || [])[0] || {});
    const upto = placedUpto(db);
    const progress = {};
    for (const p of db.progress || []) progress[p.id] = p;
    const wordById = {};
    for (const w of words) wordById[w.id] = w;
    const unitOf = {};
    for (const u of units) for (const id of u.words || []) unitOf[id] = u.n;
    const eff = (w) => progress[w.id] || (unitOf[w.id] <= upto ? virtual(w, db) : null);

    const opened = new Set((db.opened || []).map((r) => Number(r.n)));
    const reads = {};
    for (const r of db.reads || []) if (Number(r.score) * 2 >= Number(r.total || 1)) reads[r.text] = true;
    const trials = new Set((db.trials || []).filter((r) => r.ok === true || r.ok === 'true').map((r) => Number(r.n)));

    const info = {};
    for (const u of units) {
      const ws = (u.words || []).map((id) => wordById[id]).filter(Boolean);
      const learned = ws.filter((w) => eff(w)).length;
      const texts = u.texts || [];
      const read = texts.filter((t) => reads[t]).length;
      const isOpen = opened.has(u.n) || u.n <= upto;
      const trial = trials.has(u.n);
      const done = { incontro: isOpen, parole: learned === ws.length, lettura: read === texts.length, scena: trial };
      const passed = u.n <= upto || STEPS.every((s) => done[s]);
      info[u.n] = { n: u.n, title: u.title, opened: isOpen, learned, wordsTotal: ws.length,
        read, readTotal: texts.length, trial, done, passed };
    }
    let through = 0;
    for (const u of units) { if (info[u.n].passed) through = u.n; else break; }
    const last = units.length ? units[units.length - 1].n : 0;
    /* Prima della prova d'ingresso il corso non è cominciato: unità 0 (come in run.py). */
    const started = upto >= 0 || opened.size > 0;
    const unitN = started ? Math.min(through + 1, last) : 0;
    const cur = info[unitN];
    let step = started ? 'fine' : 'inizio';
    /* Il passo è il primo che manca, nell'ordine: le letture fatte prima delle parole
       contano lo stesso, solo non si ripropongono. */
    if (cur && !cur.passed) step = STEPS.find((s) => !cur.done[s]) || 'scena';

    /* le carte di oggi: prima le più in ritardo */
    /* le parole dell'utente fuori programma e i suoi errori: carte anche loro */
    const mine = (db.mine || []).map((m) => Object.assign({ u: 0, mine: true }, m))
      .concat((db.errors || []).map((e) => Object.assign({ u: 0, mine: true, kind: 'error' }, e)));
    const due = [];
    for (const w of words.concat(mine)) {
      const p = eff(w);
      if (!p) continue;
      if (p.rd <= day) due.push({ word: w, kind: 'r', since: p.rd });
      if (p.rb >= 1 && p.pd <= day) due.push({ word: w, kind: 'p', since: p.pd });
    }
    due.sort((a, b) => (a.since < b.since ? -1 : a.since > b.since ? 1 : hash(a.word.id + a.kind + day) - hash(b.word.id + b.kind + day)));
    const learnedToday = Object.values(progress).filter((p) => p.seen === day && wordById[p.id]).length;
    /* Le parole nuove sono quelle della lezione aperta, in ordine; le tue parole e i tuoi
       errori ancora da vedere entrano nel ripasso. La dose del giorno è un consiglio. */
    const fresh = [];
    const u = units.find((x) => x.n === unitN);
    if (u && cur && cur.opened && !cur.passed) {
      for (const id of u.words || []) if (!progress[id] && wordById[id]) fresh.push(wordById[id]);
    }
    const mineNew = mine.filter((m) => !progress[m.id]);
    /* Per oggi hai fatto: niente più da ripassare, e un pezzo di lezione fatto oggi (o il
       corso finito). Le righe scritte dall'app portano `ts` in UTC: si guarda il giorno qui. */
    const onDay = (rows) => (rows || []).some((r) => r.ts && today(new Date(r.ts)) === day);
    const reviewedToday = Object.values(progress).filter((p) => p.at === day && p.seen !== day).length;
    const lessonToday = learnedToday > 0 || onDay(db.reads) || onDay(db.opened) || onDay(db.trials);
    const doneToday = due.length === 0 && mineNew.length === 0 && (lessonToday || step === 'fine');
    const known = words.filter((w) => { const p = eff(w); return p && p.rb >= 2; }).length;
    return {
      day, prefs, info, units, through, unitN, step, upto, last,
      placed: upto >= 0 || opened.size > 0,
      due: due.slice(0, prefs.reviewsPerDay), dueAll: due.length, mineNew,
      fresh, dose: Math.min(fresh.length, Math.max(0, prefs.newPerDay - learnedToday)), learnedToday,
      reviewedToday, lessonToday, doneToday,
      known, progress, eff,
    };
  }

  /* ── le carte ──────────────────────────────────────────────────────────── */

  /** Che esercizio fa una carta da produrre: cambia coi giorni e con la scatola. */
  function variant(word, prog, day) {
    if (word.kind === 'error') return 'order';
    const options = ['type'];
    if (word.art) options.push('article');
    if (word.gap) options.push('gap');
    const n = String(word.ex || '').split(/\s+/).filter(Boolean).length;
    if (!word.mine && n >= 3 && n <= 9) options.push('order');
    return options[(Number(prog && prog.pb) + dayNumber(day) + hash(word.id)) % options.length];
  }

  /** Quattro traduzioni fra cui scegliere: la giusta e tre di parole vicine nel corso. */
  function choices(word, words, day) {
    const near = words.filter((w) => w.id !== word.id && w.tr !== word.tr && Math.abs((w.u || 0) - (word.u || 0)) <= 3);
    const pool = near.length >= 3 ? near : words.filter((w) => w.id !== word.id && w.tr !== word.tr);
    const wrong = shuffled(pool, word.id + day).slice(0, 3).map((w) => w.tr);
    return shuffled([word.tr].concat(wrong), day + word.id);
  }

  /** Le parole di una frase, mescolate (mai nell'ordine giusto se si può evitare). */
  function scramble(sentence, seed) {
    const parts = String(sentence || '').replace(/[.!?]+$/, '').split(/\s+/).filter(Boolean);
    let out = shuffled(parts, seed);
    if (out.join(' ') === parts.join(' ') && parts.length > 1) out = parts.slice(1).concat(parts[0]);
    return out;
  }

  const SRS = {
    INTERVALS, STEPS, DEFAULTS,
    today, addDays, dayNumber, hash, shuffled, norm, distance, answerOf, checkTyped,
    learn, answer, compute, variant, choices, scramble,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = SRS;
  else root.SRS = SRS;
})(typeof self !== 'undefined' ? self : this);
