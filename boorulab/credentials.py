"""Where a site's API login and key live, and how they are found.

An API key is a password: on e621 and Danbooru it can do anything the account can. So it
is kept out of everything the library writes or shows -- profiles, site files,
workspaces, reports, events, error messages, command-line arguments -- and read, when a
request needs it, from the first of these that has it:

1. a :class:`Credentials` object given in code (a GUI's account screen, a test);
2. the environment: ``BOORULAB_<SITE>_LOGIN`` and ``BOORULAB_<SITE>_API_KEY`` -- for scripts
   and scheduled jobs (``BOORULAB_E621_API_KEY``);
3. the operating system's keychain (Windows Credential Manager, macOS Keychain, the
   Secret Service on Linux), through the optional ``keyring`` package
   (``pip install boorulab[keyring]``), which ``boorulab auth set`` writes to;
4. ``credentials.toml`` in the user's configuration folder (``%APPDATA%\\boorulab`` on
   Windows) -- plain text outside every workspace, used only when there is no keychain,
   and said so whenever it is written.

The key leaves this process only towards the site's own API host, and only as the site
asks: an ``Authorization`` header for e621 and Danbooru; query parameters for Gelbooru,
whose API accepts nothing else, over HTTPS. Never to a CDN or a source link.

A key is filed under the site's name, and a site profile can change what a name's API
address is. So each key also records the address it is for (:attr:`Credentials.host`):
the one the site had when ``boorulab auth set`` or the app stored it. The client
(:class:`boorulab.api.client.ApiClient`) never sends a key to another address, and holds
a built-in site's key stored without one to the built-in's own address, whatever a
profile in the sites folder says.
"""

from __future__ import annotations

from ._config import config_dir

import json
import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal, Mapping
from urllib.parse import quote, quote_plus

from . import formats
from .errors import ConfigError
from .text_input import ENCODING
import logging
from typing import TYPE_CHECKING
from .i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from types import ModuleType

log = logging.getLogger(__name__)

#: The credentials file's format (see :mod:`boorulab.formats`).
CREDENTIALS_FORMAT = 1

Store = Literal["auto", "keyring", "file"]

#: The keychain "service" each site's entries are filed under.
_SERVICE = "boorulab:{site}"


@dataclass(frozen=True)
class Credentials:
    """A login and API key for one site. Neither appears in its ``repr``.

    ``login`` is what the site calls the account: a user name on e621 and Danbooru,
    and the numeric user id on Gelbooru. ``source`` says where the credentials were
    found, for ``boorulab auth show``. ``user_id`` is filled in by looking up the
    account, for a site whose user agent names it (Danbooru). ``host`` is the API
    address the key was stored for, as :func:`api_host` writes it: a client refuses to
    send the key anywhere else. None when none was recorded: the client then holds a
    stored key for a built-in site to that site's own address, and sends credentials
    given in code (``source="given"``) to the site's API, whatever its address.
    """

    login: str
    api_key: str = field(repr=False)
    source: str = "given"
    user_id: str | None = None
    host: str | None = None

    def __post_init__(self) -> None:
        if not str(self.login).strip() or not str(self.api_key).strip():
            raise ConfigError(
                msg("credentials need both a login and an API key"), field_path=("credentials",)
            )

    def __repr__(self) -> str:
        return f"Credentials(login=<set>, api_key=<hidden>, source={self.source!r})"

    __str__ = __repr__

    def with_user_id(self, user_id: Any) -> Credentials:
        """The same credentials, with the account's numeric user id."""
        return replace(self, user_id=None if user_id is None else str(user_id))

    def secrets(self) -> tuple[str, ...]:
        """What must never be written down: the key, and the login with it."""
        return (self.api_key, self.login)


class Redactor:
    """Removes secrets from text before it is shown or stored.

    Applied to every message an API failure produces: an HTTP library's own error
    names the URL, and for a site that takes its key as a query parameter, the URL
    holds the key. Encoded spellings are removed too.
    """

    def __init__(self, *secrets: str | None) -> None:
        found: set[str] = set()
        for secret in secrets:
            # Very short values (a numeric user id like "12") would scrub ordinary
            # digits out of messages; they are not secret on their own.
            if secret and len(secret) >= 4:
                found |= {secret, quote(secret, safe=""), quote_plus(secret)}
        self._secrets = sorted(found, key=len, reverse=True)

    def __call__(self, text: object) -> str:
        out = str(text)
        for secret in self._secrets:
            out = out.replace(secret, "<redacted>")
        return out

    def __bool__(self) -> bool:
        return bool(self._secrets)


NO_REDACTION = Redactor()


# ---------------------------------------------------------------- where they live


def api_host(url: str) -> str:
    """The address a key is sent to: an API's scheme, host and port, in lower case
    (``https://e621.net`` for ``https://e621.net/``). A :class:`ConfigError` for a
    value that is no whole http or https address, such as ``e621.net``."""
    from yarl import URL

    text = str(url).strip()
    try:
        parsed = URL(text)
        if parsed.scheme in ("http", "https") and parsed.host:
            return str(parsed.origin()).lower()
    except ValueError:  # not even a URL: said below, as one that is no address
        pass
    raise ConfigError(
        msg("an API address is a whole address, such as https://e621.net; got {url!r}", url=text),
        field_path=("api_host",),
        input_value=text,
    )


def env_names(site: str) -> tuple[str, str]:
    """``(BOORULAB_<SITE>_LOGIN, BOORULAB_<SITE>_API_KEY)`` for a site name."""
    prefix = "BOORULAB_" + "".join(c if c.isalnum() else "_" for c in site.upper())
    return f"{prefix}_LOGIN", f"{prefix}_API_KEY"


def credentials_file() -> Path:
    """The credentials file in the configuration folder."""
    return config_dir() / "credentials.toml"


def _keyring() -> ModuleType | None:
    """The keyring module with a usable backend, or None."""
    try:
        import keyring
        from keyring.backends import fail
    except ImportError:  # the keyring extra is not installed
        return None
    try:
        if isinstance(keyring.get_keyring(), fail.Keyring):
            return None
    except Exception as exc:  # noqa: BLE001 -- a broken backend is no backend
        log.debug("the keychain is unusable: %s", exc)
        return None
    return keyring


def keyring_available() -> bool:
    """Whether the system keychain can be used."""
    return _keyring() is not None


def _from_env(site: str, env: Mapping[str, str]) -> Credentials | None:
    login_name, key_name = env_names(site)
    login, key = env.get(login_name, "").strip(), env.get(key_name, "").strip()
    if login and key:
        return Credentials(login, key, source="environment")
    return None


def _from_keyring(site: str) -> Credentials | None:
    keyring = _keyring()
    if keyring is None:
        return None
    service = _SERVICE.format(site=site)
    try:
        login = keyring.get_password(service, "login")
        key = keyring.get_password(service, "api_key")
        host = keyring.get_password(service, "api_host") if login and key else None
    except Exception as exc:  # noqa: BLE001 -- a locked or broken keychain: try the next
        log.debug("the keychain did not answer for %s: %s", site, exc)
        return None
    if login and key:
        return Credentials(login, key, source="keychain", host=host or None)
    return None


def _read_file() -> dict[str, dict[str, str]]:
    import tomllib

    path = credentials_file()
    if not path.exists():
        return {}
    try:
        data = tomllib.loads(path.read_text(encoding=ENCODING))
    except (OSError, ValueError) as exc:
        raise ConfigError(
            msg("cannot read {path}: {name}", path=path, name=type(exc).__name__),
            field_path=("credentials",),
        ) from None
    # One a newer BooruLab wrote is refused -- and so never overwritten by a change here.
    formats.check(data, CREDENTIALS_FORMAT, path)
    return {k: v for k, v in data.items() if isinstance(v, dict)}


def _from_file(site: str) -> Credentials | None:
    entry = _read_file().get(site, {})
    login, key = str(entry.get("login", "")).strip(), str(entry.get("api_key", "")).strip()
    host = str(entry.get("api_host", "")).strip()
    if login and key:
        return Credentials(login, key, source="file", host=host or None)
    return None


def find_credentials(
    site: str,
    given: Credentials | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> Credentials | None:
    """The credentials for ``site`` from the first source that has both halves, or
    None to go without (an anonymous request)."""
    if given is not None:
        return given
    return (
        _from_env(site, os.environ if env is None else env)
        or _from_keyring(site)
        or _from_file(site)
    )


def credential_status(site: str, *, env: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    """Every place that holds credentials for ``site``, first used first -- for
    ``boorulab auth show`` and a GUI's account screen. Says *whether* a key is set,
    never what it is."""
    env = os.environ if env is None else env
    login_name, key_name = env_names(site)
    rows = []
    found = _from_env(site, env)
    rows.append(
        {
            "source": "environment",
            "where": f"{login_name}, {key_name}",
            "set": found is not None,
            "partial": bool(env.get(login_name)) != bool(env.get(key_name)),
        }
    )
    keyring = _keyring()
    rows.append(
        {
            "source": "keychain",
            "where": _SERVICE.format(site=site)
            if keyring
            else msg("unavailable (pip install keyring)"),
            "set": _from_keyring(site) is not None,
            "partial": False,
        }
    )
    where = str(credentials_file())
    try:
        in_file = _from_file(site) is not None
    except ConfigError as error:  # shown as the file's state, not hidden
        log.warning("%s", error)
        in_file = False
        where = f"{where} ({msg('unreadable')}: {error})"
    rows.append({"source": "file", "where": where, "set": in_file, "partial": False})
    active = next((r["source"] for r in rows if r["set"]), None)
    for row in rows:
        row["used"] = row["source"] == active
    return rows


def save_credentials(
    site: str, login: str, api_key: str, *, store: Store = "auto", host: str | None = None
) -> str:
    """Keep ``login`` and ``api_key`` for ``site``; returns where they went.

    ``auto`` uses the keychain when there is one, else the file. The file is written
    owner-only where the system allows it. ``host`` is the API address the key is for
    (see :func:`api_host`): ``boorulab auth set`` and the app give the site's. Without
    it, a client holds a built-in site's key to that site's own address, and sends
    another site's wherever its profile says.

    A site's key is kept in one place. Saving it to the keychain removes the site's
    entry from the file, a plain-text copy no longer needed. Saving it to the file
    removes the keychain's, which would otherwise still be used first.
    """
    host = api_host(host) if host else None
    creds = Credentials(login.strip(), api_key.strip(), source="new", host=host)
    keyring = _keyring()
    if store == "keyring" or (store == "auto" and keyring is not None):
        if keyring is None:
            raise ConfigError(
                msg(
                    "no keychain available: install the keyring package (pip install keyring), or store in the file"
                ),
                field_path=("store",),
                input_value=store,
            )
        service = _SERVICE.format(site=site)
        keyring.set_password(service, "login", creds.login)
        keyring.set_password(service, "api_key", creds.api_key)
        if creds.host:
            keyring.set_password(service, "api_host", creds.host)
        elif keyring.get_password(service, "api_host") is not None:
            keyring.delete_password(service, "api_host")
        _drop_from_file(site)
        return f"the system keychain ({service})"
    # Read first: a file this version cannot read stops the save before the keychain's
    # copy is removed.
    data = _read_file()
    if keyring is not None:
        try:
            _clear_keychain(keyring, site)
        except Exception as exc:  # noqa: BLE001 -- said, as the older key would win
            raise ConfigError(
                msg(
                    "the system keychain holds an older key for {site}, which is used before the file, and it could not be removed ({name}): remove it with 'boorulab auth clear {site}', or store the key in the keychain",
                    site=site,
                    name=type(exc).__name__,
                ),
                field_path=("store",),
                input_value=store,
            ) from None
    entry = {"login": creds.login, "api_key": creds.api_key}
    if creds.host:
        entry["api_host"] = creds.host
    data[site] = entry
    _write_file(data)
    return str(credentials_file())


#: A site's entries in the keychain.
_KEYCHAIN_NAMES = ("login", "api_key", "api_host")


def _clear_keychain(keyring: ModuleType, site: str) -> bool:
    """Delete ``site``'s keychain entries; whether there were any. Raises what the
    keychain raises."""
    service = _SERVICE.format(site=site)
    deleted = False
    for name in _KEYCHAIN_NAMES:
        if keyring.get_password(service, name) is not None:
            keyring.delete_password(service, name)
            deleted = True
    return deleted


def _drop_from_file(site: str) -> None:
    """Remove ``site``'s entry from the credentials file, if it has one. A file this
    version cannot read is left as it is, and said."""
    try:
        data = _read_file()
    except ConfigError as error:
        log.warning("%s", error)
        return
    if site in data:
        del data[site]
        _write_file(data)


def clear_credentials(site: str) -> list[str]:
    """Remove ``site``'s stored credentials from the keychain and the file; returns
    where they were removed from. The environment is the caller's to change."""
    removed = []
    keyring = _keyring()
    if keyring is not None:
        service = _SERVICE.format(site=site)
        deleted = False
        for name in _KEYCHAIN_NAMES:
            try:
                if keyring.get_password(service, name) is not None:
                    keyring.delete_password(service, name)
                    deleted = True
            except Exception as exc:  # noqa: BLE001 -- nothing there to remove
                log.debug("nothing removed from the keychain for %s: %s", site, exc)
        if deleted:
            removed.append(f"the system keychain ({service})")
    data = _read_file()
    if site in data:
        del data[site]
        _write_file(data)
        removed.append(str(credentials_file()))
    return removed


def _write_file(data: dict[str, dict[str, str]]) -> None:
    from .paths import atomic_write

    path = credentials_file()
    lines = [
        "# boorulab API credentials. Plain text: keep this file private.",
        "# 'boorulab auth clear SITE' removes an entry.",
        "",
        f"{formats.KEY} = {CREDENTIALS_FORMAT}",
        "",
    ]
    for site in sorted(data):
        lines.append(f"[{json.dumps(site)}]")
        for key in ("login", "api_key", "api_host"):
            if key in data[site]:
                # A JSON string is a valid TOML basic string.
                lines.append(f"{key} = {json.dumps(str(data[site][key]))}")
        lines.append("")
    # Owner-only from the moment it exists (Windows ignores most mode bits; the file is
    # in the user's own profile there).
    with atomic_write(path, "w", permissions=0o600, encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines))


__all__ = [
    "Credentials",
    "NO_REDACTION",
    "Redactor",
    "api_host",
    "clear_credentials",
    "config_dir",
    "credential_status",
    "credentials_file",
    "env_names",
    "find_credentials",
    "keyring_available",
    "save_credentials",
]
