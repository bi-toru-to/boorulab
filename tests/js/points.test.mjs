// Points an extension opens for other extensions: whichever loads first, the entries
// meet in one list; a failed setup takes back what it added and the point it opened.
import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.document = { querySelector: () => null };

const { App } = await import("../../boorulab/gui/static/js/core/app.js");

test("the theme lists run by order, then by the name shown", () => {
  const app = new App();
  // A theme of one's own is named in its file; its id is its file's name.
  app.registerTheme({ id: "user-a", label: "Zebra", order: 60 });
  app.registerTheme({ id: "user-b", label: "Apple", order: 60 });
  app.registerTheme({ id: "saffron", label: "Saffron", order: 40 });
  app.registerTheme({ id: "blueprint", label: "Blueprint", order: 40 });
  app.registerTheme({ id: "dark", label: "Dark", order: 2 });
  app.registerTheme({ id: "light", label: "Light", order: 1 });
  app.registerTheme({ id: "ext-night", label: "Night" });
  assert.deepEqual(app.themeList().map((theme) => theme.label),
    ["Light", "Dark", "Blueprint", "Saffron", "Night", "Apple", "Zebra"]);
  assert.deepEqual(app.sorted("themes").map((theme) => theme.id).slice(-2), ["user-a", "user-b"]);
});

function quiet(fn) {
  const error = console.error;
  console.error = () => {};
  try { return fn(); } finally { console.error = error; }
}

test("an entry added before the point is opened is there when it is", () => {
  const app = new App();
  app.use({ setup: (a) => a.register("games", { id: "snake", label: "Snake", order: 20 }) },
    { id: "snake-game", source: "x" });
  app.use({ setup: (a) => {
    const games = a.openPoint("games", { label: "games", help: "Played while a job runs" });
    a.register("games", { id: "edge", label: "Stop at the edge", order: 10 });
    assert.deepEqual(games.entries().map((g) => g.id), ["edge", "snake"]);
  } }, { id: "minigames", source: "y" });
  const point = app.points.get("games");
  assert.equal(point.owner, "minigames");
  assert.deepEqual(app.extensions[0].contributed, { games: ["snake"] });
  assert.deepEqual(app.extensions[1].contributed, { points: ["games"], games: ["edge"] });
  assert.equal(app.openPoint("games").get("snake").owner, "snake-game");
});

test("the app's own kinds are not points, and register reaches them too", () => {
  const app = new App();
  assert.throws(() => app.openPoint("panels", { label: "x" }), /app's own/);
  assert.throws(() => app.openPoint("no spaces"), /name/);
  app.register("themes", { id: "paper", label: "Paper", href: "x.css" });
  assert.equal(app.contrib.themes.get("paper").label, "Paper");
  assert.equal(app.points.has("themes"), false);
});

test("a failed setup removes its entries and the empty point it opened", () => {
  const app = new App();
  const record = quiet(() => app.use({ setup: (a) => {
    a.openPoint("layouts-extra", { label: "layout kinds" });
    a.register("layouts-extra", { id: "one" });
    throw new Error("broken");
  } }, { id: "broken", source: "z" }));
  assert.equal(record.error, "broken");
  assert.equal(app.points.has("layouts-extra"), false);
  assert.deepEqual(app.sorted("layouts-extra"), []);
  // One others added to stays, without its owner.
  app.use({ setup: (a) => a.register("captions", { id: "short" }) }, { id: "adds", source: "a" });
  quiet(() => app.use({ setup: (a) => {
    a.openPoint("captions", { label: "caption styles" });
    throw new Error("broken");
  } }, { id: "opens", source: "b" }));
  assert.deepEqual(app.points.get("captions"), { id: "captions", label: "", help: "", owner: null });
  assert.deepEqual(app.sorted("captions").map((c) => c.id), ["short"]);
});

test("a setting another owner has is refused, and its extension rolled back", () => {
  const app = new App();
  app.use({ setup: (a) => a.registerSetting({ id: "page_size", label: "Posts per page" }) },
    { id: "core", source: "built-in" });
  quiet(() => app.use({ setup: (a) => {
    a.registerSetting({ id: "speedy_level", label: "Level" });
    a.registerSetting({ id: "page_size", label: "Mine now" });
  } }, { id: "speedy", source: "x" }));
  assert.match(app.extensions[1].error, /one of the app's own.*speedy_page_size/);
  assert.equal(app.contrib.settings.get("page_size").label, "Posts per page");
  assert.equal(app.contrib.settings.has("speedy_level"), false);
  // An extension may still change its own setting, as a web part re-registering it.
  app.use({ setup: (a) => {
    a.registerSetting({ id: "calm_mode", label: "Calm" });
    a.registerSetting({ id: "calm_mode", label: "Calm mode" });
  } }, { id: "calm", source: "y" });
  assert.equal(app.contrib.settings.get("calm_mode").label, "Calm mode");
});

test("settings declared in Python are their extension's, and one refused is its error", () => {
  const app = new App();
  app.use({ setup: (a) => a.registerSetting({ id: "theme", label: "Theme" }) }, { id: "core", source: "built-in" });
  app.extensions.push({ id: "pacer", contributed: {}, error: null });
  quiet(() => app.registerServerSettings([
    { id: "pacer_speed", label: "Speed", type: "range", owner: "pacer", section: "games" },
    { id: "theme", label: "Not mine", owner: "pacer" },
  ]));
  assert.equal(app.contrib.settings.get("pacer_speed").owner, "pacer");
  assert.equal(app.contrib.settings.get("theme").label, "Theme");
  assert.match(app.extensions.at(-1).error, /theme/);
  assert.equal(app._owner, "core");
});
