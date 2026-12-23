"""Where a post's files are: the site's CDN layout as a polars expression, and the
direct file links among a post's sources.
"""

from __future__ import annotations

import ipaddress
import re
from typing import TYPE_CHECKING, Sequence
from urllib.parse import urlsplit
import polars as pl
from ..options import CdnLayout

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..db.tags import TagVocab
    from ..sites.base import Site
    from ..collect import PostSet
    from ..sites.cdn import UrlRule


#: A URL whose path names a file we could actually save, rather than a gallery page.
_DIRECT_LINK = re.compile(r"\.(png|jpe?g|gif|webm|mp4|swf|webp)$", re.IGNORECASE)


#: Several hosts serve the original from a page-shaped URL and put the real format in
#: a query parameter -- ``pbs.twimg.com/media/XXXX?format=jpg&name=orig`` is all over
#: the source column. A substring test for ``'.jpg' in link`` matches none of those,
#: and would report those posts as having no alternative source at all.
_FORMAT_PARAM = re.compile(r"[?&]format=(png|jpe?g|gif|webp)(?=$|[&#])", re.IGNORECASE)


_EXT_ALIASES = {"jpeg": "jpg"}


def url_expr(
    layout: CdnLayout | None = None, *, has_media: bool = True, site: Site | None = None
) -> pl.Expr:
    """The CDN URL as a whole-column expression, built by the site's rule.

    The host and path shape are the site's (:attr:`boorulab.sites.Site.cdn`): on e621
    ``<base>/ab/cd/abcd...ef.png``, the first two md5 byte-pairs as directories. ``layout`` picks
    the variant and may
    point at another host; ``site`` defaults to the default site.
    """
    from ..site_links import rule_url_expr
    from ..sites import site_of

    site = site_of(site)
    layout = layout or CdnLayout()
    base = layout.base_url or site.cdn.base_url
    if site.url_expr is not None:
        return site.url_expr(base_url=base, variant=layout.variant, has_media=has_media)
    rule = site.url_rule(layout.variant)
    return rule_url_expr(rule, base, has_media=has_media, site=site, variant=layout.variant)


def post_urls(
    frame: pl.DataFrame, layout: CdnLayout | None = None, *, site: Site | None = None
) -> pl.Series:
    """The CDN URL for every row of ``frame``."""
    layout = layout or CdnLayout()
    expr = url_expr(layout, has_media="media_type" in frame.columns, site=site)
    return frame.select(expr.alias("url"))["url"]


def _site_for(posts: pl.DataFrame | PostSet, vocab: TagVocab | None = None) -> Site:
    """The site a selection's URLs are built for: the vocabulary's, else its workspace's."""
    from ..sites import site_of

    workspace = getattr(posts, "workspace", None)
    if vocab is None and workspace is not None:
        vocab = workspace.vocab
    return site_of(vocab)


def _variant_rule(
    posts: pl.DataFrame | PostSet, vocab: TagVocab | None, layout: CdnLayout
) -> UrlRule:
    return _site_for(posts, vocab).url_rule(layout.variant)


def link_extension(link: str) -> str | None:
    """The file extension a URL implies, or None if it does not name a file."""
    path = link.split("?", 1)[0].split("#", 1)[0]
    match = _DIRECT_LINK.search(path)
    if match:
        return _EXT_ALIASES.get(match.group(1).lower(), match.group(1).lower())
    match = _FORMAT_PARAM.search(link)
    if match:
        return _EXT_ALIASES.get(match.group(1).lower(), match.group(1).lower())
    return None


#: Host names that are this computer or the local network, whatever they resolve to.
_LOCAL_NAMES = (".localhost", ".local", ".internal", ".lan", ".home.arpa")


def is_local_host(host: str) -> bool:
    """Whether ``host`` names this computer or the local network: ``localhost``, a
    ``.local`` name, or a loopback, private, link-local or reserved address."""
    host = host.strip("[]").lower().rstrip(".")
    if host == "localhost" or host.endswith(_LOCAL_NAMES):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return not address.is_global or address.is_multicast


def safe_source_link(link: str, *, allow_local: bool = False) -> str | None:
    """A post's source link as it may be fetched, or None.

    A source is data anyone could write, so it is never sent to this computer or the
    local network -- a router's page, a service on localhost -- unless ``allow_local``
    (the site's own files are local too, as for a mirror). A plain ``http://`` link to
    a public host is fetched over https.
    """
    try:
        parts = urlsplit(link.strip())
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return None
    local = is_local_host(parts.hostname)
    if local and not allow_local:
        return None
    if parts.scheme.lower() == "http" and not local:
        return parts._replace(scheme="https").geturl()
    return link.strip()


def direct_source_links(
    sources: Sequence[str] | None, prefer_ext: str = "", *, allow_local: bool = False
) -> tuple[str, ...]:
    """Pick the URLs in a post's ``source`` list that name a downloadable file.

    Most sources are gallery pages, which are useless to a downloader. A link is taken
    when its path ends in a known media extension or it carries a ``format=`` query
    parameter, and links matching the post's own extension are tried first. Each is
    made safe to fetch first (:func:`safe_source_link`).
    """
    if not sources:
        return ()
    scored: list[tuple[int, int, str]] = []
    for position, raw in enumerate(sources):
        link = safe_source_link(raw, allow_local=allow_local) if raw else None
        if link is None:
            continue
        ext = link_extension(link)
        if ext is None:
            continue
        scored.append((0 if ext == prefer_ext.lower() else 1, position, link))
    scored.sort()
    return tuple(link for _, _, link in scored)
