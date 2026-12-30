"""Asking a site's API, politely.

One request at a time, never faster than the site's own rate (:attr:`ApiSpec.rate`, a
ceiling a caller may lower and never raise); ``Retry-After`` obeyed when a server sends
it, by every client in the process (:mod:`boorulab.site_waits`), and exponential backoff
when it does not; a user agent that names the library and, with an account, the user --
as e621 and Danbooru require. Every failure becomes an :class:`~boorulab.errors.ApiError`
whose message has had the key and login removed.
"""

from __future__ import annotations

import asyncio
import base64
import json
import random
import re
import threading
import time
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, Mapping

from .. import site_waits
from ..credentials import NO_REDACTION, Credentials, Redactor, api_host
from ..errors import ApiError, AuthError, BooruLabError, ConfigError, SearchTooLongError
from ..events import NEVER_CANCELLED, Cancellation, Note, NullReporter, Reporter
from .mapping import error_in, get_path, items_at, next_cursor
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site
    from ..sites.api import Endpoint

#: Statuses worth another attempt: rate limiting, and the origin or its CDN failing.
_RETRY = frozenset({408, 425, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524})


#: When each API (by base URL) may next be asked: shared by every client in the process,
#: so a live search and a fetch running at once still keep to the site's rate.
_NEXT_DUE: dict[str, float] = {}
_DUE_LOCK = threading.Lock()


def key_host(site: str, credentials: Credentials | None) -> str | None:
    """The API address ``credentials`` may be sent to for ``site``, or None for any.

    The address the key was stored for; else, for a key stored for a built-in site
    without one (by an older BooruLab, or in the environment), that site's own address,
    whatever a site file changed it to; else None: credentials given in code, and another
    site's key that records no address.
    """
    from ..sites import BUILT_IN_API_HOSTS

    if credentials is None:
        return None
    if credentials.host:
        try:
            return api_host(credentials.host)
        except ConfigError:
            # Edited by hand, most likely. Never read as "no address": another site's
            # key would then go anywhere.
            raise ConfigError(
                msg(
                    "the API address kept with {site}'s key ({where}) is not an address: {host!r}. The key is not sent; store it again with 'boorulab auth set {site}'",
                    site=site,
                    where=_kept_in(credentials),
                    host=credentials.host,
                ),
                field_path=("api_host",),
                input_value=credentials.host,
            ) from None
    if credentials.source == "given":
        return None
    return BUILT_IN_API_HOSTS.get(site)


def _kept_in(credentials: Credentials) -> str:
    """Where ``credentials`` were found, for a message: the file's path, or the place."""
    from ..credentials import credentials_file

    places = {"file": str(credentials_file()), "keychain": "the system keychain"}
    return places.get(credentials.source, credentials.source)


def key_refusal(site: Site, credentials: Credentials | None) -> BooruLabError | None:
    """Why a client will not send ``credentials`` to ``site``'s API, as the error it
    raises, or None when it will: the key was stored for another address (a site file
    moved the site's API, or took the name), or the address kept with it is no address.
    For ``boorulab auth show`` and a client alike."""
    if site.api is None:
        return None
    try:
        stored = key_host(site.name, credentials)
    except ConfigError as error:
        return error
    here = api_host(site.api.base_url)
    if stored is None or stored == here:
        return None
    return AuthError(
        msg(
            "the key for {site} was stored for {stored}, and {site}'s API is now {here}: it is not sent there. If {here} is meant, store the key again with 'boorulab auth set {site}'",
            site=site.name,
            stored=stored,
            here=here,
        ),
        site=site.name,
    )


def library_version() -> str:
    """BooruLab's version, as the User-Agent names it."""
    from .._version import __version__

    return __version__


class _HeldError(Exception):
    """The next request would go to a host that asked for none yet: a redirect led there,
    or another client was told so in the last moment. Nothing was sent to it."""

    def __init__(self, held: site_waits.Held) -> None:
        super().__init__(f"{held.status}")
        self.held = held


async def _not_while_held(request: Any, handler: Any) -> Any:
    """The session's last look before each request leaves, those a redirect makes included,
    which :meth:`ApiClient.request` does not see."""
    held = site_waits.left(request.url)
    if held.seconds:
        raise _HeldError(held)
    return await handler(request)


class ApiClient:
    """One site's API. Use as ``async with ApiClient(site, creds) as client:``.

    ``requests`` counts every HTTP request made, retries included, which is what a
    site's rate limit counts too.

    ``max_retry_after`` is the longest wait, in seconds, a site may ask for with
    ``Retry-After``. A shorter one is waited out. A longer one ends the request with an
    error that says until when, and nothing is asked before then.
    """

    def __init__(
        self,
        site: Site,
        credentials: Credentials | None = None,
        *,
        rate: float | None = None,
        timeout: float = 60.0,
        max_retries: int = 5,
        backoff_base: float = 2.0,
        backoff_max: float = 60.0,
        max_retry_after: float = 300.0,
        reporter: Reporter | None = None,
        cancel: Cancellation = NEVER_CANCELLED,
        session: Any = None,
    ) -> None:
        if site.api is None:
            raise ConfigError(
                msg("{name} declares no API", name=site.name),
                field_path=("site",),
                input_value=site.name,
            )
        self.site = site
        self.api = site.api
        ceiling = self.api.rate
        if rate is not None and (rate <= 0 or rate > ceiling):
            raise ConfigError(
                msg(
                    "rate must be above 0 and at most {ceiling:g} requests a second, the most {title} asks for",
                    ceiling=ceiling,
                    title=site.title or site.name,
                ),
                field_path=("rate",),
                input_value=rate,
            )
        self.rate = rate or ceiling
        refusal = key_refusal(site, credentials)
        if refusal is not None:
            raise refusal
        self.credentials = credentials
        self._secrets: tuple[str, ...] = (
            tuple(s for s in credentials.secrets() if s) if credentials is not None else ()
        )
        self.redact = Redactor(*self._secrets) if self._secrets else NO_REDACTION
        self._once: dict[Any, asyncio.Future] = {}
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.backoff_max = backoff_max
        self.max_retry_after = max_retry_after
        self.reporter = reporter or NullReporter()
        self.cancel = cancel
        self.requests = 0
        self.waited = 0.0
        self._session = session
        self._own_session = session is None
        self._last = 0.0

    # -- the session --------------------------------------------------------------

    async def __aenter__(self) -> ApiClient:
        if self._session is None:
            import aiohttp

            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self.timeout),
                headers={"Accept": "application/json"},
                middlewares=(_not_while_held,),
            )
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._own_session and self._session is not None:
            await self._session.close()
        self._session = None

    def keep_secret(self, *values: str) -> None:
        """Take ``values`` out of every message from now on, as the login and key are: a
        token a site's ``api_request`` hook was given, which is as secret as the key."""
        self._secrets += tuple(v for v in values if v)
        self.redact = Redactor(*self._secrets)

    async def once(self, key: Any, make: Any) -> Any:
        """What ``await make()`` gave, asked for once for this client however many of a
        site module's requests wait on it: a token, which several files being saved at a
        time would otherwise each ask for. A ``make`` that fails is asked again."""
        waiting = self._once.get(key)
        if waiting is None:
            waiting = self._once[key] = asyncio.ensure_future(make())
        try:
            return await asyncio.shield(waiting)
        except BaseException:
            if waiting.done() and self._once.get(key) is waiting:
                del self._once[key]
            raise

    def user_agent(self) -> str:
        """The User-Agent the site is sent: its own template, with the version and, where it asks,
        the login."""
        values = {"version": library_version(), "login": "", "user_id": ""}
        template = self.api.user_agent
        if self.credentials is not None and self.api.user_agent_login:
            values["login"] = self.credentials.login
            values["user_id"] = self.credentials.user_id or ""
            needs_id = "{user_id}" in self.api.user_agent_login
            if not needs_id or self.credentials.user_id:
                template = self.api.user_agent_login
        return template.format(**values)

    # -- requests -----------------------------------------------------------------

    def _auth(self, params: dict[str, str]) -> dict[str, str]:
        """Headers carrying the credentials; for query auth, fills ``params`` instead."""
        if self.credentials is None:
            return {}
        if self.api.auth == "query":
            login_param, key_param = self.api.auth_params
            params[login_param] = self.credentials.login
            params[key_param] = self.credentials.api_key
            return {}
        token = f"{self.credentials.login}:{self.credentials.api_key}".encode()
        return {"Authorization": "Basic " + base64.b64encode(token).decode("ascii")}

    async def _pace(self) -> None:
        """Wait until a request is due: at most ``rate`` a second to this API, counted
        across every client in the process."""
        interval = 1.0 / self.rate
        with _DUE_LOCK:
            now = time.monotonic()
            slot = max(now, self._last + interval, _NEXT_DUE.get(self.api.base_url, 0.0))
            _NEXT_DUE[self.api.base_url] = slot + interval
        due = slot - now
        if due > 0:
            self.waited += due
            await asyncio.sleep(due)
        self._last = time.monotonic()

    async def _turn(self, url: Any, endpoint: str) -> None:
        """Wait until ``url`` may be asked: once its host's ``Retry-After`` is over, whichever
        client was given it, and then at the site's pace. Raises the error of a host that
        asked for longer than this client waits."""
        while True:
            self.cancel.check()
            held = site_waits.left(url)
            if held.seconds:
                await self._wait_out(held, endpoint)
            await self._pace()
            # Another client may have been told to wait while this one waited its turn.
            if not site_waits.left(url).seconds:
                return

    def _heed(self, url: Any, status: int, retry_after: float, endpoint: str) -> None:
        """Remember what ``url``'s host asked for with ``Retry-After``, for every client of
        this process. Raises when it is longer than this one waits, whichever attempt it
        was: the next would come too early."""
        if status in site_waits.HOLDING:
            site_waits.hold(url, retry_after, status)
        if retry_after > self.max_retry_after:
            raise self._told_to_wait(retry_after, status, endpoint)

    async def _wait_out(self, held: site_waits.Held, endpoint: str) -> None:
        if held.seconds > self.max_retry_after:
            raise self._told_to_wait(held.seconds, held.status, endpoint)
        await self._sleep(held.seconds, f"{held.status} from {endpoint}")

    def _told_to_wait(self, seconds: float, status: int, endpoint: str) -> ApiError:
        """The error for a site that asked for a longer wait than this client's longest."""
        return ApiError(
            msg(
                "{name} asked for no more requests until {when} ({status}): try again after that",
                name=self.site.title or self.site.name,
                when=site_waits.clock(seconds),
                status=status,
            ),
            site=self.site.name,
            status=status,
            endpoint=endpoint,
        )

    def _backoff(self, attempt: int) -> float:
        delay = min(self.backoff_max, self.backoff_base * (2**attempt))
        # Jittered by a quarter either way, so clients that failed together do not
        # retry together.
        return delay * (1 - _JITTER + random.random() * 2 * _JITTER)  # noqa: S311 -- backoff jitter, not a secret

    async def get_json(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        """GET ``path`` with ``params`` and return the decoded JSON."""
        return await self.request(path, params)

    async def request(
        self,
        path: str,
        params: Mapping[str, Any] | None = None,
        *,
        method: str = "GET",
        body: Any = None,
        form: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        text: bool = False,
    ) -> Any:
        """Ask the site and return the decoded JSON, or with ``text`` the answer as text
        (a web page, a feed).

        The one way to the site. A site's ``api_request`` hook asks through it, so the
        site's rate, the waits a busy site asks for, the user agent, the request count
        and a stop hold whatever the hook does. ``method`` is GET or POST; ``body`` is
        sent as JSON with a POST, for an API that reads its question there, and ``form``
        as a form's fields, which is how a token is asked for. ``path`` is a path under
        the API's base URL, or a whole https address where the site keeps its pages on
        another host than its API: that one is asked without the login and key, which
        go to the API's own host only.

        ``headers`` are sent as well, for an API that wants one of its own. An
        ``Authorization`` among them stands in for the login and key, which are then
        not sent: an API that takes a token is given the token (see
        :meth:`keep_secret`). The user agent stays the site's.
        """
        from yarl import URL

        from ..download.files import asked_wait

        method = method.upper()
        sends = body is not None or form is not None
        if (
            method not in ("GET", "POST")
            or (sends and method != "POST")
            or (body is not None and form is not None)
        ):
            raise ConfigError(
                msg(
                    "a site is asked with GET, or with POST and a body; got {method}", method=method
                ),
                field_path=("method",),
                input_value=method,
            )
        query = {k: str(v) for k, v in (params or {}).items() if v is not None}
        own = {k: v for k, v in (headers or {}).items() if k.lower() != "user-agent"}
        sent = {"User-Agent": self.user_agent()}
        if text:
            sent["Accept"] = "text/html, application/xml;q=0.9, */*;q=0.8"
        base = URL(self.api.base_url)
        if path.startswith(("https://", "http://")):
            target = URL(path)
            local = target.host in ("127.0.0.1", "localhost")
            if target.scheme != "https" and not local:
                raise ConfigError(
                    msg("a site is asked over https, got {path}", path=path.split("?", 1)[0]),
                    field_path=("path",),
                    input_value=path.split("?", 1)[0],
                )
            endpoint = str(target.with_query(None).with_fragment(None))
        else:
            target = URL(self.api.base_url + path)
            endpoint = path.split("?", 1)[0]
        if target.origin() == base.origin() and not any(k.lower() == "authorization" for k in own):
            sent.update(self._auth(query))
        sent.update(own)
        url = target.update_query(query)
        last = ""
        for attempt in range(self.max_retries + 1):
            await self._turn(url, endpoint)
            self.requests += 1
            try:
                async with self._session.request(
                    method, url, headers=sent, json=body, data=None if form is None else dict(form)
                ) as response:
                    status = response.status
                    kind = (response.headers.get("Content-Type") or "").lower()
                    answer = await response.read()
                    retry_after = asked_wait(response.headers)
                    answered = response.url  # where a redirect led, if one did
            except asyncio.CancelledError:
                raise
            except _HeldError as exc:
                last = f"{exc.held.status}"
                await self._wait_out(exc.held, endpoint)
                continue
            except Exception as exc:  # noqa: BLE001 -- the network, classified below
                last = self.redact(f"{type(exc).__name__}: {exc}")
                if attempt < self.max_retries:
                    await self._sleep(self._backoff(attempt), f"network error ({last})")
                    continue
                raise ApiError(
                    msg("{name} could not be reached: {last}", name=self.site.name, last=last),
                    site=self.site.name,
                    endpoint=endpoint,
                ) from None
            if retry_after and status in _RETRY:
                self._heed(answered, status, retry_after, endpoint)
            if status in _RETRY and attempt < self.max_retries:
                wait = (
                    retry_after
                    if retry_after is not None
                    else min(self._backoff(attempt), self.max_retry_after)
                )
                await self._sleep(wait, f"{status} from {endpoint}")
                last = f"{status}"
                continue
            if status >= HTTPStatus.BAD_REQUEST:
                raise self._error(status, answer, endpoint)
            if text:
                return page_text(answer, kind)
            return self._decode(answer, kind, endpoint, status)
        raise ApiError(
            msg(
                "{name} kept failing ({last}) after {max_retries} attempts",
                name=self.site.name,
                last=last,
                max_retries=self.max_retries + 1,
            ),
            site=self.site.name,
            status=int(last) if last.isdigit() else 0,
            endpoint=endpoint,
        )

    async def _sleep(self, seconds: float, why: str) -> None:
        self.reporter.emit(Note("api", f"waiting {seconds:.0f}s: {why}"))
        self.waited += seconds
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            self.cancel.check()
            await asyncio.sleep(min(left, 1.0))

    def _decode(self, body: bytes, kind: str, endpoint: str, status: int) -> Any:
        text = body.decode("utf-8", "replace")
        if not text.strip() and self.api.empty_is_none:
            return []  # Safebooru answers a search that found nothing with no body at all
        try:
            return json.loads(text)
        except ValueError:  # not JSON: XML, or said below with the start of what came
            pass
        if "xml" in kind or text.lstrip().startswith("<?xml"):
            data = xml_answer(text)
            if data is not None:
                return data
        snippet = _snippet(text, kind)
        raise ApiError(
            self.redact(
                f"{self.site.name} answered {endpoint} with "
                f"{'a web page' if 'html' in kind else 'something other than JSON'}"
                + (f": {snippet}" if snippet else "")
            ),
            site=self.site.name,
            status=status,
            endpoint=endpoint,
        )

    def _error(self, status: int, body: bytes, endpoint: str) -> ApiError:
        message, error = _error_text(body)
        message = self.redact(message)
        name = self.site.title or self.site.name
        where: dict[str, Any] = {"site": self.site.name, "status": status, "endpoint": endpoint}
        if status == HTTPStatus.UNAUTHORIZED:
            if self.credentials is None:
                return AuthError(
                    f"{name} needs an account for this ({status}): "
                    f"'boorulab auth set {self.site.name}'. {self.api.key_help}".strip(),
                    **where,
                )
            return AuthError(
                f"{name} refused the login and API key ({status}); check them with "
                f"'boorulab auth show {self.site.name}' -- {self.api.key_help}".strip(),
                **where,
            )
        if status == HTTPStatus.UNPROCESSABLE_ENTITY and (
            "TagLimit" in error or "more than" in message.lower()
        ):
            return SearchTooLongError(
                msg("{name} refused the search: {message}", name=name, message=message), **where
            )
        if status == HTTPStatus.FORBIDDEN:
            return ApiError(
                msg(
                    "{name} refused the request ({status}): {message}",
                    name=name,
                    status=status,
                    message=message,
                )
                if message
                else msg(
                    "{name} refused the request ({status}); the site may be refusing this client",
                    name=name,
                    status=status,
                ),
                **where,
            )
        if status == HTTPStatus.GONE:
            return ApiError(
                msg(
                    "{name} will not page this far back ({status}): {message}",
                    name=name,
                    status=status,
                    message=message,
                )
                if message
                else msg("{name} will not page this far back ({status})", name=name, status=status),
                **where,
            )
        return ApiError(
            msg("{name} answered {status}: {message}", name=name, status=status, message=message)
            if message
            else msg("{name} answered {status}", name=name, status=status),
            **where,
        )

    # -- what the fetcher asks ----------------------------------------------------

    async def items(self, endpoint: Endpoint, params: Mapping[str, Any]) -> list:
        """The items of one request to ``endpoint`` (an :class:`Endpoint`)."""
        return (await self.page(endpoint, params))[0]

    async def page(self, endpoint: Endpoint, params: Mapping[str, Any]) -> tuple[list, str | None]:
        """The items of one request to ``endpoint``, and where the site says the next
        page starts: None unless the endpoint pages by the site's own cursor."""
        query = {**endpoint.params, **params}
        response = await self._answer(endpoint, query)
        said = error_in(response, endpoint.items)
        if said is not None:
            # An error the site answered as a success: said, never an empty page.
            name = self.site.title or self.site.name
            message = self.redact(_snippet(said, ""))
            raise ApiError(
                msg("{name} answered with an error: {message}", name=name, message=message)
                if message
                else msg("{name} answered that the request failed, without saying why", name=name),
                site=self.site.name,
                status=HTTPStatus.OK,
                endpoint=endpoint.path.split("?", 1)[0],
            )
        try:
            return items_at(response, endpoint.items), next_cursor(
                response, getattr(endpoint, "paging", None)
            )
        except ValueError as exc:
            raise ApiError(
                msg(
                    "{name}: unexpected response from {split}: {exc}",
                    name=self.site.name,
                    split=endpoint.path.split("?", 1)[0],
                    exc=exc,
                ),
                site=self.site.name,
                endpoint=endpoint.path,
            ) from None

    async def _answer(self, endpoint: Endpoint, query: dict[str, Any]) -> Any:
        """The site's answer to one request of ``endpoint``: its own GET, or what the
        site's ``api_request`` hook returns in its place."""
        hook = self.site.api_request
        if hook is None:
            return await self.get_json(endpoint.path, query)
        try:
            return await hook(self, endpoint, query)
        except (BooruLabError, asyncio.CancelledError):
            raise
        except Exception as exc:  # noqa: BLE001 -- a site module's code: named, never a traceback
            failed = self.redact(f"{type(exc).__name__}: {exc}")
            raise ApiError(
                msg(
                    "{name}'s own code (api_request) failed while asking {path}: {error}",
                    name=self.site.name,
                    path=endpoint.path.split("?", 1)[0],
                    error=failed,
                ),
                site=self.site.name,
                endpoint=endpoint.path.split("?", 1)[0],
            ) from exc

    async def account(self) -> dict[str, Any]:
        """The logged-in account's id and search-term limit, where the site says.
        Fills the credentials' ``user_id`` (Danbooru's user agent names it)."""
        spec = self.api.account
        if spec is None or self.credentials is None:
            return {}
        data = await self.get_json(spec.path)
        out: dict[str, Any] = {}
        if spec.user_id and (value := get_path(data, spec.user_id)) is not None:
            out["user_id"] = str(value)
            self.credentials = self.credentials.with_user_id(value)
        if spec.term_limit and (value := get_path(data, spec.term_limit)) is not None:
            try:
                out["term_limit"] = int(value)
            except (TypeError, ValueError):  # not a number: no limit is read
                pass
        return out

    async def site_total(self) -> int | None:
        """How many posts the site has, if it says."""
        spec = self.api.total
        if spec is None:
            return None
        value = get_path(await self.get_json(spec.path, spec.params), spec.value)
        try:
            return int(value)
        except (TypeError, ValueError):
            return None


#: The share of a retry's delay it may be moved either way.
_JITTER = 0.25

#: The most of an error page quoted in a message.
_SNIPPET = 160


#: The character set a page names at its top: ``<meta charset=...>``, ``<meta
#: http-equiv=... content="...; charset=...">`` or ``<?xml ... encoding="..."?>``.
_DECLARED = re.compile(
    rb"""<meta[^>]*charset=["']?([A-Za-z0-9_.:-]+)|<\?xml[^>]*encoding=["']([A-Za-z0-9_.:-]+)""",
    re.IGNORECASE,
)
_CHARSET = re.compile(r"""charset=["']?([a-z0-9_.:-]+)""")


def page_text(answer: bytes, kind: str = "") -> str:
    """An answer as text, in the character set it is written in: the one its
    ``Content-Type`` (``kind``) names, else the one the page declares at its top, else
    UTF-8. An older site's page in Shift_JIS or Windows-1252 read as UTF-8 lost every
    letter outside ASCII."""
    named = _CHARSET.search(kind.lower())
    charset = named.group(1) if named else None
    if charset is None:
        declared = _DECLARED.search(answer[:2048])
        if declared:
            charset = (declared.group(1) or declared.group(2)).decode("ascii")
    try:
        return answer.decode(charset or "utf-8", "replace")
    except LookupError:  # a name Python does not know
        return answer.decode("utf-8", "replace")


def xml_answer(text: str) -> dict[str, Any] | None:
    """An XML answer in the shape the same site's JSON takes: the root's attributes as
    ``@attributes``, and its children, by element name, as lists of their attributes.
    Gelbooru-style sites answer this way where they have no JSON: Safebooru's search
    total (``<posts count="...">``). None when the text is not XML, or declares a doctype
    or entities -- no site's API needs them, and refusing them leaves no entity to expand
    or fetch, whatever the XML library would allow. Nothing in the answer is run."""
    import xml.etree.ElementTree as ET  # noqa: S405 -- see the docstring

    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        return None
    try:
        root = ET.fromstring(text)  # noqa: S314 -- see the docstring
    except ET.ParseError:
        return None
    out: dict[str, Any] = {"@attributes": dict(root.attrib)}
    for child in root:
        out.setdefault(child.tag, []).append(dict(child.attrib))
    return out


def _error_text(body: bytes) -> tuple[str, str]:
    """An error response's message, and its error code where the site gives one."""
    text = body.decode("utf-8", "replace")
    try:
        data = json.loads(text)
    except ValueError:
        return _snippet(text, "html" if "<" in text[:200] else ""), ""
    if not isinstance(data, Mapping):
        return "", ""
    message = str(data.get("message") or data.get("reason") or data.get("error") or "")
    return message, str(data.get("error") or "")


def _snippet(text: str, kind: str) -> str:
    """A line worth quoting from an error body: a page's title, or its first text."""
    if "html" in kind or text.lstrip().startswith("<"):
        title = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
        if title and title.group(1).strip(" |"):
            return " ".join(title.group(1).split())[:_SNIPPET]
        stripped = re.sub(r"<[^>]+>", " ", text)
        return " ".join(stripped.split())[:_SNIPPET]
    return " ".join(text.split())[:_SNIPPET]


__all__ = ["ApiClient", "key_host", "key_refusal", "library_version"]
