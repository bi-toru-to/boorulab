"""Memory budgeting for the ingest.

The build trades memory for speed: bigger batches mean fewer, larger writes and less
per-batch overhead, but a batch that does not fit pushes the machine into swap, which
is far slower than any batching saving and can make the desktop unusable.

Rather than hardcoding a batch size that is wrong on every machine but one, the caller
states a budget -- "half of what is free", or "4 GB" -- and the ingest sizes itself to
it and then *adapts*, measuring its own footprint during each batch and adjusting. That
way a machine with room finishes faster, and a machine without one still finishes.

No third-party dependency: memory is read through ctypes on Windows and macOS and
``/proc`` on Linux, with a conservative fallback when neither is available.
"""

from __future__ import annotations

import ctypes
import functools
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
import re
import subprocess
import logging
from .errors import ConfigError
from .units import GIB
from .i18n import msg

log = logging.getLogger(__name__)

#: Used when the platform cannot be queried. Deliberately small: guessing low costs
#: some speed, guessing high costs the whole machine.
FALLBACK_AVAILABLE = 2 * GIB


def _windows_memory() -> tuple[int, int] | None:
    if sys.platform != "win32":  # also tells the type checker the rest is Windows only
        return None
    from ctypes import wintypes

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", wintypes.DWORD),
            ("dwMemoryLoad", wintypes.DWORD),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return int(status.ullTotalPhys), int(status.ullAvailPhys)


def _linux_memory() -> tuple[int, int] | None:
    try:
        values: dict[str, int] = {}
        with open("/proc/meminfo", "r", encoding="ascii") as handle:
            for line in handle:
                key, _, rest = line.partition(":")
                parts = rest.split()
                if parts:
                    values[key] = int(parts[0]) * 1024
        total = values.get("MemTotal")
        # MemAvailable accounts for reclaimable cache; MemFree alone understates badly.
        available = values.get("MemAvailable", values.get("MemFree"))
        if total is None or available is None:
            return None
        return total, available
    except (OSError, ValueError):
        return None


def _mac_memory() -> tuple[int, int] | None:
    """macOS has no /proc: the total from sysctl, the available from vm_stat's free,
    inactive and speculative pages."""

    def run(*command: str) -> str:
        return subprocess.run(  # noqa: S603 -- macOS's sysctl and vm_stat, by fixed name
            command, capture_output=True, text=True, encoding="utf-8", timeout=5, check=True
        ).stdout

    total = int(run("sysctl", "-n", "hw.memsize"))
    stats = run("vm_stat")
    found = re.search(r"page size of (\d+) bytes", stats)
    if found is None:
        raise ValueError("vm_stat gave no page size")
    page = int(found.group(1))
    pages = dict(line.split(":", 1) for line in stats.splitlines()[1:] if ":" in line)
    free = sum(
        int(pages.get(name, "0").strip().rstrip(".") or 0)
        for name in ("Pages free", "Pages inactive", "Pages speculative")
    )
    return total, free * page


def system_memory() -> tuple[int, int]:
    """(total, available) physical memory in bytes."""
    probe = {"win32": _windows_memory, "darwin": _mac_memory}.get(sys.platform, _linux_memory)
    try:
        result = probe()
    except (
        OSError,
        ValueError,
        AttributeError,
        subprocess.SubprocessError,
    ) as exc:  # pragma: no cover - platform quirks
        log.debug("the memory probe failed: %s", exc)
        result = None
    if result is None:
        return (FALLBACK_AVAILABLE * 4, FALLBACK_AVAILABLE)
    return result


def available_bytes() -> int:
    return system_memory()[1]


def total_bytes() -> int:
    return system_memory()[0]


@functools.cache
def _windows_rss() -> Callable[[], int]:
    """What reads this process's working set on Windows, made once.

    The call's types name a structure made here. Made anew for each reading, two threads
    reading at the same moment changed each other's, and one of them failed. The libraries
    are opened for this alone: ctypes.windll's are the whole process's, types and all."""
    if sys.platform != "win32":  # also tells the type checker the rest is Windows only
        return lambda: 0
    from ctypes import wintypes

    class COUNTERS(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    # K32GetProcessMemoryInfo lives in kernel32 on modern Windows; the psapi.dll
    # export is a shim that is not always resolvable.
    kernel32 = ctypes.WinDLL("kernel32")
    fn = getattr(kernel32, "K32GetProcessMemoryInfo", None)
    if fn is None:
        try:
            fn = ctypes.WinDLL("psapi").GetProcessMemoryInfo
        except (AttributeError, OSError):  # pragma: no cover
            return lambda: 0
    fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(COUNTERS), wintypes.DWORD]
    fn.restype = wintypes.BOOL
    this_process = kernel32.GetCurrentProcess()

    def read() -> int:
        counters = COUNTERS()
        counters.cb = ctypes.sizeof(COUNTERS)
        if not fn(this_process, ctypes.byref(counters), counters.cb):
            return 0
        return int(counters.WorkingSetSize)

    return read


def process_rss() -> int:
    """The memory this process holds now, in bytes: its working set on Windows, its
    resident size on Linux, its physical footprint on macOS. Zero if unavailable."""
    if sys.platform == "win32":
        return _windows_rss()()

    if sys.platform == "darwin":
        return _mac_rss()

    try:
        with open("/proc/self/statm", "r", encoding="ascii") as handle:
            resident = int(handle.read().split()[1])
        return resident * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError):  # pragma: no cover
        return 0


def _mac_rss() -> int:
    """macOS has no /proc: the physical footprint from Mach's task_info, which is what
    Activity Monitor shows. Not the resident size: macOS compresses pages before it swaps,
    and a compressed page is no longer resident though it still takes memory, so a build
    holding 8.2 GB read as 4.7 GB resident. Where that call is not to be had, the peak
    resident size so far, which getrusage gives in bytes on macOS."""
    if sys.platform != "darwin":  # also tells the type checker the rest is macOS only
        return 0
    import resource

    try:
        import ctypes.util

        class Info(ctypes.Structure):  # struct task_vm_info up to phys_footprint, packed to 4
            _pack_ = 4
            _layout_ = "ms"
            _fields_ = [
                ("virtual_size", ctypes.c_uint64),
                ("region_count", ctypes.c_int32),
                ("page_size", ctypes.c_int32),
                ("resident_size", ctypes.c_uint64),
                ("resident_size_peak", ctypes.c_uint64),
                # device, internal, external and reusable, each with its peak; purgeable
                # (three); compressed, its peak and its lifetime.
                ("between", ctypes.c_uint64 * 14),
                ("phys_footprint", ctypes.c_uint64),
            ]

        libc = ctypes.CDLL(ctypes.util.find_library("c") or "libSystem.dylib")
        task = ctypes.c_uint32.in_dll(libc, "mach_task_self_")
        info = Info()
        count = ctypes.c_uint32(ctypes.sizeof(Info) // 4)
        task_vm_info = 22
        found = libc.task_info(task, task_vm_info, ctypes.byref(info), ctypes.byref(count))
        if found == 0 and info.phys_footprint > 0:  # KERN_SUCCESS
            return int(info.phys_footprint)
    except (OSError, AttributeError, ValueError):  # pragma: no cover - not macOS's libc
        pass
    return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


_UNITS = {"k": 1024, "m": 1024**2, "g": GIB, "t": GIB * 1024}


def _bytes_in(text: str) -> float:
    """The number of bytes ``text`` says, such as ``4.5gb``. A ValueError when it says
    none. ``text`` is lower case, with no spaces."""
    for suffix, scale in _UNITS.items():
        for spelling in (suffix + "b", suffix):
            if text.endswith(spelling):
                return float(text[: -len(spelling)]) * scale
    return float(text)


def _not_an_amount(spec: object) -> ConfigError:
    return ConfigError(
        msg(
            "{value} is not an amount of memory: give a size such as 2GB, or a share such as 50%",
            value=repr(str(spec)),
        )
    )


@dataclass(frozen=True, slots=True)
class MemoryBudget:
    """How much memory a build may use.

    It is either a share of what is free now, or a fixed amount. ``"50%"``, ``"4GB"``
    and ``"4.5 gb"`` are all read.

    The default takes half of what is free, not half of what is installed. A machine
    with a browser and an editor open has far less to give than it has installed, and
    what matters is how much can be taken without swapping.
    """

    fraction: float | None = 0.5
    absolute: int | None = None
    floor: int = 256 * 1024**2
    ceiling: int | None = None

    @classmethod
    def parse(cls, spec: str | int | float | None) -> MemoryBudget:
        """Read a budget from text or a number of bytes. None gives the default.

        For example::

            budget = MemoryBudget.parse("2GB")

        Text that cannot be read as a budget raises a ConfigError, and so does an
        amount below zero, infinity or nan. A small amount, zero included, is raised to
        ``floor`` when the budget is resolved.
        """
        if spec is None:
            return cls()
        if isinstance(spec, (int, float)):
            return cls._amount(spec, spec)

        text = str(spec).strip().lower().replace(" ", "")
        if not text:
            return cls()
        if text.endswith("%"):
            try:
                fraction = float(text[:-1]) / 100.0
            except ValueError:
                fraction = -1.0  # reported below, as a share out of range
            if not 0 < fraction <= 1:
                raise ConfigError(msg("memory percentage must be above 0 and at most 100"))
            return cls(fraction=fraction)
        try:
            number = _bytes_in(text)
        except ValueError:
            raise _not_an_amount(spec) from None
        return cls._amount(number, spec)

    @classmethod
    def _amount(cls, number: float, spec: object) -> MemoryBudget:
        """A budget of ``number`` bytes. ``spec`` is what was given, for the error."""
        # "not >= 0" is true of nan too. Infinity is refused before int() can overflow.
        if not number >= 0 or number == float("inf"):
            raise _not_an_amount(spec)
        return cls(fraction=None, absolute=int(number))

    def resolve(self) -> int:
        """The budget in bytes, given what is free now."""
        if self.absolute is not None:
            budget = self.absolute
        else:
            budget = int(available_bytes() * (self.fraction or 0.5))
        if self.ceiling is not None:
            budget = min(budget, self.ceiling)
        # An explicit ceiling wins over the floor. The floor exists to stop a silly
        # fraction of a nearly-full machine producing an unusable batch size, not to
        # override a caller who deliberately asked for something small.
        floor = self.floor if self.ceiling is None else min(self.floor, self.ceiling)
        return max(budget, floor)

    def describe(self) -> str:
        """The budget as text for a person, such as ``4.00 GB (50% of 8.00 GB
        available)``."""
        resolved = self.resolve()
        if self.absolute is not None:
            return f"{resolved / GIB:.2f} GB (fixed)"
        return (
            f"{resolved / GIB:.2f} GB "
            f"({(self.fraction or 0.5) * 100:.0f}% of "
            f"{available_bytes() / GIB:.2f} GB available)"
        )


class AdaptiveBatch:
    """Chooses a batch size and corrects it from observed memory use.

    Predicting bytes-per-row from a schema is guesswork -- it depends on the data, the
    engine's internals and the thread count. Measuring is not: the most the process held
    during each batch is compared against the budget, and the next batch grows or shrinks
    accordingly. A machine with room converges upward to fewer, larger batches;
    a constrained one converges down instead of dying.

    Shrinking is deliberately more aggressive than growing, because overshooting the
    budget costs far more than undershooting it.
    """

    __slots__ = (
        "budget",
        "rows",
        "minimum",
        "maximum",
        "_baseline",
        "_peak",
        "_batch_peak",
        "_warned",
        "_overshot_at",
    )

    def __init__(
        self,
        budget: int,
        *,
        start_rows: int = 100_000,
        minimum: int = 25_000,
        maximum: int = 2_000_000,
    ) -> None:
        self.budget = budget
        self.rows = max(minimum, min(start_rows, maximum))
        self.minimum = minimum
        self.maximum = maximum
        # Captured after the caller has built its fixed structures (the tag Enum
        # above all), so it represents cost the batch size cannot influence.
        self._baseline = process_rss()
        self._peak = self._baseline
        self._batch_peak = 0  # the most seen since the last observe()
        self._warned = False
        # Smallest batch size known to have overrun the budget. Growth stays
        # strictly below it, so the controller settles instead of rediscovering
        # the same overshoot forever.
        self._overshot_at: int | None = None

    @property
    def peak(self) -> int:
        return self._peak

    @property
    def baseline(self) -> int:
        """Footprint before any batch: interpreter, engine, tag vocabulary."""
        return self._baseline

    def sample(self) -> None:
        """Note the memory held now, while a batch is in memory. Called where a batch is
        at its largest: by the time :meth:`observe` runs it has been freed, and where the
        system takes freed memory back at once, as macOS does, a reading then says next
        to nothing was used. Batches grew to their maximum on it, whatever the budget."""
        self._batch_peak = max(self._batch_peak, process_rss())
        self._peak = max(self._peak, self._batch_peak)

    def observe(self) -> tuple[int, str | None]:
        """After a batch, return the next size, plus any change note, going by the most
        memory held during it: what :meth:`sample` saw, or what is held now if more.

        Regulates the part of the footprint the batch size can actually move, which is
        the growth above the fixed baseline -- the interpreter, the engine runtime, and
        the tag vocabulary, which for the real 1.6-million-tag Enum is over a gigabyte
        on its own.

        Measuring total resident memory instead is a control-loop error, and not a
        theoretical one: an early version did exactly that and, against a 1.63 GB
        budget with a 1.39 GB baseline, halved the batch three times in a row while the
        reading never moved off 1.39 GB. It finished with 195 output parts instead of
        67 and took 27% longer, having saved nothing. If the baseline alone overruns the
        budget, no batch size can help, and saying so is more useful than thrashing.
        """
        current = max(self._batch_peak, process_rss())
        self._batch_peak = 0
        if current > self._peak:
            self._peak = current
        if not current or not self.budget:
            return self.rows, None

        headroom = self.budget - self._baseline
        if headroom < self._baseline * 0.05 or headroom <= 0:
            if not self._warned:
                self._warned = True
                return self.rows, (
                    f"fixed overhead is {self._baseline / GIB:.2f} GB, at or above "
                    f"the {self.budget / GIB:.2f} GB budget; batch size cannot "
                    f"help, so it is being left at {self.rows:,} rows. Raise --memory "
                    f"to give the build room."
                )
            return self.rows, None

        used = max(current - self._baseline, 0) / headroom
        previous = self.rows
        if used > 0.85:
            self._overshot_at = (
                previous if self._overshot_at is None else min(self._overshot_at, previous)
            )
            self.rows = max(self.minimum, self.rows // 2)
        elif used < 0.40:
            # Memory does not track row count linearly, so growing back toward a size
            # that already overshot just re-triggers it: an early version oscillated
            # 150k -> 75k -> 112.5k -> 56.25k instead of settling. Cap growth below
            # the smallest size known to be too big.
            ceiling = self.maximum
            if self._overshot_at is not None:
                ceiling = min(ceiling, max(self.minimum, int(self._overshot_at * 0.9)))
            grown = min(ceiling, int(self.rows * 1.5))
            self.rows = max(self.rows, grown) if grown > self.rows else self.rows

        if self.rows == previous:
            return self.rows, None
        direction = "shrank" if self.rows < previous else "grew"
        return self.rows, (
            f"{direction} batch {previous:,} -> {self.rows:,} rows "
            f"(batch using {(current - self._baseline) / GIB:.2f} GB of "
            f"{headroom / GIB:.2f} GB headroom)"
        )
