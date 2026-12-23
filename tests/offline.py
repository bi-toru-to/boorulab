"""Keep a script that runs samples on this computer.

The docs' samples and the recipes are run with a local stand-in for the site. A sample that
reaches a real site by mistake, because nothing marked it as one that does, would then pass
or fail with the network, on every machine CI runs on. ``refuse_the_network()`` makes it
fail at once instead, with the host it tried.
"""

from __future__ import annotations

import socket
from typing import Any

#: The hosts a script may still reach: the stand-ins it starts itself.
LOCAL = {"localhost", "127.0.0.1", "::1", None}


def refuse_the_network() -> None:
    """Refuse to look up any host but this computer, for the rest of this process.

    Every connection by name starts with a lookup, asyncio's and aiohttp's included, so
    this one place stops them all.
    """
    real = socket.getaddrinfo

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        name = host.decode() if isinstance(host, bytes) else host
        if name not in LOCAL:
            raise OSError(f"this test runs offline, and a sample tried to reach {name}")
        return real(host, *args, **kwargs)

    socket.getaddrinfo = getaddrinfo
