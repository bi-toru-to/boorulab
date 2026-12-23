"""The command line's logging switches, defined once beneath the two places that need
them: the commands, which show the log as asked (``cli_logs``), and the thread and
allocator settings made before polars loads (``_threads``), which look past them to the
command (``boorulab -v app``)."""

from __future__ import annotations

import argparse


def add_log_flags(parser: argparse.ArgumentParser) -> None:
    """The command line's logging switches; they may come anywhere in a command."""
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="also say what BooruLab is doing"
    )
    parser.add_argument(
        "--debug", action="store_true", help="say everything, with the traceback of any error"
    )
    parser.add_argument("--log", metavar="FILE", help="keep the whole log in FILE")


def take_log_flags(argv: list[str]) -> tuple[argparse.Namespace, list[str]]:
    """The logging switches wherever they are in ``argv``, and the rest of it."""
    flags = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    add_log_flags(flags)
    return flags.parse_known_args(argv)
