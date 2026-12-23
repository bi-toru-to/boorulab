// What a post in the results is known by. Each site numbers its own posts, so in a
// search over several sites two rows can have one id; there a row is known by its site
// and id together. A search of one site knows its rows by id alone, as it always has --
// what the store's `selected` and `picked` hold, and what an extension reads there.

/** A row's key: its id, or `site:id` for a row of a several-site search. */
export const keyOf = (row) => (row?.db ? `${row.db}:${row.id}` : row?.id);

/** A key read back from text (an element's `data-key`): an id is a number again. */
export const asKey = (text) => (/^\d+$/.test(String(text)) ? Number(text) : text);

/** The row a key names, among the rows on screen. */
export const rowOf = (posts, key) => (posts || []).find((p) => keyOf(p) === key);

/** The post ids of some keys, for what takes ids: a key no row answers to is kept as it is. */
export const idsOf = (posts, keys) => keys.map((key) => rowOf(posts, key)?.id ?? key);

/** The referrer policy a row's files are asked for with: its own site's, where the page
 * shows several sites' files; else the page's. A site that wants none sends none. */
export const referrerOf = (row, page) => (row?.referrer ?? page) || "no-referrer";
