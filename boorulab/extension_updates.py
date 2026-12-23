"""Whether newer versions of the installed extensions are out.

An extension says where it is published in its manifest -- ``"repository":
"https://github.com/<owner>/<repository>"`` -- and a release there is tagged
``<id>-v<x.y.z>`` (a repository of several extensions: ``checksums-v1.2.0``) or
``v<x.y.z>`` (a repository of one). :func:`check` asks GitHub for each repository's
releases, once a repository however many of its extensions are installed, and says for
each extension the latest version released and whether it is newer than the one here.

Nothing here runs unless asked. It only reads: nothing is downloaded and nothing
installed, and all that is sent is the request for a repository's releases, to GitHub
(:data:`boorulab.updates.HOSTS`). BooruLab keeps no list of extensions: each one names
its own repository, so one BooruLab has never heard of is checked as its own are -- and
what it says is published there is that extension's word, not BooruLab's.

Each answer carries the release's page and files as well as its version: what a tool
that installs updates would start from.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable, Protocol

from .errors import message_arg
from .i18n import msg
from .updates import UpdateError, _allowed, _read, _version_key

__all__ = ["STATUSES", "check", "read_tag", "repository_of"]

#: GitHub's API. A test points it at a server of its own.
API = "https://api.github.com"
#: Releases asked for at a time (GitHub's most), and how many times at most: a
#: repository of many extensions lists them all together, newest first.
PER_PAGE = 100
MAX_PAGES = 5
#: The most one answer may be.
MAX_REPLY = 16 << 20

#: What a check can say of one extension:
#:
#: * ``newer`` -- a later version is released; ``current`` -- this is the latest, or later;
#: * ``unreleased`` -- its repository has no release of it;
#: * ``unreadable`` -- a release is out, but the installed version isn't ``x.y.z``, so the
#:   two can't be compared;
#: * ``no_repository`` -- it doesn't say where it is published;
#: * ``unsupported`` -- it is published somewhere other than GitHub;
#: * ``off`` -- it is switched off, so not loaded, so nothing of it is known;
#: * ``not_loaded`` -- it failed to load before it said where it is published;
#: * ``error`` -- its repository couldn't be asked (``error`` says why).
STATUSES = (
    "newer",
    "current",
    "unreleased",
    "unreadable",
    "no_repository",
    "unsupported",
    "off",
    "not_loaded",
    "error",
)

_REPOSITORY = re.compile(
    r"^https://github\.com/"
    r"(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)/"
    r"(?P<name>[A-Za-z0-9._-]+?)(?:\.git)?/?$"
)
_TAG = re.compile(r"^(?:(?P<id>.+)-)?v(?P<version>\d+\.\d+\.\d+)$")


class Installed(Protocol):
    """What is read of an installed extension (:class:`boorulab.extensions.Extension`)."""

    id: str
    name: str
    version: str
    repository: str
    enabled: bool
    error: str | None


def repository_of(address: str) -> tuple[str, str] | None:
    """``(owner, name)`` of a GitHub repository's address, or None for anything else.
    Only these are asked: the address goes into a request, so nothing looser is read."""
    found = _REPOSITORY.match(address.strip())
    if found is None or found["name"] in (".", ".."):
        return None
    return found["owner"], found["name"]


def read_tag(tag: str) -> tuple[str | None, str] | None:
    """What a release's tag names: ``("checksums", "1.2.0")`` for ``checksums-v1.2.0``,
    ``(None, "1.2.0")`` for ``v1.2.0``, None for a tag that is neither."""
    found = _TAG.match(tag)
    return (found["id"], found["version"]) if found else None


def _releases(owner: str, name: str) -> list[dict[str, Any]]:
    """The repository's published releases, newest first."""
    found: list[dict[str, Any]] = []
    for page in range(1, MAX_PAGES + 1):
        url = f"{API}/repos/{owner}/{name}/releases?per_page={PER_PAGE}&page={page}"
        missing = msg(
            "GitHub shows no repository {repository}: it is missing, or private",
            repository=f"{owner}/{name}",
        )
        reply = _read(url, MAX_REPLY, missing=missing)
        try:
            data = json.loads(reply)
        except ValueError:
            data = None
        if not isinstance(data, list):
            raise UpdateError(
                msg(
                    "{repository} didn't answer with a list of releases",
                    repository=f"{owner}/{name}",
                )
            )
        found += [r for r in data if isinstance(r, dict)]
        if len(data) < PER_PAGE:
            break
    return [r for r in found if not r.get("draft") and not r.get("prerelease")]


def _latest(releases: list[dict[str, Any]], ext_id: str) -> dict[str, Any] | None:
    """The highest version released of ``ext_id``: by its own tags (``<id>-v1.2.0``), or
    in a repository with no such tags at all -- one extension's own -- by plain ones
    (``v1.2.0``). Where others are tagged by name, a plain tag is not this one's."""
    tagged = [(t, r) for r in releases if (t := read_tag(str(r.get("tag_name", ""))))]
    own = [(t, r) for t, r in tagged if t[0] == ext_id]
    if not own and not any(t[0] for t, _ in tagged):
        own = tagged
    best: tuple[tuple[int, int, int], str, dict[str, Any]] | None = None
    for (_, version), release in own:
        key = _version_key(version)
        if key is not None and (best is None or key > best[0]):
            best = (key, version, release)
    if best is None:
        return None
    _, version, release = best
    page = release.get("html_url")
    return {
        "latest": version,
        "tag": str(release.get("tag_name")),
        "page": page if isinstance(page, str) and _allowed(page) else None,
        "files": {
            str(a["name"]): a["browser_download_url"]
            for a in release.get("assets") or []
            if isinstance(a, dict)
            and a.get("name")
            and isinstance(a.get("browser_download_url"), str)
            and _allowed(a["browser_download_url"])
        },
    }


def check(extensions: Iterable[Installed]) -> list[dict[str, Any]]:
    """For each extension: the version here, the latest released where its manifest says
    it is published, and whether that is newer (``status``, one of :data:`STATUSES`).

    One request a repository. Never raises for a repository that can't be asked: its
    extensions say so (``error``) and the others are still checked.
    """
    asked: dict[tuple[str, str], list[dict[str, Any]] | str] = {}
    rows = []
    for ext in extensions:
        row: dict[str, Any] = {
            "id": ext.id,
            "name": ext.name or ext.id,
            "version": ext.version,
            "repository": ext.repository,
            "status": "",
            "latest": None,
            "newer": False,
            "tag": None,
            "page": None,
            "files": {},
            "error": None,
        }
        rows.append(row)
        if not ext.repository:
            row["status"] = (
                "off" if not ext.enabled else "not_loaded" if ext.error else "no_repository"
            )
            continue
        where = repository_of(ext.repository)
        if where is None:
            row["status"] = "unsupported"
            continue
        key = (where[0].lower(), where[1].lower())
        if key not in asked:
            try:
                asked[key] = _releases(*where)
            except UpdateError as exc:
                asked[key] = message_arg(exc)
        releases = asked[key]
        if isinstance(releases, str):
            row.update(status="error", error=releases)
            continue
        found = _latest(releases, ext.id)
        if found is None:
            row["status"] = "unreleased"
            continue
        row.update(found)
        here = _version_key(ext.version)
        if here is None:
            row["status"] = "unreadable"
            continue
        row["newer"] = (_version_key(found["latest"]) or (0, 0, 0)) > here
        row["status"] = "newer" if row["newer"] else "current"
    return rows
