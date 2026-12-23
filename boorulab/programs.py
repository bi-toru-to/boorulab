"""Other programs BooruLab or an extension runs -- FFmpeg, FFprobe -- and where they are.

Which program runs is the user's choice, never a saved setting's: a collection can come
from anyone, and one that named the program to start would start whatever it named. So
a program is the one on PATH, or the one an environment variable the user sets names:
``BOORULAB_FFMPEG`` for ``ffmpeg``, ``BOORULAB_FFPROBE`` for ``ffprobe``.
"""

from __future__ import annotations

import os
import re
import shutil
from typing import Any

from .errors import ConfigError
from .i18n import msg

__all__ = ["find_program", "no_chosen_program", "program_variable", "where_to_set"]

_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


def program_variable(name: str) -> str:
    """The environment variable naming where the program ``name`` is."""
    if not _NAME.match(name):
        raise ValueError(f"not a program name: {name!r}")
    return f"BOORULAB_{name.upper()}"


def find_program(name: str) -> str | None:
    """The whole path of the program ``name``: the one its environment variable names,
    else the one on PATH; None when there is neither, or the variable names no program."""
    chosen = os.environ.get(program_variable(name), "").strip()
    return shutil.which(os.path.expanduser(chosen) if chosen else name)


def where_to_set(name: str) -> str:
    """How to tell BooruLab where ``name`` is, for a message saying it was not found."""
    variable = program_variable(name)
    chosen = os.environ.get(variable, "").strip()
    if chosen:
        return msg(
            "{variable} names {chosen}, which is not a program", variable=variable, chosen=chosen
        )
    return msg("put it on PATH, or set {variable} to its whole path", variable=variable)


def no_chosen_program(values: Any, *names: str) -> Any:
    """For an options model's ``mode="before"`` validator: options that once named a
    program to run (``"ffmpeg": "C:/..."``) are refused, saying where it is set now. The
    program's own name, which every saved form wrote, is let through and dropped."""
    if not isinstance(values, dict):
        return values
    values = dict(values)
    for name in names:
        chosen = values.pop(name, name)
        if str(chosen).strip().lower() not in (name, f"{name}.exe"):
            raise ConfigError(
                msg(
                    "which {name} program runs is no longer a saved setting, so a collection cannot start another program; {how}",
                    name=name,
                    how=where_to_set(name),
                ),
                field_path=(name,),
                input_value=str(chosen),
            )
    return values
