"""A gallery page's HTML: its tiles, captions, counts and footer, and the stylesheet
written into every page, so a gallery is one file that opens anywhere.
"""

from __future__ import annotations

import html
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Mapping

if TYPE_CHECKING:  # pragma: no cover - typing only
    pass
    from ..sites.base import Site


def _image_source(
    row: Mapping[str, Any], local: Mapping[int, str] | None, site: Site
) -> tuple[str | None, str]:
    """The tile's image source, or None and the reason it has none."""
    url = row.get("thumbnail")
    if url is None:
        name = site.title or site.name
        if site.cdn.thumbnail is None:
            return None, f"{name} has no thumbnails"
        return None, f"{name} makes no thumbnail for {row.get('media') or 'these'} posts"
    if local is not None:
        if row["id"] in local:
            return local[row["id"]], ""
        return None, "The thumbnail could not be fetched"
    if not _web_url(url):
        return None, "The thumbnail address is not a web link"
    return url, ""


def _web_url(url: str | None) -> bool:
    return url is not None and url.lower().startswith(("https://", "http://"))


def _referrer_attr(policy: str) -> str:
    return f' referrerpolicy="{policy}"' if policy else ""


def _tile(index: int, row: Mapping[str, Any], src: str | None, why: str, referrer: str = "") -> str:
    post_id = row["id"]
    caption = row.get("caption") or ""
    alt = f"Post {post_id}" + (f": {_clip(caption, 280)}" if caption else "")
    if src is not None:
        width, height = _thumb_box(row.get("width"), row.get("height"))
        picture = (
            f'<img src="{_attr(src)}" alt="{_attr(alt)}" width="{width}" '
            f'height="{height}" loading="lazy" decoding="async"'
            f"{_referrer_attr(referrer)}>"
        )
    else:
        picture = f'<span class="none">{_text(why)}</span>'
    rating = row.get("rating")
    score = row.get("score")
    ext = row.get("ext") or row.get("media") or ""
    facts = []
    if rating:
        facts.append(f'<span class="rating" data-rating="{_attr(rating)}">{_text(rating)}</span>')
    if score is not None:
        facts.append(f'<span class="score">{score:+,}</span>')
    if ext:
        facts.append(f'<span class="ext">{_text(ext)}</span>')
    edge = (
        f'<span class="edge"><span class="frame">{index}</span>'
        f'<span class="post-id">{post_id}</span></span>'
    )
    inner = (
        edge
        + f'<span class="well">{picture}</span>'
        + f'<span class="facts">{"".join(facts)}</span>'
    )
    page = row.get("page")
    title = f' title="{_attr(caption)}"' if caption else ""
    if _web_url(page):
        body = (
            f'<a class="tile" href="{_attr(page)}" rel="noreferrer noopener" '
            f'target="_blank"{title}>{inner}</a>'
        )
    else:
        body = f'<div class="tile"{title}>{inner}</div>'
    return f"<li>{body}</li>"


def _thumb_box(width: Any, height: Any, side: int = 256) -> tuple[int, int]:
    """The thumbnail's likely size, from the post's own proportions -- e621's previews
    are 256 px on the shorter side -- so the browser knows its shape before it
    arrives."""
    try:
        w, h = int(width), int(height)
    except (TypeError, ValueError):
        return side, side
    if w <= 0 or h <= 0:
        return side, side
    scale = side / min(w, h)
    return max(1, round(w * scale)), max(1, round(h * scale))


def _lede(shown: int, total: int) -> str:
    if total == 0:
        return "No posts match."
    if shown >= total:
        return f"All {total:,} post{'s' if total != 1 else ''}, in the order they are taken."
    return f"The first {shown:,} of {total:,} posts, in the order they are taken."


def _count_text(shown: int, total: int) -> str:
    noun = "post" if total == 1 else "posts"
    if shown >= total:
        return f"{total:,} {noun}"
    return f"{total:,} {noun}, first {shown:,} shown"


def _footer(site: Site, thumbnails: str, target: Path) -> str:
    if thumbnails == "local":
        return (
            f"Thumbnails are stored beside this page, in {target.stem}_files. "
            "Opening it sends no requests; each frame links to the post's page."
        )
    host = site.cdn.base_url.split("//", 1)[-1].split("/", 1)[0]
    if site.cdn.embedding == "referrer":
        return (
            f"Thumbnails load from {host} as you scroll, which tells it this page's "
            "address but not its path. They show only when the page is served over "
            "the web, not opened from disk. Each frame links to the post's page."
        )
    return (
        f"Thumbnails load from {host} as you scroll, without telling it which page "
        "asked. Each frame links to the post's page."
    )


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip(", ") + "…"


def _text(value: Any) -> str:
    return html.escape(str(value), quote=False)


def _attr(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _page(
    *, title: str, lede: str, criteria: Iterable[str], notes: Iterable[str], body: str, footer: str
) -> str:
    criteria = [c for c in criteria if c]
    notes = [n for n in notes if n]
    parts = [
        "<!doctype html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        # Each image carries its own referrer policy, which the site's CDN decides; the
        # links to post pages send none (rel="noreferrer").
        # No scripts, no fetches but images: the page can show posts and nothing else.
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        "img-src https: http: 'self' file: data:; style-src 'unsafe-inline'\">",
        f"<title>{_text(title)}</title>",
        f"<style>{_CSS}</style>",
        "</head>",
        "<body>",
        "<header>",
        f"<h1>{_text(title)}</h1>",
        f'<p class="lede">{_text(lede)}</p>' if lede else "",
    ]
    if criteria:
        parts.append(
            '<ul class="criteria" aria-label="Selected by">'
            + "".join(f"<li>{_text(c)}</li>" for c in criteria)
            + "</ul>"
        )
    for note in notes:
        parts.append(f'<p class="note">{_text(note)}</p>')
    parts += ["</header>", f"<main>{body}</main>"]
    if footer:
        parts.append(f"<footer><p>{_text(footer)}</p></footer>")
    parts += ["</body>", "</html>", ""]
    return "\n".join(p for p in parts if p)


#: A contact sheet: dark film frames with the frame number and post id printed along
#: the edge in amber, on a neutral page that does not tint the pictures. Light or dark
#: follows the viewer's setting; the frames stay dark in both, as film does.
_CSS = """
:root {
  color-scheme: light dark;
  --page: #e4e5e6;
  --ink: #1c1d1f;
  --quiet: #55585c;
  --rule: #c5c7ca;
  --film: #202122;
  --well: #2b2c2e;
  --edge: #e3a83b;
  --safe: #5fb877;
  --questionable: #e3c552;
  --explicit: #e2676a;
  --face: "Bahnschrift", "DIN Alternate", "Barlow Semi Condensed", "Roboto Condensed",
          "Arial Narrow", system-ui, sans-serif;
}
@media (prefers-color-scheme: dark) {
  :root {
    --page: #3a3c3f;
    --ink: #eceae6;
    --quiet: #b3b5b8;
    --rule: #55585c;
  }
}
* { box-sizing: border-box; }
html { background: var(--page); }
body {
  margin: 0;
  padding: 32px clamp(16px, 4vw, 48px) 48px;
  background: var(--page);
  color: var(--ink);
  font: 16px/1.5 system-ui, sans-serif;
}
header { max-width: 72ch; margin-bottom: 28px; }
h1 {
  margin: 0 0 6px;
  font-family: var(--face);
  font-stretch: semi-condensed;
  font-weight: 600;
  font-size: clamp(2rem, 5vw, 3.25rem);
  line-height: 1.05;
  letter-spacing: -0.01em;
  overflow-wrap: anywhere;
}
.lede { margin: 0 0 12px; font-size: 1.125rem; }
.criteria {
  margin: 0 0 12px;
  padding: 0;
  list-style: none;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.criteria li {
  padding: 2px 10px;
  border: 1px solid var(--rule);
  border-radius: 999px;
  color: var(--quiet);
  font-size: 0.875rem;
}
.note { margin: 0 0 6px; color: var(--quiet); font-size: 0.9375rem; }
.sheet {
  margin: 0;
  padding: 0;
  list-style: none;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(164px, 1fr));
  gap: 14px;
}
.tile {
  display: flex;
  flex-direction: column;
  height: 100%;
  padding: 0 8px;
  background: var(--film);
  color: #d9d7d2;
  text-decoration: none;
  border-radius: 3px;
  outline: 2px solid transparent;
  outline-offset: 2px;
}
a.tile:hover { outline-color: var(--rule); }
a.tile:focus-visible { outline-color: var(--edge); }
.edge {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  padding: 5px 0 4px;
  font-family: var(--face);
  font-stretch: condensed;
  font-size: 0.8125rem;
  color: var(--edge);
  font-variant-numeric: tabular-nums;
}
.frame { font-weight: 700; }
.well {
  display: grid;
  place-items: center;
  aspect-ratio: 1;
  background: var(--well);
  overflow: hidden;
}
.well img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: contain;
}
.none {
  padding: 12px;
  color: #9a9894;
  font-size: 0.8125rem;
  text-align: center;
}
.facts {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 10px;
  padding: 6px 0 7px;
  font-size: 0.8125rem;
  font-variant-numeric: tabular-nums;
}
.rating::before {
  content: "";
  display: inline-block;
  width: 7px;
  height: 7px;
  margin-right: 5px;
  border-radius: 50%;
  background: #8a8884;
  vertical-align: 1px;
}
.rating[data-rating="safe"]::before { background: var(--safe); }
.rating[data-rating="questionable"]::before { background: var(--questionable); }
.rating[data-rating="explicit"]::before { background: var(--explicit); }
.ext { color: #a9a7a2; }
.empty { max-width: 60ch; color: var(--quiet); }
.index { margin: 0; padding: 0; list-style: none; display: grid; gap: 28px; }
.entry { border-top: 1px solid var(--rule); padding-top: 14px; }
.entry-link {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px 16px;
  color: var(--ink);
  text-decoration: none;
}
.entry-link:focus-visible { outline: 2px solid var(--edge); outline-offset: 4px; }
.entry-name {
  font-family: var(--face);
  font-stretch: semi-condensed;
  font-weight: 600;
  font-size: 1.75rem;
  text-decoration: underline;
  text-decoration-thickness: 1px;
  text-underline-offset: 4px;
}
.entry-count { color: var(--quiet); }
.entry-label { margin: 2px 0 0; color: var(--quiet); font-size: 0.9375rem; }
.strip {
  margin: 10px 0 0;
  padding: 6px;
  list-style: none;
  display: flex;
  gap: 6px;
  overflow: hidden;
  background: var(--film);
  border-radius: 3px;
  width: fit-content;
  max-width: 100%;
}
.strip img {
  display: block;
  width: 96px;
  height: 96px;
  object-fit: contain;
  background: var(--well);
}
footer { margin-top: 32px; max-width: 72ch; color: var(--quiet); font-size: 0.875rem; }
@media (max-width: 480px) {
  .sheet { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  .strip img { width: 72px; height: 72px; }
}
"""
