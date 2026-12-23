"""What a run is made of: a stage, the context it runs in, and the registry a stage is
added to -- by the library, by a recipe's ``@stage``, or by an extension.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Literal, Mapping
from pydantic import BaseModel, ValidationError
from .._registry import Registry
from ..errors import ConfigError
from ..events import (
    Cancellation,
    Reporter,
)
from ..options import Profile
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    import polars as pl

    from ..collect import PostSet
    from ..options import QueryBase
    from ..workspace import Workspace


#: The runner's own first step for every batch: choosing its posts. Not a registered
#: stage -- every batch has one -- but reported like one, so a UI shows it the same way.
SELECT = "select"


@dataclass
class StageContext:
    """Everything a stage needs for one batch.

    ``results`` holds the reports of the stages already run on this batch, by name,
    so a stage can build on them. The tag writer reads ``results["download"]`` to
    name tag files after the files that were saved. ``reporter`` marks every event
    with the batch's name.

    In a batch that searches several sites, the stages run once for each site, each
    on the posts that site gives, and all into the batch's one folder. ``site`` names
    the site's database. ``paths`` (``id``, ``path``) are the file names worked out
    across every site's part, so no two sites' files share a name. Both are None for
    a batch of one site.
    """

    workspace: Workspace
    profile: Profile
    batch: str
    query: QueryBase
    posts: PostSet
    dest: Path
    options: Any
    results: dict[str, Any]
    reporter: Reporter
    cancel: Cancellation
    reports_dir: Path | None
    site: str | None = None
    paths: pl.DataFrame | None = None
    #: Set for a ``scope="folder"`` stage in a batch of several sites: each site's
    #: posts, by database name. ``posts`` is then the first site's. ``results`` then
    #: hold every site's reports merged, which cover the files the whole folder got.
    parts: Mapping[str, PostSet] | None = None
    #: The ids of the posts that the batch's record says an earlier run saved into
    #: ``dest``. The download may fetch such a post again over its file when the size is
    #: wrong (resized since, or damaged). It leaves alone any other post's file that is
    #: in its way.
    saved_before: pl.Series | None = None


@dataclass(frozen=True)
class StageSpec:
    """One step a batch can go through.

    ``run`` takes a :class:`StageContext` and returns the stage's report, which may
    be any object. A run's report uses its ``describe()``, ``as_dict()`` and
    ``save(path)`` when it has them. ``order`` places the stage among the others,
    whatever order a profile lists them in. Download is 10, tag files 20 and resize
    30, and a new stage is 50 by default, after all three.

    Options come from the profile. They come from the profile's own field when
    ``profile_field`` is set, and otherwise from ``profile.stage_options[name]``,
    checked against ``options``. ``check(options, profile)`` runs before any batch
    starts, so a mistake stops the run early. It raises a ConfigError whose
    ``field_path`` starts at the profile, such as ``("images", "output_dir")``, so a
    UI marks the right widget. A check that also takes a ``site`` keyword is given
    the workspace's :class:`~boorulab.sites.Site`, for options that name the site's
    categories or attributes. ``summary`` is the one line a dry run shows.
    ``enabled`` lets a stage turn itself off from its options, as
    ``TagFileOptions.enabled`` does. A report's ``save`` is called with
    ``<reports_dir>/<batch>/<stage>.parquet``.

    ``scope`` says what a stage works on. ``"posts"``, the default, works on a
    batch's posts. In a batch of several sites it runs once for each site, on the
    posts that site gives. ``"folder"`` works on the folder as a whole, as a checksum
    file, a manifest or a trainer's config does. In a batch of several sites it runs
    once, after every site's part, with every site's reports merged in
    ``ctx.results`` and each site's posts in ``ctx.parts``. In a batch of one site
    the two run alike.
    """

    name: str
    run: Callable[[StageContext], Any] = field(repr=False)
    order: int = 50
    label: str = ""
    help: str = ""
    options: type[BaseModel] | None = None
    profile_field: str | None = None
    check: Callable[[Any, Profile], None] | None = field(default=None, repr=False)
    summary: Callable[[Any, Profile], str] | None = field(default=None, repr=False)
    enabled: Callable[[Profile], bool] | None = field(default=None, repr=False)
    scope: Literal["posts", "folder"] = "posts"

    def options_for(self, profile: Profile) -> Any:
        """This stage's options in ``profile``, checked. A bad one raises a ConfigError
        that names it."""
        if self.profile_field:
            return getattr(profile, self.profile_field)
        raw = profile.stage_options.get(self.name, {})
        if self.options is None:
            return dict(raw)
        try:
            return self.options.model_validate(raw)
        except ValidationError as exc:
            item = exc.errors()[0]
            loc = tuple(item.get("loc", ()))
            message = str(item.get("msg", exc)).removeprefix("Value error, ")
            raise ConfigError(
                msg(
                    "step {name!r}: {loc}: {message}",
                    name=self.name,
                    loc=".".join(map(str, loc)) or "options",
                    message=message,
                ),
                field_path=("stage_options", self.name, *loc),
                input_value=item.get("input"),
            ) from None


class _StageRegistry(Registry[StageSpec]):
    def _order(self, spec: StageSpec) -> tuple:
        return (spec.order, spec.name)


#: Every stage a profile can name. Populated at import and only appended to.
STAGES: Registry[StageSpec] = _StageRegistry("stage")


def register_stage(spec: StageSpec) -> StageSpec:
    """Make a stage available to every profile, by name."""
    return STAGES.add(spec)


def stage(
    name: str,
    *,
    order: int = 50,
    label: str = "",
    help: str = "",
    options: type[BaseModel] | None = None,
    check: Callable[[Any, Profile], None] | None = None,
    summary: Callable[[Any, Profile], str] | None = None,
    scope: Literal["posts", "folder"] = "posts",
) -> Callable[[Callable[[StageContext], Any]], Callable[[StageContext], Any]]:
    """The decorator form of :func:`register_stage`.

    For example::

        @stage("count_posts", help="Print how many posts the batch has.")
        def count_posts(ctx):
            print(len(ctx.posts))

    Without ``help``, the first paragraph of the function's docstring is the stage's
    help. Without ``label``, the stage's name with spaces for underscores is its
    label.

    ``name``, ``order``, ``options``, ``check``, ``summary`` and ``scope`` are as
    :class:`StageSpec` takes them.
    """

    def decorate(fn: Callable[[StageContext], Any]) -> Callable[[StageContext], Any]:
        # The docstring's first paragraph, as a file handler's and an operation's.
        first = " ".join((fn.__doc__ or "").strip().split("\n\n")[0].split())
        register_stage(
            StageSpec(
                name=name,
                run=fn,
                order=order,
                label=label or name.replace("_", " "),
                help=help or first,
                options=options,
                check=check,
                summary=summary,
                scope=scope,
            )
        )
        return fn

    return decorate


def chosen_stages(
    stages: Mapping[str, Mapping[str, Any]],
    *,
    field_path: tuple = ("stages",),
    unknown: str = "refuse",
) -> dict[str, dict[str, Any]]:
    """A save's further steps -- stages a recipe or an extension registered, by name, with
    their options -- checked: a ConfigError naming the step, or the option inside it.
    The library's own (download, tag files, resize) have fields of their own and are
    refused here. ``unknown="keep"`` keeps one not registered as it is -- a collection
    whose extension is off -- where ``"refuse"`` says the extension may be missing."""
    out: dict[str, dict[str, Any]] = {}
    for name, values in stages.items():
        if name not in STAGES:
            if unknown == "keep":
                out[name] = dict(values)
                continue
            raise ConfigError(
                msg(
                    "no save step named {name!r}: the extension that adds it may not be loaded",
                    name=name,
                ),
                field_path=(*field_path, name),
                input_value=name,
            )
        spec = STAGES.get(name)
        if spec.profile_field:
            raise ConfigError(
                msg("{name!r} has settings of its own, not a further step", name=name),
                field_path=(*field_path, name),
                input_value=name,
            )
        if spec.options is not None:
            try:
                spec.options.model_validate(dict(values))
            except ValidationError as exc:
                item = exc.errors()[0]
                loc = tuple(item.get("loc", ()))
                message = str(item.get("msg", exc)).removeprefix("Value error, ")
                raise ConfigError(
                    msg(
                        "{name}: {loc}{message}",
                        name=name,
                        loc=".".join(map(str, loc)) + ": " if loc else "",
                        message=message,
                    ),
                    field_path=(*field_path, name, *loc),
                ) from None
        out[name] = dict(values)
    return out


def describe_stages() -> list[dict[str, Any]]:
    """The registered stages as plain data: what a UI lists, with each one's form."""
    return [
        {
            "name": spec.name,
            "label": spec.label or spec.name,
            "help": spec.help,
            "order": spec.order,
            "scope": spec.scope,
            "profile_field": spec.profile_field,
            "options_schema": spec.options.model_json_schema() if spec.options else None,
        }
        for spec in STAGES
    ]
