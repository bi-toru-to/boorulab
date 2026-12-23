// ESLint for the app's and the ComfyUI pack's ES modules, and the front end's tests; CI runs
//   npx eslint@10 boorulab/gui/static/js comfyui/web tests/js
// There is no package.json (the front end has no build and no dependencies), so the rules
// are written here rather than imported from @eslint/js: the errors of its recommended set.

const browser = Object.fromEntries([
  "window", "document", "navigator", "location", "history", "localStorage", "sessionStorage",
  "fetch", "console", "setTimeout", "clearTimeout", "setInterval", "clearInterval",
  "requestAnimationFrame", "cancelAnimationFrame", "queueMicrotask", "structuredClone",
  "performance", "getComputedStyle", "matchMedia", "alert", "confirm", "prompt", "crypto",
  "URL", "URLSearchParams", "WebSocket", "AbortController", "Blob", "File", "FileReader",
  "FormData", "Headers", "Response", "Request", "TextEncoder", "TextDecoder", "Image",
  "DOMParser", "Event", "CustomEvent", "KeyboardEvent", "MouseEvent", "PointerEvent",
  "DragEvent", "ClipboardItem", "EventTarget", "Node", "Element", "HTMLElement",
  "HTMLInputElement", "HTMLSelectElement", "HTMLTextAreaElement", "HTMLImageElement",
  "ResizeObserver", "IntersectionObserver", "MutationObserver", "CSS", "devicePixelRatio",
  "innerWidth", "innerHeight", "scrollX", "scrollY", "screen", "open", "self",
].map((name) => [name, "readonly"]));

const rules = {
  "constructor-super": "error", "for-direction": "error", "getter-return": "error",
  "no-async-promise-executor": "error", "no-case-declarations": "error",
  "no-class-assign": "error", "no-compare-neg-zero": "error", "no-cond-assign": "error",
  "no-const-assign": "error", "no-constant-binary-expression": "error",
  "no-constant-condition": ["error", { checkLoops: false }], "no-debugger": "error",
  "no-delete-var": "error", "no-dupe-args": "error", "no-dupe-class-members": "error",
  "no-dupe-else-if": "error", "no-dupe-keys": "error", "no-duplicate-case": "error",
  "no-empty-character-class": "error", "no-empty-pattern": "error", "no-ex-assign": "error",
  "no-fallthrough": "error", "no-func-assign": "error", "no-global-assign": "error",
  "no-import-assign": "error", "no-invalid-regexp": "error", "no-loss-of-precision": "error",
  "no-misleading-character-class": "error", "no-new-native-nonconstructor": "error",
  "no-obj-calls": "error", "no-prototype-builtins": "error", "no-redeclare": "error",
  "no-self-assign": "error", "no-setter-return": "error", "no-shadow-restricted-names": "error",
  "no-sparse-arrays": "error", "no-this-before-super": "error", "no-undef": "error",
  "no-unexpected-multiline": "error", "no-unreachable": "error", "no-unsafe-finally": "error",
  "no-unsafe-negation": "error", "no-unsafe-optional-chaining": "error",
  "no-unused-labels": "error", "no-unused-private-class-members": "error",
  "no-unused-vars": ["error", { args: "none", caughtErrors: "none", ignoreRestSiblings: true }],
  "no-useless-backreference": "error", "no-useless-catch": "error", "no-with": "error",
  "require-yield": "error", "use-isnan": "error", "valid-typeof": "error",
  "no-eval": "error", "no-implied-eval": "error", "no-new-func": "error",
};

// t() and tn() translate (core/i18n.js): a variable or parameter of either name would hide
// them, and a text inside its scope would silently stay English.
const keepTranslators = { "no-restricted-syntax": ["error",
  ...[":function > Identifier.params", "VariableDeclarator > Identifier.id", "CatchClause > Identifier.param"]
    .map((selector) => ({ selector: `${selector}[name=/^tn?$/]`,
      message: "t and tn are the translation functions (core/i18n.js); name this otherwise" }))] };

export default [
  {
    files: ["**/*.js"],
    languageOptions: { ecmaVersion: 2024, sourceType: "module", globals: browser },
    rules,
  },
  {
    files: ["boorulab/gui/static/js/**/*.js"],
    rules: keepTranslators,
  },
  {
    // The front end's tests run under Node, standing in for the browser's globals.
    files: ["tests/js/**/*.mjs"],
    languageOptions: { ecmaVersion: 2024, sourceType: "module",
      globals: { ...browser, globalThis: "writable" } },
    rules,
  },
];
