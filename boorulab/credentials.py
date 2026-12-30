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
from contextlib import suppress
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


def _keychains(keyring: ModuleType) -> list[Any]:
    """The system's keychains, the first used first. Mostly there is one.

    There are two on a desktop with KWallet beside the Secret Service, say. keyring then
    looks up each entry by itself, wherever it is, so one keychain's login could come back
    beside the other's key. Asked one at a time, each has whole accounts.
    """
    backend = keyring.get_keyring()
    try:
        return list(getattr(backend, "backends", None) or [backend])
    except Exception:  # noqa: BLE001 -- what is wrong with it shows when it is asked
        return [backend]


def _account_in(keychain: Any, service: str) -> Credentials | None:
    """The account one keychain holds, if it has both halves."""
    login = keychain.get_password(service, "login")
    key = keychain.get_password(service, "api_key")
    if not login or not key:
        return None
    host = keychain.get_password(service, "api_host")
    return Credentials(login, key, source="keychain", host=host or None)


def _read_keychain(keyring: ModuleType, site: str) -> Credentials | None:
    """What the system keychain holds for ``site``. Raises what a keychain raises."""
    service = _SERVICE.format(site=site)
    found = (_account_in(keychain, service) for keychain in _keychains(keyring))
    return next((account for account in found if account is not None), None)


def _from_keyring(site: str) -> Credentials | None:
    keyring = _keyring()
    if keyring is None:
        return None
    try:
        return _read_keychain(keyring, site)
    except Exception as exc:  # noqa: BLE001 -- a locked or broken keychain: try the next
        log.debug("the keychain did not answer for %s: %s", site, exc)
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
    never what it is, and which places could not be read (``unreadable``): a locked
    keychain may hold a key that is not used until it opens."""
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
            "unreadable": False,
        }
    )
    keyring = _keyring()
    where = _SERVICE.format(site=site) if keyring else msg("unavailable (pip install keyring)")
    held = unreadable = False
    if keyring is not None:
        try:
            held = _read_keychain(keyring, site) is not None
        except Exception as exc:  # noqa: BLE001 -- shown as the keychain's state, not hidden
            unreadable = True
            where = f"{where} ({msg('unreadable')}: {type(exc).__name__})"
    rows.append(_place("keychain", where, held, unreadable))
    where = str(credentials_file())
    held = unreadable = False
    try:
        held = _from_file(site) is not None
    except ConfigError as error:  # shown as the file's state, not hidden
        log.warning("%s", error)
        unreadable = True
        where = f"{where} ({msg('unreadable')}: {error})"
    rows.append(_place("file", where, held, unreadable))
    active = next((r["source"] for r in rows if r["set"]), None)
    for row in rows:
        row["used"] = row["source"] == active
    return rows


def _place(source: str, where: str, held: bool, unreadable: bool) -> dict[str, Any]:
    """One stored place's row of :func:`credential_status`."""
    return {
        "source": source,
        "where": where,
        "set": held,
        "partial": False,
        "unreadable": unreadable,
    }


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

    A keychain that is locked, or fails part-way, raises a ConfigError, and the key it
    held before is put back. The file is not written instead unless ``store`` asks for
    it, as it is plain text.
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
        _save_to_keychain(keyring, site, creds, store)
        _drop_from_file(site)
        return f"the system keychain ({_SERVICE.format(site=site)})"
    # Read first: a file this version cannot read stops the save before the keychain's
    # copy is removed.
    data = _read_file()
    held = [] if keyring is None else _make_way_for_the_file(keyring, site, store)
    entry = {"login": creds.login, "api_key": creds.api_key}
    if creds.host:
        entry["api_host"] = creds.host
    data[site] = entry
    try:
        _write_file(data)
    except BaseException:  # a full disk, or the program was told to stop
        _put_all_back(held, site)
        raise
    return str(credentials_file())


#: A site's entries in a keychain. The key comes first, so removing them never leaves it
#: behind when the keychain fails part-way.
_KEYCHAIN_NAMES = ("api_key", "login", "api_host")

#: Keychains, each with the entries it held before they were changed.
_Held = list[tuple[Any, Mapping[str, str | None]]]


def _save_to_keychain(keyring: ModuleType, site: str, creds: Credentials, store: Store) -> None:
    """Put ``creds`` in the keychain in the place of the key it holds for ``site``, or put
    that one back and raise a ConfigError.

    Of two keychains this is the first that can be written to, which is read first too. The
    other isn't asked: a key it holds is used no more, and it may be locked."""
    service = _SERVICE.format(site=site)
    entries = {"api_key": creds.api_key, "login": creds.login, "api_host": creds.host}
    keychain, before = None, None
    try:
        for keychain in _keychains(keyring):
            before = None  # nothing in this one was changed yet
            before = _keychain_entries(keychain, service)
            with suppress(NotImplementedError):  # one that is only read, as keyring has some
                _set_keychain(keychain, service, entries)
                return
        raise NotImplementedError
    except Exception as exc:  # noqa: BLE001 -- raised again in words
        unchanged = before is None or _put_back(keychain, service, before)
        name = type(exc).__name__
        raise ConfigError(
            msg(
                "the system keychain could not store the key for {site} ({name}), and what it held before is unchanged: unlock the keychain and try again, or store the key in the file",
                site=site,
                name=name,
            )
            if unchanged
            else msg(
                "the system keychain failed while it was storing the key for {site} ({name}), and the key it held before may be gone: unlock the keychain and store the key again, or store it in the file",
                site=site,
                name=name,
            ),
            field_path=("store",),
            input_value=store,
        ) from None
    except BaseException:  # Ctrl+C at the keychain's own question
        if before is not None:
            _put_all_back([(keychain, before)], site)
        raise


def _keychain_entries(keychain: Any, service: str) -> dict[str, str | None]:
    return {name: keychain.get_password(service, name) for name in _KEYCHAIN_NAMES}


def _set_keychain(keychain: Any, service: str, entries: Mapping[str, str | None]) -> None:
    """Make these ``service``'s entries.

    The older key is removed first and the new one written last. Stopped in between, by
    the keychain or with the program, it holds no key: never one beside another account's
    login, or beside an address it was not stored for, where it would be sent.
    """
    _delete(keychain, service, "api_key")
    for name in ("login", "api_host", "api_key"):
        value = entries[name]
        if value is not None:
            keychain.set_password(service, name, value)
        else:
            _delete(keychain, service, name)


def _delete(keychain: Any, service: str, name: str) -> bool:
    """Delete an entry; whether it was there, as deleting one that isn't is an error."""
    if keychain.get_password(service, name) is None:
        return False
    keychain.delete_password(service, name)
    return True


def _clear_keychain(keychain: Any, service: str) -> bool:
    """Delete ``service``'s entries; whether there were any."""
    return any([_delete(keychain, service, name) for name in _KEYCHAIN_NAMES])


def _put_back(keychain: Any, service: str, before: Mapping[str, str | None]) -> bool:
    """Whether the keychain holds what it did ``before``, once what had changed is put
    back. Read from it, as a change that failed may have been made all the same: Windows'
    removes an entry from two places. False where it can't be read or put back, or the
    program was told to stop once more."""
    try:
        if _keychain_entries(keychain, service) != before:
            _set_keychain(keychain, service, before)
    except BaseException as exc:  # noqa: BLE001 -- the caller says so, and ends in an error
        log.debug("the keychain's older entries were not put back: %s", type(exc).__name__)
        return False
    return True


def _put_all_back(held: _Held, site: str) -> None:
    """Put back what each keychain held, and say so where a key may be lost."""
    service = _SERVICE.format(site=site)
    lost = [before for keychain, before in held if not _put_back(keychain, service, before)]
    if any(before["api_key"] for before in lost):
        log.warning(
            "the key for %s that the system keychain held could not be put back, and may be "
            "gone: unlock the keychain and store it again",
            site,
        )


def _make_way_for_the_file(keyring: ModuleType, site: str, store: Store) -> _Held:
    """Take ``site``'s key out of every keychain, as it would be used before the one about
    to go into the file; returns what each held, to put back if the file can't be written.

    A keychain that can't be read, or locks on the way, doesn't stop that: the file is what
    there is without one. But the older key it may hold comes first again once it opens, so
    that is said."""
    service = _SERVICE.format(site=site)
    held: _Held = []
    try:
        for keychain in _keychains(keyring):
            try:
                held.append((keychain, _keychain_entries(keychain, service)))
                refused = _why_a_key_is_left(keychain, service)
            except Exception as exc:  # noqa: BLE001 -- locked, or locked by now
                _say_an_older_key_comes_first(site, exc)
                continue
            if refused:
                raise ConfigError(
                    msg(
                        "the system keychain holds an older key for {site}, which is used before the file, and it could not be removed ({name}): remove it with 'boorulab auth clear {site}', or store the key in the keychain",
                        site=site,
                        name=refused,
                    ),
                    field_path=("store",),
                    input_value=store,
                )
    except BaseException:  # Ctrl+C at a keychain's own question among them
        _put_all_back(held, site)
        raise
    return held


def _why_a_key_is_left(keychain: Any, service: str) -> str:
    """Clear the keychain; the name of the error that left a whole key there, or nothing."""
    try:
        _clear_keychain(keychain, service)
        return ""
    except Exception as exc:  # noqa: BLE001 -- what counts is what it left
        name = type(exc).__name__
    return name if _account_in(keychain, service) else ""  # half a key is used by nothing


def _say_an_older_key_comes_first(site: str, exc: Exception) -> None:
    log.warning(
        "the system keychain could not be read (%s). If it holds an older key for %s, that "
        "one is used first once the keychain opens: remove it then with 'boorulab auth clear "
        "%s', and store this one again",
        type(exc).__name__,
        site,
        site,
    )


def _drop_from_file(site: str) -> None:
    """Remove ``site``'s entry from the credentials file, if it has one. A file that
    cannot be read or written is left as it is, and said."""
    try:
        data = _read_file()
        if site in data:
            del data[site]
            _write_file(data)
    except ConfigError as error:
        log.warning("%s", error)


def clear_credentials(site: str) -> list[str]:
    """Remove ``site``'s stored credentials from the keychain and the file; returns
    where they were removed from. The environment is the caller's to change.

    A keychain that is locked may still hold the key, so that raises a ConfigError,
    once the file's copy is gone.
    """
    removed = []
    service = _SERVICE.format(site=site)
    keyring = _keyring()
    cleared, locked = False, ""
    for keychain in [] if keyring is None else _keychains(keyring):
        try:
            cleared = _clear_keychain(keychain, service) or cleared
        except Exception as exc:  # noqa: BLE001 -- said below: a key may still be there
            locked = type(exc).__name__
    if cleared and not locked:
        removed.append(f"the system keychain ({service})")
    data = _read_file()
    if site in data:
        del data[site]
        _write_file(data)
        removed.append(str(credentials_file()))
    if locked:
        raise ConfigError(
            msg(
                "the key for {site} was removed from {where}, but the system keychain could not be cleared ({name}) and may still hold one: unlock the keychain and remove the key again",
                site=site,
                where=removed[0],
                name=locked,
            )
            if removed
            else msg(
                "the system keychain could not be cleared of the key for {site} ({name}) and may still hold it: unlock the keychain and remove the key again",
                site=site,
                name=locked,
            ),
            field_path=("site",),
            input_value=site,
        )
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
    try:
        with atomic_write(path, "w", permissions=0o600, encoding="utf-8", newline="\n") as handle:
            handle.write("\n".join(lines))
    except OSError as exc:
        raise ConfigError(
            msg(
                "can't write {path}: {reason}. Nothing in it was changed",
                path=path,
                reason=exc.strerror or str(exc),
            ),
            field_path=("credentials",),
        ) from exc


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
