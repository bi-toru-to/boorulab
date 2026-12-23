"""The repository's secret scan (``scripts/secret_scan.py``), which CI runs. The made-up
secrets here are put together at run time, so this file itself holds none to find."""

from __future__ import annotations

import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import secret_scan  # noqa: E402


def test_secrets_are_found_and_never_shown():
    token = "gh" + "p_" + "Zq8" * 13
    key = "Kd8" + "fQ2pX9mWl3Rt7Yb1"
    for line in (
        f'GITHUB = "{token}"',
        f'api_key = "{key}"',
        "https://user:" + "hunter2x@example.org/",
        "-----BEGIN " + "RSA PRIVATE KEY-----",
    ):
        found = secret_scan.scan_line(line)
        assert found, line
        assert all(masked.endswith("****") and len(masked) == 8 for _, masked in found)
        assert token not in str(found) and key not in str(found)


def test_placeholders_and_marked_lines_pass():
    assert secret_scan.scan_line('api_key = "your-api-key-goes-here"') == []
    assert secret_scan.scan_line('api_key = "aaaaaaaaaaaaaaaaaaaa"') == []  # too regular
    key = "Kd8" + "fQ2pX9mWl3Rt7Yb1"
    assert secret_scan.scan_line(f'api_key = "{key}"  # secret-scan: allow') == []


def test_ones_own_keys_are_read_whatever_the_lines_look_like():
    """samples/keys.txt holds whole request URLs, not NAME=value lines: every key in
    either shape is found, and a host or a login isn't taken for one."""
    first = "Kd8" + "fQ2pX9mWl3Rt7Yb1"
    second = "zZ4" + "mN7qR2tW9yB3cE5h"
    text = (
        f"example.net(/posts.json?api_key={first}&login=someone)\n"
        f"EXAMPLE_API_KEY={second}\n"
        "booru.example.org(&user_id=12345)\n"
    )
    assert secret_scan.own_values(text) == {first, second}


def test_files_named_like_secrets():
    for name in ("samples/keys.txt", ".env", "deploy/id_rsa", "credentials.toml"):
        assert secret_scan.SENSITIVE_NAME.search(name), name
    assert not secret_scan.SENSITIVE_NAME.search("boorulab/credentials.py")


def test_the_repository_holds_none():
    assert secret_scan.main([]) == 0
