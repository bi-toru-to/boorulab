"""Workflow features -- prompts, escaping, related tags, exports, datasets,
paging.

Everything runs on the SFW fixture database (cats, dogs, landscapes) or on small frames
built here. The ComfyUI facts the features rely on were read from an installed ComfyUI
0.31 and are restated where a test depends on them.
"""

from __future__ import annotations

import csv
import json

import polars as pl
import pytest
from pydantic import ValidationError

from boorulab import Profile, Query, Workspace, check_prompt, format_prompt, parse_prompt
from boorulab.__main__ import main
from boorulab.db.tags import TagVocab, normalise_tag
from boorulab.engine import shuffle_key
from boorulab.errors import ConfigError, UnknownTagError
from boorulab.exports import write_autocomplete, write_prompts, write_wildcards
from boorulab.options import Batch, ImagePolicy, TagFileOptions
from boorulab.profile_templates import (
    PROFILE_TEMPLATES,
    profile_from_template,
    register_template,
)
from boorulab.related import associated_tags, estimated, sample_tags
from boorulab.sites import E621
from boorulab.tagfiles.pipeline import TagPipeline
from boorulab.tagfiles.ops import categories, escape, join, prepend

from . import fixtures


@pytest.fixture(scope="module")
def ws(tmp_path_factory) -> Workspace:
    from boorulab.db import build_database

    root = tmp_path_factory.mktemp("workflow_ws")
    fixtures.write_all(root / "samples")
    build_database(root)
    return Workspace(root).load_db()


def vocab_of(rows: list[tuple[str, int, int]]) -> TagVocab:
    """A vocabulary from (name, category, post_count), ids in descending count order."""
    rows = sorted(rows, key=lambda r: -r[2])
    frame = pl.DataFrame(
        {
            "local_id": pl.Series(range(len(rows)), dtype=pl.UInt32),
            "name": [r[0] for r in rows],
            "category": pl.Series([r[1] for r in rows], dtype=pl.UInt8),
            "post_count": pl.Series([r[2] for r in rows], dtype=pl.UInt32),
        }
    )
    order = frame.sort("name")
    return TagVocab(
        frame["name"],
        frame["category"],
        frame["post_count"],
        order["name"],
        order["local_id"],
        site=E621,
    )


# -------------------------------------------------------------------- escaping


def test_escape_follows_each_prompt_syntax(ws):
    """ComfyUI unescapes only \\( and \\) (comfy/sd1_clip.py escape_important), so only
    those; A1111 adds brackets; prompt-control parses : | < > # and \\ too."""
    posts = ws.collect(Query(only_ids=(2,)))  # dog solo 16:9 3d_(artwork)
    base = TagPipeline(ops=(categories(), join(", ")))

    def line(*ops) -> str:
        return base.then(*ops).lines(posts)["line"][0]

    assert line(escape("comfyui")) == "dog, solo, 16:9, 3d_\\(artwork\\)"
    assert line(escape("prompt_control")) == "dog, solo, 16\\:9, 3d_\\(artwork\\)"
    assert (
        line(
            escape("()[]"),
        )
        == "dog, solo, 16:9, 3d_\\(artwork\\)"
    )
    assert line(escape("comfyui", category="general")) == "dog, solo, 16:9, 3d_(artwork)"


def test_escape_leaves_added_text_alone(ws):
    """Per tag: '(masterpiece:1.2)' added by a pipeline is prompt syntax on purpose."""
    posts = ws.collect(Query(only_ids=(2,)))
    pipeline = TagPipeline.prompt().then(prepend("(masterpiece:1.2)"))
    assert pipeline.lines(posts)["line"][0] == "(masterpiece:1.2), dog, solo"


def test_the_prompt_preset_drops_what_describes_the_file(ws):
    """e621's non-topical categories, meta and invalid: 16:9 and 3d_(artwork) are meta."""
    posts = ws.collect(Query(only_ids=(1, 2)))
    lines = dict(TagPipeline.prompt().lines(posts).iter_rows())
    assert lines == {1: "cat, solo, outdoors", 2: "dog, solo"}


def test_topical_also_drops_the_labels_that_name_nobody(tmp_path):
    """On e621 conditional_dnp is filed under artist and names no artist; a prompt or a
    caption has no use for it. The site lists such labels for its artist attribute, and
    'topical' leaves out whatever it lists -- here the fixture's posting_policy."""
    from boorulab.db import build_database
    from boorulab.sites import TagAttribute

    fixtures.write_artist_exports(tmp_path / "samples")
    build_database(tmp_path)
    site = E621.replace(
        tag_attributes=(
            TagAttribute(name="artist", category="artist", skip=frozenset({"posting_policy"})),
        )
    )
    ws = Workspace(tmp_path, site=site).load_db()
    posts = ws.collect(Query(require="posting_policy"))
    assert len(posts) == 6
    for line in TagPipeline.prompt().lines(posts)["line"]:
        assert "posting" not in line
    kept = TagPipeline(ops=(categories(), join(", "))).lines(posts)["line"]
    assert all("posting_policy" in line for line in kept)
    revived = TagPipeline.from_json(TagPipeline.prompt("a1111").to_json())
    assert revived == TagPipeline.prompt("a1111")


def test_tag_file_options_can_escape_tag_files_for_comfyui(ws):
    posts = ws.collect(Query(only_ids=(2,)))
    options = TagFileOptions(escape="comfyui")
    assert options.to_pipeline().lines(posts)["line"][0] == "dog, solo, 16:9, 3d \\(artwork\\)"
    topical = TagFileOptions(escape="comfyui", topical_only=True)
    assert topical.to_pipeline().lines(posts)["line"][0] == "dog, solo"


# --------------------------------------------------------------------- prompts


def test_a_prompt_is_read_as_comfyui_reads_it():
    text = "blue sky, 3d \\(artwork\\), (forest:1.2), ((river)), [hill], (a, b:1.3)"
    terms = parse_prompt(text)
    assert [(t.tag, t.weight) for t in terms] == [
        ("blue_sky", 1.0),
        ("3d_(artwork)", 1.0),
        ("forest", 1.2),
        ("river", 1.21),
        ("[hill]", 1.0),
        ("a", 1.3),
        ("b", 1.3),
    ]
    # Spans point at each term's own text, inside any brackets.
    assert [text[t.start : t.end] for t in terms][:4] == [
        "blue sky",
        "3d \\(artwork\\)",
        "forest",
        "river",
    ]


def test_other_syntaxes():
    a1111 = parse_prompt("[mountain], (lake), <lora:style:0.8>, sun", "a1111")
    assert [(t.kind, t.tag, t.weight) for t in a1111] == [
        ("tag", "mountain", 0.9091),
        ("tag", "lake", 1.1),
        ("network", "", 1.0),
        ("tag", "sun", 1.0),
    ]
    control = parse_prompt("[day:night:0.5], meadow, 16\\:9, BREAK", "prompt_control")
    assert [(t.kind, t.tag) for t in control] == [
        ("schedule", ""),
        ("tag", "meadow"),
        ("tag", "16:9"),
        ("keyword", ""),
    ]
    assert parse_prompt("unclosed (paren, ok")[0].tag == "unclosed_(paren"
    assert parse_prompt("embedding:soft, tree")[0].kind == "embedding"
    with pytest.raises(ConfigError, match="unknown prompt syntax 'novelai'"):
        parse_prompt("x", "novelai")


def test_tags_become_prompt_text():
    assert format_prompt(["blue_sky", ("3d_(artwork)", 1.2)]) == "blue sky, (3d \\(artwork\\):1.2)"
    assert format_prompt(["a[b]"], "a1111", spaces=False) == "a\\[b\\]"
    assert normalise_tag("  Blue  Sky ") == "blue_sky"
    assert normalise_tag("3d \\(artwork\\)") == "3d_(artwork)"
    assert normalise_tag("solo　") == "solo　"  # part of real tag names


def test_check_prompt_flags_unknown_rare_and_repeated(ws):
    result = check_prompt(
        "cat, (solo:1.2), dogg, artist_beta, cat, <lora:x:1>",
        ws.vocab,
        rare_below=15,
        syntax="a1111",
    )
    assert [(t.text, t.problem) for t in result.terms] == [
        ("cat", None),
        ("solo", None),
        ("dogg", "unknown"),
        ("artist_beta", "rare"),
        ("cat", "duplicate"),
        ("<lora:x:1>", None),
    ]
    unknown = result.unknown[0]
    assert unknown.suggestions[0]["name"] == "dog"
    assert result.terms[0].category == "species" and result.terms[0].post_count == 400
    assert result.summary() == "5 tags, 1 unknown, 1 rare, 1 repeated"
    assert not result.ok
    assert result.cleaned() == "cat, (solo:1.2), artist beta, <lora:x:1>"
    assert result.cleaned(fix=True) == "cat, (solo:1.2), dog, artist beta, <lora:x:1>"
    json.dumps(result.as_dict())  # plain data, for a GUI or --json


def test_a_rare_tag_is_offered_the_one_used_far_more():
    """bleu_eyes and sitting_on_the_ground are tags, on one post each: a prompt with them
    was told "rare" and no more, and two testers' models went looking for blue_eyes and
    sitting_on_ground themselves (the chats of 2026-12-16, on e621's tags)."""
    vocab = vocab_of(
        [
            ("blue_eyes", 0, 673_966),
            ("bleu_eyes", 0, 1),
            ("sitting_on_ground", 0, 11_771),
            ("sitting_on_the_ground", 0, 1),
            ("tail", 0, 2_118_361),
            ("tial", 1, 16),
            ("rare_thing", 0, 5),
            ("rare_things", 0, 40),
            ("common_thing", 0, 900),
            ("common_things", 0, 90_000),
            # Rare tags meant as written, each beside tags used far more: the first
            # version offered bunker "bucket" and "burger", fjord "food", and animal_earrings
            # "earrings": 66 tags to 301 of e621's rare tags, 43 to 243 of Danbooru's.
            ("bunker", 0, 75),
            ("bucket", 0, 21_524),
            ("burger", 0, 16_572),
            ("fjord", 0, 8),
            ("food", 0, 649_694),
            ("animal_earrings", 0, 93),
            ("earrings", 0, 897_983),
            ("pink_leaf", 0, 61),
            ("pink_scarf", 0, 10_509),
            ("pink_hat", 0, 31_838),
            ("hand_on_hip", 0, 3),
            ("hand_on_own_hip", 0, 400_000),
            ("2027", 0, 35),
            ("2023", 0, 7_238),
        ]
    )
    result = check_prompt(
        "bleu eyes, sitting on the ground, tial, rare thing, common thing, "
        "bunker, fjord, animal earrings, pink leaf, hand on hip, 2027",
        vocab,
        syntax="a1111",
    )
    assert [(t.text, t.problem, [s["name"] for s in t.suggestions]) for t in result.terms] == [
        ("bleu eyes", "rare", ["blue_eyes"]),
        ("sitting on the ground", "rare", ["sitting_on_ground"]),
        ("tial", "rare", []),  # an artist's name, meant as written: not a slip for tail
        ("rare thing", "rare", []),  # its neighbour is rare too
        ("common thing", None, []),  # not rare: nothing to offer
        ("bunker", "rare", []),
        ("fjord", "rare", []),
        ("animal earrings", "rare", []),
        ("pink leaf", "rare", []),
        ("hand on hip", "rare", ["hand_on_own_hip"]),
        ("2027", "rare", []),
    ]
    # A rare tag is still a tag: fixing a prompt leaves it as written.
    assert result.cleaned(fix=True).startswith("bleu eyes, sitting on the ground, tial")


def test_a_rare_name_is_offered_no_tag_of_another_category():
    """popy, a character on 45 posts, was offered pony, a species: a tag someone put in a
    category is a name, meant as written. A rare tag nobody categorised (general) may
    still be a slip for a tag of any category (the review of 2026-12-16)."""
    vocab = vocab_of(
        [
            ("popy", 4, 45),
            ("pony", 5, 144_620),
            ("wolff", 0, 3),
            ("wolf", 5, 431_467),
            ("tial", 1, 16),
            ("tail", 0, 2_118_361),
        ]
    )
    assert vocab.slips("popy") == []
    assert vocab.slips("tial") == []
    assert [s["name"] for s in vocab.slips("wolff")] == ["wolf"]
    assert vocab.slips("wolf") == [] and vocab.slips("no_such_tag") == []


def test_a_guess_that_is_rare_is_not_written_into_a_prompt():
    """The app's "Copy, with guesses" wrote the closest tag whatever it was:
    masterpiece, on no post, became master_piece, a name on two posts (the review of
    2026-12-16)."""
    vocab = vocab_of(
        [
            ("masterpiece", 0, 0),
            ("master_piece", 4, 2),
            ("landscape", 0, 4_189),
            ("forest", 0, 76_035),
        ]
    )
    result = check_prompt("masterpiece, landscpae, forest", vocab)
    assert [s["name"] for s in result.terms[0].suggestions] == ["master_piece"]  # still said
    assert result.cleaned(drop_unknown=False, fix=True) == "masterpiece, landscape, forest"


def test_a_search_with_a_rare_slip_names_the_tag_meant():
    """find_tags and a search said nothing of sitting_on_the_ground, a tag on one post,
    while check_prompt named sitting_on_ground; a search with it counted 0 (the review
    of 2026-12-16). The search still asks for the tag as written: it is the site's."""
    from types import SimpleNamespace

    from boorulab.diagnostics import diagnose

    vocab = vocab_of(
        [("sitting_on_ground", 0, 11_771), ("sitting_on_the_ground", 0, 1), ("fox", 5, 9_000)]
    )
    ctx = SimpleNamespace(vocab=vocab, store=None, site=E621)
    found = [
        d
        for d in diagnose(Query(require="fox, sitting_on_the_ground"), ctx)
        if d.kind == "tag_slip"
    ]
    assert [d.message for d in found] == [
        "'sitting_on_the_ground' is a tag on 1 post; 'sitting_on_ground' (11,771) may be what "
        "was meant"
    ]
    assert found[0].detail == {
        "term": "sitting_on_the_ground",
        "post_count": 1,
        "tags": ["sitting_on_ground"],
    }
    assert not [d for d in diagnose(Query(require="fox"), ctx) if d.kind == "tag_slip"]


def test_brackets_a_tag_needs_escaped_are_caught(ws):
    """'3d (artwork)' is the real tag 3d_(artwork); ComfyUI reads it as '3d artwork'
    weighted 1.1, which the model never learned. The check names the tag it spells."""
    result = check_prompt("cat, 3d (artwork), (solo:1.2), unused_tag", ws.vocab)
    rows = [(t.text, t.weight, t.problem) for t in result.terms]
    assert rows == [
        ("cat", 1.0, None),
        ("3d artwork", 1.1, "unescaped"),
        ("solo", 1.2, None),
        ("unused_tag", 1.0, "unused"),
    ]
    assert result.terms[1].meant == "3d_(artwork)"
    assert result.cleaned() == "cat, 3d \\(artwork\\), (solo:1.2), unused tag"
    assert result.summary() == "4 tags, 1 unescaped, 1 unused"
    # Escaped, it is the tag, and nothing is wrong with it.
    fine = check_prompt("3d \\(artwork\\)", ws.vocab, rare_below=1)
    assert fine.ok and fine.terms[0].tag == "3d_(artwork)"


def test_suggestions_are_close_and_bounded(ws):
    vocab = ws.vocab
    assert [s["name"] for s in vocab.suggest("landscap")] == ["landscape"]
    assert vocab.suggest("Out Doors")[0]["name"] == "outdoors"
    assert vocab.suggest("zz") == []  # too short to say anything
    assert vocab.suggest("cat") == []  # an exact tag needs no suggestion


def test_a_typo_gets_its_correction_not_names_sharing_letters():
    """landscpae got landscape, lanpae and lansane; tial never got tail, its first three
    letters being wrong; wolfff got the 7-post wolff before wolf (the MCP check of
    2026-12-15, on e621's tags)."""
    vocab = vocab_of(
        [
            ("landscape", 0, 4_189),
            ("lanpae", 1, 1),
            ("lansane", 1, 22),
            ("lance", 4, 473),
            ("tail", 0, 2_118_361),
            ("tia", 4, 10),
            ("tribal", 0, 17_344),
            ("wolf", 5, 431_467),
            ("wolff", 1, 7),
            ("wolfffff", 1, 15),
            ("canine_penis", 0, 209_866),
        ]
    )

    def names(typo):
        return [s["name"] for s in vocab.suggest(typo, 5)]

    assert names("landscpae") == ["landscape"]
    assert names("tial") == ["tail"]
    assert names("wolfff") == ["wolf", "wolff"]
    assert names("canine_(species)") == []  # many edits away is another word


def test_a_word_more_or_less_is_still_the_tag_meant():
    """hands_behind_the_back, sitting_on_the_ground and starry_night_sky got no suggestion
    once a candidate had to be within three edits: a prompt's wording adds whole words,
    four letters and more (the check of 2026-12-16, on e621's tags)."""
    vocab = vocab_of(
        [
            ("hands_behind_back", 0, 50_233),
            ("hand_behind_back", 0, 7_939),
            ("hands_behind_head", 0, 46_736),
            ("sitting_on_ground", 0, 11_771),
            ("sitting_on_throne", 0, 710),
            ("starry_sky", 0, 16_186),
            ("the_starry_night", 3, 42),
            ("fluffy_tail", 0, 161_742),
            ("big_tail", 0, 51_557),
            ("looking_at_viewer", 0, 1_251_136),
            ("looking_at_another", 0, 40_000),
        ]
    )

    def names(written):
        return [s["name"] for s in vocab.suggest(written, 5)]

    # The name without "the" is one letter from hand_behind_back too: second, as less used.
    assert names("hands_behind_the_back") == ["hands_behind_back", "hand_behind_back"]
    assert names("sitting_on_the_ground") == ["sitting_on_ground"]
    assert names("starry_night_sky") == ["starry_sky"]
    assert names("big_fluffy_tail") == ["fluffy_tail"]
    assert names("looking_viewer") == ["looking_at_viewer"]  # a word less
    assert names("hands_behind_the_neck") == []  # another word is another tag


def test_a_suggestion_keeps_the_words_written():
    """Checked on e621's and Danbooru's tags (the review of 2026-12-16). best quality,
    two words, was offered a one-word tag three edits away; cat on a roof was offered
    on_roof, which drops what it is about; lying on the bed got lying_on_food and
    sitting on a chair sitting_on_stairs, a word changed whole."""
    vocab = vocab_of(
        [
            ("starlit", 0, 9_000),
            ("on_roof", 0, 478),
            ("lying_on_food", 0, 15),
            ("lying_on_bed", 0, 90_000),
            ("sitting_on_stairs", 0, 4_043),
            ("cloudy_sky", 0, 107_487),
            ("forest", 0, 76_035),
            ("sunset", 0, 17_911),
            ("cat", 0, 400_000),
        ]
    )

    def names(written):
        return [s["name"] for s in vocab.suggest(written, 5)]

    assert names("star_light") == []  # rejoined and respelled: another word
    assert names("cat_on_a_roof") == []
    assert names("lying_on_the_bed") == ["lying_on_bed"]
    assert names("lying_on_a_bead") == ["lying_on_bed"]
    assert names("sitting_on_a_chair") == []
    # What still is a slip: a word's ending, one word of two, words joined, a word less.
    assert names("cloudy_skies") == ["cloudy_sky"]
    assert names("snowy_forest") == ["forest"]
    assert names("sun_set") == ["sunset"]
    assert names("a_cat") == ["cat"]


def test_an_old_name_with_a_word_more_finds_the_tag_it_became():
    """hands behind the back got nothing where hands behind back got arms_behind_back,
    the tag Danbooru's old name hands_behind_back now means: an old name has no posts
    to compare with (the review of 2026-12-16)."""
    from boorulab.db.aliases import TagAliases

    vocab = vocab_of([("arms_behind_back", 0, 130_672), ("arms_up", 0, 90_000)])
    vocab.aliases = TagAliases(
        pl.DataFrame({"antecedent": ["hands_behind_back"], "consequent": ["arms_behind_back"]})
    )
    assert [s["name"] for s in vocab.suggest("hands_behind_the_back")] == ["arms_behind_back"]
    assert vocab.suggest("hands_behind_back")[0]["alias"] is True  # the site's own word


def test_an_unknown_query_tag_says_what_was_meant(ws):
    with pytest.raises(UnknownTagError, match="did you mean 'landscape'"):
        ws.count(Query(require="landscap"))


# ----------------------------------------------------------------- related tags


def test_associated_tags_rank_what_is_characteristic():
    """river is on 30% of the selection and 0.05% of the site; sky 40% against 5%;
    solo is everywhere, so it is no clue at all."""
    vocab = vocab_of(
        [
            ("forest", 0, 1_000),
            ("sky", 0, 5_000),
            ("solo", 0, 90_000),
            ("river", 0, 50),
            ("fox", 5, 400),
        ]
    )
    ids = {name: vocab.id_of(name) for name in ("forest", "sky", "solo", "river", "fox")}
    lists = []
    for i in range(100):
        tags = [ids["forest"]]
        if i < 30:
            tags.append(ids["river"])
        if i < 40:
            tags.append(ids["sky"])
        if i < 50:
            tags.append(ids["solo"])
        if i < 1:
            tags.append(ids["fox"])
        lists.append(tags)
    tags = pl.DataFrame({"tags": pl.Series(lists, dtype=pl.List(pl.UInt32))})
    ranked = associated_tags(tags, vocab, total_posts=100_000, exclude=[ids["forest"]])
    assert ranked["name"].to_list() == ["river", "sky"]  # fox: 1 post, under min_posts
    assert ranked["lift"][0] == pytest.approx(600)
    species = associated_tags(
        tags, vocab, total_posts=100_000, category="species", min_posts=1, min_share=0
    )
    assert species["name"].to_list() == ["fox"]


def test_a_sample_is_deterministic_and_bounded():
    frame = pl.DataFrame(
        {
            "id": pl.Series(range(1, 10_001), dtype=pl.UInt32),
            "tags": pl.Series([[1]] * 10_000, dtype=pl.List(pl.UInt32)),
        }
    )
    one = sample_tags(frame.lazy(), 10_000, sample=1_000, seed=3)
    two = sample_tags(frame.lazy(), 10_000, sample=1_000, seed=3)
    assert one.equals(two) and 800 < one.height < 1_200
    assert sample_tags(frame.lazy(), 10_000, sample=20_000).height == 10_000


def test_an_estimate_from_a_sample_of_a_big_selection_does_not_wrap():
    # The Inspector's numbers for `outside` on e621: every one of 19,573 sampled posts
    # carries it, of 392,537. In 32 bits, 19,573 x 392,537 wraps around, to 173,104.
    counts = pl.DataFrame({"count": pl.Series([19_573, 10_893], dtype=pl.UInt32)})
    out = estimated(counts, posts=392_537, sampled=19_573)
    assert out["estimate"].to_list() == [392_537, round(10_893 * 392_537 / 19_573)]
    assert out["share"].to_list()[0] == 1.0


def test_workspace_associations_leave_out_the_required_tags(ws):
    ranked = ws.associated_tags(Query(require="dog"), min_posts=1, min_share=0)
    assert "dog" not in ranked["name"].to_list()
    counts = ws.tag_counts(Query(require="dog"))
    assert counts.row(0, named=True)["name"] == "dog"
    assert counts["count"][0] == 3


FIRST_N = [
    {"top_n": 2, "sort_by": "score_desc"},
    {"top_n": 2, "sort_by": "id_asc"},
    {"top_n": 3},
    {"require": "dog", "top_n": 1, "sort_by": "id_desc"},
    {"top_n": 2, "sort_by": "random", "seed": 5},
]


@pytest.mark.parametrize("criteria", FIRST_N, ids=repr)
def test_the_tags_of_a_first_n_are_those_posts_tags(ws, criteria):
    """A first N selects N posts. Their tags are counted, and only theirs are read:
    every match's were, unsampled -- past 3 GB for the best 100 of six million."""
    query = Query(**criteria)
    shown = ws.page(query, 0, 100).posts
    assert shown.df.height == query.top_n < ws.count(Query(**{**criteria, "top_n": None}))
    picked = ws.selection(query).select("id").collect()["id"]
    assert sorted(picked.to_list()) == sorted(shown.df["id"].to_list())
    named = lambda counts: sorted(counts.select("name", "count").iter_rows())  # noqa: E731
    assert named(ws.tag_counts(query)) == named(shown.tag_counts())
    ranked = ws.associated_tags(query, min_posts=1, min_share=0)
    assert set(ranked["name"].to_list()) <= set(shown.tag_counts()["name"].to_list())
    assert ranked.height == 0 or ranked["count"].max() <= query.top_n


# ---------------------------------------------------------------------- paging


@pytest.mark.parametrize(
    "criteria",
    [
        {"sort_by": "score_desc"},
        {"sort_by": "date_asc"},
        {"sort_by": "random", "seed": 11},
        {},
    ],
)
def test_pages_follow_one_another_exactly(ws, criteria):
    query = Query(**criteria)
    whole = ws.collect(query).ids()
    seen, offset = [], 0
    while offset is not None:
        page = ws.page(query, offset, 3)
        seen += page.posts.ids()
        assert page.total == len(whole)
        offset = page.next_offset
    assert seen == whole


def test_paging_edges(ws):
    beyond = ws.page(Query(), 1_000, 5)
    assert len(beyond.posts) == 0 and not beyond.has_more
    with pytest.raises(ConfigError, match="give the query a seed"):
        ws.page(Query(sort_by="random"))
    assert ws.page(Query(), 0, 2, total=False).total is None
    assert json.dumps(ws.page(Query(), 0, 2).as_dict())


def test_random_order_is_the_same_everywhere():
    """splitmix64, written out: the first output for state 0 is 0xE220A8397B1DCDAF on
    any machine and any polars version."""
    keys = pl.DataFrame({"id": pl.Series([0], dtype=pl.UInt32)}).select(
        shuffle_key(pl.col("id"), 0)
    )
    assert keys.item() == 0xE220A8397B1DCDAF


def test_neighbouring_seeds_shuffle_apart():
    """Seed 102's order was seed 101's moved along by one id, and 202's by 101 ids (found
    through the MCP server on 2026-12-15): the first posts of one shuffle were the
    neighbours of another's."""
    ids = pl.DataFrame({"id": pl.Series(range(1, 20_001), dtype=pl.UInt32)})

    def first(seed):
        return ids.sort(shuffle_key(pl.col("id"), seed)).head(200)["id"].to_list()

    for one, other in ((101, 102), (101, 202), (0, 1), (7, 8)):
        a, b = set(first(one)), first(other)
        moved = max(len(a & {i + shift for i in b}) for shift in range(-110, 111))
        assert moved < 10, (one, other, moved)  # by chance about 2 (200 of 20,000)


def test_ties_are_broken_by_id(ws):
    ids = ws.collect(Query(sort_by="score_asc")).df.select("score", "id").rows()
    assert ids == sorted(ids)


# --------------------------------------------------------------------- exports


def test_an_autocomplete_list_for_comfyui_and_a1111(ws, tmp_path):
    """custom-scripts reads four columns as a1111's format: name, category, count,
    aliases (web/js/autocompleter.js); no header row."""
    target = tmp_path / "autocomplete.txt"
    report = write_autocomplete(ws.vocab, target, min_count=100)
    rows = list(csv.reader(target.read_text(encoding="utf-8").splitlines()))
    assert rows == [
        ["solo", "0", "900", ""],
        ["cat", "5", "400", ""],
        ["dog", "5", "300", ""],
        ["outdoors", "0", "250", ""],
        ["landscape", "0", "120", ""],
    ]
    assert report.lines == 5
    spaced = write_autocomplete(
        ws.vocab, tmp_path / "a.txt", min_count=20, categories=["meta"], spaces=True
    )
    assert (tmp_path / "a.txt").read_text(encoding="utf-8").splitlines() == [
        "comic,7,60,",
        "animation,7,45,",
        "16:9,7,30,",
        "3d (artwork),7,20,",
    ]
    assert spaced.lines == 4


def test_wildcards_from_the_vocabulary_and_from_a_selection(ws, tmp_path):
    report = write_wildcards(ws.vocab, tmp_path / "all", categories=["species", "meta"])
    assert (tmp_path / "all" / "species.txt").read_text(encoding="utf-8") == "cat\ndog\n"
    meta = (tmp_path / "all" / "meta.txt").read_text(encoding="utf-8").splitlines()
    assert meta[-1] == "3d \\(artwork\\)"  # escaped for ComfyUI by default
    assert report.files[str(tmp_path / "all" / "species.txt")] == 2
    counts = ws.tag_counts(Query(require="dog"))
    write_wildcards(counts, tmp_path / "dogs", categories=["species"], vocab=ws.vocab)
    assert (tmp_path / "dogs" / "species.txt").read_text(encoding="utf-8") == "dog\n"


def test_prompts_one_per_post(ws, tmp_path):
    posts = ws.collect(Query(require="dog", sort_by="id_asc"))
    report = write_prompts(posts, tmp_path / "prompts.txt", chunk=2)
    assert (tmp_path / "prompts.txt").read_text(encoding="utf-8").splitlines() == [
        "dog, solo",
        "dog",
        "dog, solo",
    ]
    assert report.lines == 3


# -------------------------------------------------------------------- datasets


def test_repeats_name_the_folder_as_kohya_and_comfyui_read_it(tmp_path):
    """ComfyUI's Load Image-Text node takes a subfolder '<n>_<name>' as 'repeat n
    times' (comfy_extras/nodes_dataset.py), as kohya's scripts do."""
    profile = Profile(
        name="pets",
        output_dir="data",
        repeats=5,
        batches={
            "cats": Batch(query={"require": "cat"}, repeats=10),
            "dogs": {"query": {"require": "dog"}},
            "birds": Batch(query={"require": "bird"}, dest="air/birds"),
        },
    )
    assert profile.batch_folder("cats") == "10_cats"
    assert profile.batch_folder("dogs") == "5_dogs"
    assert profile.batch_dest("birds").replace("\\", "/") == "data/air/5_birds"
    assert Profile.from_json(profile.to_json()) == profile
    with pytest.raises(ValidationError, match="dest cannot be '.'"):
        Batch(dest=".", repeats=3)


def test_resized_copies_keep_the_repeats_folder(tmp_path):
    from boorulab.runner.builtin import _resize_policy

    profile = Profile(
        name="pets",
        output_dir=str(tmp_path),
        repeats=4,
        images=ImagePolicy(max_short_side=512, output_dir="small"),
    )
    policy = _resize_policy(profile.images, profile, "pets")
    assert policy.output_dir.replace("\\", "/").endswith("/small/4_pets")


def test_the_tagged_folder_template_plans(ws, tmp_path):
    profile = profile_from_template("tagged-folder", "trees")
    assert profile.tag_files.escape == "comfyui"
    assert profile.history.skip_obtained and profile.images.ext == ".png"
    # The fixture has no forest; the template's batch is an example to edit anyway.
    plan = ws.plan(
        profile.model_copy(
            update={
                "output_dir": str(tmp_path),
                "batches": {"subject": Batch(query={"require": "cat"}, repeats=10)},
            }
        )
    )
    assert plan.batches[0].dest.replace("\\", "/").endswith("/10_subject")
    assert "tag_files" in [name for name, _ in plan.stages]


def test_templates_are_a_registry(tmp_path):
    @register_template("one-batch", "a single batch")
    def _one(name: str) -> Profile:
        return Profile(name=name, query={"require": "forest"})

    try:
        assert profile_from_template("one-batch", "x").query == {"require": "forest"}
        with pytest.raises(ConfigError):
            profile_from_template("no-such-template", "x")
    finally:
        PROFILE_TEMPLATES.discard("one-batch")


# ------------------------------------------------------------------------- CLI


def test_the_cli(ws, tmp_path, capsys):
    root = str(ws.paths.root)

    assert main(["tags", "search", "land", "--root", root, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["name"] == "landscape"

    assert main(["prompt", "check", "cat, dogg", "--root", root]) == 1
    out = capsys.readouterr().out
    assert "dogg: unknown; closest: dog" in out and "cleaned:\ncat" in out
    assert main(["prompt", "check", "cat, solo", "--root", root, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"]

    assert main(["prompt", "post", "2", "--root", root]) == 0
    assert capsys.readouterr().out.strip() == "dog, solo"
    assert main(["prompt", "post", "424242", "--root", root]) == 1
    capsys.readouterr()

    assert main(
        ["tags", "related", "dog", "--root", root, "--min-posts", "1", "--min-share", "0", "--json"]
    ) in (0, 1)
    capsys.readouterr()

    auto = tmp_path / "auto.txt"
    assert (
        main(["tags", "export", "autocomplete", str(auto), "--root", root, "--min-count", "300"])
        == 0
    )
    assert auto.read_text(encoding="utf-8").splitlines()[0] == "solo,0,900,"
    assert (
        main(
            [
                "tags",
                "export",
                "wildcards",
                str(tmp_path / "w"),
                "--root",
                root,
                "--category",
                "species",
                "--require",
                "cat",
            ]
        )
        == 0
    )
    assert (tmp_path / "w" / "species.txt").read_text(encoding="utf-8") == "cat\n"
    capsys.readouterr()

    prompts = tmp_path / "p.txt"
    assert (
        main(
            [
                "query",
                "--root",
                root,
                "--require",
                "dog",
                "--prompts",
                str(prompts),
                "--prompts-limit",
                "2",
                "--sort-by",
                "id_asc",
            ]
        )
        == 0
    )
    assert prompts.read_text(encoding="utf-8").splitlines() == ["dog, solo", "dog"]
    capsys.readouterr()

    path = tmp_path / "set.json"
    assert main(["profile", "init", str(path), "--template", "tagged-folder"]) == 0
    assert Profile.load(path).tag_files.escape == "comfyui"
    assert main(["profile", "init", str(tmp_path / "x.json"), "--template", "nope"]) == 2
