"""Text a person gives BooruLab: a file they wrote by hand, or what a shell pipes in.

Windows tools often begin UTF-8 text with a byte-order mark: Notepad's "UTF-8 with BOM",
Windows PowerShell's ``Set-Content -Encoding utf8``, and Windows PowerShell's pipe into a
program. The mark is no character of the text. Read as one, it makes JSON and TOML
unreadable, and the first line of a list matches nothing, as ``str.strip`` keeps it.
Reading with :data:`ENCODING` drops it. BooruLab's own files are written without one.
"""

from __future__ import annotations

import locale
import sys

#: UTF-8 with a leading byte-order mark dropped: for a file a person may have written.
ENCODING = "utf-8-sig"


def read_stdin() -> str:
    """All of standard input, as text. A pipe carries the bytes the other program wrote,
    whatever the console's code page: they are read as UTF-8, a byte-order mark dropped,
    and bytes that are not UTF-8 in the system's code page, as Python reads a pipe. A
    line ends with ``\\n`` however it was sent, as Python's own reading of stdin gives it."""
    raw = getattr(sys.stdin, "buffer", None)
    if raw is None:  # a stream that is text already (a test's): only the mark to drop
        return sys.stdin.read().removeprefix("\ufeff")
    data = raw.read()
    try:
        text = data.decode(ENCODING)
    except UnicodeDecodeError:
        text = data.decode(locale.getpreferredencoding(False), errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")
