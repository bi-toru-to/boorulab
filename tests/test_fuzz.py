"""Seeded random input into the parsers and the name sanitiser: whatever is typed or a
site sends, the answer is a result or a BooruLab error -- never another exception -- and
a name is one safe path component, the same through either sanitiser."""

from __future__ import annotations

import random

import polars as pl
import pytest

from boorulab import syntax
from boorulab.errors import BooruLabError
from boorulab.paths import safe_name, safe_name_expr
from boorulab.template import Template

ALPHABET = (
    list("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789") * 3
    + list(" -_:|~*?(){}[]<>=\"'\\/.,!%#$^&+;@`") * 2
    + [
        "\t",
        "\n",
        "\x00",
        "\x1f",
        "\u00e9",
        "\u65e5",
        "\U0001f600",
        "\u202e",
        "\ufeff",
        "\u00df",
        "\u0130",
        "\u00b9",
    ]
)
WORDS = [
    "order:score",
    "score:>=50",
    "rating:s",
    "-night",
    "a|b",
    "~cat",
    "*fox*",
    "pool:7",
    "id:<100",
    "date:2026-01-01..2026-02-01",
    "width:>1000",
    "{id}",
    "{artist|slug}",
    "{date:%Y-%m}",
    "{tags[0:3]}",
    "{md5[:2]}",
    "{",
    "}",
    "{{",
    "}}",
    "{nope}",
    "|",
    "..",
    "duration:>5",
    "fav:>10",
    "limit:5",
    "sort:",
    ":",
    "-",
    "~",
    "*",
    "CON",
    "con .txt",
    "COM\u00b9",
    "CONIN$",
    "../x",
    "C:x",
    "nul.tar.gz",
]


def _texts(seed: int, n: int) -> list[str]:
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        if rng.random() < 0.35:
            out.append(" ".join(rng.choice(WORDS) for _ in range(rng.randint(1, 6))))
        else:
            out.append("".join(rng.choice(ALPHABET) for _ in range(rng.randint(0, 60))))
    return out


@pytest.mark.parametrize(
    "parse",
    [syntax.parse, lambda t: Template(t, field_path=("filename",))],
    ids=["search text", "name template"],
)
def test_any_text_is_read_or_refused_in_words(parse):
    for text in _texts(2026, 600):
        try:
            parse(text)
        except BooruLabError:
            pass  # a refusal that says what is wrong: what should happen


def test_any_name_becomes_one_safe_component():
    texts = _texts(7, 600)
    vectorised = (
        pl.LazyFrame({"name": texts}).select(safe_name_expr(pl.col("name"))).collect()["name"]
    )
    for text, fast in zip(texts, vectorised, strict=True):
        name = safe_name(text)
        assert name == fast, text
        assert name and "/" not in name and "\\" not in name and name not in (".", "..")
        assert name.upper().split(".")[0].rstrip(" ") not in {"CON", "NUL", "AUX", "PRN"}


@pytest.mark.parametrize(
    "name", ["COM\u00b9", "lpt\u00b3.txt", "CONIN$", "conout$.log", "con .txt", "Aux  .png"]
)
def test_every_windows_device_name_is_kept_out(name):
    assert safe_name(name).startswith("_")
