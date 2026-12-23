"""The app's themes: the built-in ones and the user's own stylesheets."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

from ..text_input import ENCODING
from . import ledgers as _ledgers  # noqa: E402,F401 -- registers its operations
from . import sources as _sources  # noqa: E402,F401
from . import tagging as _tagging  # noqa: E402,F401
from . import live as _live  # noqa: E402,F401
from . import multi as _multi  # noqa: E402,F401
from . import clients as _clients  # noqa: E402,F401
from ._host import ServiceHost


#: Built-in themes: the CSS files in gui/static/themes, by name.
_STATIC = Path(__file__).resolve().parents[1] / "gui" / "static"

#: Where a theme stands in the lists (lowest first, then by name): the plain themes, the
#: other built-in ones, an extension's (which keep the app's default, 50), the user's.
_BASIC = ("light", "dark", "contrast")
_ORDER_BUILT_IN = 40
_ORDER_USER = 60


def _theme_label(path: Path) -> str:
    """A theme's label: its first ``/* Theme: Name */`` comment, else its file name."""
    try:
        head = path.read_text(encoding=ENCODING)[:400]
    except OSError:
        head = ""
    for line in head.splitlines():
        line = line.strip().strip("/*").strip()
        if line.lower().startswith("theme:"):
            # The CSS may follow on the same line, after the comment's end.
            return line.split(":", 1)[1].split("*/", 1)[0].strip() or path.stem
    return path.stem.replace("-", " ").title()


class Themes(ServiceHost):
    """The app's themes. A mixin of :class:`Service`."""

    def themes_dir(self) -> Path:
        return self.config_dir / "themes"

    def themes(self) -> list[dict[str, Any]]:
        built_in = sorted((_STATIC / "themes").glob("*.css"))
        out: list[dict[str, Any]] = [
            {"name": "system", "label": "System", "href": None, "source": "built-in"}
        ]
        for path in built_in:
            order = _BASIC.index(path.stem) + 1 if path.stem in _BASIC else _ORDER_BUILT_IN
            out.append(
                {
                    "name": path.stem,
                    "label": _theme_label(path),
                    "href": f"/static/themes/{path.name}",
                    "source": "built-in",
                    "order": order,
                }
            )
        folder = self.themes_dir()
        taken = {theme["label"].casefold() for theme in out}
        for path in sorted(folder.glob("*.css")) if folder.is_dir() else []:
            label = _theme_label(path)
            # A name another theme already has (a light.css of one's own, two files with
            # one Theme: label) gets its file's name, so the list never shows two alike.
            if label.casefold() in taken:
                label = f"{label} ({path.name})"
            taken.add(label.casefold())
            out.append(
                {
                    "name": f"user-{path.stem}",
                    "label": label,
                    "href": f"/user-themes/{quote(path.name)}",
                    "order": _ORDER_USER,
                    "source": str(path),
                }
            )
        return out
