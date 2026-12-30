"""The tag vocabulary.

Tags are stored in the posts parquet as dense integer ids, so this table is what turns
them back into names and what a query's tag expression is resolved against.

Ids are assigned by descending ``post_count``. The win is not id density -- the real
export has 1,611,800 tags against a maximum site id of 1,713,415, so both need 21 bits
-- it is that the vast majority of the roughly 400 million tag references in the posts
table then point at low-numbered common tags, which parquet bit-packs hard inside each
row group. The site's own id is kept for cross-referencing but never used as the
in-parquet encoding.

Local ids shift whenever the database is rebuilt. That is harmless because queries and
saved profiles always name tags as strings and resolve them through this table.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator, Mapping

import polars as pl

from ..events import Stage
from ..paths import DbPaths, ensure_dirs, write_parquet_atomic
from .common import (
    TableBuild,
    table_builder,
    BuildReport,
    decompress,
    null_census,
    read_header,
    typed_columns,
)
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site
    from .aliases import TagAliases
    from .extra import ExtraTables

#: Whitespace a query may leave around a tag term. Deliberately not the default
#: str.strip() set, which also removes U+3000 -- a character that is part of 76
#: real tag names rather than padding around them. Built from ordinals so that no
#: escape sequence appears here to be mangled in transit.
QUERY_PADDING = " " + chr(9) + chr(13) + chr(10)


@table_builder
def build_tags_parquet(source: Path, paths: DbPaths, build: TableBuild) -> BuildReport:
    """Read the tags export and write ``tags.parquet``, reading it as ``site`` says."""
    site, reporter, cancel = build.site, build.reporter, build.cancel
    work_dir, keep_csv = build.work_dir, build.keep_csv
    report = BuildReport(source=source.name, site=site.name)

    with Stage(msg("build tags"), reporter, cancel=cancel) as stage:
        csv_path = source
        if source.suffix == ".gz":
            csv_path = decompress(
                source, work_dir / source.name[:-3], reporter=reporter, cancel=cancel
            )

        header = read_header(csv_path)
        mapping = site.export_spec().tags.map_header(
            header, table="tags", site=site.name, path=str(source)
        )
        report.notes.update(mapping.notes())
        report.blank_columns["tags"] = list(mapping.nulls())
        # Names are taken verbatim, deliberately NOT stripped: e621's profile reads them
        # with strip=False. 76 names in the real export carry a leading or trailing
        # U+3000 (ideographic space), and stripping collapses 57 of them onto an
        # existing name: 'blush' with 1,305,998 posts and 'blush　' with none become
        # the same key. Worse, a post's tag_string is split on the ASCII space only, so
        # its tokens keep the U+3000 -- stripping here would make those tokens
        # unresolvable.
        rows = pl.scan_csv(
            csv_path, has_header=True, quote_char='"', infer_schema_length=0, low_memory=True
        ).select(
            [
                pl.col(header).alias(name)
                for header, name in zip(mapping.read(), mapping.names(), strict=True)
            ]
        )
        frame = mapping.kept(rows).select(typed_columns("tags", mapping, site)).collect()
        cancel.check()
        write_vocab(frame, paths, site, report, counts_known="post_count" not in mapping.nulls())
        report.emit(stage)

        if csv_path != source and not keep_csv:
            csv_path.unlink(missing_ok=True)

    return report


def write_vocab(
    frame: pl.DataFrame,
    paths: DbPaths,
    site: Site,
    report: BuildReport,
    *,
    counts_known: bool = True,
) -> pl.DataFrame:
    """Write ``tags.parquet`` from canonical, typed tag rows; fills in ``report``.

    Shared by the build from the site's exports and the build from a BooruLab export,
    so local ids are assigned the same way whichever route the tags came by.
    """
    report.rows = frame.height
    report.nulls = null_census(frame)

    odd = int(frame.select((pl.col("name") != pl.col("name").str.strip_chars()).sum()).item() or 0)
    if odd:
        report.notes["names with surrounding whitespace (kept verbatim)"] = odd

    # A tag with no name is unusable, and a null post_count sorts unpredictably.
    frame = frame.filter(
        pl.col("name").is_not_null() & (pl.col("name").str.len_chars() > 0)
    ).with_columns(
        pl.col("post_count").fill_null(0),
        pl.col("category").fill_null(0),
    )

    # Defensive: the vocabulary is used to build a polars Enum, which requires
    # unique categories, so a duplicate name would fail the whole posts build far
    # from its cause. The real export has none, but keep the most-used row if a
    # future one does, and say so rather than failing.
    duplicates = frame.height - int(frame.select(pl.col("name").n_unique()).item())
    if duplicates:
        frame = frame.sort(["post_count", "site_id"], descending=[True, False]).unique(
            subset=["name"], keep="first", maintain_order=True
        )
        report.notes["duplicate tag names collapsed"] = duplicates

    # No rating pseudo-tags are added to the vocabulary: tag files supply the site's
    # rating names themselves (boorulab.tagfiles), so a database never needs a rebuild
    # for a site to name its ratings differently.
    vocab = (
        frame.sort(["post_count", "name"], descending=[True, False])
        .with_row_index("local_id")
        .with_columns(pl.col("local_id").cast(pl.UInt32))
        .select("local_id", "site_id", "name", "category", "post_count")
    )

    ensure_dirs(paths.db_dir)
    write_parquet_atomic(vocab, paths.tags, compression="zstd", statistics=True)

    report.rows = vocab.height
    report.output_bytes = paths.tags.stat().st_size
    report.notes["tags.parquet_rows"] = vocab.height
    used = int(vocab.select((pl.col("post_count") >= 1).sum()).item())
    report.notes["tags in use (post_count >= 1)"] = f"{used:,}"
    report.notes["unused tags"] = f"{vocab.height - used:,}"
    if not counts_known:
        report.notes[
            "tags: no post_count, so the vocabulary is in name order and "
            "'rarest' attributes pick by name"
        ] = True
    histogram = vocab.group_by("category").len().sort("category")
    report.domains["tag categories"] = [
        f"{site.category_name(c)}={n:,}"
        for c, n in zip(histogram["category"].to_list(), histogram["len"].to_list(), strict=True)
    ]
    unknown = sorted(set(histogram["category"].to_list()) - set(site.category_names()))
    if unknown:
        report.notes[f"tag category codes {site.name} does not name"] = unknown
    return vocab


def _edits(a: str, b: str, most: int) -> int:
    """How many edits make ``a`` into ``b`` -- a letter added, dropped or changed, or two
    neighbours swapped -- counted up to ``most``; more is ``most + 1``."""
    if abs(len(a) - len(b)) > most:
        return most + 1
    before: list[int] = []
    previous = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        row = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            row[j] = min(previous[j] + 1, row[j - 1] + 1, previous[j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                row[j] = min(row[j], before[j - 2] + 1)
        if min(row) > most:
            return most + 1
        before, previous = previous, row
    return min(previous[-1], most + 1)


#: Words a tag's name gains or loses in the writing with nothing else meant.
_JOINING = frozenset({"a", "an", "the", "own"})
_DIGIT = re.compile(r"\d")


def _plain(name: str) -> str:
    """``name`` without its joining words: ``hands_behind_the_back`` is
    ``hands_behind_back``. A name of joining words alone is kept as it is."""
    return "_".join(word for word in name.split("_") if word not in _JOINING) or name


def _words_apart(a: str, b: str) -> bool:
    """Whether ``a`` and ``b`` differ by whole words alone: the words of one are all in
    the other, in its order (``hands_behind_the_back`` and ``hands_behind_back``), and
    the shorter keeps more than half of the longer's words, one of two (``snowy_forest``
    and ``forest``), or the first half (``sunset_sky_at_dusk`` and ``sunset_sky``), or
    all but its joining words (``a_cat`` and ``cat``). ``cat_on_a_roof`` is not
    ``on_roof``: that drops what it is about."""
    short, long = sorted((a.split("_"), b.split("_")), key=len)
    if len(short) == len(long):
        return False
    rest = iter(long)
    if not all(word in rest for word in short):
        return False
    if 2 * len(short) > len(long) or len(long) == 2 or _plain(a) == _plain(b):
        return True
    return 2 * len(short) == len(long) and long[: len(short)] == short


def _rejoined(a: str, b: str) -> bool:
    """Whether ``b`` splits or joins ``a``'s words otherwise and changes more than one
    letter as well: ``best_quality`` and ``bestiality``, three edits apart, are two
    words and another one. A slip is mostly one or the other: ``masterpiece`` for
    ``master_piece``, or ``bleu_eyes`` for ``blue_eyes``."""
    if a.count("_") == b.count("_"):
        return False
    return _edits(a.replace("_", ""), b.replace("_", ""), 1) > 1


def _most(text: str) -> int:
    """How many edits a typo of ``text`` may take: one for up to four characters, two up
    to eight, three beyond."""
    return 1 if len(text) <= 4 else 2 if len(text) <= 8 else 3


def _typo(written: str, candidate: str) -> bool:
    """Whether ``candidate`` is ``written`` spelled right: a few edits away
    (:func:`_most`), and each word too or in its ending alone (``skies`` and ``sky``),
    without rejoining its words (:func:`_rejoined`). ``lying_on_bed`` is three edits
    from ``lying_on_food``, and another thing."""
    most = _most(written)
    if _edits(written, candidate, most) > most or _rejoined(written, candidate):
        return False
    words = written.split("_"), candidate.split("_")
    if len(words[0]) != len(words[1]):
        return True
    return all(
        _edits(a, b, _most(a)) <= _most(a) or _ending(a, b) for a, b in zip(*words, strict=True)
    )


def _ending(a: str, b: str) -> bool:
    """Whether words ``a`` and ``b`` differ in their last few letters alone, as a word's
    forms do: ``skies`` and ``sky``, ``wolves`` and ``wolf``; not ``chair`` and
    ``stairs``."""
    same = len(os.path.commonprefix([a, b]))
    return same >= 2 and max(len(a), len(b)) - same <= 3


def _close(written: str, candidate: str) -> bool:
    """Whether ``candidate`` may be what ``written`` meant: a typo's correction
    (:func:`_typo`), or a word more or less (:func:`_words_apart`)."""
    return _typo(written, candidate) or _words_apart(written, candidate)


#: Where a rare tag's slip is looked for: its slip may not be among the first three.
_RARE_LOOKED_AT = 8

#: The category code a tag gets on these sites when nobody chose one (general). A rare
#: tag in it may be a slip for a tag of any category; one put in another category by
#: hand (a character, an artist) is a name, meant as written: ``popy`` is not ``pony``.
_UNCHOSEN = 0


def slip_for(written: str, tag: str) -> bool:
    """Whether ``written`` reads as a slip for ``tag``: one edit away (``bleu_eyes`` for
    ``blue_eyes``), or apart by joining words alone (``sitting_on_the_ground`` for
    ``sitting_on_ground``). Narrower than :meth:`TagVocab.suggest`, which serves a name
    that is no tag: this one is for a name that is a tag, and may be meant as written.
    Names apart in their digits alone are two tags (``2027`` and ``2023``), not a slip."""
    if _DIGIT.sub("0", written) == _DIGIT.sub("0", tag):
        return False
    if _edits(written, tag, 1) <= 1:
        return True
    return _plain(written) == _plain(tag)


# TagVocab holds Arrow series, not Python containers. Measured on the 1,611,800-tag
# vocabulary, against an earlier version built from a Python list and a name->id dict:
#
#   operation                   before      after
#   load                        0.71 s      0.12 s
#   resident memory             0.47 GB     0.31 GB
#   resolve("landscape*")       250.8 ms    0.21 ms
#   resolve("*_(artwork)")      316.0 ms    47.4 ms
#   search("land")              106.9 ms    5.4 ms
#
# A trailing wildcard is a range between two binary searches. A leading wildcard has no
# prefix to narrow by and still looks at every name, which is why search_stream exists.
class TagVocab:
    """A database's tags: each tag's name, id, category and post count, and the lookups
    a query makes over them. A workspace's is ``ws.vocab``.

    A build numbers the tags in order of post count, so the most-used tags have the
    lowest ids. Tags added later, by appending an export, are numbered after them.
    The names are kept twice, in id order and sorted, so a lookup by name is a binary
    search.
    """

    __slots__ = (
        "_names",
        "_categories",
        "_post_counts",
        "_sorted_names",
        "_sorted_ids",
        "site",
        "aliases",
        "tables",
    )

    def __init__(
        self,
        names: pl.Series,
        categories: pl.Series,
        post_counts: pl.Series,
        sorted_names: pl.Series,
        sorted_ids: pl.Series,
        site: Site | None = None,
    ) -> None:
        self._names = names
        self._categories = categories
        self._post_counts = post_counts
        self._sorted_names = sorted_names
        self._sorted_ids = sorted_ids
        #: The site these tags belong to. Everything that takes a vocabulary -- tag
        #: files, templates, the downloader -- reads the site's names through it.
        self.site = site
        #: Old names and the tags they now mean (:class:`~boorulab.db.aliases.TagAliases`),
        #: when the database has them; a literal term is read through them, as the
        #: site reads a search.
        self.aliases: TagAliases | None = None
        #: The database's extra tables (:class:`~boorulab.db.extra.ExtraTables`), when
        #: it was loaded from one: what a tag step reads beyond the tags.
        self.tables: ExtraTables | None = None

    @classmethod
    def load(cls, path: Path, site: Site | None = None, *, aliases: Path | None = None) -> TagVocab:
        """The vocabulary in the file ``path``. With ``aliases``, the alias table in the
        file ``aliases`` is read too.

        ``site`` is the site the tags are from, and the default site is used without
        one.
        """
        frame = pl.read_parquet(path, columns=["local_id", "name", "category", "post_count"]).sort(
            "local_id"
        )
        order = frame.sort("name")
        vocab = cls(
            names=frame["name"],
            categories=frame["category"],
            post_counts=frame["post_count"],
            sorted_names=order["name"],
            sorted_ids=order["local_id"],
            site=site,
        )
        if aliases is not None:
            from ..sites import site_of
            from .aliases import TagAliases

            vocab.aliases = TagAliases.load(aliases, site_of(site))
        return vocab

    @classmethod
    def from_names(
        cls, names: list, categories: Mapping[str, int], site: Site | None = None
    ) -> TagVocab:
        """A small vocabulary of ``names``, numbered in order. Each takes its category
        code from ``categories``, or 0 when none is given. It is for posts with no
        database behind them, such as a live search's, whose tags come as names.

        ``site`` is the site the tags are from, and the default site is used without
        one.
        """
        names = list(dict.fromkeys(names))
        frame = pl.DataFrame(
            {
                "local_id": pl.Series(range(len(names)), dtype=pl.UInt32),
                "name": pl.Series(names, dtype=pl.String),
                "category": pl.Series([int(categories.get(n, 0)) for n in names], dtype=pl.UInt8),
                "post_count": pl.Series([0] * len(names), dtype=pl.UInt32),
            }
        )
        order = frame.sort("name")
        return cls(
            names=frame["name"],
            categories=frame["category"],
            post_counts=frame["post_count"],
            sorted_names=order["name"],
            sorted_ids=order["local_id"],
            site=site,
        )

    def __len__(self) -> int:
        return self._names.len()

    def __contains__(self, name: str) -> bool:
        return self.id_of(name) is not None

    @property
    def names(self) -> pl.Series:
        """Every tag's name, in id order."""
        return self._names

    @property
    def categories(self) -> pl.Series:
        """Every tag's category code, in id order."""
        return self._categories

    @property
    def post_counts(self) -> pl.Series:
        """How many posts each tag is on, in id order."""
        return self._post_counts

    def id_of(self, name: str) -> int | None:
        """The id of the tag ``name``, or None when there is no such tag.

        It is a binary search over the sorted names, which costs a microsecond and
        needs no dictionary of every name.
        """
        position = int(self._sorted_names.search_sorted(name, "left"))
        if position >= self._sorted_names.len():
            return None
        if self._sorted_names[position] != name:
            return None
        return int(self._sorted_ids[position])

    def name_of(self, local_id: int) -> str:
        """The name of the tag whose id is ``local_id``."""
        return self._names[local_id]

    def alias_of(self, name: str) -> str | None:
        """The tag that ``name`` is an old name for, when the site's aliases say so and
        that tag is here.

        A site searched for an old name finds the posts of the tag it now means
        (``trees`` finds ``tree``), and so does a query here. The target must be in
        the vocabulary. Otherwise a typo could become an error about a different
        name.
        """
        if self.aliases is None:
            return None
        target = self.aliases.target(name.strip(QUERY_PADDING).lower())
        if target is None or self.id_of(target) is None:
            return None
        return target

    def category_of(self, name: str) -> int | None:
        """The category code of the tag ``name``, or None when there is no such tag."""
        index = self.id_of(name)
        return None if index is None else int(self._categories[index])

    def post_count_of(self, name: str) -> int | None:
        """How many posts the tag ``name`` is on, or None when there is no such tag."""
        index = self.id_of(name)
        return None if index is None else int(self._post_counts[index])

    # -- pattern matching ---------------------------------------------------------

    def _prefix_range(self, prefix: str) -> tuple[int, int]:
        """Half-open range in sorted order covering every name starting with prefix."""
        low = int(self._sorted_names.search_sorted(prefix, "left"))
        # U+10FFFF sorts above any character that can follow the prefix, so this is the
        # first name that no longer starts with it.
        high = int(self._sorted_names.search_sorted(prefix + "\U0010ffff", "left"))
        return low, high

    def resolve(self, pattern: str) -> tuple[int, ...]:
        """The ids of the tags that one query term matches.

        A wildcard is expanded here, once, into a list of ids. The filter can then
        compare sets of numbers, and need not run a pattern against every row of the
        posts table.

        A plain name is a binary search. A pattern that ends in a wildcard, such as
        ``art*``, is a range of the sorted names. Any other pattern is matched
        against every name, narrowed by the letters the pattern begins with.
        """
        # Strip only the ASCII whitespace a query may leave around a term.
        # A bare str.strip() also removes U+3000, which is part of 76 real tag
        # names, so it would make every one of them unresolvable.
        pattern = pattern.strip(QUERY_PADDING).lower()
        if not pattern:
            return ()

        if "*" not in pattern and "?" not in pattern:
            # An alias wins over the old name's own row: the site moved its posts to
            # the target, so the old name's count, if any, is stale.
            index = self.id_of(self.alias_of(pattern) or pattern)
            return () if index is None else (index,)

        prefix = _literal_prefix(pattern)

        # `art*` -- the whole pattern is a prefix, so the range is the answer.
        if pattern == prefix + "*":
            low, high = self._prefix_range(prefix)
            return tuple(int(i) for i in self._sorted_ids[low:high])

        regex = _wildcard_regex(pattern)
        if prefix:
            low, high = self._prefix_range(prefix)
            if low >= high:
                return ()
            candidates = self._sorted_names[low:high]
            ids = self._sorted_ids[low:high]
            mask = candidates.str.contains(regex)
            return tuple(int(i) for i in ids.filter(mask))

        # Leading wildcard: no prefix to narrow with, so scan every name -- but in
        # Rust, not in a Python loop.
        mask = self._names.str.contains(regex)
        return tuple(int(i) for i in mask.arg_true())

    def search(self, needle: str, limit: int = 25) -> list[dict[str, object]]:
        """The tags that match what is being typed, best first, for autocomplete.

        Names that start with ``needle`` come first, then names with a word that
        starts with it (after ``_`` or a bracket), then the rest. Within each group
        the most-used come first. A match can be anywhere in a name, because the part
        people remember is often in the middle. ``fores`` gives ``forest`` before
        ``rainforest``.

        ``limit`` is the most to give.
        """
        from ..sites import site_of

        needle = needle.strip().lower()
        if not needle:
            return []
        hits = self._names.str.contains(needle, literal=True).arg_true()
        found = pl.DataFrame({"id": hits, "name": self._names.gather(hits)})
        word = r"[_(]" + re.escape(needle)
        best = (
            found.with_columns(
                rank=pl.when(pl.col("name").str.starts_with(needle))
                .then(0)
                .when(pl.col("name").str.contains(word))
                .then(1)
                .otherwise(2)
            )
            .sort(["rank", "id"])
            .head(limit)
        )
        names = site_of(self).category_names()
        return [
            {
                "id": index,
                "name": name,
                "category": names.get(int(self._categories[index]), "?"),
                "post_count": int(self._post_counts[index]),
            }
            for index, name in zip(best["id"].to_list(), best["name"].to_list(), strict=True)
        ]

    def search_stream(
        self, needle: str, *, limit: int = 25, chunk: int = 200_000
    ) -> Iterator[dict[str, Any]]:
        """Yield the tags that match ``needle`` as they are found, best first.

        It is for an interface that shows results as they arrive and does not wait
        for every name to be looked at. Ids are in order of use, so the first
        ``chunk`` of names already holds the most-used matches.

        ``limit`` is the most to give.
        """
        from ..sites import site_of

        needle = needle.strip().lower()
        if not needle:
            return
        names = site_of(self).category_names()
        found = 0
        total = self._names.len()
        for start in range(0, total, chunk):
            window = self._names[start : start + chunk]
            hits = window.str.contains(needle, literal=True).arg_true()
            for offset in hits:
                index = start + int(offset)
                yield {
                    "id": index,
                    "name": self._names[index],
                    "category": names.get(int(self._categories[index]), "?"),
                    "post_count": int(self._post_counts[index]),
                }
                found += 1
                if found >= limit:
                    return

    def suggest(self, name: str, n: int = 3, *, cutoff: float = 0.6) -> list[dict[str, object]]:
        """Real tags close to ``name``, best first: for a typo, or for a prompt's
        spelling.

        ``name`` is read as a prompt writes it: spaces for underscores, any case, and
        prompt escapes (``\\(``) undone. A misspelling is compared with a limited set
        of candidates, never the whole vocabulary. They are the most-used 2,000 names
        that share its first three characters, the most-used 500 that share its first
        character (``tial`` is ``tail``), and the most-used 200 that contain its
        longest word.

        A candidate corrects a typo only when it is a few edits away: one for a name
        of up to four characters, two for up to eight, three beyond that. A candidate
        that both joins or splits words and changes letters is left out. A prompt's
        wording with one word more or fewer counts as well: ``hands_behind_the_back``
        is ``hands_behind_back``. The name without its joining words (``a``, ``the``
        and so on) is compared too, and is looked up as an old name.

        Each candidate is scored by how alike it is, with a little added for how
        widely it is used. So ``blue_skye`` suggests ``blue_sky``, and ``wolfff``
        suggests ``wolf`` before a rarer near-spelling. A candidate that scores well
        behind the best is left out. ``n`` is how many to give.

        ``cutoff`` is the lowest score kept, from 0 to 1.
        """
        import difflib
        import math

        target = normalise_tag(name)
        if not target:
            return []
        from ..sites import site_of

        aliased = self.alias_of(target)
        index = self.id_of(aliased) if aliased is not None else None
        if aliased is not None and index is not None:
            # Not a guess: the site itself says what this name means now.
            return [
                {
                    "name": aliased,
                    "category": site_of(self)
                    .category_names()
                    .get(int(self._categories[index]), "?"),
                    "post_count": int(self._post_counts[index]),
                    "score": 1.0,
                    "alias": True,
                }
            ]
        candidates: dict[int, None] = {}
        if len(target) >= 3:
            for prefix, most in ((target[:3], 2_000), (target[:1], 500)):
                low, high = self._prefix_range(prefix)
                ids = self._sorted_ids[low:high]
                if ids.len() > most:
                    # Local ids follow descending post count, so the smallest are most used.
                    ids = ids.sort().head(most)
                candidates.update(dict.fromkeys(int(i) for i in ids))
        words = sorted((w for w in target.split("_") if len(w) >= 3), key=len, reverse=True)
        if words:
            for hit in self.search_stream(words[0], limit=200):
                candidates.setdefault(int(hit["id"]), None)
        exact = self.id_of(target)
        plain = _plain(target)
        # The tag an old name without the joining words now means: the site's word.
        renamed = self.alias_of(plain) if plain != target else None
        renamed_id = self.id_of(renamed) if renamed is not None else None
        for extra in (renamed_id, self.id_of(plain) if plain != target else None):
            if extra is not None:
                candidates.setdefault(extra, None)
        scored = []
        for index in candidates:
            if index == exact:
                continue
            count = int(self._post_counts[index])
            if count == 0:  # a typo or a retired name: no better than the input
                continue
            candidate = self._names[index]
            if index == renamed_id:
                ratio = 1.0
            else:
                ratio = difflib.SequenceMatcher(None, target, candidate).ratio()
                close = _close(target, candidate) or (plain != target and _typo(plain, candidate))
                if ratio < cutoff or not close:
                    continue
            scored.append((ratio + 0.04 * math.log10(1 + count), index, candidate, count))
        scored.sort(key=lambda row: (-row[0], row[1]))
        # A name far behind the best is another word, not what was meant.
        scored = [row for row in scored if row[0] >= scored[0][0] - 0.1]
        from ..sites import site_of

        category_names = site_of(self).category_names()
        return [
            {
                "name": candidate,
                "category": category_names.get(int(self._categories[index]), "?"),
                "post_count": count,
                "score": round(score, 3),
            }
            for score, index, candidate, count in scored[:n]
        ]

    def slips(self, name: str, n: int = 3, *, rare_below: int = 100) -> list[dict[str, object]]:
        """For a tag here that is on few posts (fewer than ``rare_below``), the tags it
        reads as a slip for. ``sitting_on_the_ground``, on one post, is a slip for
        ``sitting_on_ground``.

        A rare tag is mostly meant as written, so this is narrower than
        :meth:`suggest`. A tag is given only when the rare one reads as a slip for
        it, it is used a hundred times as much, and it is not rare itself. It must
        also be in the rare tag's category, unless nobody chose that category. The
        list is empty for a tag that is not here, is on no post, or is not rare.
        ``check_prompt``, a tag's lookup and a search's notes use it for a rare tag.

        ``n`` is how many to give.
        """
        index = self.id_of(name)
        if index is None:
            return []
        count = int(self._post_counts[index])
        if not 0 < count < rare_below:
            return []
        from ..sites import site_of

        category = int(self._categories[index])
        own = site_of(self).category_names().get(category, "?")
        used = max(rare_below, 100 * count)
        return [
            s
            for s in self.suggest(name, max(n, _RARE_LOOKED_AT))
            if int(s["post_count"]) >= used  # type: ignore[call-overload]
            and slip_for(name, str(s["name"]))
            and (category == _UNCHOSEN or s["category"] == own)
        ][:n]

    def ids_in_categories(self, categories: set[int]) -> set[int]:
        """The ids of every tag in ``categories``, which are category codes."""
        wanted = sorted(categories)
        mask = self._categories.cast(pl.Int64).is_in(wanted)
        return {int(i) for i in mask.arg_true()}


def normalise_tag(text: str) -> str:
    """A tag as the vocabulary spells it, from how a prompt or a person writes it:
    ``Blue Sky`` and ``blue  sky`` are ``blue_sky``; ``3d \\(artwork\\)`` is
    ``3d_(artwork)``.

    Only ASCII spaces become underscores. U+3000 is part of 76 real tag names, so it is
    kept, as the query parser keeps it.
    """
    unescaped = re.sub(r"\\(.)", r"\1", text.strip(QUERY_PADDING))
    return re.sub(r"[ _]+", "_", unescaped.lower()).strip("_")


def _literal_prefix(pattern: str) -> str:
    """The leading run of the pattern containing no wildcard."""
    cut = len(pattern)
    for i, char in enumerate(pattern):
        if char in "*?":
            cut = i
            break
    return pattern[:cut]


def _wildcard_regex(pattern: str) -> str:
    """Translate a glob into an anchored regex, escaping everything else.

    Escaping matters: real tag names contain regex metacharacters -- ``16:9`` and
    ``3d_(artwork)`` both appear in the export -- so an unescaped translation would
    match the wrong things or fail to compile.
    """
    return "^" + re.escape(pattern).replace(r"\*", ".*").replace(r"\?", ".") + "$"
