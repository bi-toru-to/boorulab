"""What a search alias may be called, wherever aliases are declared -- a site's file, the
app's settings. An alias is a word (``sfw``) or a metatag value (``rating:general``), and
stands for search text; :func:`boorulab.syntax.expand_aliases` reads them.
"""

from __future__ import annotations

import re
from .errors import ConfigError
from .i18n import msg

__all__ = ["ALIAS_KEY", "alias_key"]

#: A word -- no ``:``, not a ``-`` or ``~`` term -- or ``metatag:value``, the value
#: one item of the metatag's list.
ALIAS_KEY = re.compile(r"^(?:[^\s:\-~][^\s:]*|[a-z_]+:[^\s,:\"]+)$", re.IGNORECASE)


def alias_key(key: str) -> str:
    """``key`` as aliases are kept -- trimmed, lower case -- or ValueError saying why it
    cannot be one."""
    key = str(key).strip().lower()
    if not ALIAS_KEY.match(key):
        raise ConfigError(
            msg(
                "{key!r} cannot be an alias: a word (no ':', not starting with - or ~), or a metatag value such as rating:general",
                key=key,
            )
        )
    return key
