# Check Prompt (BooruLab)

Each term of a prompt checked against a database's tags. The prompt is passed on, and what was found is shown on the node.

## What it finds

- **unknown**: a tag the site does not have, with the closest real tags.
- **alias**: an old name, and the tag it means now (`forrest` → `forrest_(disambiguation)`).
- **unescaped**: brackets your syntax reads as weight, where a tag meant them (`3d (artwork)` → `3d_(artwork)`).
- **rare**: a tag on few posts.
- **unused**: a tag on no post.

## Inputs

- **prompt**: the prompt to check.
- **database**: whose tags to check against.
- **syntax**: the syntax the prompt is written in.
- **unknown_tags**: what the prompt passed on does with an unknown tag:
  - **leave out**;
  - **closest real tag**, which also updates old names and escapes brackets;
  - **keep**, which passes the prompt on as it is.

## Outputs

- **prompt**: the prompt passed on.
- **report**: what was found, one line per term.

## Tip

**Check tags**, in the toolbox above a selected prompt node, does the same on the spot and offers the corrected prompt.
