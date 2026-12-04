/** Shared Application State — global reactive state. */

export const AppState = {
  // Current view/mode
  currentMode: 'chat',

  // Se il prossimo messaggio parte in sola lettura. Lo scrive soltanto
  // `home-compose-menu.js`; lo leggono il placeholder del composer e `ws-manager`,
  // che lo mette nell'envelope di ogni invio.
  readonlyTurn: false,

  // Il tasto Piano nel composer di un quaderno (`home-plan.js`): se il prossimo
  // messaggio chiede un piano, e se rivede quello con questo id. A differenza
  // di `readonlyTurn`, `ws-manager` non li legge: valgono solo per il messaggio
  // del composer, che li passa esplicito (`HomePlan.composerExtra`), e il tasto
  // si spegne appena quel messaggio parte.
  planTurn: false,
  planRevise: null,

  // State change listeners
  _listeners: new Map(),

  on(key, callback) {
    if (!this._listeners.has(key)) this._listeners.set(key, []);
    this._listeners.get(key).push(callback);
  },

  set(key, value) {
    const oldValue = this[key];
    this[key] = value;
    if (this._listeners.has(key)) {
      this._listeners.get(key).forEach(cb => cb(value, oldValue));
    }
  }
};
