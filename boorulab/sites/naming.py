"""What a site calls things: its ratings and their levels, its tag categories, the
attributes its tags give a post -- and the methods a site answers about them.
"""

from __future__ import annotations

import difflib
from typing import TYPE_CHECKING, Any, Literal

from pydantic import (
    BaseModel,
    Field,
    field_serializer,
)

from .. import schema
from ..errors import ConfigError
from .tables import _FROZEN
from ..i18n import msg


class Rating(BaseModel):
    """One rating: the code the export stores, and the word the site uses for it."""

    model_config = _FROZEN

    code: str = Field(min_length=1)
    name: str = Field(min_length=1, pattern=r"^\S+$")


class Category(BaseModel):
    """One tag category: the number the tags export stores, and its name."""

    model_config = _FROZEN

    code: int = Field(ge=0, lt=schema.RATING_CATEGORY)
    name: str = Field(min_length=1, pattern=r"^[a-z][a-z0-9_]*$")


class TagAttribute(BaseModel):
    """A post attribute read from its tags in one category: ``{artist}``, ``{characters}``.

    ``pick="rarest"`` gives one name, the category's tag used on the fewest posts
    site-wide -- so a post's name does not depend on which batch fetched it, and a
    prolific label does not win over the real credit. ``"all"`` gives every one, by
    name. ``skip`` lists tags in the category that should not be reported: labels
    filed there that name nobody.
    """

    model_config = _FROZEN

    name: str = Field(pattern=r"^[a-z_][a-z0-9_]*$")
    category: str
    pick: Literal["rarest", "all"] = "rarest"
    skip: frozenset[str] = frozenset()
    help: str = ""

    @field_serializer("skip")
    def _sorted(self, value: frozenset[str]) -> list[str]:
        # Sorted, not iteration order: a set's order depends on hash randomisation, and
        # the site's fingerprint -- recorded with every database -- is a hash of this.
        return sorted(value)

    def describe(self) -> str:
        if self.help:
            return self.help
        if self.pick == "rarest":
            text = f"The {self.category} tag used on the fewest posts site-wide."
        else:
            text = f"Every {self.category} tag, sorted by name."
        if self.skip:
            text += f" Skips labels such as {sorted(self.skip)[0]}."
        return text


RATING_SCALE = ("general", "sensitive", "questionable", "explicit")


def level_of_word(word: str) -> str | None:
    """Where a rating word sits on the shared scale: the scale's own words, or what
    every registered site that uses the word means by it (e621's safe is general)."""
    word = word.lower()
    if word in RATING_SCALE:
        return word
    from .known import SITES

    levels = {
        site.rating_levels.get(r.name, r.name)
        for site in SITES
        for r in site.ratings
        if r.name.lower() == word
    }
    levels &= set(RATING_SCALE)
    return levels.pop() if len(levels) == 1 else None


class SiteNaming:
    """What a site answers about its names: its ratings with their letters and levels, its
    tag categories with their codes, the attributes its tags give a post, and its search
    aliases. A mixin of :class:`~boorulab.sites.base.Site`, whose fields these read."""

    if TYPE_CHECKING:  # pragma: no cover - the Site's fields, as this mixin reads them
        name: str
        ratings: tuple[Rating, ...]
        rating_levels: dict[str, str]
        search_aliases: dict[str, str | None]
        rating_aliases: bool
        tag_categories: tuple[Category, ...]
        tag_attributes: tuple[TagAttribute, ...]
        tag_order: tuple[str, ...]

    def rating_codes(self) -> tuple[str, ...]:
        """The site's rating codes, in its order."""
        return tuple(r.code for r in self.ratings)

    def rating_names(self) -> dict[str, str]:
        """Each rating's code and name, in the site's order."""
        return {r.code: r.name for r in self.ratings}

    def rating_code(self, value: str, *, field_path: tuple = ("ratings",)) -> str:
        """The code for a rating given by code or by name, in any case for a name. Only
        the site's own words are read. Other sites' words reach it through search
        text, where the site's :meth:`aliases` stand in for them.

        An unknown rating raises a ConfigError that lists the site's ratings.
        """
        text = str(value).strip()
        for r in self.ratings:
            if text == r.code or text.lower() == r.name.lower():
                return r.code
        listed = ", ".join(f"{r.name} ({r.code})" for r in self.ratings)
        raise ConfigError(
            msg(
                "unknown rating {value!r}; {name} has {listed}",
                value=value,
                name=self.name,
                listed=listed,
            ),
            field_path=field_path,
            input_value=value,
        )

    def aliases(self, *, sources: bool = False) -> dict[str, Any]:
        """The search aliases this site's searches read, before the user's own. First
        come those its ratings give, unless ``rating_aliases`` is off, then its
        ``search_aliases``. With ``sources``, each is ``(text, "ratings" | "site")``,
        which says where it came from."""
        out: dict[str, Any] = {}
        if self.rating_aliases:
            for word, name in self._rating_words().items():
                out[f"rating:{word}"] = (f"rating:{name}", "ratings")
        for key, text in self.search_aliases.items():
            if text is None:
                out.pop(key, None)
            else:
                out[key] = (text, "site")
        return out if sources else {key: text for key, (text, _) in out.items()}

    def _rating_words(self) -> dict[str, str]:
        """Rating words this site does not use, each for its rating of the same meaning:
        the shared scale's words, and every registered site's rating names -- only where
        exactly one rating here means that."""
        own = {r.name.lower() for r in self.ratings} | {r.code for r in self.ratings}
        from .known import SITES

        words = set(RATING_SCALE) | {r.name.lower() for site in SITES for r in site.ratings}
        out = {}
        for word in sorted(words - own):
            meant = level_of_word(word)
            same = [
                r.name
                for r in self.ratings
                if meant and self.rating_levels.get(r.name, r.name) == meant
            ]
            if len(same) == 1:
                out[word] = same[0]
        return out

    def rating_name(self, code: str) -> str:
        """The site's name for a rating code. An unknown code is returned as it is."""
        return self.rating_names().get(code, code)

    def rating_level(self, value: str) -> str | None:
        """Where a rating, by code or name, sits on the shared scale: general,
        sensitive, questionable, explicit. None if it has no place."""
        name = self.rating_name(self.rating_code(value))
        level = self.rating_levels.get(name, name)
        return level if level in RATING_SCALE else None

    def category_names(self) -> dict[int, str]:
        """Each tag category's code and name, including ``rating``, a category the
        library adds."""
        out = {c.code: c.name for c in self.tag_categories}
        out[schema.RATING_CATEGORY] = schema.RATING_CATEGORY_NAME
        return out

    def category_codes(self) -> dict[str, int]:
        """Each tag category's name and its code."""
        return {name: code for code, name in self.category_names().items()}

    def category_code(self, name: str, *, field_path: tuple = ("category",)) -> int:
        """The code of a tag category. An unknown name raises a ConfigError that names
        the closest."""
        codes = self.category_codes()
        if name not in codes:
            close = difflib.get_close_matches(str(name), list(codes), n=1)
            hint = f"; did you mean {close[0]!r}?" if close else ""
            raise ConfigError(
                msg(
                    "unknown tag category {name!r}{hint} {name2} has {tag_categories} (and 'rating', for a post's rating written as a tag)",
                    name=name,
                    hint=hint,
                    name2=self.name,
                    tag_categories=", ".join(c.name for c in self.tag_categories),
                ),
                field_path=field_path,
                input_value=name,
            )
        return codes[name]

    def category_name(self, code: int) -> str:
        """The name of a tag category code. An unknown code is returned as text."""
        return self.category_names().get(int(code), str(code))

    def default_tag_order(self) -> tuple[str, ...]:
        """The order tags are written in: the site's own, or else the order of its
        categories."""
        return self.tag_order or tuple(c.name for c in self.tag_categories)

    def tag_attribute(self, name: str) -> TagAttribute | None:
        """The tag attribute named ``name``, if the site has one."""
        return next((a for a in self.tag_attributes if a.name == name), None)
