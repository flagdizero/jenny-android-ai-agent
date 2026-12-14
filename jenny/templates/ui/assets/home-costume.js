/** La casa — Impostazioni → Aspetto → Costume: la riga e il cassetto a carosello.
 *
 *  La riga e' un ritratto (14/12/2026): il viso del costume addosso in un
 *  quadrato da 64 px, il nome in grande e cosa fa il tocco. Prima era una
 *  miniatura da 30 px in fondo a una riga, e non la notava nessuno.
 *
 *  Il cassetto si apre sul costume che indossa adesso, **da solo**: gli altri
 *  si vedono appena, trasparenti e piu' piccoli ai lati, e mezzo secondo dopo
 *  l'apertura il carosello si sporge verso il prossimo e torna — c'e' altro,
 *  si scorre. Quello che arriva al centro saluta subito, mentre il dito lo
 *  porta, col saluto vero della
 *  mascotte (le stesse pose, le stesse animazioni di `mobile-style.css`), e
 *  finito il saluto resta a riposo felice: corpo e faccia a due livelli, col
 *  respiro della mascotte vera. Gli altri stanno a riposo con la faccia normale.
 *  Il bottone dice cosa succede al tocco: su quello che ha gia' addosso
 *  invita a scorrere, sugli altri la veste. Scelto, il cassetto si chiude e lei
 *  saluta col costume nuovo (`JennyMascot._applyMascotPrefs`).
 *
 *  Il costume e' una preferenza del telefono, come la taglia: `shared/mascot.js`.
 *  Il movimento ridotto toglie la spinta e il saluto; il carosello resta.
 */

import { i18n } from './shared/i18n.js';
import { botName } from './shared/bot-name.js';
import { el } from './shared/dom.js';
import { MASCOT_ART } from './shared/jenny-mascot.js';
import { MotionChannels } from './shared/mascot-motion.js';
import { COSTUMES, mascotCostume, setMascotCostume, wearing } from './shared/mascot.js';
import { closeActionSheet, closeOnVeil, openActionSheet } from './shared/sheet.js';

const IDLE = '/html-mobile/assets/jenny-idle.webp';
/* Il riposo a due livelli, come la mascotte fuori dal bordo: il corpo si veste,
   la faccia e' sempre di Jenny. Le tabelle sono quelle della mascotte. */
const BODY = MASCOT_ART.body;
const FACE = MASCOT_ART.face;
const WAVE = MASCOT_ART.wave;

/* Il carosello. La larghezza di una figura e' quanto si sposta il centro fra
   due costumi: piu' stretta della figura stessa, cosi' i vicini si affacciano. */
const NUDGE_AFTER_MS = 550;
const NUDGE_MS = 700;
const NUDGE_PX = 46;

function reducedMotion() {
  return globalThis.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
}

/** Il nome di un costume. Quello di sempre porta il nome di lei, anche rinominata. */
export function costumeName(id) {
  if (id === 'jenny') return botName.get();
  return i18n.t(`home.costume.names.${id}`);
}

export class HomeCostume {
  /** @param onChange  la riga di «Tu e Jenny» si riscrive da se'. */
  constructor({ onChange } = {}) {
    this.row = document.getElementById('home-jenny-costume-row');
    this.label = document.getElementById('home-jenny-costume-label');
    this.value = document.getElementById('home-jenny-costume-value');
    this.thumb = document.getElementById('home-jenny-costume-thumb');
    this.hint = document.getElementById('home-jenny-costume-hint');
    this.sheet = document.getElementById('home-costume-sheet');
    this._onChange = onChange;
    this._timers = [];
    this.row?.addEventListener('click', () => this.open());
    closeOnVeil(this.sheet, () => this.close());
    this.sheet?.addEventListener('close', () => this._stop());
  }

  applyTranslations() {
    if (this.label) this.label.textContent = i18n.t('home.costume.title');
    if (this.hint) this.hint.textContent = i18n.t('home.costume.rowHint');
    this.paintRow();
  }

  /** La riga: il ritratto del costume addosso e il suo nome. */
  paintRow() {
    const id = mascotCostume();
    if (this.value) this.value.textContent = costumeName(id);
    if (this.thumb) {
      const src = wearing(IDLE, id);
      if (this.thumb.getAttribute('src') !== src) this.thumb.src = src;
    }
  }

  open() {
    if (!this.sheet) return;
    this._stop();
    const current = mascotCostume();
    const track = el('div', 'home-costume-track');
    track.setAttribute('role', 'radiogroup');
    track.setAttribute('aria-label', i18n.t('home.costume.title'));
    const slides = COSTUMES.map((c) => this._slide(c.id, c.id === current));
    track.append(...slides);
    const car = el('div', 'home-costume-car');
    car.appendChild(track);
    const dots = el('div', 'home-costume-dots');
    dots.setAttribute('aria-hidden', 'true');
    for (let i = 0; i < slides.length; i += 1) dots.appendChild(el('i'));
    const go = el('button', 'home-costume-go');
    go.type = 'button';
    this._track = track;
    this._slides = slides;
    this._dots = dots;
    this._go = go;
    this._current = current;
    this._shown = -1;
    this._nudging = false;

    go.addEventListener('click', () => this._wear());
    for (const slide of slides) {
      // Un tocco su un vicino lo porta al centro: e' il gesto che ci si aspetta.
      slide.addEventListener('click', () => this._scrollTo(slides.indexOf(slide), true));
    }
    track.addEventListener('scroll', () => this._onScroll(), { passive: true });

    openActionSheet(this.sheet, {
      children: [el('h2', 'home-plan-sheet-title', i18n.t('home.costume.title')), car, dots, go],
      closeLabel: i18n.t('common.close'),
      onClose: () => this.close(),
    });
    const start = Math.max(0, slides.findIndex((s) => s.dataset.costume === current));
    this._scrollTo(start, false);
    this._shown = start;
    this._paint();
    if (!reducedMotion() && slides.length > 1) {
      this._later(() => this._nudge(start), NUDGE_AFTER_MS);
    }
  }

  close() {
    closeActionSheet(this.sheet);
    this._stop();
  }

  /* ── Il carosello ── */

  _slide(id, worn) {
    const slide = el('div', 'home-costume-slide');
    slide.dataset.costume = id;
    slide.setAttribute('role', 'radio');
    slide.setAttribute('aria-checked', String(worn));
    slide.setAttribute('aria-label', costumeName(id));
    // La struttura del saluto della mascotte: il riposo e i due fotogrammi.
    const fig = el('div', 'home-costume-fig');
    const squash = el('div', 'jenny-squash');
    const rest = el('div', 'jenny-rest');
    const face = this._img(worn ? FACE.happy : FACE.normal);
    rest.append(this._img(wearing(BODY, id)), face);
    const wave = el('div', 'jenny-wave');
    for (const [key, src] of Object.entries(WAVE)) {
      const frame = el('div', `jenny-wave-${key}`);
      frame.appendChild(this._img(wearing(src, id)));
      wave.appendChild(frame);
    }
    squash.append(rest, wave);
    fig.appendChild(squash);
    fig._motion = new MotionChannels(fig);
    fig._face = face;
    slide.append(
      fig,
      el('div', 'home-costume-floor'),
      el('div', 'home-costume-name', costumeName(id)),
      el('div', 'home-costume-now', worn ? i18n.t('home.costume.wearing') : ''),
    );
    return slide;
  }

  _img(src) {
    const im = document.createElement('img');
    im.src = src;
    im.alt = '';
    im.draggable = false;
    return im;
  }

  _scrollTo(i, smooth) {
    const slide = this._slides?.[i];
    if (!slide || !this._track) return;
    const left = slide.offsetLeft + slide.offsetWidth / 2 - this._track.clientWidth / 2;
    if (smooth && !reducedMotion()) this._track.scrollTo({ left, behavior: 'smooth' });
    else this._track.scrollLeft = left;
  }

  /* Ogni fotogramma dello scorrimento: piu' lontano dal centro, piu' piccolo,
     piu' basso e piu' trasparente; il nome si spegne prima, cosi' due nomi non
     si sovrappongono mai a meta' strada. Torna l'indice di quello al centro. */
  _paint() {
    const track = this._track;
    if (!track) return 0;
    const mid = track.scrollLeft + track.clientWidth / 2;
    let best = 0;
    let bestGap = Infinity;
    this._slides.forEach((slide, i) => {
      const center = slide.offsetLeft + slide.offsetWidth / 2;
      const gap = Math.abs(center - mid);
      const d = Math.min(gap / (slide.offsetWidth || 1), 1);
      slide.style.transform = `translateY(${d * 14}px) scale(${1 - d * 0.22})`;
      slide.style.opacity = String(1 - d * 0.5);
      const label = String(Math.max(0, 1 - d * 2.2));
      slide.querySelector('.home-costume-name').style.opacity = label;
      slide.querySelector('.home-costume-now').style.opacity = label;
      if (gap < bestGap) {
        bestGap = gap;
        best = i;
      }
    });
    // Solo quello al centro e' vivo: ai lati, grigi, stanno fermi.
    this._slides.forEach((slide, i) => slide.classList.toggle('is-center', i === best));
    [...this._dots.children].forEach((dot, i) => dot.classList.toggle('is-on', i === best));
    const id = this._slides[best].dataset.costume;
    const worn = id === this._current;
    this._go.disabled = worn;
    if (worn) {
      // La freccia guarda dove c'e' un altro costume: dopo, o se e' l'ultimo, prima.
      const ahead = best < this._slides.length - 1;
      const text = document.createTextNode(i18n.t('home.costume.swipe'));
      const chev = el('span', `home-costume-chev${ahead ? '' : ' is-back'}`, ahead ? '›' : '‹');
      this._go.replaceChildren(...(ahead ? [text, chev] : [chev, text]));
    } else {
      this._go.textContent = i18n.t('home.costume.wear', { name: costumeName(id) });
    }
    return best;
  }

  /* Il saluto parte nel fotogramma in cui un costume passa al centro, non
     quando lo scorrimento si ferma: aspettare l'assestamento lo faceva arrivare
     in ritardo. */
  _onScroll() {
    // La spinta muove lo scorrimento da se' e ridisegna a ogni suo fotogramma.
    if (this._nudging) return;
    cancelAnimationFrame(this._paintRaf);
    this._paintRaf = requestAnimationFrame(() => {
      const i = this._paint();
      if (i === this._shown || this._nudging) return;
      this._shown = i;
      this._greet(this._slides[i]);
    });
  }

  /* Saluta, e poi resta felice. Chi esce dal centro torna alla faccia normale:
     la felicita' e' di quello che hai davanti. */
  _greet(slide) {
    for (const other of this._slides) {
      if (other === slide) continue;
      const fig = other.querySelector('.home-costume-fig');
      fig._motion.stop('squash');
      this._face(fig, 'normal');
    }
    const fig = slide?.querySelector('.home-costume-fig');
    if (!fig) return;
    if (reducedMotion()) {
      this._face(fig, 'happy');
      return;
    }
    this._face(fig, 'normal');
    fig._motion.play('squash', 'greet', () => {
      this._face(fig, 'happy');
      fig._motion.play('squash', 'happy');
    });
  }

  _face(fig, mood) {
    const src = FACE[mood];
    if (fig._face.getAttribute('src') !== src) fig._face.src = src;
  }

  /* La spinta: il carosello si sporge verso il prossimo e torna, una volta.
     Lo scatto si spegne il tempo del gesto, o lo riporterebbe al centro a ogni
     fotogramma; e nessuno saluta, perche' nessuno e' arrivato. Il dito vince:
     un tocco sul carosello la ferma e rimette lo scatto. */
  _nudge(start) {
    const track = this._track;
    if (!track || !this.sheet?.open) return;
    const x0 = track.scrollLeft;
    const dir = start < this._slides.length - 1 ? 1 : -1;
    const t0 = performance.now();
    this._nudging = true;
    track.classList.add('is-nudging');
    const tick = (t) => {
      if (this._track !== track || !this._nudging) return;
      const k = Math.min((t - t0) / NUDGE_MS, 1);
      track.scrollLeft = x0 + dir * NUDGE_PX * Math.sin(Math.PI * k) * (1 - 0.15 * k);
      this._paint();
      if (k < 1) {
        this._nudgeRaf = requestAnimationFrame(tick);
        return;
      }
      track.scrollLeft = x0;
      this._endNudge();
    };
    track.addEventListener('pointerdown', () => this._endNudge(), { once: true });
    this._nudgeRaf = requestAnimationFrame(tick);
  }

  _endNudge() {
    cancelAnimationFrame(this._nudgeRaf);
    this._track?.classList.remove('is-nudging');
    this._nudging = false;
  }

  _wear() {
    const slide = this._slides?.[this._paint()];
    if (!slide) return;
    const id = slide.dataset.costume;
    this.close();
    if (id === mascotCostume()) return;
    setMascotCostume(id);
    this.paintRow();
    this._onChange?.();
  }

  _later(fn, ms) {
    this._timers.push(setTimeout(fn, ms));
  }

  _stop() {
    for (const t of this._timers) clearTimeout(t);
    this._timers = [];
    cancelAnimationFrame(this._paintRaf);
    this._endNudge();
    for (const slide of this._slides || []) {
      slide.querySelector('.home-costume-fig')?._motion.stopAll();
    }
    this._track = null;
  }
}
