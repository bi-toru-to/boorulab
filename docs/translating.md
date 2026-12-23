---
type: how-to
version: 0.1.0
owner: bi-toru-to
---

# Translating BooruLab

This page is for translators. It shows how to add a language to BooruLab, a text at a time
or the whole app at once with a kit, and how to correct a few texts of a built-in language.
You need BooruLab installed (see the [README](https://github.com/bi-toru-to/boorulab/blob/main/README.md#install)) and a terminal.

The app speaks English, Japanese, Simplified Chinese and Russian. A language model made the
Japanese, Chinese and Russian translations, and corrections from people who speak them are
welcome: send them as the README's [Problems and questions](https://github.com/bi-toru-to/boorulab/blob/main/README.md#problems-and-questions)
says.

## Add a language

1. Start a language's file, naming its code, its own name and its English name. Korean, for
   example:

   ```bash
   boorulab locale new ko --name 한국어 --english Korean
   ```

   It says where it wrote the file:

   ```text
   wrote …\locales\ko.json: 2073 texts to translate. Put each translation in place of its empty value; one left empty shows in English.
   ```

   The file is in the config folder's `locales` folder, and Settings > General > Open the
   languages folder opens it.

2. Fill in the values you can. Each key is a text the app shows. Leave a value empty to show
   that text in English.
   - `{placeholders}` stay as they are, in whatever place your language puts them.
   - A text with a count takes its plural forms, e.g. `{"one": "…", "other": "…"}`.

3. Check the file:

   ```bash
   boorulab locale check ko
   ```

   It says how much is translated, then lists what is missing or wrong:

   ```text
   ko: 0 of 2073 texts translated (0%)
     missing: ' (declared in its file)'
   ```

4. Choose the language in Settings > General > Language, or let the app follow your
   system's language.

## Correct a built-in translation

To change a few texts of Japanese, Chinese or Russian and keep the rest, write a small file by
hand rather than with `locale new`:

1. In the config folder's `locales` folder, make a file named for the language: `ja.json`,
   `zh-Hans.json` or `ru.json`.
2. Put in it only the texts you correct, each English text as the key and your translation
   as the value:

   ```json
   {"Delete": "消去"}
   ```

   The key is the text exactly as the app shows it in English: switch Settings > General >
   Language to English to read it. `boorulab locale check ja` lists a key that matches no
   text as stale.

3. Reload the app's page. Those texts show your translation, and every other text keeps the
   built-in one.

## Translate the whole app at once

A kit suits a translation done in one go: by you, with others, or with a language model.

1. Write the kit into a new folder:

   ```bash
   boorulab locale kit my_kit
   ```

   It ends by saying where the translations go:

   ```text
   wrote the kit in my_kit: 2073 texts. Its README.md is the whole brief; translations go in my_kit\out.
   ```

   The kit holds a brief for the translator (`README.md`), a glossary of BooruLab's terms,
   every text in five parts with where it appears, a `check.py` that runs on its own, and an
   empty `out/` folder.

2. Translate, as the kit's `README.md` says, into its `out/` folder.

3. Bring the translation back:

   ```bash
   boorulab locale import my_kit
   ```

   It checks what is in `out/` and writes each language's file into the config folder's
   `locales` folder, as `locale new` does.

An extension's own texts are translated the same way, from its folder. The extensions' README
says how, under [Making one](https://github.com/bi-toru-to/boorulab-extensions#making-one).
