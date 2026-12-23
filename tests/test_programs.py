"""Other programs are the user's choice: on PATH, or named by an environment variable
(:mod:`boorulab.programs`) -- never by a saved setting."""

from __future__ import annotations

import sys

import pytest

from boorulab.errors import ConfigError
from boorulab.programs import find_program, no_chosen_program, program_variable


def test_the_variable_names_the_program_else_path(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("BOORULAB_FFMPEG", raising=False)
    assert find_program("ffmpeg") is None
    monkeypatch.setenv("BOORULAB_FFMPEG", sys.executable)
    assert find_program("ffmpeg") is not None
    monkeypatch.setenv("BOORULAB_FFMPEG", str(tmp_path / "missing.exe"))
    assert find_program("ffmpeg") is None


def test_saved_options_never_name_a_program():
    assert no_chosen_program({"ffmpeg": "FFmpeg.exe", "crf": 1}, "ffmpeg") == {"crf": 1}
    assert no_chosen_program({"crf": 1}, "ffmpeg") == {"crf": 1}
    with pytest.raises(ConfigError, match="BOORULAB_FFPROBE") as chosen:
        no_chosen_program({"ffprobe": "/tmp/x"}, "ffmpeg", "ffprobe")
    assert chosen.value.field_path == ("ffprobe",)


def test_only_plain_program_names():
    assert program_variable("ffprobe") == "BOORULAB_FFPROBE"
    with pytest.raises(ValueError):
        program_variable("../x")
