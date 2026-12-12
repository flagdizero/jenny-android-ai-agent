"""«Tu e Jenny»: la striscia dei temi, e la riga della versione.

Il tema e' l'unica impostazione della casa il cui effetto e' tutto a schermo,
e per questo non apre una stanza: si tocca e c'e'. Le due cose che qui si
misurano non si vedrebbero guardando lo schermo una volta sola.

**Il quadrato porta tre tinte, non l'accento.** Fra ``chanel`` e ``pietra``
l'accento e' quasi lo stesso: con un pallino solo i due temi sarebbero due
pastiglie identiche, e la striscia smetterebbe di essere una scelta.

**La striscia si disegna una volta.** I sette temi non cambiano mentre guardi,
e ridisegnarli a ogni tocco butterebbe via lo scorrimento di lato — chi ha
appena scelto il settimo si ritroverebbe riportato al primo.

I membri si ritagliano dal sorgente e girano in node su un DOM finto:
``home-you.js`` importa ``theme.js``, che al caricamento tocca il documento e il
``localStorage``, e importarlo davvero vorrebbe dire montare il guscio per
provare una striscia. ``THEMES`` e ``swatchGradient`` invece sono **veri**: i
sette temi e i loro colori sono proprio cio' che non deve essere ricostruito a
mano.
"""

from __future__ import annotations

import json
import re

from support.js_harness import ASSETS, FAKE_ELEMENT, function, locale, member, requires_node, run_js

YOU_JS = ASSETS / "home-you.js"
THEME_JS = ASSETS / "shared" / "theme.js"
I18N_JS = ASSETS / "shared" / "i18n.js"


pytestmark = requires_node


def _const_block(source: str, name: str) -> str:
    m = re.search(rf"(?ms)^export const {re.escape(name)} = (?:\{{.*?^\}}|\[.*?^\]);$", source)
    assert m, f"const {name} non trovata"
    return m.group(0).removeprefix("export ")


_HARNESS = """
import assert from 'node:assert/strict';

const TRANSLATIONS = __TRANSLATIONS__;
const i18n = { locale: 'it', translations: TRANSLATIONS, __T__ };
/* Il nome di lei (`shared/bot-name.js`): qui quello di partenza. */
const botName = { get: () => 'Jenny', set() {}, onChange() { return () => {}; } };

__MAKE_EL__

const nodi = {};
/* Gli ascoltatori di pagina e di finestra, per tipo: la riga «Schermata Home»
   si ridisegna su `jenny-home-role` e rientrando nell'app. */
const heard = { window: {}, document: {} };
const fire = (where, type) => (heard[where][type] || []).forEach((fn) => fn());
const document = {
  createElement: (tag) => makeEl(tag),
  createDocumentFragment: () => makeEl('#fragment'),
  getElementById: (id) => (nodi[id] ||= makeEl('div')),
  addEventListener: (type, fn) => { (heard.document[type] ||= []).push(fn); },
};
/* Il guscio Android: assente finche' un test non lo monta. */
const window = {
  JennyNative: undefined,
  addEventListener: (type, fn) => { (heard.window[type] ||= []).push(fn); },
};

/* I sette temi sono veri; il motore che li applica no — `setTheme` scrive su
   `<html>`, sul `localStorage` e sulle barre di sistema di Android. Qui conta
   che la striscia chieda il tema giusto e si rimetta a posto dopo. */
__THEMES__
let lit = 'chanel';
const applied = [];
function currentTheme() { return THEMES.find((t) => t.id === lit) || THEMES[0]; }
function setTheme(id) {
  applied.push(id);
  lit = id;
  return currentTheme();
}

__SWATCH__
__SHORT_NAME__

class HomeYou {
  __CTOR__
  __OPEN__
  __APPLY_TRANSLATIONS__
  __PICK_THEME__
  __PAINT_THEMES__
  __THEME_CARD__
  __MARK_THEME__
  __SAY_THEME__
  __SHOW_VERSION__
  __SAY_JENNY__
  __CHOOSE_HOME__
  __SAY_HOME__
}

function room() {
  for (const k of Object.keys(nodi)) delete nodi[k];
  heard.window = {};
  heard.document = {};
  window.JennyNative = undefined;
  lit = 'chanel';
  applied.length = 0;
  return new HomeYou({});
}
"""


def _harness() -> str:
    src = YOU_JS.read_text(encoding="utf-8")
    theme = THEME_JS.read_text(encoding="utf-8")
    it = locale("it")
    return (
        _HARNESS.replace("__MAKE_EL__", FAKE_ELEMENT)
        .replace("__TRANSLATIONS__", json.dumps({"it": it}, ensure_ascii=False))
        .replace("__T__", member(I18N_JS.read_text(encoding="utf-8"), "t"))
        .replace("__THEMES__", _const_block(theme, "THEMES"))
        .replace("__SWATCH__", function(src, "swatchGradient"))
        .replace("__SHORT_NAME__", function(src, "shortThemeName"))
        .replace("__CTOR__", member(src, "constructor"))
        .replace("__OPEN__", member(src, "open"))
        .replace("__APPLY_TRANSLATIONS__", member(src, "applyTranslations"))
        .replace("__PICK_THEME__", member(src, "pickTheme"))
        .replace("__PAINT_THEMES__", member(src, "_paintThemes"))
        .replace("__THEME_CARD__", member(src, "_themeCard"))
        .replace("__MARK_THEME__", member(src, "_markTheme"))
        .replace("__SAY_THEME__", member(src, "_sayTheme"))
        .replace("__SHOW_VERSION__", member(src, "sayUpdates"))
        .replace("__SAY_JENNY__", member(src, "sayJenny"))
        .replace("__CHOOSE_HOME__", member(src, "chooseHome"))
        .replace("__SAY_HOME__", member(src, "_sayHome"))
    )


def _run_js(script: str) -> None:
    run_js(_harness() + "\n" + script)


# ── I tre colori ────────────────────────────────────────────────────────────


def test_a_swatch_carries_all_three_tints() -> None:
    """Non l'accento soltanto: e' lo sfondo a dire di che tema si tratta."""
    _run_js("""
      const g = swatchGradient(['#111111', '#222222', '#333333']);
      for (const c of ['#111111', '#222222', '#333333']) {
        assert.ok(g.includes(c), 'manca una tinta: ' + c);
      }
      assert.ok(/34%/.test(g) && /67%/.test(g), 'le tinte non sono divise in tre: ' + g);
    """)


def test_the_strip_shows_every_theme_with_its_own_colours() -> None:
    """Sette pastiglie, nell'ordine del registro, e ognuna coi suoi colori.

    Se il quadrato prendesse i colori di un tema solo — il primo, o quello
    acceso — la striscia sarebbe sette volte la stessa immagine.
    """
    _run_js("""
      const you = room();
      you.open();
      assert.equal(you.themesEl.children.length, THEMES.length);
      THEMES.forEach((theme, i) => {
        const card = you.themesEl.children[i];
        assert.equal(card.dataset.theme, theme.id, 'ordine diverso da quello del registro');
        const name = card.children[card.children.length - 1];
        assert.equal(name.textContent, shortThemeName(theme.label));
        const square = card.children[0];
        for (const c of theme.swatch) {
          assert.ok(square.style.background.includes(c),
                    theme.id + ' non porta ' + c + ': ' + square.style.background);
        }
      });
    """)


# ── Quale e' acceso ─────────────────────────────────────────────────────────


def test_the_ring_marks_exactly_the_one_that_is_on() -> None:
    _run_js("""
      const you = room();
      lit = 'kyoto';
      you.open();
      const litOnes = you.themesEl.children.filter((c) => c.classList.contains('is-on'));
      assert.equal(litOnes.length, 1, 'anelli accesi: ' + litOnes.length);
      assert.equal(litOnes[0].dataset.theme, 'kyoto');
      for (const card of you.themesEl.children) {
        assert.equal(card.attrs['aria-checked'],
                     String(card.dataset.theme === 'kyoto'),
                     card.dataset.theme + ': quel che si legge e quel che si vede non coincidono');
      }
    """)


def test_picking_a_theme_moves_the_ring_without_redrawing_the_strip() -> None:
    """Ridisegnare butterebbe via lo scorrimento di lato: chi ha appena scelto
    il settimo si ritroverebbe riportato al primo."""
    _run_js("""
      const you = room();
      you.open();
      const before = [...you.themesEl.children];
      you.pickTheme('y2k');
      assert.deepEqual(applied, ['y2k'], 'il tema non e\\u2019 stato applicato');
      assert.equal(you.themesEl.children.length, before.length);
      you.themesEl.children.forEach((card, i) => {
        assert.equal(card, before[i], 'la striscia e\\u2019 stata ridisegnata');
      });
      const litOnes = you.themesEl.children.filter((c) => c.classList.contains('is-on'));
      assert.equal(litOnes.length, 1);
      assert.equal(litOnes[0].dataset.theme, 'y2k', 'l\\u2019anello e\\u2019 rimasto sul tema di prima');

      /* E nemmeno riaprendo la stanza: da «Tu e Jenny» ci si torna a ogni
         giro, e senza la guardia le sette pastiglie diventano quattordici —
         un secondo elenco identico in coda al primo. */
      you.open();
      assert.equal(you.themesEl.children.length, THEMES.length, 'la striscia si accumula');
      you.themesEl.children.forEach((card, i) => {
        assert.equal(card, before[i], 'ridisegnata alla riapertura');
      });
    """)


def test_the_name_and_the_phrase_follow_the_theme_that_is_on() -> None:
    """Il nome non si traduce — «Jenny Kyoto» e' un nome — ma la frase che lo
    racconta si'."""
    _run_js("""
      const you = room();
      you.open();
      assert.equal(you.themeValue.textContent, THEMES.find((t) => t.id === 'chanel').label);
      assert.equal(you.themeDesc.textContent, i18n.t('themes.chanel.desc'));
      assert.ok(!you.themeDesc.textContent.startsWith('themes.'), 'la chiave grezza a schermo');

      you.pickTheme('stone');
      assert.equal(you.themeValue.textContent, THEMES.find((t) => t.id === 'stone').label);
      assert.equal(you.themeDesc.textContent, i18n.t('themes.stone.desc'));
      assert.notEqual(i18n.t('themes.stone.desc'), i18n.t('themes.chanel.desc'),
                      'due temi con la stessa frase: il banco non misura piu\\u2019 niente');
    """)


def test_the_words_come_back_when_the_language_changes() -> None:
    """Cambiata la lingua, la stanza si ridice: l'etichetta, la scheda
    dell'officina e la frase del tema."""
    _run_js("""
      const you = room();
      you.open();
      you.themeLabel.textContent = '';
      you.workshopName.textContent = '';
      you.workshopHint.textContent = '';
      you.themeDesc.textContent = '';
      you.jennyLabel.textContent = '';
      you.applyTranslations();
      assert.equal(you.themeLabel.textContent, i18n.t('settings.themeLabel'));
      assert.equal(you.workshopName.textContent, i18n.t('home.workshop'));
      assert.equal(you.workshopHint.textContent, i18n.t('home.you.workshopHint'));
      assert.equal(you.jennyLabel.textContent, i18n.t('home.jenny.title', { name: 'Jenny' }));
      assert.equal(you.themeDesc.textContent, i18n.t('themes.chanel.desc'));
    """)


# ── La versione ─────────────────────────────────────────────────────────────


def test_the_pill_keeps_the_word_that_tells_the_themes_apart() -> None:
    """Sei nomi su sette cominciano per «Jenny»: in una fila di pastiglie larghe
    56 px quella parola mangia il posto di quella che distingue, e a schermo
    restavano «Jenny Ky…», «Jenny Sti…», «Jenny Fu…» — tre pastiglie diverse
    che dicono la stessa cosa. Il nome intero resta dove c'e' posto."""
    _run_js("""
      assert.equal(shortThemeName('Jenny Kyoto'), 'Kyoto');
      assert.equal(shortThemeName("Synthwave '84"), 'Synthwave', 'l\u2019anno e\u2019 la coda del nome');
      assert.equal(shortThemeName('Chanel'), 'Chanel', 'un nome senza «Jenny» resta intero');
      const short = THEMES.map((t) => shortThemeName(t.label));
      assert.equal(new Set(short).size, THEMES.length, 'due temi con lo stesso nome corto');
      for (const name of short) {
        assert.ok(name.length <= 9, 'non ci sta nella pastiglia: ' + name);
        assert.ok(!name.startsWith('Jenny'), 'e\u2019 rimasto il nome di lei: ' + name);
      }
    """)


def test_the_version_rides_on_the_row_that_opens_the_updates() -> None:
    """Stava su una riga muta in fondo alla pagina, e un numero e basta non e'
    un'impostazione: e' un'etichetta. Adesso e' il valore della riga che porta
    agli aggiornamenti, come «grande» lo e' della riga che porta da lei.

    Il patto resta quello: un numero che non si sa non si scrive — una stringa
    vuota, non «versione {version}» con la graffa dentro.
    """
    _run_js("""
      const you = room();
      you.sayUpdates('');
      assert.equal(nodi['home-updates-value'].textContent, '',
        'una versione che non si sa e\u2019 finita a schermo');

      you.sayUpdates('0.11.0 \u00b7 aggiornata');
      assert.equal(nodi['home-updates-value'].textContent, '0.11.0 \u00b7 aggiornata');
      assert.ok(!nodi['home-updates-value'].textContent.includes('{'),
        'il segnaposto e\u2019 rimasto dentro');
    """)


def test_the_row_that_leads_to_her_says_how_she_is_now() -> None:
    """Una riga che non porta il suo valore e' un collegamento, non
    un'impostazione. Il valore lo compone la stanza di lei; qui si misura che
    arrivi a schermo, e che svuotarlo non lasci a mezz'aria quello di prima."""
    _run_js("""
      const you = room();
      you.sayJenny('piccola \u00b7 flottante');
      assert.equal(you.jennyValue.textContent, 'piccola \u00b7 flottante');
      you.sayJenny(undefined);
      assert.equal(you.jennyValue.textContent, '', 'il valore di prima e\u2019 rimasto');
    """)


# ── «Schermata Home» ────────────────────────────────────────────────────────


def test_the_home_screen_row_exists_only_in_the_android_shell() -> None:
    """Fuori dal guscio — o con un APK piu' vecchio della pagina, che non ha
    la domanda — non c'e' niente da scegliere: una riga che non apre niente
    sarebbe un tasto morto."""
    _run_js("""
      let you = room();
      you.open();
      assert.equal(nodi['home-row-launcher'].hidden, true, 'la riga c\u2019e\u2019 fuori da Android');

      you = room();
      window.JennyNative = { isDefaultHome: () => false };
      you.open();
      assert.equal(nodi['home-row-launcher'].hidden, true, 'la riga c\u2019e\u2019 senza la domanda');
    """)


def test_the_home_screen_row_says_who_is_the_home_and_follows_the_choice() -> None:
    """La riga porta il suo valore: il nome di lei, o «un'altra app». La scelta
    si fa fuori dalla WebView, e la riga la segue all'evento del guscio e
    rientrando nell'app."""
    _run_js("""
      const you = room();
      let held = false;
      const asked = [];
      window.JennyNative = { isDefaultHome: () => held, chooseHome: () => asked.push(1) };
      you.applyTranslations();
      you.open();
      const row = nodi['home-row-launcher'];
      assert.equal(row.hidden, false);
      assert.equal(nodi['home-launcher-label'].textContent, 'Schermata Home');
      assert.equal(nodi['home-launcher-value'].textContent, "un'altra app");

      row.listeners.click.forEach((fn) => fn());
      assert.equal(asked.length, 1, 'il tocco non chiede niente al guscio');

      held = true;
      fire('window', 'jenny-home-role');
      assert.equal(nodi['home-launcher-value'].textContent, 'Jenny', 'l\u2019esito della domanda non arriva');

      held = false;
      fire('document', 'visibilitychange');
      assert.equal(nodi['home-launcher-value'].textContent, "un'altra app", 'rientrando non si rilegge');
    """)


def test_a_failing_read_is_not_a_crash() -> None:
    """Un ponte che solleva lascia la riga a «un'altra app»: il tocco porta
    comunque alla scelta, e il resto della pagina si disegna."""
    _run_js("""
      const you = room();
      window.JennyNative = {
        isDefaultHome: () => { throw new Error('boom'); },
        chooseHome: () => { throw new Error('boom'); },
      };
      you.open();
      assert.equal(nodi['home-launcher-value'].textContent, "un'altra app");
      nodi['home-row-launcher'].listeners.click.forEach((fn) => fn());
    """)
