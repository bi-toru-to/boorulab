"""Tag files: a post's tags, turned into the line saved beside its image.

A tag file is the output of a :class:`TagPipeline`: a sequence of small operations,
each either declarative (saved in a profile, shown in a GUI) or a Python callback (code
only), so a format nobody anticipated -- an ``@`` before artist tags only, say -- is a
pipeline rather than a feature request. :class:`~boorulab.options.TagFileOptions` is
the simple form, the switches a form shows; it compiles to a pipeline.

Two parts, the second depending on the first:

* :mod:`~boorulab.tagfiles.ops` -- the operations, and the functional spellings a recipe
  writes (``prefix("@", category="artist")``). The extension point: register an op and
  every pipeline loaded from JSON can use it.
* :mod:`~boorulab.tagfiles.pipeline` -- :class:`TagPipeline`: composition, the presets,
  the check against a site, and rendering, in two tiers -- once per *distinct* tag, then
  once per post. Pure: ``pipeline.lines(posts)`` is a preview, writing nothing.

Writing the files -- the sidecars beside each post and their tag counts, the only part
with side effects -- is :mod:`boorulab.tag_writer`'s :func:`~boorulab.tag_writer.write_tag_files`,
or ``ws.write_tag_files(posts)``. It sits apart because it names files the way a download
does, and profiles, which downloads read, hold pipelines.

The operations and the pipeline are importable from here: ``from boorulab import tagfiles as
tf; tf.TagPipeline.default().then(tf.prefix("@", category="artist"))``.

Two presets: :meth:`TagPipeline.default`, the recommended output, and
:meth:`TagPipeline.prompt`, a prompt in a given syntax.

**The site's words.** Category names (``artist``, ``contributor``) and rating names
(``safe``, ``explicit``) belong to the site, so a pipeline holds them as text and they
are resolved when the files are made, through the vocabulary's site. A pipeline saved
for e621 is plain data; :meth:`TagPipeline.check` says before a run whether a site has
every name it uses. ``rating`` is the library's own pseudo-category: a post's rating
written as a tag (:func:`rating_tag`).
"""

from __future__ import annotations

from .ops import (
    ALL_RATINGS,
    Append,
    Category,
    Categories,
    Dedupe,
    Drop,
    DropQualifier,
    DropWhere,
    Escape,
    Join,
    Limit,
    MapEach,
    MapLine,
    MapPost,
    MapTag,
    MapText,
    MinGlobalCount,
    OPS,
    PROMPT_ESCAPES,
    Prefix,
    Prepend,
    RatingTag,
    Rename,
    Replace,
    ReplaceInLine,
    SetCategory,
    Shuffle,
    StripParentheses,
    Suffix,
    TagInfo,
    TagOp,
    UnderscoresToSpaces,
    append,
    categories,
    dedupe,
    drop,
    drop_qualifier,
    drop_where,
    escape,
    join,
    limit,
    map_each,
    map_line,
    map_post,
    map_tag,
    map_text,
    min_global_count,
    prefix,
    prepend,
    rating_tag,
    read_rename_file,
    read_tag_list,
    register_op,
    rename,
    replace,
    replace_in_line,
    set_category,
    shuffle,
    strip_parentheses,
    suffix,
    tag_matches,
    tag_op_rows,
    underscores_to_spaces,
)
from .pipeline import (
    TagPipeline,
)

__all__ = [
    "ALL_RATINGS",
    "Append",
    "Categories",
    "Category",
    "Dedupe",
    "Drop",
    "DropQualifier",
    "DropWhere",
    "Escape",
    "Join",
    "Limit",
    "MapEach",
    "MapLine",
    "MapPost",
    "MapTag",
    "MapText",
    "MinGlobalCount",
    "OPS",
    "PROMPT_ESCAPES",
    "Prefix",
    "Prepend",
    "RatingTag",
    "Rename",
    "Replace",
    "ReplaceInLine",
    "SetCategory",
    "Shuffle",
    "StripParentheses",
    "Suffix",
    "TagInfo",
    "TagOp",
    "TagPipeline",
    "UnderscoresToSpaces",
    "append",
    "categories",
    "dedupe",
    "drop",
    "drop_qualifier",
    "drop_where",
    "escape",
    "join",
    "limit",
    "map_each",
    "map_line",
    "map_post",
    "map_tag",
    "map_text",
    "min_global_count",
    "prefix",
    "prepend",
    "rating_tag",
    "read_rename_file",
    "read_tag_list",
    "register_op",
    "rename",
    "replace",
    "replace_in_line",
    "set_category",
    "shuffle",
    "strip_parentheses",
    "suffix",
    "tag_matches",
    "tag_op_rows",
    "underscores_to_spaces",
]
