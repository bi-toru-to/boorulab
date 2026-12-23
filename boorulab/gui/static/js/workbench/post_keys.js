// The keys of a list of posts: the grid's tiles and the table's rows. The list is one
// Tab stop -- Tab comes in at the post last focused (else the selected one, else the
// first) and goes out past the rest -- so a long list is not a long Tab run, and tabbing
// never loads more posts. The arrow keys, Home and End move between the posts; Enter
// enlarges the one that has focus and Space picks it, as a click does. A key that takes
// the focus to the last row asks for the posts after it, as scrolling there does.

/** Where a key takes the focus from post `at`, among `count` posts shown `columns` to a
 * row: the post's place, or null for a key that moves nothing. */
export function moved(key, at, count, columns = 1) {
  const sideways = key === "ArrowLeft" || key === "ArrowRight";
  if (columns === 1 && sideways) return null; // a table's rows: nothing beside one
  const to = { ArrowLeft: at - 1, ArrowRight: at + 1, ArrowUp: at - columns, ArrowDown: at + columns,
    Home: 0, End: count - 1 }[key];
  if (to === undefined) return null;
  // Down from above a short last row lands on its last post.
  if (key === "ArrowDown" && to >= count) {
    return Math.floor(at / columns) < Math.floor((count - 1) / columns) ? count - 1 : null;
  }
  return to < 0 || to >= count || to === at ? null : to;
}

/** How many posts stand in the list's first row. */
function columnsOf(items) {
  const top = items[0].getBoundingClientRect().top;
  let count = 1;
  while (count < items.length && Math.abs(items[count].getBoundingClientRect().top - top) < 1) count += 1;
  return count;
}

/**
 * Give `list` the keys above. `item` selects a post's focusable element, `keyOf` reads
 * the post's key from one, `current` returns the selected post's element (or null), and
 * `enlarge(key)` and `pick(key, event)` do what the keys ask; `more()` is told when the
 * focus reaches the last row, to load the posts after it. A view calls the returned
 * `refresh()` after it draws: with `{ focus: true }` when it drew over the post that
 * had the focus, which then goes to that post's new element. `reset()` forgets the Tab
 * stop, for other results: theirs starts at the selected post or the first.
 */
export function postKeys(list, { item, keyOf, current = () => null, enlarge, pick, more = () => {} }) {
  let stop = null;
  let stopKey;
  const items = () => [...list.querySelectorAll(item)];
  const setStop = (el) => {
    if (stop === el) return;
    if (stop) stop.tabIndex = -1;
    stop = el;
    if (el) { el.tabIndex = 0; stopKey = keyOf(el); }
  };
  const itemOf = (event) => {
    const el = event.target.closest?.(item);
    return el && list.contains(el) ? el : null;
  };
  list.addEventListener("focusin", (event) => { const el = itemOf(event); if (el) setStop(el); });
  list.addEventListener("keydown", (event) => {
    const el = itemOf(event);
    if (!el || event.ctrlKey || event.altKey || event.metaKey) return;
    if (event.key === "Enter") {
      event.preventDefault(); // on a tile, Enter would otherwise click it
      enlarge(keyOf(el));
    } else if (event.key === " ") {
      if (el.tagName === "BUTTON") return; // a button's own Space is its click
      event.preventDefault();
      pick(keyOf(el), event);
    } else {
      const all = items();
      const at = all.indexOf(el);
      const columns = columnsOf(all);
      const to = moved(event.key, at, all.length, columns);
      const onward = ["ArrowRight", "ArrowDown", "End"].includes(event.key);
      if (to !== null) {
        event.preventDefault();
        // Before asking for more: a view may draw every post afresh as soon as it is
        // asked (the table does), and the focus then follows the post it is on.
        all[to].focus();
      }
      if (onward && (to ?? at) >= all.length - columns) more();
    }
  });
  return {
    reset() { stop = null; stopKey = undefined; },
    refresh({ focus = false } = {}) {
      if (!stop?.isConnected) {
        const all = items();
        stop = null;
        setStop(all.find((el) => keyOf(el) === stopKey) || current() || all[0] || null);
      }
      if (focus) stop?.focus();
    },
  };
}
