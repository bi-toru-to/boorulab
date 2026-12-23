# BooruLab translation kit

You are translating the user interface of **BooruLab** into one or more languages. This
folder holds everything you need, so nothing else has to be read. Work through it in the
order below, check your work with `check.py`, and leave the results in `out/`.

**Contents:** [What BooruLab is](#what-boorulab-is) · [Your task](#your-task) · [The entries](#the-entries) · [What is not translated](#what-is-not-translated) · [Words BooruLab never uses](#words-boorulab-never-uses) · [Style, by language](#style-by-language) · [Checking and handing back](#checking-and-handing-back) · [If something is unclear](#if-something-is-unclear)

## What BooruLab is

BooruLab is a free desktop program (it runs in the web browser, on the person's own
computer) for people who use **boorus**: tag-based image boards such as Danbooru,
Safebooru, e621 and Gelbooru. It keeps a site's whole catalogue on the person's disk, so they can:

- **search** it the way they would on the site, with booru syntax (`forest -night
  rating:safe score:>=50`), but with no limits;
- **filter** it far more finely, and see what each filter removed (the funnel);
- **save** exactly what they selected into folders, named their way, with a tag file
  beside each image if they want, resized if they want;
- keep **collections** of saved searches up to date, never saving the same file twice.

Its users are collectors, people gathering reference images, artists, and people who
just browse. It also works inside **ComfyUI**, an image-generation program.

The tone of the program is plain, friendly and exact: short sentences, everyday words,
no marketing, no exclamation marks. It talks to the person as "you" and says what will
happen ("Saves the posts into this folder; nothing is fetched twice").

## Your task

You need Python 3.9 or newer for the checker, and nothing else.

For each language you are asked to do (the person who gave you this kit will say which;
usually Japanese `ja`, Simplified Chinese `zh-Hans` and Russian `ru`):

1. **Make the language's folder**: `out/<code>/`, for example `out/ja/`. Then
   `python check.py ja` reads it: it lists each part as `0 of N translated` and counts
   every text as an error, which is where you start.
2. **Describe the language** in `out/<code>/meta.json`:
   `{"name": "日本語", "english": "Japanese", "dir": "ltr"}`.
   `name` is the language's name in itself, and `dir` is `rtl` only for a right-to-left
   language. `check.py` no longer reports `error [meta] 'meta.json'`.
3. **Translate the glossary first**: `glossary.json` lists BooruLab's core terms, each
   with what it means here. Write `out/<code>/glossary.json` as one object,
   `{"post": "投稿", "tag": "タグ", ...}`, one entry per term (use the `term` exactly as
   the key). Then use exactly these words everywhere: consistency matters more than any
   single choice. `check.py`'s warning that `glossary.json` is missing goes.
4. **Translate the parts**, one at a time: `parts/01-app-shell.json` to
   `parts/05-messages.json`. For each part write `out/<code>/<same file name>`, for
   example `out/ja/01-app-shell.json`, as **one JSON object** whose keys are the
   entries' `text` copied exactly, and whose values are your translations:

   ```json
   {
     "Save posts…": "投稿を保存…",
     "Saved the search as “{name}”.": "検索を「{name}」として保存しました。",
     "{n} posts": {"other": "{n} 件の投稿"}
   }
   ```

   When a part is done, `check.py` counts all of it, the two numbers the same:
   `01-app-shell: 410 of 410 translated`, say.

5. **Check** after each part:

   ```
   python check.py ja
   python check.py ja --part 01
   ```

   It lists what is missing or wrong. Fix every **error**; read the **warnings** and fix
   those that are real. When it says `0 errors` for every part, the language is done.

You can stop and resume at any time: the checker tells you what is left.

## The entries

Each part is a list of entries like this one:

```json
{"text": "Copy {n} post ids", "plural": true, "one": "Copy the post id",
 "placeholders": ["n"], "short": true,
 "where": "menus, commands and right-click menus",
 "places": [{"source": "gui/static/js/core.js:252",
             "code": "ctxItem(\"post\", { label: (ctx, a) => tn(\"Copy the post id\", \"Copy {n} post ids\", ..."}]}
```

- **`text`** is the English and the key. Copy it into your file exactly, character for
  character, including its punctuation, quotes and `{placeholders}`.
- A space at the **start or end** of a `text` (`" Its folders' files too"`, `" or "`)
  joins it to what the program puts beside it. Keep one there in the translation too,
  unless your language writes no space at that point. Japanese and Chinese usually do
  not, so leave it out there.
- **`where`** says where a person sees it, and **`places`** shows the code that shows it,
  which often tells you whether it is a button, a title, a tooltip or an error.
- **`short`: true** means a button, a menu entry, a tab or a heading. Keep the
  translation about as short as the English, or shorter.

### Placeholders

`{name}`, `{n}`, `{path}`… are filled in by the program. Keep each one exactly as it is,
and put it where your language's grammar wants it. Never translate what is inside the
braces.

- `{name!r}` puts the value in quotes ('river'). You may write `{name}` and your own
  quotation marks instead: `「{name}」`, `«{name}»`.
- `{n:,}` or `{size:.1f}` format a number: keep the part after the colon as it is.
- `{{` and `}}` are literal braces (the text shows `{id}`): keep them doubled.

### Plurals

An entry with `"plural": true` has a count `{n}`. Its `text` is the English plural and
`one` the English singular. Write the translation as an object with your language's
plural categories (CLDR):

- **Japanese, Chinese, Korean**: `{"other": "{n} 件の投稿"}`, with one form.
- **Russian, Ukrainian**: `{"one": "{n} пост", "few": "{n} поста", "many": "{n} постов", "other": "{n} поста"}`
  Here `one` is for 1, 21, 31…, `few` for 2–4, 22–24…, `many` for 0, 5–20, 25–30…, and
  `other` for fractions.
- **English-like languages** (German, Spanish, Portuguese…): `{"one": "...", "other": "..."}`.

`check.py` knows which categories each language needs. In the `one` form you may write
the number as a word ("the post") and leave `{n}` out, as the English does.

### Context

A `text` that starts with a bracket, such as `[layout] Save`, has a hint in brackets
telling two meanings of the same English apart. Translate only what follows the
bracket; never put the hint in your translation.

## What is not translated

Keep these exactly as they are, inside any translation:

- **Search syntax**: `rating:safe`, `score:>=50`, `order:score`, `-tag`, `~tag`,
  `list:name`, `pool:123`, and any other `word:value`.
- **Tag names and tag categories**: river, by_artist, artist, character, general, meta…
- **Site ratings**: safe, questionable, explicit, general, sensitive.
- **Key names**: Ctrl, Shift, Alt, Escape, Enter, F1, Ctrl+S.
- **Names**: BooruLab, ComfyUI, Danbooru, Safebooru, e621, Gelbooru, Python, JSON, CSV, Parquet,
  libvips, ffmpeg, A1111, Prompt Control.
- **File and code words**: file extensions (png, jpg, webm, .txt), `{id}`, `{artist}`,
  `md5`, `boorulab` commands (`boorulab locale new`), option names written in
  `code_style` such as `skip_obtained` or `check_free_space`, and paths.

## Words BooruLab never uses

BooruLab is used by artists and by communities wary of AI training and of scraping. Its
words are chosen with care, so keep the same care in every language:

- Never use words for **dataset**, **training (a model)**, **scraping** or **scraper**,
  even where English software might. Say *collection*, *save*, *folder*, *archive*,
  *references*, *tag files*.
- Never call anything **safe by default** or **safe mode**.
- Keep **ComfyUI** where the English names it; do not add other tool names.

## Style, by language

**All languages**
- Desktop-software conventions of the language: how its well-known programs (file
  managers, image editors, office software) word buttons, menus and settings.
- Menu entries and buttons as commands; headings as nouns; tooltips and messages as
  full sentences.
- `…` at the end of a menu entry or button means "opens a dialog": keep it.
- Use the language's own quotation marks for English “ ” and ' '.
- Numbers, sizes and dates are formatted by the program; do not add your own.

**Japanese (`ja`)**
- Messages, tooltips and help in です/ます form; buttons, menu entries, labels and
  headings in short plain forms (「保存」「投稿を保存…」「設定」).
- Full-width punctuation (、。「」（）：) in Japanese sentences; keep half-width in
  code, syntax and numbers.
- Katakana loanwords as Japanese software uses them (タグ, フィルター, フォルダー,
  ダウンロード, レイアウト); 投稿 for post.
- No spaces between Japanese and Latin text unless a placeholder needs one for clarity.

**Simplified Chinese (`zh-Hans`)**
- Mainland China software conventions (简体中文): 保存, 设置, 文件夹, 标签, 筛选,
  帖子 or 作品 for post (choose one in the glossary and keep it).
- Full-width punctuation（，。：“”（））in Chinese sentences; half-width in code,
  syntax and numbers.
- Concise; no 您 unless the sentence really needs it (use 你 or no pronoun).

**Russian (`ru`)**
- Polite, impersonal register; address the person with «вы» (lower case) only when a
  pronoun is needed.
- Buttons and menu entries in the infinitive («Сохранить», «Открыть папку…»);
  headings as nouns.
- «Ёлочки» for quotation marks; plural forms as described above.
- Keep translations compact: Russian runs longer than English, and buttons are narrow.

## Checking and handing back

- `python check.py <code>` checks everything in `out/<code>/`;
  `--part 02` checks one part.
- Errors are: an entry missing or empty, a placeholder lost or invented, a command
  option such as `--site` lost or changed, plural forms missing, a value that is neither text nor plural forms, a key that is not in the kit.
- Warnings are: a translation identical to the English (fine for names; not for
  sentences), a glossary term translated differently from the glossary, a long
  translation of a `short` entry.
- When every part checks clean, the language is done. Tell the person who gave you the
  kit, and they will import it with `boorulab locale import`.

Do not edit anything outside `out/`.

## If something is unclear

Ask the person who gave you the kit. A question about what an entry means can also go to
BooruLab's [issue tracker](https://github.com/bi-toru-to/boorulab/issues): name the entry's
key and the language.

Checked against BooruLab 0.1.0 by bi-toru-to.
