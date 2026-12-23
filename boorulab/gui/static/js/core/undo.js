// What Undo (Ctrl+Z) undoes: what a notice on the screen offers to undo, the newest first,
// as its button does, or the last change to the search where that is newer. The search is
// the Workbench's, so it is undone only there: on another screen nothing would show it.

/** The undoings notices offer. Each is `{at, run, shown, lasting?, about?}`: it can be used
 * while its notice is shown, and after that where `lasting()` says so. */
export class Undos {
  /** `failed(err)` is told of an undoing that raised. */
  constructor(failed, now = () => performance.now()) {
    this._failed = failed;
    this._now = now;
    this._offers = [];
    this._last = Promise.resolve();
  }

  /** Offer `run`; `close` takes its notice away. */
  add({ run, lasting, about }) {
    const offer = { at: this._now(), run, lasting, about, shown: true, close: () => {} };
    this._offers.push(offer);
    return offer;
  }

  /** Its notice is gone. */
  gone(offer) {
    offer.shown = false;
    if (!offer.lasting) this._drop(offer);
  }

  /** The newest that can be used now. */
  get next() { return this._offers.findLast((o) => o.shown || o.lasting()); }

  /** The newest whose notice is on the screen. */
  get shown() { return this._offers.findLast((o) => o.shown); }

  /** Undo it, once, after any that is still being undone. Where `run` gives null it was
   * refused for now, and a lasting one can be tried again. Where it gives false it is too
   * late, and so it is for the lasting ones about the same thing, made before it. */
  use(offer) {
    this._drop(offer);
    offer.close();
    offer.shown = false;
    this._last = this._last.then(offer.run).then((done) => {
      if (done === false) this._offers = this._offers.filter((o) => o.shown || o.about !== offer.about);
      if (done === null && offer.lasting) this._offers = [...this._offers, offer].sort((a, b) => a.at - b.at);
    }).catch((err) => this._failed(err));
    return this._last;
  }

  _drop(offer) { this._offers = this._offers.filter((o) => o !== offer); }
}

const searchShown = (app) => app.store.get("screen") === "workbench";

/** What Undo would do now, or nothing. */
function nextUndo(app) {
  const offer = app.undos.next;
  const search = searchShown(app) && app.qc.canUndo;
  if (offer && !(search && app.qc.changedAt > offer.at)) return () => app.undos.use(offer);
  return search ? () => app.qc.undo() : null;
}

export const canUndo = (app) => !!nextUndo(app);
export const undo = (app) => nextUndo(app)?.();
/** What Undo does over a dialog, whose keys are its own: only what a notice there offers,
 * as its button can be pressed too. Or null. */
export function undoOverDialog(app) {
  const offer = app.undos.shown;
  return offer ? () => app.undos.use(offer) : null;
}
export const canRedo = (app) => searchShown(app) && app.qc.canRedo;
