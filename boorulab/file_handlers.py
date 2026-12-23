"""File handlers: code that makes a saved file's output -- a video resized with FFmpeg,
an image made by another library, the smallest of several formats -- in place of the
resize step's own libvips work, or of copying a file it does not read.

A save chooses its handlers in its image settings (``ImagePolicy.handlers``), each
by name with its own settings: ``[{"handler": "ffmpeg_video", "crf": 28}]``. A file
goes to the first chosen handler that takes its extension; the rest are resized with
libvips (images) or copied (anything else), as before. A handler only makes the
output: the resize step does what every output needs -- an output already newer than
its source is kept, the file moves into place whole, the tag file goes with it, the
original is deleted if asked, and the report says what happened.

A handler is registered, by the library or an extension::

    @file_handler("ffmpeg_video", exts={"webm", "mp4"}, options=VideoOptions)
    def ffmpeg_video(job):
        out = job.temp("mp4")
        subprocess.run(["ffmpeg", "-i", job.source, ..., out], check=True)
        return {"path": out}

It writes into files from :meth:`HandlerJob.temp` -- as many as it likes, in any
format -- and returns the one to keep (``path``), or nothing to keep the source as it
is. The rest are removed. ``job.policy`` holds the save's own resize settings
(``max_short_side``, ``quality``...), and :meth:`HandlerJob.target_size` the size they
give, so a handler can follow them as the libvips step does.

Plain data in a profile, so it loads where the handler's extension is missing; the save
says so when it is planned.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterable, Mapping

from pydantic import BaseModel, ValidationError

from ._registry import Registry
from .errors import ConfigError, message_arg
from .i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .events import Cancellation
    from .options import ImagePolicy

__all__ = [
    "HANDLERS",
    "FileHandler",
    "HandlerJob",
    "chosen_handlers",
    "file_handler",
    "handler_rows",
    "register_handler",
    "target_size",
]


@dataclass
class HandlerJob:
    """One file for a handler: where it is, where its output goes, and the settings.

    ``output`` is where the output goes, with the source's extension; the one the
    handler returns takes the extension it was written with.
    """

    source: Path
    output: Path
    #: The save's resize settings: the size, format and quality it asks for.
    policy: ImagePolicy
    #: The handler's own settings, validated against its ``options`` model.
    options: Any
    cancel: Cancellation
    temps: list[Path] = field(default_factory=list)
    #: Where :meth:`progress` goes: the save's progress, as a word beside its count.
    on_progress: Callable[[str], None] | None = field(default=None, repr=False)

    @property
    def ext(self) -> str:
        """The source's extension, lower case, without the dot."""
        return self.source.suffix.lower().lstrip(".")

    def temp(self, ext: str | None = None) -> Path:
        """A file to write into, beside the output, with this extension (the source's
        by default). Whichever the handler returns becomes the output; the rest are
        removed."""
        ext = (ext or self.ext).lstrip(".")
        self.output.parent.mkdir(parents=True, exist_ok=True)
        # ``.part.<ext>`` names are passed over by a folder walk, should one be left.
        path = self.output.with_name(f"{self.output.stem}.{len(self.temps)}.part.{ext}")
        self.temps.append(path)
        return path

    def progress(self, fraction: float) -> None:
        """How far along this file is, 0 to 1 -- for a handler that takes a while over
        one, a video say: the save shows it beside its count of files."""
        if self.on_progress is not None:
            share = min(max(float(fraction), 0.0), 1.0)
            self.on_progress(msg("{file}: {share:.0%}", file=self.source.name, share=share))

    def target_size(self, width: int, height: int) -> tuple[int, int]:
        """The size the save's ``max_short_side`` gives a ``width`` by ``height`` file:
        the shorter side at most that, proportions kept, never enlarged."""
        short = self.policy.max_short_side
        if not short or min(width, height) <= short:
            return width, height
        return target_size(width, height, short)


@dataclass(frozen=True)
class FileHandler:
    """What a handler takes and runs. ``outputs(ext, options)`` gives the extensions its
    output may have for a source of ``ext`` (the source's own by default), so an output
    already made is found and kept; ``check(options, policy)`` raises a ConfigError
    before any file is fetched -- a missing program, say; ``threads`` caps the files it
    works on at once, for a handler that is itself multi-threaded."""

    name: str
    run: Callable[[HandlerJob], Mapping[str, Any] | None] = field(repr=False)
    exts: frozenset[str] = frozenset()
    label: str = ""
    help: str = ""
    options: type[BaseModel] | None = None
    outputs: Callable[[str, Any], Iterable[str]] | None = field(default=None, repr=False)
    check: Callable[[Any, ImagePolicy], None] | None = field(default=None, repr=False)
    threads: int | None = None

    def options_for(self, values: Mapping[str, Any], field_path: tuple = ()) -> Any:
        """The settings, validated; a ConfigError naming the bad one."""
        if self.options is None:
            return dict(values)
        try:
            return self.options.model_validate(dict(values))
        except ValidationError as exc:
            error = exc.errors()[0]
            loc = tuple(error.get("loc", ()))
            cause = (error.get("ctx") or {}).get("error")
            if isinstance(cause, ConfigError):  # a validator's own words, still translatable
                raise ConfigError(
                    message_arg(cause),
                    field_path=(*field_path, *loc, *cause.field_path),
                    input_value=cause.input_value,
                ) from None
            raise ConfigError(
                msg(
                    "{name}: {loc}{error}",
                    name=self.name,
                    loc=".".join(map(str, loc)) + ": " if loc else "",
                    error=error["msg"],
                ),
                field_path=(*field_path, *loc),
            ) from None

    def output_exts(self, ext: str, options: Any) -> tuple[str, ...]:
        found = (
            tuple(e.lower().lstrip(".") for e in self.outputs(ext, options)) if self.outputs else ()
        )
        return found or (ext,)

    def row(self) -> dict[str, Any]:
        """Plain data for a form: name, label, help, the extensions it takes and its
        settings' JSON Schema."""
        schema = self.options.model_json_schema() if self.options else {"properties": {}}
        schema.pop("title", None)
        return {
            "name": self.name,
            "label": self.label or self.name.replace("_", " "),
            "help": self.help,
            "exts": sorted(self.exts),
            "schema": schema,
        }


HANDLERS: Registry[FileHandler] = Registry("file handler")


def target_size(width: int, height: int, short: int) -> tuple[int, int]:
    """The shorter side becomes ``short``; the longer keeps the proportion, rounded. The
    one rule the libvips step and a handler both size by."""
    if width <= height:
        return short, max(1, round(height * short / width))
    return max(1, round(width * short / height)), short


def register_handler(handler: FileHandler) -> FileHandler:
    """Make a handler available to every save, by name."""
    return HANDLERS.add(handler)


def file_handler(
    name: str,
    *,
    exts: Iterable[str],
    label: str = "",
    help: str = "",
    options: type[BaseModel] | None = None,
    outputs: Callable[[str, Any], Iterable[str]] | None = None,
    check: Callable[[Any, ImagePolicy], None] | None = None,
    threads: int | None = None,
) -> Callable:
    """Decorator form of :func:`register_handler`; the docstring's first paragraph is
    its help."""

    def register(fn: Callable[[HandlerJob], Mapping[str, Any] | None]) -> Callable:
        text = help or (fn.__doc__ or "").strip().split("\n\n")[0]
        register_handler(
            FileHandler(
                name=name,
                run=fn,
                exts=frozenset(e.lower().lstrip(".") for e in exts),
                label=label,
                help=" ".join(text.split()),
                options=options,
                outputs=outputs,
                check=check,
                threads=threads,
            )
        )
        return fn

    return register


def chosen_handlers(
    policy: ImagePolicy, field_path: tuple = ("handlers",)
) -> list[tuple[FileHandler, Any]]:
    """The handlers ``policy`` chooses, in its order, each with its settings validated:
    a ConfigError naming the entry if one is not registered -- its extension not loaded
    -- or a setting is wrong."""
    out = []
    for i, choice in enumerate(policy.handlers):
        name = choice.get("handler")
        if not isinstance(name, str) or name not in HANDLERS:
            known = ", ".join(HANDLERS.names()) or "none"
            raise ConfigError(
                msg(
                    "no file handler named {name!r}: the extension that adds it may not be loaded (known: {known})",
                    name=name,
                    known=known,
                ),
                field_path=(*field_path, i, "handler"),
                input_value=name,
            )
        handler = HANDLERS.get(name)
        settings = {k: v for k, v in choice.items() if k != "handler"}
        out.append((handler, handler.options_for(settings, (*field_path, i))))
    return out


def handler_rows() -> list[dict[str, Any]]:
    """Every registered handler as :meth:`FileHandler.row`, for a form's picker."""
    return [h.row() for h in HANDLERS]
