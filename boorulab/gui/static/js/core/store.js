// A tiny observable store: state is a plain object; listeners subscribe to keys.

export class Store {
  constructor(initial = {}) {
    this.state = { ...initial };
    this.listeners = new Map(); // key -> Set<fn>
  }

  get(key) { return this.state[key]; }

  /** Merge `patch` into the state and tell whoever listens to a changed key. */
  set(patch) {
    const changed = [];
    for (const [key, value] of Object.entries(patch)) {
      if (this.state[key] !== value) {
        this.state[key] = value;
        changed.push(key);
      }
    }
    const called = new Set();
    for (const key of [...changed, "*"]) {
      for (const fn of this.listeners.get(key) || []) {
        if (called.has(fn)) continue;
        called.add(fn);
        try { fn(this.state, changed); } catch (err) { console.error(err); }
      }
    }
    return changed;
  }

  /**
   * Call `fn(state)` when any of `keys` changes ("*" for every change).
   * @returns {() => void} unsubscribe
   */
  on(keys, fn) {
    const list = Array.isArray(keys) ? keys : [keys];
    for (const key of list) {
      if (!this.listeners.has(key)) this.listeners.set(key, new Set());
      this.listeners.get(key).add(fn);
    }
    return () => list.forEach((key) => this.listeners.get(key)?.delete(fn));
  }
}
