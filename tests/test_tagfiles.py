"""Tag files: the pipeline, its presets, the simple options, and the writer.

The export here is kept apart from the shared fixtures and carries the awkward cases: a
real tag named for a rating (``explicit``) used on a post, ``safe`` and ``questionable``
as ordinary unused tags, a tag the export says no post uses, a tag missing from the
export entirely, a rename that collides with another tag and one that collides with a
prepended tag, a contributor tag (e621's category 2), a U+3000 name, and a post with
no tags. ``okay`` is an ordinary general tag on 13 posts.
"""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest

from boorulab import Query, Workspace
from boorulab import tagfiles as tf
from boorulab.download import DownloadReport
from boorulab.errors import ConfigError
from boorulab.events import Cancellation
from boorulab.options import DownloadOptions, Profile, TagFileOptions

from . import fixtures

TAG_ROWS = [
    ("artist_one", 1, 5),
    ("artist_two", 1, 50),
    ("red_car", 0, 100),
    ("crimson_car", 0, 40),
    ("3d_(artwork)", 7, 20),
    ("16:9", 7, 30),
    ("solo", 0, 900),
    ("tree", 0, 800),
    ("domestic_cat", 5, 400),
    ("hero_(character)", 4, 10),
    ("some_show", 3, 60),
    ("lore_note", 8, 2),
    ("bad_tag", 6, 3),
    ("unused_tag", 0, 0),
    ("okay", 0, 13),
    ("explicit", 0, 3),
    ("someone_(modeler)", 2, 6),
    ("safe", 0, 0),
    ("questionable", 6, 0),
    ("ゴジラ", 4, 8),
    ("solo　", 0, 0),
    ("trigger", 0, 7),
]

#: (id, rating, tag_string). "ghost_tag" is in no tags export row.
POSTS = [
    (1, "s", "artist_one domestic_cat red_car solo tree 16:9"),
    (
        2,
        "q",
        "artist_two artist_one crimson_car red_car hero_(character) some_show "
        "3d_(artwork) someone_(modeler)",
    ),
    (3, "e", "okay explicit domestic_cat unused_tag ghost_tag lore_note bad_tag"),
    (4, "s", "trigger solo ゴジラ solo　 tree"),
    (5, "s", ""),
    (6, "q", "safe questionable tree"),
]
TAG_STRING = {post_id: tags for post_id, _r, tags in POSTS}
RATING = {post_id: rating for post_id, rating, _t in POSTS}


def write_exports(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    rows = [
        fixtures._post(
            id=post_id,
            created_at=f"2022-02-{post_id:02d} 10:00:00.5",
            md5=f"{post_id:032x}",
            source="",
            rating=rating,
            width="640",
            height="480",
            tags=tags,
            fav="1",
            ext="png",
            size="1000",
            description="",
            score=str(10 * post_id),
        )
        for post_id, rating, tags in POSTS
    ]
    (directory / "posts-2026-02-02.csv").write_text(
        fixtures.POSTS_HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8"
    )
    lines = [fixtures.TAGS_HEADER] + [
        f"{i},{name},{cat},{count},2019-01-01 00:00:00.1,2026-01-01 00:00:00.1,f"
        for i, (name, cat, count) in enumerate(TAG_ROWS, start=500)
    ]
    (directory / "tags-2026-02-02.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture(scope="module")
def ws(tmp_path_factory) -> Workspace:
    from boorulab.db import build_database

    root = tmp_path_factory.mktemp("tagfiles_ws")
    write_exports(root / "samples")
    build_database(root)
    return Workspace(root).load_db()


@pytest.fixture(scope="module")
def posts(ws):
    return ws.collect(Query())


def lines(pipeline, posts) -> dict[int, str]:
    return dict(pipeline.lines(posts).iter_rows())


# ------------------------------------------------------------- ratings and names


def with_rating(*codes):
    """A rating tag kept by a categories op that lists the rating category."""
    return tf.TagPipeline(
        ops=(
            tf.rating_tag(*codes),
            tf.categories("rating", "general"),
            tf.dedupe(),
            tf.join(", "),
        )
    )


def test_rating_tags_write_the_sites_words(posts):
    """e621's word for rating e is explicit, written whatever the vocabulary holds --
    this one has no rating entries at all."""
    got = lines(with_rating(), posts)
    assert got[3].startswith("explicit, okay")
    assert got[1].startswith("safe") and got[2].startswith("questionable")
    only = lines(with_rating("explicit"), posts)
    assert only[3].startswith("explicit") and not only[1].startswith("safe")
    assert lines(with_rating("e"), posts) == only
    with pytest.raises(ConfigError, match="unknown rating 'okay'"):
        with_rating("okay").check()
    # Without the rating category, a categories op after it removes it again...
    default = tf.TagPipeline.default()
    assert "safe" not in lines(tf.TagPipeline(ops=(tf.rating_tag(), *default.ops)), posts)[1]
    # ...and one before it does not: the rating goes in front of what that one kept.
    assert lines(default.then(tf.rating_tag()), posts)[1].startswith("safe, artist one")
    last = tf.TagPipeline(ops=(tf.categories("general", "rating"), tf.rating_tag()))
    assert lines(last, posts)[1].endswith("tree, safe")


def test_contributor_is_category_2(posts):
    only = tf.TagPipeline(
        ops=(tf.categories("contributor"), tf.underscores_to_spaces(), tf.join(", "))
    )
    assert lines(only, posts)[2] == "someone (modeler)"
    # Not in e621's default order, so the default files are as they were.
    assert "modeler" not in lines(tf.TagPipeline.default(), posts)[2]


# ---------------------------------------------------------------- semantics


def test_the_default_groups_spaces_and_dedupes(posts):
    got = lines(tf.TagPipeline.default(), posts)
    assert got[1] == "artist one, domestic cat, red car, solo, tree, 16:9"
    assert got[5] == ""  # a post with no tags still gets a line
    renamed = tf.TagPipeline.default().then(tf.rename({"crimson_car": "red_car"}))
    assert lines(renamed, posts)[2].count("red car") == 1
    no_dedupe = tf.TagPipeline(
        ops=(tf.rename({"crimson_car": "red_car"}), tf.categories(), tf.join(", "))
    )
    assert lines(no_dedupe, posts)[2].count("red_car") == 2


def test_a_category_prefix_rewrites_rather_than_adds(posts):
    got = lines(TagFileOptions(prefixes={"artist": "by "}).to_pipeline(), posts)
    assert got[2].startswith("by artist two, by artist one, ")
    assert "artist one" not in got[2].replace("by artist one", "")


def test_tags_to_leave_out_come_from_a_list_and_a_file(posts, tmp_path):
    listed = tmp_path / "leave-out.txt"
    listed.write_text("# kept for every save\ntree\n\nsolo  # common\n", encoding="utf-8")
    got = lines(
        TagFileOptions(remove_tags={"red_car"}, remove_tags_file=str(listed)).to_pipeline(), posts
    )
    assert got[1] == "artist one, domestic cat, 16:9"
    with pytest.raises(ConfigError, match="no file of tags"):
        TagFileOptions(remove_tags_file=str(tmp_path / "missing.txt")).to_pipeline()


def test_a_template_to_leave_out_is_explained():
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="leave that category out"):
        TagFileOptions(remove_tags={"{artist}"})


def test_per_tag_ops_reach_only_their_category(posts):
    pipeline = tf.TagPipeline.default().then(tf.prefix("@", category="artist"))
    got = lines(pipeline, posts)
    assert got[2].startswith("@artist two, @artist one, ")
    assert "@" not in got[2].split(", ", 2)[2]


def test_a_renamed_tag_keeps_its_own_category(posts):
    pipeline = tf.TagPipeline.default().then(
        tf.rename({"domestic_cat": "felis"}), tf.prefix("~", category="species")
    )
    assert "~felis" in lines(pipeline, posts)[1]


def test_map_tag_sees_each_distinct_tag_once_and_none_drops(posts):
    seen = []

    def fn(info: tf.TagInfo):
        seen.append(info.name)
        return None if info.category == "meta" else info.text.upper()

    got = lines(tf.TagPipeline.default().then(tf.map_tag(fn)), posts)
    assert got[1] == "ARTIST ONE, DOMESTIC CAT, RED CAR, SOLO, TREE"
    assert len(seen) == len(set(seen))  # once per tag, not per occurrence
    assert seen.count("tree") == 1


def test_prepended_tags_are_templates_and_suppress_body_duplicates(posts):
    pipeline = (
        tf.TagPipeline.default()
        .without("underscores_to_spaces")
        .then(tf.prepend("{rating}", "trigger", "by {artist}"))
    )
    got = lines(pipeline, posts)
    assert got[4].startswith("safe, trigger, ")
    assert got[4].count("trigger") == 1  # the post's own trigger tag is not repeated
    assert got[1].startswith("safe, trigger, by artist_one, ")
    # Post 2 credits two artists: the rarest site-wide (artist_one, 5) is named.
    assert got[2].startswith("questionable, trigger, by artist_one, ")
    # No artist: the "by" tag is omitted, not written as "by unknown".
    assert "by" not in got[4]


def test_several_steps_adding_tags_keep_the_steps_order(posts):
    """Each step's tags follow the step before's, the same in every file however many
    posts are written at once."""
    pipeline = tf.TagPipeline.default().then(
        tf.prepend("trigger", "{rating}"),
        tf.append("last_a"),
        tf.prepend("quality", "masterpiece"),
        tf.prepend("third"),
        tf.append("last_b", "last_c"),
    )
    many = pl.concat(
        [posts.df.with_columns(pl.col("id") + 1000 * i) for i in range(500)]
    )  # enough rows that a sort leaving ties as they fall mixes them
    for line in lines(pipeline, posts._derive(many)).values():
        entries = line.split(", ")
        assert entries[0] == "trigger"
        assert entries[2:5] == ["quality", "masterpiece", "third"]
        assert entries[-3:] == ["last_a", "last_b", "last_c"]


def test_categories_order_filter_and_unordered(posts):
    got = lines(tf.TagPipeline(ops=(tf.categories("meta", "artist"), tf.join(" "))), posts)
    assert got[1] == "16:9 artist_one"
    got = lines(
        tf.TagPipeline(ops=(tf.categories("meta", "artist", reorder=False), tf.join(" "))), posts
    )
    assert got[1] == "artist_one 16:9"  # the post's own order


def test_drop_wildcards_qualifiers_and_rare_tags(posts):
    base = tf.TagPipeline(ops=(tf.join(" "),))
    assert "hero" not in lines(base.then(tf.drop("*_(character)")), posts)[2]
    assert (
        "hero_(character)" in lines(base.then(tf.drop("*_(character)", wildcards=False)), posts)[2]
    )
    assert "hero " in lines(base.then(tf.drop_qualifier()), posts)[2] + " "
    rare = lines(base.then(tf.min_global_count(10)), posts)[3]
    assert "lore_note" not in rare and "bad_tag" not in rare and "domestic_cat" in rare


def test_limit_and_shuffle(posts):
    base = tf.TagPipeline.default()
    assert len(lines(base.then(tf.limit(2), tf.prepend("x")), posts)[1].split(", ")) == 3
    shuffled = base.then(tf.prepend("first"), tf.shuffle(seed=3, keep_first=1))
    once, again = lines(shuffled, posts), lines(shuffled, posts)
    assert once == again
    assert all(line.startswith("first") for line in once.values())
    assert sorted(once[1].split(", ")) == sorted(
        lines(base.then(tf.prepend("first")), posts)[1].split(", ")
    )
    assert once[1] != lines(base.then(tf.prepend("first")), posts)[1]


def test_map_post_can_rewrite_the_list(posts):
    def fn(tags, post):
        return [f"score {post['score']}"] + tags[:1]

    got = lines(tf.TagPipeline.default().then(tf.map_post(fn)), posts)
    assert got[1] == "score 10, artist one"


def test_line_ops_and_each_ops(posts):
    each = tf.TagPipeline.default().then(tf.prepend("a_b"), tf.replace(" ", "-"))
    assert lines(each, posts)[1].startswith("a_b, artist-one")
    line = tf.TagPipeline.default().then(tf.replace_in_line(", ", "|"))
    assert lines(line, posts)[1].startswith("artist one|domestic cat")


# ------------------------------------------------------- plain data and a GUI


def test_declarative_pipelines_round_trip_through_json(posts):
    pipeline = tf.TagPipeline.default().then(
        tf.prefix("@", category="artist"),
        tf.prepend("{rating}"),
        tf.limit(5),
        tf.shuffle(2, keep_first=1),
        tf.join(" | "),
    )
    restored = tf.TagPipeline.from_json(pipeline.to_json())
    assert restored == pipeline
    assert lines(restored, posts) == lines(pipeline, posts)
    assert pipeline.separator == " | "
    assert [s["op"] for s in pipeline.steps()][-1] == "join"


def test_code_ops_refuse_to_be_saved_by_name():
    pipeline = tf.TagPipeline.default().then(tf.map_tag(str), tf.map_post(lambda t, p: t))
    with pytest.raises(ConfigError, match="map_tag, map_post"):
        pipeline.to_json()


def test_bad_declarations_are_structured_errors():
    # A category name is the site's to judge, so a pipeline is checked against one --
    # with the field path of the step and the name, and a suggestion.
    pipeline = tf.TagPipeline(ops=(tf.drop("x"), tf.categories("artist", "artsit")))
    with pytest.raises(
        ConfigError, match="unknown tag category 'artsit'; did you mean 'artist'"
    ) as caught:
        pipeline.check()
    assert caught.value.field_path == ("ops", 1, "names", 1)
    with pytest.raises(ConfigError) as caught:
        tf.TagPipeline(ops=(tf.prefix("@", category="artsit"),)).check(field_path=("tag_pipeline",))
    assert caught.value.field_path == ("tag_pipeline", "ops", 0, "category")
    with pytest.raises(ValueError, match="listed twice"):
        tf.categories("artist", "artist")
    # Raised inside pydantic validation, so it arrives as pydantic's structured
    # ValidationError (a ValueError) carrying the registry's message.
    with pytest.raises(ValueError, match="unknown tag op 'nonsense'; available"):
        tf.TagPipeline(ops=[{"op": "nonsense"}])
    with pytest.raises(ValueError, match="rating"):
        tf.prepend("{rating")


def test_steps_add_any_op_to_the_simple_options(posts):
    """A step is any registered op, saved by name: it does what the switch it stands
    for does, runs before escaping, and a join step sets the separator."""
    as_step = TagFileOptions(steps=[{"op": "strip_parentheses"}])
    assert lines(as_step.to_pipeline(), posts) == lines(
        TagFileOptions(remove_parentheses=True).to_pipeline(), posts
    )
    piped = TagFileOptions(
        escape="comfyui", steps=[{"op": "prefix", "text": "(x)"}, {"op": "join", "sep": " | "}]
    )
    ops = [step["op"] for step in piped.to_pipeline().steps()]
    assert ops.index("prefix") < ops.index("escape") and ops.count("join") == 1
    assert all(
        " | " in line or "," not in line for line in lines(piped.to_pipeline(), posts).values()
    )
    saved = piped.model_dump(mode="json", exclude_defaults=True)
    assert saved["steps"][0] == {"op": "prefix", "text": "(x)", "category": None, "labels": False}
    assert TagFileOptions.model_validate(saved) == piped


def test_steps_choosing_what_a_tag_is_come_before_the_forms_choices(posts):
    """A step that renames a tag, moves it to another category or adds the rating works
    with the form's choices, not after them: its tag is ordered, prefixed and spaced."""

    def got(post, *steps, **options):
        made = TagFileOptions(prefixes={"artist": "@"}, steps=list(steps), **options)
        return lines(made.to_pipeline(), posts)[post].split(", ")

    renamed = got(1, {"op": "rename", "mapping": {"artist_one": "some_one", "tree": "big_tree"}})
    assert renamed[0] == "@some one" and "big tree" in renamed
    moved = got(1, {"op": "set_category", "names": ["solo"], "category": "artist"})
    assert moved[:2] == ["@artist one", "@solo"]
    # Also into a category that is written, from one that is not.
    moved = got(
        2,
        {"op": "set_category", "names": ["3d_(artwork)"], "category": "general"},
        categories=("general",),
    )
    assert "3d (artwork)" in moved
    assert got(1, {"op": "rating_tag"})[:2] == ["safe", "@artist one"]
    assert got(1, {"op": "rating_tag", "codes": ["explicit"]})[0] == "@artist one"
    assert got(3, {"op": "rating_tag", "codes": ["explicit"]})[0] == "explicit"


def test_tags_named_as_a_file_shows_them_are_found(posts):
    def got(*steps, **options):
        return lines(TagFileOptions(steps=list(steps), **options).to_pipeline(), posts)

    assert "red car" not in got(remove_tags=["Red Car"])[1]
    assert "hero" not in got(remove_tags=["* (character)"])[2]
    assert "red car" not in got({"op": "drop", "names": ["red car"], "wildcards": False})[1]
    assert "auto" in got({"op": "rename", "mapping": {"red car": "auto"}})[1]
    assert "auto" in got(replace_tags={"red car": "auto"})[1]
    moved = got({"op": "set_category", "names": ["red car"], "category": "artist"})[1]
    assert moved.startswith("artist one, red car")
    rare = {"op": "min_global_count", "count": 200}
    assert "red car" not in got(rare)[1]
    assert "red car" in got({**rare, "exempt": ["red car"]})[1]


def test_replacing_text_needs_the_text_and_leaves_each_tag_once(posts):
    for op in ("replace", "replace_in_line"):
        for given in ({"old": ""}, {}):
            with pytest.raises(ValueError, match=': fill in "Text to replace"'):
                TagFileOptions(steps=[{"op": op, "new": "x", **given}])
    options = TagFileOptions(steps=[{"op": "replace", "old": "crimson", "new": "red"}])
    assert lines(options.to_pipeline(), posts)[2].count("red car") == 1
    kept = TagFileOptions(steps=options.steps, dedupe=False)
    assert lines(kept.to_pipeline(), posts)[2].count("red car") == 2


def test_faces_keep_their_underscore():
    faces = ["^_^", ">_<", "+_+", "0_0", "o_o", "|_|", "(o)_(o)", "^_~"]
    words = {"red_car": "red car", "3d_(artwork)": "3d (artwork)", "a_b": "a b", "x_x_x": "x x x"}
    table = pl.DataFrame({"text": [*faces, *words], "category": [0] * (len(faces) + len(words))})
    got = tf.UnderscoresToSpaces().tags(table, None)["text"].to_list()
    assert got == [*faces, *words.values()]


def test_a_character_is_escaped_once(posts):
    """By the escaping setting, or by a step, never by both."""
    for step in ({"op": "escape"}, {"op": "escape", "chars": "()[]", "category": "character"}):
        options = TagFileOptions(escape="comfyui", steps=[step])
        assert "hero \\(character\\)" in lines(options.to_pipeline(), posts)[2]
    ops = (
        TagFileOptions(escape="comfyui", steps=[{"op": "escape", "chars": "()[]"}])
        .to_pipeline()
        .ops
    )
    assert [o.chars for o in ops if o.op == "escape"] == ["[]", "()"]


def test_a_tag_in_an_added_tag_is_written_as_the_tags_are(posts):
    """Its name, not the text around it, which is written as typed."""
    options = TagFileOptions(prepend_tags=("score_7 {characters}",), escape="comfyui")
    assert lines(options.to_pipeline(), posts)[2].startswith("score_7 hero \\(character\\), ")
    plain = TagFileOptions(prepend_tags=("by {artist}",), replace_underscores=False)
    assert lines(plain.to_pipeline(), posts)[1].startswith("by artist_one, ")


def test_a_bad_step_is_named_by_its_place():
    from pydantic import ValidationError

    for bad, said in (
        ({"op": "nonsense"}, "unknown tag op 'nonsense'"),
        ({"op": "limit", "n": -1}, "limit: n:"),
        ("dedupe", "a step is"),
    ):
        with pytest.raises(ValidationError, match=said) as caught:
            TagFileOptions(steps=[{"op": "dedupe"}, bad])
        assert caught.value.errors()[0]["loc"] == ("steps", 1)
    options = TagFileOptions(
        steps=[{"op": "dedupe"}, {"op": "prefix", "text": "@", "category": "artsit"}]
    )
    with pytest.raises(ConfigError) as caught:
        options.check(field_path=("tag_options",))
    assert caught.value.field_path == ("tag_options", "steps", 1, "category")
    with pytest.raises(ConfigError, match="tag_files step 1 \\(map_tag\\)"):
        Profile(name="p", tag_files=TagFileOptions(steps=[tf.map_tag(str)])).to_json()


def test_the_ops_a_form_can_offer_describe_themselves():
    rows = {row["name"]: row for row in tf.tag_op_rows()}
    assert "map_tag" not in rows and "drop_where" not in rows, "code cannot be a step"
    prefix = rows["prefix"]
    assert prefix["tier"] == "tag" and prefix["help"].startswith("Put text before")
    assert "op" not in prefix["schema"]["properties"]
    assert prefix["schema"]["required"] == ["text"]
    assert prefix["schema"]["properties"]["category"]["x-choices-from"] == "site.tag_categories"
    assert all(row["help"] and "``" not in row["help"] for row in rows.values())


def test_simple_options_compile_to_the_same_lines_as_the_pipeline(posts):
    options = TagFileOptions(prepend_tags=("by {artist}",), include_rating_tag=True)
    expected = tf.TagPipeline.default().then(tf.prepend("{rating}", "by {artist}"))
    assert lines(options.to_pipeline(), posts) == lines(expected, posts)


# ------------------------------------------------------------------ the writer


def test_sidecars_follow_the_file_that_actually_landed(ws, posts, tmp_path):
    """Post 2 came back as .jpg from an alternative source; post 3 never landed."""
    report = DownloadReport(
        df=pl.DataFrame(
            {
                "id": [1, 2, 3],
                "status": ["ok", "ok", "missing"],
                "path": [
                    f"{tmp_path.as_posix()}/1.png",
                    f"{tmp_path.as_posix()}/2.jpg",
                    f"{tmp_path.as_posix()}/3.png",
                ],
                "bytes": [1, 1, 0],
                "url": ["", "", ""],
                "reason": ["", "", "404"],
            },
            schema={
                "id": pl.UInt32,
                "status": pl.String,
                "path": pl.String,
                "bytes": pl.UInt64,
                "url": pl.String,
                "reason": pl.String,
            },
        ),
        dest=tmp_path.as_posix(),
    )
    result = ws.write_tag_files(posts, report=report)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["1.txt", "2.txt"]
    assert result.summary() == {"no_file": 1, "written": 2}

    separate = ws.write_tag_files(posts, report=report, missing="separate")
    assert (tmp_path / "tag_files_no_post" / "3.txt").exists()
    assert separate.summary() == {"separate": 1, "unchanged": 2}


def test_dest_mode_names_sidecars_by_the_filename_template(ws, posts, tmp_path):
    options = DownloadOptions(filename="{artist|slug}/{id:03d}", subdir="{rating}")
    result = ws.write_tag_files(posts, dest=tmp_path, options=options)
    assert (tmp_path / "safe" / "artist_one" / "001.txt").read_text(
        encoding="utf-8"
    ) == "artist one, domestic cat, red car, solo, tree, 16:9"
    assert (tmp_path / "questionable" / "unknown" / "006.txt").exists()
    assert result.summary() == {"written": len(posts)}


def test_unchanged_files_are_not_rewritten(ws, posts, tmp_path):
    ws.write_tag_files(posts, dest=tmp_path)
    path = tmp_path / "1.txt"
    stamp = path.stat().st_mtime_ns
    again = ws.write_tag_files(posts, dest=tmp_path)
    assert again.summary() == {"unchanged": len(posts)}
    assert path.stat().st_mtime_ns == stamp
    changed = ws.write_tag_files(posts, tf.TagPipeline.default().then(tf.join(" ")), dest=tmp_path)
    assert changed.summary() == {"written": len(posts) - 1, "unchanged": 1}  # post 5 is ""


def test_counts_agree_with_the_files_written(ws, posts, tmp_path):
    pipeline = tf.TagPipeline.default().then(tf.prepend("{rating}"))
    result = ws.write_tag_files(posts, pipeline, dest=tmp_path)
    recount: dict[str, int] = {}
    for path in tmp_path.glob("*.txt"):
        text = path.read_text(encoding="utf-8")
        for tag in filter(None, text.split(", ")):
            recount[tag] = recount.get(tag, 0) + 1
    assert dict(result.tag_counts().iter_rows()) == recount

    written = result.save_counts(tmp_path / "counts")
    names = sorted(p.name for p in written)
    assert names[-1] == "tags.csv" and "artist.csv" in names
    artist = pl.read_csv(tmp_path / "counts" / "artist.csv")
    assert artist.columns == ["artist", "count"]
    assert artist.row(0) == ("artist one", 2)


def test_chunking_does_not_change_a_single_byte(ws, posts, tmp_path):
    pipeline = tf.TagPipeline.default().then(
        tf.prepend("{index}/{total}"), tf.shuffle(5, keep_first=1)
    )
    a, b = tmp_path / "a", tmp_path / "b"
    ra = ws.write_tag_files(posts, pipeline, dest=a, chunk=1)
    rb = ws.write_tag_files(posts, pipeline, dest=b, chunk=10_000)
    for path in a.glob("*.txt"):
        assert path.read_bytes() == (b / path.name).read_bytes()
    assert ra.tag_counts().equals(rb.tag_counts())


def test_cancelling_leaves_a_report_that_says_so(ws, posts, tmp_path):
    token = Cancellation()
    token.cancel()
    result = ws.write_tag_files(posts, dest=tmp_path, cancel=token)
    assert result.summary() == {"cancelled": len(posts)}
    assert list(tmp_path.iterdir()) == []


def test_the_writer_needs_exactly_one_destination(ws, posts, tmp_path):
    with pytest.raises(ConfigError, match="exactly one"):
        ws.write_tag_files(posts)


def test_a_file_cut_short_by_an_interrupted_run_is_replaced(ws, posts, tmp_path):
    ws.write_tag_files(posts, dest=tmp_path)
    path = tmp_path / "1.txt"
    full = path.read_bytes()
    path.write_bytes(full[:7])  # what a crash mid-write would leave
    again = ws.write_tag_files(posts, dest=tmp_path)
    assert path.read_bytes() == full
    assert again.summary() == {"unchanged": len(posts) - 1, "written": 1}
    assert not list(tmp_path.glob("*.part"))
