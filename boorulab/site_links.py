"""A site's links as whole-column expressions: each post's page, and its files' CDN URLs
and extensions.

A site profile holds these as templates (:attr:`~boorulab.sites.Site.post_page`, the
CDN's :class:`~boorulab.sites.UrlRule`); rendering one reads post attributes, and the
attributes read site details, so the rendering lives here, above both, rather than in
the site profile itself.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable

import polars as pl

from .template import Template

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .sites.base import Site
    from .sites.cdn import UrlRule


def page_expr(site: Site) -> pl.Expr:
    """Each post's page on ``site`` as a whole-column expression; null without one."""
    if site.post_page is None:
        return pl.lit(None, dtype=pl.String)
    return Template(site.post_page, field_path=("post_page",), path=False).expr(site=site)


def _expr(text: str, base_url: str, site: Site, where: tuple) -> pl.Expr:
    return Template(text, field_path=where, path=False).expr(
        values={"base_url": pl.lit(base_url)}, site=site
    )


def rule_url_expr(
    rule: UrlRule, base_url: str, *, has_media: bool, site: Site, variant: str = ""
) -> pl.Expr:
    """The file URL ``rule`` builds for each post, with any per-media-type override."""
    where = ("cdn", "variants", variant)
    default = _expr(rule.url, base_url, site, (*where, "url"))
    return _by_media(
        rule,
        default,
        has_media,
        site,
        lambda m, spec: _expr(spec.url, base_url, site, (*where, "media", m, "url")),
    )


def rule_ext_expr(rule: UrlRule, *, has_media: bool, site: Site, variant: str = "") -> pl.Expr:
    """The extension ``rule`` saves each post's file with, with any per-media override."""
    where = ("cdn", "variants", variant)
    default = _expr(rule.ext, "", site, (*where, "ext"))
    return _by_media(
        rule,
        default,
        has_media,
        site,
        lambda m, spec: _expr(spec.ext, "", site, (*where, "media", m, "ext")),
    )


def _by_media(
    rule: UrlRule, default: pl.Expr, has_media: bool, site: Site, build: Callable
) -> pl.Expr:
    if not rule.media and not rule.unavailable:
        return default
    # A frame without media_type still has file_ext, which every URL needs anyway:
    # the site's own mapping gives the media type, so a flash post never gets a
    # thumbnail URL just because the caller selected few columns.
    media_type = (pl.col("media_type") if has_media else site.media_expr()).cast(pl.String)
    chain: Any = None  # a polars when/then chain, once a branch is added
    if rule.unavailable:
        chain = pl.when(media_type.is_in(list(rule.unavailable))).then(
            pl.lit(None, dtype=pl.String)
        )
    for media, spec in rule.media.items():
        branch = build(media, spec)
        chain = (
            pl.when(media_type == media) if chain is None else chain.when(media_type == media)
        ).then(branch)
    return chain.otherwise(default)


__all__ = [
    "page_expr",
    "rule_ext_expr",
    "rule_url_expr",
]
