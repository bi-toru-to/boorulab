"""Updating BooruLab: which release is the latest, and for the Windows portable zip, getting
it ready to put in place.

Nothing here runs unless asked: no check at start-up, nothing sent but the request for the
latest release, to GitHub. The portable zip updates in two halves, because a running
Python can't replace itself:

1. :func:`stage` downloads the latest portable zip and the release's ``SHA256SUMS``,
   checks the zip against them, and unpacks it into ``.update/new`` inside the portable
   folder -- refusing any entry that would land outside it. Nothing of the running copy
   changes.
2. ``update.bat`` (:data:`UPDATE_BAT`), once BooruLab is closed, swaps the folder's
   ``python`` and its start and update files for the new ones, checks that the new one
   runs, and puts the old one back if it doesn't -- or, where something holds its files,
   says that it couldn't, where the old one is kept and how to put it back. What
   BooruLab keeps -- settings, keys, collections, databases -- is not in that folder,
   and nothing of it is touched.

An install through pipx, uv or a clone updates as the README's Upgrading says;
:func:`check` tells it so.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterator

from ._version import __version__
from .errors import BooruLabError, ConfigError
from .events import NEVER_CANCELLED, Cancellation, Cancelled
from .i18n import msg

__all__ = [
    "ASSET",
    "Release",
    "check",
    "latest_release",
    "portable_root",
    "stage",
    "staged",
]

#: Where the latest release is asked for. ``BOORULAB_UPDATE_URL`` points elsewhere -- a
#: fork's releases, or a test's server.
RELEASES = "https://api.github.com/repos/bi-toru-to/boorulab/releases/latest"
#: The portable zip's name in every release: the same each time, so a link to the latest
#: one never changes.
ASSET = "boorulab-windows-portable.zip"
SUMS = "SHA256SUMS"
#: The most a download may be: the zip is about 100 MB.
MAX_BYTES = 1 << 30
#: Inside the portable folder: what an update is staged in, and its parts.
STAGING = ".update"
#: The files update.bat puts in place beside ``python``.
TOP_FILES = ("start.bat", "update.bat", "LICENSE", "NOTICE", "THIRD-PARTY-NOTICES.txt")
_TIMEOUT = 30
#: What a clone installed with pipx or uv runs, in its folder, to update: one line to
#: get the code, then one for pipx and one for uv. The README's Upgrading says the same.
#: pipx's is ``reinstall``, which builds a new environment from the folder it came from:
#: ``install --force`` runs the old one's Python, which pipx refuses where another account
#: can change it (python.org's Python on a Mac).
OTHER_COMMANDS = (
    "git pull",
    "pipx reinstall boorulab",
    'uv tool install --reinstall ".[images,keyring]"',
)
_VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


class UpdateError(BooruLabError):
    """An update that couldn't be checked, fetched or trusted; nothing was changed."""


@dataclass(frozen=True)
class Release:
    """The latest release: its version, its page, and where its portable zip and
    checksums are."""

    version: str
    page: str
    zip_url: str | None
    sums_url: str | None


def _source() -> str:
    return os.environ.get("BOORULAB_UPDATE_URL") or RELEASES


def _version_key(text: str) -> tuple[int, int, int] | None:
    found = _VERSION.match(text.strip())
    return tuple(int(p) for p in found.groups()) if found else None  # type: ignore[return-value]


#: The hosts a release and its files come from: GitHub's API, its release pages, and where
#: it redirects a release's files to. Anything else is refused, redirects included.
HOSTS = frozenset(
    {
        "api.github.com",
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    }
)
#: Plain http to this computer: a test's stand-in for GitHub.
_LOCAL = frozenset({"127.0.0.1", "localhost"})


def _allowed(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    return (parts.scheme == "https" and host in HOSTS) or (
        parts.scheme == "http" and host in _LOCAL
    )


def _refuse(url: str) -> UpdateError:
    return UpdateError(
        msg("refused to download from {url}: only GitHub's own addresses, over https", url=url)
    )


class _Redirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to a host :data:`HOSTS` allows."""

    def redirect_request(  # noqa: PLR0913 -- urllib's own signature
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg_: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        if not _allowed(newurl):
            raise _refuse(newurl)
        return super().redirect_request(req, fp, code, msg_, headers, newurl)


@contextmanager
def _reaching(url: str) -> Iterator[None]:
    """What goes wrong on the way to ``url`` -- while it is asked, or while its answer is
    read -- as an :class:`UpdateError` that names it."""
    try:
        yield
    except (OSError, http.client.HTTPException) as exc:
        raise UpdateError(msg("couldn't reach {url}: {error}", url=url, error=exc)) from None


def _open(url: str, *, missing: str | None = None) -> Any:
    """``url`` opened for reading: GitHub's own hosts over https (:data:`HOSTS`), or http
    to this computer (a test's server); a redirect elsewhere is refused too. ``missing``
    is what to say when GitHub has nothing at ``url``."""
    if not _allowed(url):
        raise _refuse(url)
    request = urllib.request.Request(  # noqa: S310 -- an allowed host, checked above
        url, headers={"User-Agent": f"BooruLab/{__version__}", "Accept": "*/*"}
    )
    opener = urllib.request.build_opener(_Redirects)
    with _reaching(url):
        try:
            return opener.open(request, timeout=_TIMEOUT)
        except urllib.error.HTTPError as exc:
            if exc.code == 404 and url == _source():
                raise UpdateError(msg("no release is published yet")) from None
            if exc.code == 404 and missing is not None:
                raise UpdateError(missing) from None
            raise


def _read(url: str, most: int, *, missing: str | None = None) -> bytes:
    """What :func:`_open` finds at ``url``, to its end or ``most`` bytes of it."""
    with _reaching(url), _open(url, missing=missing) as reply:
        return reply.read(most)


def latest_release() -> Release:
    """The latest release, as its page says."""
    data = json.loads(_read(_source(), 1 << 20))
    version = str(data.get("tag_name", "")).lstrip("v")
    if _version_key(version) is None:
        raise UpdateError(msg("the latest release has no version BooruLab can read"))
    assets = {a.get("name"): a.get("browser_download_url") for a in data.get("assets") or []}
    return Release(version, str(data.get("html_url", "")), assets.get(ASSET), assets.get(SUMS))


def portable_root(executable: str | None = None) -> Path | None:
    """The portable folder this BooruLab runs from -- its Python in ``python`` beside
    ``start.bat`` -- or None for any other install."""
    exe = Path(executable or sys.executable).resolve()
    root = exe.parent.parent
    if exe.parent.name.lower() == "python" and (root / "start.bat").is_file():
        return root
    return None


def check() -> dict[str, Any]:
    """This version, the latest, and how this install updates: ``portable`` with
    ``update.bat`` beside it, else by its installer."""
    found = latest_release()
    newer = (_version_key(found.version) or (0, 0, 0)) > (_version_key(__version__) or (0, 0, 0))
    root = portable_root()
    return {
        "current": __version__,
        "latest": found.version,
        "newer": newer,
        "page": found.page,
        "portable": root is not None,
        "folder": str(root) if root else None,
        "staged": staged(root) if root else None,
        "can_update": bool(newer and root and found.zip_url and found.sums_url),
        "commands": [] if root else list(OTHER_COMMANDS),
    }


def staged(root: Path) -> str | None:
    """The version an update waiting in ``root`` would put in place, or None."""
    ready = root / STAGING / "ready.json"
    try:
        return str(json.loads(ready.read_text(encoding="utf-8"))["version"])
    except (OSError, ValueError, KeyError):
        return None


def stage(
    root: Path | None = None,
    *,
    progress: Callable[[int, int | None], None] | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
) -> dict[str, Any]:
    """Download the latest portable zip, check it against the release's ``SHA256SUMS``
    and unpack it into ``<root>/.update/new``, for ``update.bat`` to put in place.
    Changes nothing of the running copy; an UpdateError if anything is wrong."""
    root = root or portable_root()
    if root is None:
        raise ConfigError(
            msg("this BooruLab isn't the portable zip; update it as the README's Upgrading says"),
            field_path=("portable",),
        )
    found = latest_release()
    if not (found.zip_url and found.sums_url):
        raise UpdateError(
            msg("the latest release, {version}, has no portable zip", version=found.version)
        )
    area = root / STAGING
    shutil.rmtree(area, ignore_errors=True)
    area.mkdir(parents=True)
    try:
        sums = _read(found.sums_url, 1 << 20).decode("utf-8", "replace")
        wanted = _sum_of(sums, ASSET)
        archive = area / ASSET
        digest = _download(found.zip_url, archive, progress, cancel)
        if digest != wanted:
            raise UpdateError(
                msg(
                    "the downloaded zip isn't the one the release lists (SHA-256 {got}, not {wanted}); nothing was changed",
                    got=digest,
                    wanted=wanted,
                )
            )
        new = area / "new"
        _unpack(archive, new)
        archive.unlink()
        (area / "ready.json").write_text(
            json.dumps({"version": found.version, "from": __version__}), encoding="utf-8"
        )
    except BaseException:
        shutil.rmtree(area, ignore_errors=True)
        raise
    return {"version": found.version, "folder": str(root), "staged": str(new)}


def _sum_of(sums: str, name: str) -> str:
    for line in sums.splitlines():
        parts = line.strip().split()
        if (
            len(parts) == 2
            and parts[1].lstrip("*") == name
            and re.fullmatch(r"[0-9a-f]{64}", parts[0].lower())
        ):
            return parts[0].lower()
    raise UpdateError(msg("the release's {sums} doesn't list {name}", sums=SUMS, name=name))


def _download(
    url: str,
    target: Path,
    progress: Callable[[int, int | None], None] | None,
    cancel: Cancellation,
) -> str:
    """``url`` into ``target``, its SHA-256 as it comes."""
    digest = hashlib.sha256()
    done = 0
    with _open(url) as reply, open(target, "wb") as out:
        length = reply.headers.get("Content-Length")
        total = int(length) if length and length.isdigit() else None
        if total and total > MAX_BYTES:
            raise UpdateError(msg("the release's zip is larger than BooruLab expects"))
        while True:
            with _reaching(url):  # not the writing: a full disk isn't GitHub's doing
                chunk = reply.read(1 << 20)
            if not chunk:
                break
            if cancel.is_cancelled:
                raise Cancelled()
            done += len(chunk)
            if done > MAX_BYTES:
                raise UpdateError(msg("the release's zip is larger than BooruLab expects"))
            digest.update(chunk)
            out.write(chunk)
            if progress is not None:
                progress(done, total)
    return digest.hexdigest()


def _unpack(archive: Path, into: Path) -> None:
    """The zip's one top folder's contents into ``into``: every entry checked to stay
    inside, and the result checked to be a portable BooruLab."""
    with zipfile.ZipFile(archive) as zipped:
        names = [n for n in zipped.namelist() if n and not n.endswith("/")]
        tops = {PurePosixPath(n).parts[0] for n in names}
        if len(tops) != 1:
            raise UpdateError(msg("the zip isn't one folder, as a portable BooruLab is"))
        into.mkdir(parents=True)
        base = into.resolve()
        for name in names:
            parts = PurePosixPath(name).parts[1:]
            if not parts or any(p in ("", "..") or ":" in p or "\\" in p for p in parts):
                raise UpdateError(msg("the zip holds a path outside its folder: {name}", name=name))
            target = into.joinpath(*parts)
            if not target.resolve().is_relative_to(base):
                raise UpdateError(msg("the zip holds a path outside its folder: {name}", name=name))
            target.parent.mkdir(parents=True, exist_ok=True)
            with zipped.open(name) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
    for need in ("python/python.exe", "start.bat", "update.bat"):
        if not (into / need).is_file():
            raise UpdateError(msg("the zip has no {name}: not a portable BooruLab", name=need))


#: The portable zip's update.bat, written by scripts/build_portable.py. It runs from a
#: copy in %TEMP% -- cmd reads a .bat as it goes, and this one replaces itself -- waits
#: for BooruLab to close (its Python can't move while running), swaps the folder's
#: ``python`` and top files for the staged ones, checks the new Python runs BooruLab, and
#: puts the old one back if it doesn't. No ``%VAR%`` stands inside a bracketed block
#: unquoted: cmd puts the value in before it reads the line, and a ``)`` in a path (a
#: temporary folder, "BooruLab (2)") would end the block. ``--staged`` skips the download (the app did it);
#: ``--restart`` starts BooruLab again afterwards.
UPDATE_BAT = r"""@echo off
rem BooruLab, portable: update this folder to the latest release.
rem Your settings, keys, collections and databases are elsewhere and are not touched.
setlocal
if /i "%~1"=="--from-temp" goto run
copy /y "%~f0" "%TEMP%\boorulab-update.bat" >nul
if errorlevel 1 goto nocopy
"%TEMP%\boorulab-update.bat" --from-temp "%~dp0." %*

:nocopy
echo Could not copy the updater to "%TEMP%".
pause
exit /b 1

:run
set "ROOT=%~f2"
set "STAGED="
set "RESTART="
if /i "%~3"=="--staged" set "STAGED=1"
if /i "%~4"=="--staged" set "STAGED=1"
if /i "%~3"=="--restart" set "RESTART=1"
if /i "%~4"=="--restart" set "RESTART=1"
set "NEW=%ROOT%\.update\new"
set "OLD=%ROOT%\.update\old"
if defined STAGED goto staged
echo Getting the latest BooruLab...
"%ROOT%\python\python.exe" -m boorulab update --stage || goto failed
:staged
if not exist "%ROOT%\.update\ready.json" (echo Nothing to update: no new version is waiting. & goto end)
if not exist "%NEW%\python\python.exe" (echo Nothing to update: no new version is waiting. & goto end)
echo Waiting for BooruLab to close...
if exist "%OLD%" rmdir /s /q "%OLD%"
mkdir "%OLD%"
set /a TRIES=0
:wait
move "%ROOT%\python" "%OLD%\python" >nul 2>&1
if not errorlevel 1 goto swap
set /a TRIES+=1
if %TRIES% geq 60 goto busy
ping -n 2 127.0.0.1 >nul
goto wait

:swap
move "%NEW%\python" "%ROOT%\python" >nul || goto rollback
for %%F in (@TOP_FILES@) do (
  if exist "%ROOT%\%%F" copy /y "%ROOT%\%%F" "%OLD%\%%F" >nul
  if exist "%NEW%\%%F" copy /y "%NEW%\%%F" "%ROOT%\%%F" >nul
)
if exist "%NEW%\licenses" (
  if exist "%ROOT%\licenses" move "%ROOT%\licenses" "%OLD%\licenses" >nul
  move "%NEW%\licenses" "%ROOT%\licenses" >nul
)
"%ROOT%\python\python.exe" -c "import boorulab" || goto rollback
rmdir /s /q "%ROOT%\.update"
echo BooruLab is up to date.
if defined RESTART start "BooruLab" "%ROOT%\start.bat"
goto end

:rollback
echo The new version didn't start; putting the one you had back.
set "BACK=1"
if exist "%ROOT%\python" rmdir /s /q "%ROOT%\python"
if exist "%ROOT%\python" goto stuck
move "%OLD%\python" "%ROOT%\python" >nul
if errorlevel 1 goto stuck
for %%F in (@TOP_FILES@) do (
  if exist "%OLD%\%%F" copy /y "%OLD%\%%F" "%ROOT%\%%F" >nul || set "BACK="
)
if exist "%OLD%\licenses" (
  if exist "%ROOT%\licenses" rmdir /s /q "%ROOT%\licenses"
  move "%OLD%\licenses" "%ROOT%\licenses" >nul || set "BACK="
)
if not defined BACK goto stuck
if defined RESTART start "BooruLab" "%ROOT%\start.bat"
goto failed

:stuck
echo.
echo The version you had could not be put back: something is using its files.
echo BooruLab may not start from this folder as it is.
echo The version you had is kept in "%OLD%".
echo To put it back yourself: close anything that has this folder open, then move the
echo "python" folder and the files from there into "%ROOT%",
echo replacing what is there. Or unpack the portable zip over this folder again.
echo Your settings, keys, collections and databases are elsewhere and are not touched.
pause
(goto) 2>nul & del "%~f0" & exit /b 2

:busy
rmdir "%OLD%" 2>nul
echo BooruLab is still running. Close its window, then run update.bat again.
goto failed

:failed
echo Nothing else was changed.
if not defined RESTART pause
(goto) 2>nul & del "%~f0" & exit /b 1

:end
if not defined RESTART pause
(goto) 2>nul & del "%~f0" & exit /b 0
"""
UPDATE_BAT = UPDATE_BAT.replace("@TOP_FILES@", " ".join(TOP_FILES))


def _cmd() -> str:
    """Windows' own cmd.exe, by its full path: never one a folder on PATH puts first."""
    return os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "cmd.exe")


def finish(root: Path, *, restart: bool = True) -> None:
    """Start ``update.bat`` for an update already staged, in a window of its own that
    outlives this process: it waits for BooruLab to close, then puts the update in place
    (and with ``restart`` starts it again)."""
    import subprocess

    if staged(root) is None:
        raise ConfigError(msg("no update is waiting; download it first"), field_path=("staged",))
    bat = root / "update.bat"
    if not bat.is_file():
        raise ConfigError(msg("this portable folder has no update.bat"), field_path=("portable",))
    flags = ["--staged", *(["--restart"] if restart else [])]
    # Detached from this process's console, and `start` gives update.bat a window of its
    # own: that is what lets it outlive the app. Not a new process group as well:
    # Windows turns Ctrl+C off in one and in everything it starts, so Ctrl+C would no
    # longer stop the BooruLab that update.bat starts again.
    subprocess.Popen(  # noqa: S603 -- the folder's own update.bat, no input from a page
        [_cmd(), "/c", "start", "BooruLab update", str(bat), *flags],
        cwd=str(root),
        creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
        close_fds=True,
    )
