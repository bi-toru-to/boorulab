"""The units sizes and times are shown in, so a message and its arithmetic agree."""

from __future__ import annotations

#: Bytes in a megabyte and a gigabyte, as sizes are shown (decimal, like file managers).
MB = 1_000_000
GB = 1_000_000_000
#: Bytes in a gibibyte, which memory is measured in.
GIB = 1024**3

#: Seconds in a minute.
MINUTE = 60.0

#: The exit status of a command stopped with Ctrl+C (128 + SIGINT), as shells report it.
EXIT_INTERRUPTED = 130


def size_text(n: int) -> str:
    """Bytes in words, as a file manager shows them: ``2.1 TB``, ``189.0 GB``."""
    for unit, size in (("TB", 1000 * GB), ("GB", GB), ("MB", MB)):
        if n >= size:
            return f"{n / size:,.1f} {unit}"
    return f"{n:,} bytes"


__all__ = ["EXIT_INTERRUPTED", "GB", "GIB", "MB", "MINUTE", "size_text"]


#: Transfers a download runs at once, unless told otherwise. Here, not only in
#: ``DownloadOptions``, so the command line can show it without loading the options.
DOWNLOAD_CONCURRENCY = 32
#: Connections one large file is fetched over, unless told otherwise.
DOWNLOAD_SPLITS = 8
