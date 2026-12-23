"""Draw the ComfyUI pack's pictures: the README's diagram and the templates' thumbnails.

    python scripts/make_comfyui_pictures.py

- ``comfyui/docs/img/nodes.svg``: how the nodes connect, in the colours they have on the
  canvas (``comfyui/web/boorulab_look.js``). Standard library only.
- ``comfyui/example_workflows/<template>.jpg``: what ComfyUI's template browser shows
  beside each template. These need Pillow (ComfyUI's own Python has it); without it the
  diagram is still written and the script says what it skipped.

Everything is drawn here from shapes: no post, no model output and no metadata is in any
of them, so they can be redrawn anywhere and compared.
"""

from __future__ import annotations

import sys
from html import escape
from pathlib import Path

PACK = Path(__file__).resolve().parent.parent / "comfyui"
TEMPLATES = PACK / "example_workflows"

PANEL = "#15171c"
INK = "#e8eaf0"
SOFT = "#c9d0dc"
MUTED = "#98a2b3"
LINE = "#8a93a6"
#: (fill, edge) for each role of ``boorulab_look.js``, and for ComfyUI's own nodes.
ROLES = {
    "search": ("#2f3470", "#6f78d8"),
    "load": ("#2c5a35", "#58b36b"),
    "text": ("#5a2f66", "#b06fd0"),
    "save": ("#1f4f55", "#4fb8c4"),
    "comfy": ("#2b2f38", "#6b7488"),
}
FONT = 'font-family="Segoe UI, Helvetica, Arial, sans-serif"'

# ------------------------------------------------------------------------ the diagram


class Svg:
    """A dark panel of boxes and arrows, which reads the same on a light or dark page."""

    def __init__(self, width, height, title):
        self.w, self.h, self.title, self.parts = width, height, title, []

    def box(self, x, y, w, h, role, *lines):
        fill, edge = ROLES[role]
        self.parts.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{fill}" '
            f'stroke="{edge}" stroke-width="1.6"/>'
        )
        top = y + h / 2 - (len(lines) - 1) * 10 + 5
        for i, line in enumerate(lines):
            self.text(x + w / 2, top + i * 20, line, 15 if i == 0 else 13, INK if i == 0 else SOFT)

    def text(self, x, y, said, size=13, colour=MUTED, anchor="middle"):
        weight = "600" if colour == INK else "400"
        self.parts.append(
            f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" '
            f'font-weight="{weight}" fill="{colour}" {FONT}>{escape(said)}</text>'
        )

    def arrow(self, *points, label=None):
        path = "M " + " L ".join(f"{x} {y}" for x, y in points)
        self.parts.append(
            f'<path d="{path}" fill="none" stroke="{LINE}" stroke-width="1.8" '
            'marker-end="url(#arrow)"/>'
        )
        if label:
            (x1, y1), (x2, _) = points[-2], points[-1]
            self.text((x1 + x2) / 2, y1 - 7, label, 12)

    def render(self):
        title = escape(self.title)
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
            f'viewBox="0 0 {self.w} {self.h}" role="img" aria-label="{title}">'
            f"<title>{title}</title>"
            '<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
            f'markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" '
            f'fill="{LINE}"/></marker></defs>'
            f'<rect width="{self.w}" height="{self.h}" rx="14" fill="{PANEL}"/>'
            + "".join(self.parts)
            + "</svg>\n"
        )


def diagram() -> Svg:
    svg = Svg(
        800,
        436,
        "Posts or Posts from Site Search feed Load Images, Load Videos and Tags to Prompt, "
        "which feed ComfyUI's own nodes; Check Prompt and Tags That Go With work on "
        "prompts; Save a Collection fills a folder that Load Image-Text reads",
    )
    # The answer, as a title the eye reads first; then each row's job above it.
    svg.text(24, 32, DIAGRAM_TITLE, 15, INK, "start")
    rows = (
        (60, "Load posts into a workflow"),
        (242, "Work on a prompt you write"),
        (340, "Save a collection for ComfyUI's own loader"),
    )
    for y, said in rows:
        svg.text(24, y, said, 12, MUTED, "start")
    svg.box(24, 94, 216, 92, "search", "Posts", "Posts from Site Search")
    svg.box(318, 72, 200, 58, "load", "Load Images", "Load Videos")
    svg.box(318, 150, 200, 58, "text", "Tags to Prompt")
    svg.box(596, 72, 180, 58, "comfy", "Your nodes", "img2img, ControlNet…")
    svg.box(596, 150, 180, 58, "comfy", "CLIP Text Encode")
    svg.arrow((240, 120), (318, 102), label="posts")
    svg.arrow((240, 160), (318, 178), label=None)
    svg.arrow((518, 101), (596, 101), label="images")
    svg.arrow((518, 179), (596, 179), label="prompts")
    svg.box(24, 254, 216, 58, "text", "Tags That Go With", "ideas for a prompt")
    svg.box(318, 254, 200, 58, "text", "Check Prompt", "unknown tags, old names")
    svg.box(596, 254, 180, 58, "comfy", "Your prompt")
    svg.arrow((240, 283), (318, 283), label="tags")
    svg.arrow((518, 283), (596, 283), label="prompt")
    svg.box(24, 352, 216, 58, "save", "Save a Collection", "pictures and tag files")
    svg.box(318, 352, 200, 58, "comfy", "Load Image-Text", "(from Folder)")
    svg.arrow((240, 381), (318, 381), label="folder")
    legend = [
        ("search", "finds posts"),
        ("load", "loads their files"),
        ("text", "tags and prompts"),
        ("save", "saves"),
        ("comfy", "ComfyUI's own"),
    ]
    for i, (role, said) in enumerate(legend):
        y = 358 + i * 15 if i < 4 else 418
        fill, edge = ROLES[role]
        svg.parts.append(
            f'<rect x="596" y="{y - 9}" width="10" height="10" rx="2" fill="{fill}" '
            f'stroke="{edge}" stroke-width="1.2"/>'
        )
        svg.text(614, y, said, 12, MUTED, "start")
    return svg


#: What the diagram answers, said in a line above it.
DIAGRAM_TITLE = "Posts feed the loaders and Tags to Prompt; Save a Collection feeds Load Image-Text"


# --------------------------------------------------------------------- the thumbnails

W, H = 512, 384


def _font(size, bold=False):
    from PIL import ImageFont

    names = (
        ["segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"]
        if bold
        else ["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"]
    )
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _canvas(title, caption):
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (W, H), PANEL)
    draw = ImageDraw.Draw(image)
    draw.text((24, 18), title, font=_font(26, bold=True), fill=INK)
    draw.text((24, H - 40), caption, font=_font(17), fill=MUTED)
    return image, draw


def _picture(draw, x, y, w, h, role="search"):
    """A picture's stand-in: a framed sky with a sun and two hills."""
    fill, edge = ROLES[role]
    draw.rounded_rectangle([x, y, x + w, y + h], radius=7, fill=fill, outline=edge, width=2)
    r = max(4, min(w, h) // 9)
    draw.ellipse([x + w * 0.68 - r, y + h * 0.3 - r, x + w * 0.68 + r, y + h * 0.3 + r], fill=edge)
    base = y + h - 5
    draw.polygon(
        [(x + 5, base), (x + w * 0.36, y + h * 0.48), (x + w * 0.62, base)],
        fill=edge,
    )
    draw.polygon(
        [(x + w * 0.42, base), (x + w * 0.72, y + h * 0.62), (x + w - 5, base)],
        fill=edge,
    )


def _chips(draw, x, y, widths, role="text", height=20, gap=8):
    """A row of tags, as bars: their words would be too small to read."""
    fill, edge = ROLES[role]
    for width in widths:
        draw.rounded_rectangle(
            [x, y, x + width, y + height], radius=height // 2, fill=fill, outline=edge, width=2
        )
        x += width + gap
    return x


def _arrow(draw, x1, x2, y):
    draw.line([x1, y, x2, y], fill=LINE, width=3)
    draw.polygon([(x2 + 2, y), (x2 - 9, y - 6), (x2 - 9, y + 6)], fill=LINE)


def prompts_from_posts():
    image, draw = _canvas("Prompts from posts", "One prompt per post, escaped for ComfyUI")
    rows = [(58, 34, 76, 44), (40, 70, 52, 62), (66, 46, 38, 72)]
    for i, widths in enumerate(rows):
        y = 78 + i * 84
        _picture(draw, 40, y, 84, 64)
        _arrow(draw, 140, 186, y + 32)
        _chips(draw, 204, y + 8, widths)
        _chips(draw, 204, y + 36, widths[::-1][:3])
    return image


def reference_images():
    image, draw = _canvas("Reference images", "The posts' pictures, each in its own size")
    sizes = [(120, 160), (150, 100), (100, 100), (150, 56), (100, 56), (120, 86), (152, 86)]
    spots = [(40, 82), (172, 82), (334, 82), (172, 194), (334, 194), (40, 254), (172, 262)]
    for (x, y), (w, h) in zip(spots[:5], sizes[:5], strict=True):
        _picture(draw, x, y, w, h, "load")
    _picture(draw, 40, 254, 120, 72, "load")
    _picture(draw, 172, 262, 262, 64, "load")
    return image


def collection_folder():
    image, draw = _canvas(
        "A collection into a tagged folder", "Pictures with their tag files, kept up to date"
    )
    fill, edge = ROLES["save"]
    draw.rounded_rectangle([40, 76, 196, 120], radius=8, fill=fill, outline=edge, width=2)
    draw.rounded_rectangle([40, 106, 472, 326], radius=10, fill="#17282b", outline=edge, width=2)
    draw.text((56, 81), "input / boorulab", font=_font(14), fill=SOFT)
    for row in range(2):
        for col in range(3):
            x, y = 62 + col * 136, 130 + row * 96
            _picture(draw, x, y, 58, 58)
            for i, width in enumerate((52, 40, 46)):
                _chips(draw, x + 66, y + 4 + i * 19, [width], height=12)
    return image


def inspiration():
    image, draw = _canvas(
        "Inspiration", "The tags that go with a search, and a site's newest posts"
    )
    _chips(draw, 40, 84, [150], role="search", height=30)
    draw.text((58, 89), "your search", font=_font(15), fill=INK)
    _arrow(draw, 206, 246, 99)
    for i, widths in enumerate([(96, 64, 46), (70, 88, 54), (52, 60, 82)]):
        _chips(draw, 262, 76 + i * 30, widths)
    draw.line([40, 182, 472, 182], fill="#2b2f38", width=2)
    for i in range(5):
        _picture(draw, 40 + i * 88, 204, 76, 110, "load")
    return image


THUMBNAILS = {
    "Prompts from posts": prompts_from_posts,
    "Reference images": reference_images,
    "A collection into a tagged folder": collection_folder,
    "Inspiration": inspiration,
}


def main() -> int:
    target = PACK / "docs" / "img" / "nodes.svg"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(diagram().render(), encoding="utf-8", newline="\n")
    print(f"wrote {target.relative_to(PACK.parent).as_posix()}")
    unmatched = {p.stem for p in TEMPLATES.glob("*.json")} ^ set(THUMBNAILS)
    if unmatched:
        raise SystemExit(f"templates and thumbnails differ: {sorted(unmatched)}")
    try:
        import PIL  # noqa: F401 -- only asked whether it is there
    except ImportError:
        print("Pillow is not installed here: the thumbnails were not redrawn")
        return 1
    for name, draw in THUMBNAILS.items():
        path = TEMPLATES / f"{name}.jpg"
        # Pillow writes no EXIF unless given one.
        draw().save(path, "JPEG", quality=88, optimize=True)
        print(f"wrote {path.relative_to(PACK.parent).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
