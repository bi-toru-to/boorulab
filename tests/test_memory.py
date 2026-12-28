"""Tests for the memory budget and adaptive batching.

The build's memory ceiling is a user-facing setting, so both the parsing of a budget
and the feedback loop that keeps to it need to behave predictably.
"""

from __future__ import annotations

import ctypes
import sys
import threading

import pytest

from boorulab.errors import ConfigError
from boorulab.memory import (
    AdaptiveBatch,
    MemoryBudget,
    available_bytes,
    process_rss,
    system_memory,
)


@pytest.mark.parametrize(
    "spec, fraction, absolute",
    [
        ("50%", 0.5, None),
        ("25 %", 0.25, None),
        ("100%", 1.0, None),
        ("4GB", None, 4 * 1024**3),
        ("4 gb", None, 4 * 1024**3),
        ("4.5G", None, int(4.5 * 1024**3)),
        ("512MB", None, 512 * 1024**2),
        (None, 0.5, None),
        ("", 0.5, None),
        (2048, None, 2048),
    ],
)
def test_budget_parsing(spec, fraction, absolute):
    budget = MemoryBudget.parse(spec)
    assert budget.fraction == fraction
    assert budget.absolute == absolute


@pytest.mark.parametrize(
    "bad",
    [
        "0%",
        "150%",
        "abc",
        "12xb",
        "abc%",
        "nan%",
        "inf",
        "infgb",
        "1e999",
        "nan",
        float("inf"),
        float("nan"),
        "-1",
        "-1gb",
        "-0.1gb",
        "-inf",
        -1,
    ],
)
def test_bad_budget_specs_are_a_config_error(bad):
    """What the docstring promises, for infinity and nan too, which int() refuses with an
    OverflowError or a ValueError of its own. A negative amount is a mistake, as a
    negative share is, not a small amount to raise to the floor."""
    with pytest.raises(ConfigError):
        MemoryBudget.parse(bad)


@pytest.mark.parametrize("small", ["0", "0gb", 0, "1"])
def test_a_small_amount_is_raised_to_the_floor(small):
    assert MemoryBudget.parse(small).resolve() == MemoryBudget().floor


def test_absolute_budget_resolves_exactly():
    assert MemoryBudget.parse("4GB").resolve() == 4 * 1024**3


def test_fractional_budget_tracks_available_memory():
    """A percentage means "of what is free now", not "of what is installed".

    A machine with a browser and an IDE open has far less to give than its spec sheet
    suggests, and the figure that matters is what can be taken without swapping.
    """
    half = MemoryBudget(fraction=0.5).resolve()
    quarter = MemoryBudget(fraction=0.25).resolve()
    assert half > quarter
    assert half <= available_bytes()


def test_budget_never_goes_below_its_floor():
    assert MemoryBudget.parse("1").resolve() == MemoryBudget().floor


def test_budget_respects_a_ceiling():
    budget = MemoryBudget(fraction=1.0, ceiling=64 * 1024**2)
    assert budget.resolve() == 64 * 1024**2


def test_describe_mentions_the_basis():
    assert "fixed" in MemoryBudget.parse("2GB").describe()
    assert "available" in MemoryBudget.parse("50%").describe()


def test_system_memory_is_plausible():
    total, avail = system_memory()
    assert total > 0
    assert 0 < avail <= total


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS's own measure")
def test_macos_memory_is_the_footprint_which_counts_compressed_pages():
    """The resident size leaves out what macOS compressed, so a build holding 8.2 GB said it
    held 4.7. The system's own count of a process, from another call, is the same number."""
    import os

    class Usage(ctypes.Structure):  # struct rusage_info_v0
        _fields_ = [
            ("uuid", ctypes.c_uint8 * 16),
            *((f"before{i}", ctypes.c_uint64) for i in range(7)),
            ("phys_footprint", ctypes.c_uint64),
            *((f"after{i}", ctypes.c_uint64) for i in range(2)),
        ]

    usage = Usage()
    held = bytearray(os.urandom(1 << 20)) * 200
    ours = process_rss()
    libproc = ctypes.CDLL("/usr/lib/libproc.dylib")
    assert libproc.proc_pid_rusage(os.getpid(), 0, ctypes.byref(usage)) == 0
    assert ours > len(held) and abs(ours - usage.phys_footprint) < 20_000_000


def test_process_rss_is_reported():
    """Adaptive sizing is useless if the platform will not report a footprint."""
    assert process_rss() > 0


def test_threads_can_read_the_footprint_at_the_same_moment():
    """The app's requests are answered by several threads, and with -v each reads it for the
    log: one that set the Windows call up anew could undo another's, whose request failed."""
    answers: list[int] = []
    failures: list[Exception] = []

    def read() -> None:
        for _ in range(500):
            try:
                answers.append(process_rss())
            except Exception as exc:  # noqa: BLE001 - whatever it is, the request would fail
                failures.append(exc)

    readers = [threading.Thread(target=read) for _ in range(6)]
    before = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)  # the threads take turns far more often than they would
    try:
        for reader in readers:
            reader.start()
        for reader in readers:
            reader.join()
    finally:
        sys.setswitchinterval(before)
    assert not failures, f"{len(failures)} of 3000: {failures[0]}"
    assert len(answers) == 3000 and min(answers) > 0


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own call")
def test_another_librarys_types_do_not_reach_the_footprint():
    """ctypes.windll's functions are one for the whole process: what another library sets
    on them is not to be in the way here."""
    if sys.platform != "win32":  # tells the type checker the rest is Windows only
        return
    process_rss()
    shared = ctypes.windll.kernel32.K32GetProcessMemoryInfo
    before = shared.argtypes
    shared.argtypes = [ctypes.c_char_p]
    try:
        assert process_rss() > 0
        assert shared.argtypes == [ctypes.c_char_p], "nor are its types changed from here"
    finally:
        shared.argtypes = before


class _Sizer(AdaptiveBatch):
    """AdaptiveBatch with both the baseline and later readings under test control.

    The baseline has to be injected, not inherited from the real process: what the
    controller regulates is growth *above* it, so a test that cannot set it is testing
    arithmetic that has nothing to do with the batch.
    """

    def __init__(self, budget, baseline, readings, **kwargs):
        import boorulab.memory as mem

        original = mem.process_rss
        mem.process_rss = lambda: baseline
        try:
            super().__init__(budget, **kwargs)
        finally:
            mem.process_rss = original
        self._readings = list(readings)

    def observe(self):
        import boorulab.memory as mem

        original = mem.process_rss
        mem.process_rss = lambda: self._readings.pop(0) if self._readings else 0
        try:
            return super().observe()
        finally:
            mem.process_rss = original


#: 1 GB of fixed overhead, 2 GB budget -> 1 GB of controllable headroom.
BASE = 1_000_000_000
BUDGET = 2_000_000_000
HEADROOM = BUDGET - BASE


def test_batch_shrinks_when_the_batch_fills_its_headroom():
    sizer = _Sizer(BUDGET, BASE, [BASE + int(HEADROOM * 0.90)], start_rows=100_000)
    rows, note = sizer.observe()
    assert rows == 50_000
    assert "shrank" in note


def test_batch_grows_when_well_under_its_headroom():
    sizer = _Sizer(BUDGET, BASE, [BASE + int(HEADROOM * 0.10)], start_rows=100_000)
    rows, note = sizer.observe()
    assert rows == 150_000
    assert "grew" in note


def test_batch_holds_steady_in_the_middle_band():
    sizer = _Sizer(BUDGET, BASE, [BASE + int(HEADROOM * 0.60)], start_rows=100_000)
    rows, note = sizer.observe()
    assert rows == 100_000
    assert note is None


def test_batch_respects_bounds():
    small = _Sizer(BUDGET, BASE, [BASE + HEADROOM] * 40, start_rows=100_000, minimum=40_000)
    for _ in range(40):
        small.observe()
    assert small.rows == 40_000

    large = _Sizer(BUDGET, BASE, [BASE] * 40, start_rows=100_000, maximum=200_000)
    for _ in range(40):
        large.observe()
    assert large.rows == 200_000


def test_shrinking_is_faster_than_growing():
    """Overshooting the budget costs far more than undershooting it.

    The asymmetry is in the ratio -- halving against growing by half -- so repeated
    oscillation converges downward, which is the safe direction.
    """
    over = _Sizer(BUDGET, BASE, [BASE + HEADROOM], start_rows=100_000)
    under = _Sizer(BUDGET, BASE, [BASE], start_rows=100_000)
    shrunk, _ = over.observe()
    grew, _ = under.observe()
    assert 100_000 / shrunk > grew / 100_000

    both = _Sizer(BUDGET, BASE, [BASE, BASE + HEADROOM], start_rows=100_000)
    both.observe()
    settled, _ = both.observe()
    assert settled < 100_000


def test_peak_is_tracked():
    sizer = _Sizer(BUDGET, BASE, [BASE + 5, BASE + 900, BASE + 3], start_rows=100_000)
    for _ in range(3):
        sizer.observe()
    assert sizer.peak >= BASE + 900


class _BaselineSizer(_Sizer):
    """Alias kept for the regression tests below."""


def test_fixed_overhead_does_not_cause_endless_shrinking():
    """Regression: only the growth above the baseline is controllable.

    An early version regulated total resident memory. Against a 1.63 GB budget with a
    1.39 GB fixed baseline (mostly the 1.6-million-entry tag Enum), it halved the batch
    three times while the reading never moved -- finishing with 195 output parts
    instead of 67 and taking 27% longer, having saved nothing.
    """
    baseline = 1_390_000_000
    budget = 1_630_000_000
    sizer = _BaselineSizer(budget, baseline, [baseline] * 5, start_rows=100_000)

    notes = []
    for _ in range(5):
        rows, note = sizer.observe()
        if note:
            notes.append(note)

    # The batch itself is using no headroom, so it should grow, never shrink.
    assert sizer.rows >= 100_000
    assert not any("shrank" in n for n in notes), notes


def test_budget_below_the_fixed_overhead_says_so_once():
    baseline = 2_000_000_000
    sizer = _BaselineSizer(1_000_000_000, baseline, [baseline] * 4, start_rows=100_000)

    rows, first = sizer.observe()
    assert first is not None and "cannot help" in first
    assert rows == 100_000  # left alone rather than thrashed

    for _ in range(3):
        _, repeat = sizer.observe()
        assert repeat is None, "the warning should not repeat every batch"


def test_batch_growth_is_measured_above_the_baseline():
    baseline = 1_000_000_000
    budget = 2_000_000_000  # 1 GB of headroom
    # Batch is using 900 MB of the 1 GB headroom -> over 85%, so shrink.
    sizer = _BaselineSizer(budget, baseline, [baseline + 900_000_000], start_rows=100_000)
    rows, note = sizer.observe()
    assert rows == 50_000
    assert "shrank" in note


def test_a_batch_is_judged_by_its_peak_not_by_what_is_left_after_it(monkeypatch):
    """By the end of a batch its rows are freed. Judged by what was held then, batches of
    e621's export grew to two million rows, whatever the budget."""
    from boorulab import memory

    held = [BASE]
    monkeypatch.setattr(memory, "process_rss", lambda: held[0])
    sizer = AdaptiveBatch(BUDGET, start_rows=100_000)
    held[0] = BASE + int(HEADROOM * 0.9)
    sizer.sample()
    held[0] = BASE + int(HEADROOM * 0.5)  # a later, smaller moment of the same batch
    sizer.sample()
    held[0] = BASE
    rows, note = sizer.observe()
    assert rows == 50_000 and "shrank" in note
    assert sizer.peak == BASE + int(HEADROOM * 0.9)
    # The next batch starts afresh: the last one's peak is not held against it.
    held[0] = BASE + int(HEADROOM * 0.6)
    assert sizer.observe() == (50_000, None)


def test_reading_a_csv_measures_while_the_rows_are_held(tmp_path, monkeypatch):
    from boorulab import csv_stream

    path = tmp_path / "posts.csv"
    path.write_text("id,name\n" + "".join(f"{i},n{i}\n" for i in range(5)), encoding="utf-8")
    rows_held: list[int] = []
    at_sample: list[int] = []
    build = csv_stream._text_frame
    batches = []

    def text_frame(batch, names):
        batches.append(batch)
        return build(batch, names)

    class Sizer:
        def sample(self):
            at_sample.append(len(batches[-1]))

        def observe(self):
            return 2, None

    monkeypatch.setattr(csv_stream, "_text_frame", text_frame)
    ids = []
    for frame in csv_stream.iter_csv_batches(path, ["id", "name"], batch_rows=2, sizer=Sizer()):
        rows_held.append(len(batches[-1]))
        ids += frame["id"].to_list()
    assert ids == ["0", "1", "2", "3", "4"]
    assert at_sample == [2, 2, 1] and rows_held == [0, 0, 0]


def test_the_build_measures_a_batch_again_once_its_tags_are_read(tmp_path, monkeypatch):
    """Reading the tags can take more than the rows did: each is measured, and before the
    batch is written and freed."""
    from boorulab.db import build_database, posts

    from . import fixtures

    fixtures.write_all(tmp_path / "samples")
    order: list[str] = []
    sample, transform = AdaptiveBatch.sample, posts._transform_batch

    def noted(name, call):
        def run(*args, **kwargs):
            result = call(*args, **kwargs)
            order.append(name)
            return result

        return run

    monkeypatch.setattr(AdaptiveBatch, "sample", noted("sample", sample))
    monkeypatch.setattr(posts, "_transform_batch", noted("tags", transform))
    monkeypatch.setattr(posts._Parts, "write", noted("write", posts._Parts.write))
    build_database(tmp_path)
    assert order == ["sample", "tags", "sample", "write"]


def test_controller_settles_instead_of_oscillating():
    """Regression: memory does not track row count linearly.

    An early version grew back toward a size that had already overshot, producing the
    cycle 150k -> 75k -> 112.5k -> 56.25k on the real export instead of converging.
    Growth is now capped below the smallest size known to be too big.
    """

    # Under 40% of headroom when small, over 85% once the batch grows past ~100k.
    class _Cliff(_Sizer):
        def __init__(self):
            super().__init__(BUDGET, BASE, [], start_rows=100_000)

        def observe(self):
            import boorulab.memory as mem

            reading = BASE + (HEADROOM if self.rows > 100_000 else HEADROOM // 5)
            original = mem.process_rss
            mem.process_rss = lambda: reading
            try:
                return AdaptiveBatch.observe(self)
            finally:
                mem.process_rss = original

    sizer = _Cliff()
    seen = []
    for _ in range(12):
        rows, _ = sizer.observe()
        seen.append(rows)

    # It must stop revisiting the size that overshot.
    assert seen[-4:] == [seen[-1]] * 4, seen
    assert seen[-1] <= 100_000


def test_macos_memory_comes_from_sysctl_and_vm_stat(monkeypatch):
    import subprocess

    from boorulab import memory

    answers = {
        "sysctl": "17179869184\n",
        "vm_stat": (
            "Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
            "Pages free:                               100.\n"
            "Pages active:                             500.\n"
            "Pages inactive:                           200.\n"
            "Pages speculative:                         50.\n"
        ),
    }

    def run(command, **kwargs):
        return subprocess.CompletedProcess(command, 0, stdout=answers[command[0]])

    monkeypatch.setattr(memory.subprocess, "run", run)
    assert memory._mac_memory() == (17179869184, (100 + 200 + 50) * 16384)
