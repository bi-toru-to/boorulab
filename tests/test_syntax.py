"""Booru search syntax: what the search box reads, and that it writes the same back.

Parse and format must be inverses on everything the syntax can say, because the app's
search text, its chips and its query JSON are three views of one value: a control that
changes the query writes text, and that text must parse to the query the control set.
"""

from __future__ import annotations

import pytest

from boorulab import syntax
from boorulab.options.query import query_model
from boorulab.registry import POST, REGISTRY
from boorulab.sites import get_site

SITE = get_site("e621")


def parse(text: str) -> syntax.Parsed:
    return syntax.parse(text, SITE)


def round_trip(text: str) -> dict:
    first = parse(text)
    assert first.ok, first.problems
    again = parse(syntax.format(first.query, SITE))
    assert again.query == first.query
    return first.query


def test_tags_exclusions_and_alternatives():
    query = round_trip("forest -night ~cat ~dog")
    assert query["require"] == "forest, cat | forest, dog"
    assert query["exclude"] == "night"


def test_ranges_in_every_form():
    assert round_trip("score:>=50")["min_score"] == 50
    assert round_trip("score:<=10")["max_score"] == 10
    query = round_trip("score:10..100 favcount:>20 date:2020..2021")
    assert (query["min_score"], query["max_score"]) == (10, 100)
    assert query["min_fav_count"] == 21  # '>' on whole numbers is exact
    assert (query["min_date"], query["max_date"]) == ("2020", "2021")
    assert round_trip("score:7") == {"min_score": 7, "max_score": 7}


def test_units_and_scales():
    query = round_trip("filesize:<=2mb mpixels:>=1 ratio:16:9")
    assert query["max_file_size"] == 2 * 1024**2
    assert query["min_area"] == 1_000_000
    assert query["min_aspect_ratio"] == pytest.approx(16 / 9)


def test_ratings_by_name_letter_and_negation():
    assert set(round_trip("rating:s,q")["ratings"]) == {"safe", "questionable"}
    assert set(round_trip("-rating:e")["ratings"]) == {"safe", "questionable"}
    assert syntax.format({"ratings": ["safe", "questionable"]}, SITE) == "-rating:explicit"
    # The shared scale's words, as another site would write them: general is e621's safe.
    assert set(round_trip("rating:general")["ratings"]) == {"safe"}
    assert not parse("rating:sensitive").ok  # e621 has nothing there
    # And another site's word by what it means there: e621's safe is Danbooru's general.
    danbooru = get_site("danbooru")
    assert set(syntax.parse("rating:safe", danbooru).query["ratings"]) == {"general"}
    assert set(syntax.parse("rating:s", danbooru).query["ratings"]) == {"sensitive"}


def test_sets_flags_order_and_settings():
    query = round_trip(
        "type:png,jpg -type:swf media:video -status:pending parent:none "
        "order:random randseed:5 limit:100"
    )
    assert set(query["extensions"]) == {"png", "jpg"}
    assert set(query["exclude_extensions"]) == {"swf"}
    assert query["exclude_pending"] is True and query["has_parent"] is False
    assert (query["sort_by"], query["seed"], query["top_n"]) == ("random", 5, 100)


def test_any_filter_by_name_and_shaping_by_op():
    query = round_trip("min_up_ratio:0.9 has_source:false limit_per:group=artist;n=3")
    assert query["min_up_ratio"] == 0.9 and query["has_source"] is False
    assert query["shape"] == [{"op": "limit_per", "n": 3}]


def test_quoted_values_and_nested_queries():
    query = round_trip('in_pool:"categories=series; min_post_count=10" require:"a, b | c"')
    assert query["in_pool"] == {"categories": frozenset({"series"}), "min_post_count": 10}
    assert query["require"] == "a, b | c"


def test_a_key_that_is_nothing_registered_is_part_of_a_tag():
    assert round_trip("re:zero")["require"] == "re:zero"


def test_what_cannot_be_used_is_reported_never_raised():
    parsed = parse("forest score:abc score: -~x rating:nope")
    assert parsed.query == {"require": "forest"}
    messages = " ".join(p.message for p in parsed.problems)
    assert "'abc' is not a whole number" in messages
    assert "needs a value" in messages
    assert not parsed.ok
    by_severity = {p.term: p.severity for p in parsed.problems}
    assert by_severity["score:"] == "info"


def test_a_bar_on_its_own_is_a_problem_that_says_how_to_ask_for_either():
    """It was read as a tag named "|", silently: a search for both tags and a third
    that no post has."""
    parsed = parse("forest | river")
    assert parsed.query == {"require": "forest, river"}
    (problem,) = parsed.problems
    assert problem.term == "|" and problem.severity == "error"
    assert "~forest ~river" in problem.message
    assert [term.text for term in parsed.terms] == ["forest", "river"]
    # Nothing either side to rewrite: an example instead.
    assert "~forest ~river" in parse("| score:>5").problems[0].message
    assert "~cat ~dog" in parse("~cat | ~dog").problems[0].message
    # A tag that holds a bar is a tag, and a quoted value keeps its own.
    assert parse("|_|").query == {"require": "|_|"} and parse("|_|").ok
    assert parse('require:"forest | river"').ok


def test_terms_say_which_fields_they_set():
    terms = {t.text: t for t in parse("forest -night score:>=5 order:score").terms}
    assert terms["forest"].kind == "tag" and terms["forest"].fields == ("require",)
    assert terms["-night"].kind == "exclude"
    assert terms["score:>=5"].fields == ("min_score", "max_score")
    assert terms["order:score"].kind == "order"


def test_every_query_field_has_a_written_form():
    """Each registered filter can be written and read back -- by a metatag or by its
    own name -- so a filter an extension registers is reachable from the search box."""
    model = query_model(POST)
    for spec in REGISTRY.for_entity(POST):
        name = spec.name
        if name in ("require", "exclude", "in_pool"):
            continue
        value = {"int": 3, "float": 0.5, "bool": True, "str": "2020"}.get(
            {int: "int", float: "float", bool: "bool", str: "str"}.get(spec.field.annotation, "")
        )
        if spec.field.annotation in (frozenset, tuple):
            value = {"ratings": ["safe"], "media": ["image"]}.get(
                name, ["png"] if "ext" in name else ["7"]
            )
        if value is None:
            continue
        query = model.model_validate({name: value})
        text = syntax.format(query, SITE)
        assert parse(text).query == syntax.parse(text, SITE).query
        assert name in parse(text).query, (name, text)


def test_json_only_settings_have_no_text_form():
    from boorulab.errors import ConfigError

    with pytest.raises(ConfigError):
        syntax.format({"on_missing": "drop", "min_score": 1}, SITE)


def test_metatags_are_a_registry():
    spec = syntax.range_metatag(
        "hearts",
        "min_fav_count",
        "max_fav_count",
        "int",
        "Favourites, spelled differently.",
        writes=False,
    )
    syntax.register_metatag(spec)
    try:
        assert parse("hearts:>=4").query == {"min_fav_count": 4}
        assert "hearts" in {m["name"] for m in syntax.catalog()}
    finally:
        syntax.METATAGS.discard("hearts")


def test_aliases_stand_for_search_text():
    # Yours, with the site's own (another site's rating word) as the service gives them.
    aliases = {
        **SITE.aliases(),
        "sfw": "rating:general",
        "pets": "~cat ~dog",
        "forest": "forest -night",
        "Pet": "cat",
    }
    assert set(syntax.parse("sfw", SITE, aliases).query["ratings"]) == {"safe"}
    assert syntax.parse("pets", SITE, aliases).query["require"] == "cat | dog"
    # Not read again: an alias may stand for itself and more.
    assert syntax.parse("forest", SITE, aliases).query == {"require": "forest", "exclude": "night"}
    # One term takes - or ~; several cannot as a whole, and are said so, not widened.
    assert syntax.parse("-pet", SITE, aliases).query == {"exclude": "cat"}
    refused = syntax.parse("-pets", SITE, aliases)  # its terms are ~cat ~dog already
    assert not refused.ok and "write them out" in refused.problems[0].message
    # A set of tags: -set leaves out every one of them, ~set takes any; plain, all.
    sets = {"myblacklist": "cat dog\nsolo"}
    assert syntax.parse("forest -myblacklist", SITE, sets).query == {
        "require": "forest",
        "exclude": "cat | dog | solo",
    }
    assert syntax.parse("~myblacklist", SITE, sets).query == {"require": "cat | dog | solo"}
    assert syntax.parse("myblacklist", SITE, sets).query == {"require": "cat, dog, solo"}
    said = syntax.parse("sfw", SITE, aliases).problems
    assert said[0].severity == "info" and "stands for rating:general" in said[0].message
    assert "reads as rating:safe" in said[1].message  # the site's alias, in the word's text
    assert syntax.parse("sfw", SITE).problems == []  # the site's own only: an ordinary tag


def test_a_site_declares_its_own_aliases_by_word_or_metatag_value():
    site = SITE.replace(
        search_aliases={"Rating:Clean": "rating:safe", "pic": "media:image", "rating:general": None}
    )
    assert site.aliases(sources=True) == {
        "rating:clean": ("rating:safe", "site"),
        "pic": ("media:image", "site"),
    }
    read = syntax.parse("pic rating:clean,questionable", site).query
    assert set(read["ratings"]) == {"safe", "questionable"} and set(read["media"]) == {"image"}
    assert not syntax.parse("rating:general", site).ok  # dropped by the site
    plain = SITE.replace(rating_aliases=False)
    assert plain.aliases() == {} and not syntax.parse("rating:general", plain).ok


def test_the_order_words_text_says_which_way_each_sorts():
    """It said "order:id ... add _asc to reverse": order:id is oldest first and its reverse
    is order:id_desc, and a model asked for the newest posts took order:id for them (a
    tester's chat of 2026-12-16)."""
    from boorulab import syntax

    text = next(m["help"] for m in syntax.catalog() if m["name"] == "order")
    for word in ("score", "favcount", "date"):
        assert syntax.ORDERS[word].endswith("_desc") and f"{word}_asc" in syntax.ORDERS
        assert f"order:{word}" in text
    assert "(add _asc to reverse)" in text
    assert syntax.ORDERS["id"] == "id_asc" and "id_asc" not in syntax.ORDERS
    assert "order:id, oldest first (order:id_desc to reverse)" in text
