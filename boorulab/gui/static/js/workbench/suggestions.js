// What the search box suggests for the word being typed: the server's sources
// (catalog.suggesters -- your aliases, search terms and their values, the tags, and
// extensions' sources in Python) and those registered in the browser
// (app.registerSuggester), merged by their order, each name once. A browser source
// that fails is logged and left out; the rest still answer.

/** Lists of suggestions as one: by their `order` (ties keep their place), each name
 * once, at most `limit`. */
export function mergeSuggestions(lists, limit) {
  const all = lists.flat().map((item, i) => ({ item, i }));
  all.sort((a, b) => (a.item.order ?? 50) - (b.item.order ?? 50) || a.i - b.i);
  const seen = new Set();
  const out = [];
  for (const { item } of all) {
    if (!item?.name || seen.has(item.name)) continue;
    seen.add(item.name);
    out.push(item);
    if (out.length >= limit) break;
  }
  return out;
}

/** Ask every source, here and on the server, what `word` might become. */
export async function askSuggesters(app, word, limit = 10) {
  const db = app.store.get("db");
  const orders = new Map((app.catalog?.suggesters || []).map((s) => [s.name, s.order]));
  const server = app.api.op("suggest", { db, needle: word, limit, terms: true })
    .then((found) => found.map((x) => ({ ...x, order: orders.get(x.source) ?? 50 })), () => []);
  const local = app.sorted("suggesters").map(async (s) => {
    try {
      const found = (await s.suggest(word, { db, limit, catalog: app.catalog }, app)) || [];
      return found.slice(0, limit).map((x) => ({ ...x, source: s.id, order: s.order ?? 50 }));
    } catch (err) {
      console.error(`suggestions from ${s.id}:`, err); // i18n: code
      return [];
    }
  });
  return mergeSuggestions(await Promise.all([server, ...local]), limit);
}
