// Themes are CSS files of token overrides (see css/tokens.css). Choosing one swaps
// the stylesheet in <link id="theme">; "system" follows the operating system's light
// or dark choice and changes with it. Density and other numeric settings are tokens
// too, set here on :root.

const dark = window.matchMedia("(prefers-color-scheme: dark)"); // i18n: code

export function applyTheme(app) {
  const settings = app.settings || {};
  const link = document.getElementById("theme");
  let name = settings.theme || "system";
  if (name === "system" || !app.contrib.themes.has(name)) name = dark.matches ? "dark" : "light";
  const theme = app.contrib.themes.get(name);
  if (theme?.href && link.getAttribute("href") !== theme.href) link.setAttribute("href", theme.href);
  document.documentElement.dataset.theme = name;
  const root = document.documentElement.style;
  if (settings.tile_size) root.setProperty("--tile", `${settings.tile_size}px`);
}

export function watchTheme(app) {
  dark.addEventListener("change", () => applyTheme(app));
  app.store.on("settings", () => applyTheme(app));
  app.on("contribution", ({ kind }) => { if (kind === "themes") applyTheme(app); });
  applyTheme(app);
}
