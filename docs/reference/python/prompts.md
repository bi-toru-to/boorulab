---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# Prompts

Reading a prompt's terms, checking them against a site's tags, and writing tags as a prompt. Import each name from `boorulab`, as in `from boorulab import check_prompt`. This page is part of the [Python library reference](index.md).

<!-- Written by scripts/docs_reference.py from the code: change the code, then run it. -->

## check_prompt {#check_prompt}

```python
check_prompt(
    text: str,
    vocab: TagVocab,
    *,
    syntax: str | PromptSyntax = "comfyui",
    rare_below: int = 100,
    suggestions: int = 3,
) -> PromptCheck
```

Check every term of `text` against `vocab` (a workspace's `vocab`).

For example:

```python
check = check_prompt("forest, rivr", ws.vocab)
print(check.ok, [term.text for term in check.unknown])  # False ['rivr']
```

A tag on fewer than `rare_below` posts is flagged `rare`, because a model
made from the site has seen it only a few times. An unknown tag gets up to
`suggestions` real tags that are close to it
([`suggest`](more.md#TagVocab-suggest)). A rare tag gets the tags it could
be a slip for, if those are used far more.

`syntax` names the tool whose prompt syntax is read: `"comfyui"`, `"a1111"`
or `"prompt_control"`. A [`PromptSyntax`](more.md#PromptSyntax) may be given
instead.

Without `vocab` it raises a ConfigError.

Source: [`boorulab/prompts.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/prompts.py)

## format_prompt {#format_prompt}

```python
format_prompt(
    tags: Iterable[str | tuple[str, float]],
    syntax: str | PromptSyntax = "comfyui",
    *,
    spaces: bool = True,
    sep: str = ", ",
) -> str
```

Write tag names as prompt text. `["blue_sky", ("3d_(artwork)", 1.2)]` becomes
`blue sky, (3d \(artwork\):1.2)` in ComfyUI syntax.

`tags` are names, or `(name, weight)` pairs. `syntax` is as
[`parse_prompt`](#parse_prompt) takes it. `spaces=False` keeps underscores, and `sep`
goes between the terms.

Source: [`boorulab/prompts.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/prompts.py)

## parse_prompt {#parse_prompt}

```python
parse_prompt(text: str, syntax: str | PromptSyntax = "comfyui") -> list[PromptTerm]
```

The terms of `text`, in order, each with its weight and kind.

For example:

```python
for term in parse_prompt("forest, (blue sky:1.2)"):
    print(term.tag, term.weight)
```

Weights follow the tool the syntax belongs to. `(a)` multiplies by 1.1 and can
be nested. `(a:1.3)` sets 1.3. A weight on a group, `(a, b:1.2)`, applies to
each term inside. A bracket with no partner is text, as the tools treat it.

`syntax` names the tool whose prompt syntax is read: `"comfyui"`, `"a1111"`
or `"prompt_control"`. A [`PromptSyntax`](more.md#PromptSyntax) may be given
instead.

Source: [`boorulab/prompts.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/prompts.py)
