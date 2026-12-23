"""The app's own settings: theme, layout, page size, disabled extensions.

Kept in ``<config_dir>/app/settings.json``, outside every workspace, so the standalone
app and a ComfyUI sidebar share one set. Unknown keys an extension's settings add are
kept (``extra="allow"``); a file that cannot be read gives the defaults and says so,
rather than stopping the app.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .. import formats
from ..paths import atomic_write
from ..text_input import ENCODING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..options.query import QueryBase
    from ..sites.base import Site

#: The settings file's format (see :mod:`boorulab.formats`).
SETTINGS_FORMAT = 1

__all__ = ["AppSettings", "LEAVE_OUT_FIELDS", "SettingsStore", "leaving_out"]

#: What "always leave out" may say: the query fields a search's exclusions set -- -tag,
#: -type:, -list:, -id:, -status:, and a rating (-rating:e, or rating:s) -- each of
#: which joins any search's own without changing what else it asks.
LEAVE_OUT_FIELDS = frozenset(
    {
        "exclude",
        "exclude_extensions",
        "not_in_lists",
        "skip_ids",
        "exclude_pending",
        "exclude_flagged",
        "ratings",
    }
)
#: The searches remembered per database, newest first.
RECENT_SEARCHES = 20


class AppSettings(BaseModel):
    """The app's settings: theme, layouts, searching, saving and the extensions turned off."""

    model_config = ConfigDict(extra="allow")

    theme: str = Field(
        default="system",
        description="The colour theme: 'system' follows "
        "the operating system's light or dark choice.",
    )
    layout: str = Field(default="curate", description="The workspace layout in use.")
    language: str = Field(
        default="system",
        pattern=r"^(system|[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*)$",
        description="The app's language, by code (ja, zh-Hans, ru), or "
        "'system' for the first of the browser's languages there is a "
        "file of; English otherwise.",
    )
    layouts: dict[str, dict[str, Any]] = Field(
        default_factory=dict,
        description="Your own layouts (user: true, with a label) and your changes to the "
        "built-in ones, by id: which panel sits in which dock, in order, and each dock's "
        "size.",
    )
    page_size: int = Field(
        default=60, ge=10, le=500, description="Posts fetched per page of results."
    )
    tile_size: int = Field(
        default=180, ge=90, le=400, description="Thumbnail size in the grid, in pixels."
    )
    tile_labels: list[str] = Field(
        default_factory=lambda: ["score", "media"],
        description="What each thumbnail shows of its post, by label id: id, rating, "
        "score, favorites, media, type, pixels, size, uploaded, or an extension's.",
    )
    tile_label_icons: bool = Field(
        default=True,
        description="Whether thumbnail labels show their icons (the theme's --icon-* tokens).",
    )
    tile_label_colors: bool = Field(
        default=True,
        description="Whether a rating's label "
        "is coloured by what it means (the theme's --rating-* "
        "tokens).",
    )
    tooltip_delay: int = Field(
        default=450,
        ge=0,
        le=3000,
        description="How long to hover before a tooltip shows, in milliseconds.",
    )
    disabled_extensions: list[str] = Field(
        default_factory=list, description="Extensions not loaded, by id."
    )
    search_delay: int = Field(
        default=900,
        ge=0,
        le=5000,
        description="How long to wait after typing stops before "
        "searching, in milliseconds. Enter searches at once.",
    )
    open_with: str = Field(
        default="none",
        description="What the Workbench opens with: "
        "'none', 'last' (the last search) or 'saved:<name>'.",
    )
    last_search: str = Field(default="", description="The last search, for open_with='last'.")
    search_bar: bool = Field(default=True, description="Whether the search bar shows.")
    left_panels: bool = Field(default=True, description="Whether the left panels show.")
    right_panels: bool = Field(default=True, description="Whether the right panels show.")
    save_options: dict[str, Any] = Field(
        default_factory=dict,
        description="The Save dialog's last choices, so the next save starts from them.",
    )
    save_folder: str = Field(
        default="",
        description="The folder Save posts last saved "
        "into, or was pointed at: where the next save starts.",
    )
    save_presets: dict[str, dict[str, Any]] = Field(
        default_factory=dict, description="Save settings kept under a name."
    )
    remove_older_exports: bool = Field(
        default=False,
        description="What an update started in the app starts with: whether the older "
        "export files are deleted once the new ones are checked. The update's window "
        "says so, and can choose otherwise. The command line has --remove-older.",
    )
    threads: int = Field(
        default=4,
        ge=1,
        le=64,
        description="Threads a search may use. "
        "More are faster and hold more memory at once; applies when the "
        "app starts. --threads overrides it.",
    )
    thumbnail_cache_mb: int = Field(
        default=1024,
        ge=64,
        le=65536,
        description="Disk each database's thumbnail cache may use, in megabytes; past "
        "it the thumbnails shown least recently are deleted, to be fetched again.",
    )
    cache_mb: int = Field(
        default=256,
        ge=32,
        le=8192,
        description="Memory kept for "
        "repeating searches quickly, per database, in megabytes; "
        "applies when the app starts.",
    )
    enlarge_with: Literal["thumbnail", "sample", "original"] = Field(
        default="sample",
        description="What an enlarged post shows: its thumbnail scaled "
        "up (nothing more is fetched), the site's sample size, or the full original.",
    )
    search_aliases_on: bool = Field(
        default=True, description="Whether your search aliases are read in searches."
    )
    search_aliases: dict[str, dict[str, str]] = Field(
        default_factory=dict,
        description="Your own aliases -- a word, or a metatag value "
        "such as rating:general -- and the search text each stands for, by scope: '*' for "
        "every site, or a site's name for that site alone, which wins over '*'. Yours win "
        "over a site's own.",
    )
    site_aliases_on: bool = Field(
        default=True,
        description="Whether the sites' own "
        "aliases are read: those their files declare, and those "
        "their ratings give (another site's word for a rating).",
    )
    site_aliases_off: dict[str, list[str]] = Field(
        default_factory=dict,
        description="A site's own aliases switched off one by one, by site name.",
    )
    leave_out_on: bool = Field(
        default=True, description="Whether every search leaves out what leave_out says."
    )
    leave_out: dict[str, str] = Field(
        default_factory=dict,
        description="What every search leaves out -- a blacklist -- "
        "as search text of exclusions (e.g. -tag, -myblacklist, -type:swf, -rating:e, "
        "-list:seen), by scope: '*' for every site, or a site's name; both apply. Empty "
        "by default; the app shows it beside the search and can switch it off.",
    )
    recent_searches: dict[str, list[str]] = Field(
        default_factory=dict, description="The last searches, newest first, by database."
    )
    dialog_sizes: dict[str, dict[str, int]] = Field(
        default_factory=dict,
        description="The size each dialog was left at, by its id or "
        "title: {'w': pixels, 'h': pixels}; the most recent few dozen.",
    )
    keys: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Your keyboard shortcuts, by command id (e.g. "
        "'search.focus': ['Ctrl+K']): they replace the command's own and win over any "
        "other command's; an empty list leaves the command without one.",
    )

    @field_validator("leave_out")
    @classmethod
    def _only_exclusions(cls, value: dict[str, str]) -> dict[str, str]:
        from .. import syntax

        out: dict[str, str] = {}
        for scope, text in value.items():
            if not text.strip():
                continue
            parsed = syntax.parse(text)
            # Rating words are the site's, read when a search runs.
            unread = [
                p for p in parsed.problems if p.severity == "error" and "rating" not in p.term
            ]
            if unread:
                raise ValueError(f"{unread[0].term}: {unread[0].message}")
            other = sorted(set(parsed.query) - LEAVE_OUT_FIELDS)
            if other:
                raise ValueError(
                    f"{text.strip()!r} asks for more than leaving posts out "
                    f"({', '.join(other)}); only exclusions belong here: "
                    "-tag, -type:, -list:, -id:, -status:, -rating:"
                )
            out[scope.strip() or "*"] = text.strip()
        return out

    def leave_out_for(self, site: Site) -> str:
        """The search text every search on ``site`` leaves out: every site's, then the
        site's own; empty when switched off."""
        if not self.leave_out_on:
            return ""
        return " ".join(t for t in (self.leave_out.get("*"), self.leave_out.get(site.name)) if t)

    @field_validator("search_aliases")
    @classmethod
    def _alias_words(cls, value: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
        from ..aliases import alias_key

        out: dict[str, dict[str, str]] = {}
        for scope, words in value.items():
            for word, stands in words.items():
                word = alias_key(word)
                if not stands.strip():
                    raise ValueError(f"the alias {word!r} stands for nothing")
                out.setdefault(scope.strip() or "*", {})[word] = stands.strip()
        return out

    def aliases_for(self, site: Site) -> dict[str, str]:
        """The aliases a search on ``site`` (a :class:`~boorulab.sites.Site`) reads: the
        site's own, but for those switched off; then yours for every site; then yours
        for the site. Later ones win."""
        out: dict[str, str] = {}
        if self.site_aliases_on:
            off = set(self.site_aliases_off.get(site.name, ()))
            out.update({k: v for k, v in site.aliases().items() if k not in off})
        if self.search_aliases_on:
            out.update(self.search_aliases.get("*", {}))
            out.update(self.search_aliases.get(site.name, {}))
        return out


def leaving_out(query: QueryBase, left: dict[str, Any], site: Site) -> QueryBase:
    """``query``, also leaving out what ``left`` -- "always leave out" read as a query --
    does. Exclusions join the search's own; ratings keep only those both allow."""
    update: dict[str, Any] = {}
    for key, value in left.items():
        mine = getattr(query, key, None)
        if key == "exclude":
            update[key] = f"{mine} | {value}" if mine else value
        elif key == "exclude_extensions":
            update[key] = frozenset(mine or ()) | frozenset(value)
        elif key in ("not_in_lists", "skip_ids"):
            update[key] = tuple(dict.fromkeys([*(mine or ()), *value]))
        elif key in ("exclude_pending", "exclude_flagged"):
            update[key] = bool(mine) or bool(value)
        elif key == "ratings":
            theirs = {site.rating_code(r) for r in value}
            update[key] = frozenset(
                theirs if mine is None else {site.rating_code(r) for r in mine} & theirs
            )
    return type(query).model_validate({**query.model_dump(exclude_unset=True), **update})


class SettingsStore:
    """The settings file: read, changed and written whole, one change at a time."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.problem: str | None = None
        self._lock = threading.Lock()

    def load(self) -> AppSettings:
        """The settings kept, or the defaults if there are none or they cannot be read.
        Settings from a newer BooruLab are refused (NewerFormatError), never overwritten."""
        if not self.path.exists():
            return AppSettings()
        try:
            data = json.loads(self.path.read_text(encoding=ENCODING))
        except (OSError, ValueError) as exc:
            self.problem = f"{self.path} could not be read, so the defaults are used: {exc}"
            return AppSettings()
        if isinstance(data, dict):
            data = formats.without(data, SETTINGS_FORMAT, self.path)
        try:
            return AppSettings.model_validate(data)
        except ValidationError as exc:
            self.problem = f"{self.path} could not be read, so the defaults are used: {exc}"
            return AppSettings()

    def update(self, patch: dict[str, Any]) -> AppSettings:
        """Merge ``patch`` over the current settings, validate, and write."""
        with self._lock:
            merged = {**self.load().model_dump(), **patch}
            settings = AppSettings.model_validate(merged)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with atomic_write(self.path, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(
                    {formats.KEY: SETTINGS_FORMAT, **settings.model_dump()},
                    handle,
                    indent=2,
                    sort_keys=True,
                )
                handle.write("\n")
            self.problem = None
            return settings
