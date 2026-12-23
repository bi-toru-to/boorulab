"""Look for secrets in the repository: keys, tokens, passwords and private keys in the
tracked files and, with ``--history``, in every line any commit on any branch added, and
files whose names say they hold secrets. Prints where, the rule, and the first four
characters of a value -- never a value itself. Exits 1 on any finding. Run by CI.

    python scripts/secret_scan.py [--history] [--exact FILE]

``--exact FILE`` also searches for the secret-looking values in FILE -- a developer's own
test keys, such as ``samples/keys.txt`` (which git ignores) -- reporting only how many were
found where. A line that holds a pattern on purpose (a test's made-up key) says so with
``secret-scan: allow`` on it.
"""

from __future__ import annotations

import argparse
import math
import re
import subprocess
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

RULES = [
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("AWS access key", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})\b")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("API secret key", re.compile(r"\bsk-(ant-)?[A-Za-z0-9_\-]{20,}\b")),
    ("credentials in a URL", re.compile(r"https?://[^/\s:@'\"]+:[^@/\s'\"]{3,}@[^\s'\"]+")),
    (
        "key in a query",
        re.compile(r"[?&](api_key|apikey|token|password|login_key)=([A-Za-z0-9_\-]{12,})"),
    ),
    (
        "key assignment",
        re.compile(
            r"(?i)\b(api[_-]?key|apikey|secret|token|passw(or)?d|auth)\w*['\"]?\s*[:=]\s*['\"]"
            r"([A-Za-z0-9_\-+/=]{16,})['\"]"
        ),
    ),
]
#: Values the two loose rules let through: placeholders, and anything too regular to be
#: a key.
_PLACEHOLDER = re.compile(
    r"(?i)(x{6,}|0{8,}|example|placeholder|your[_-]?|dummy|fake|test|"
    r"sentinel|redacted|changeme|<|\{)"
)
_LOOSE = ("key assignment", "key in a query")
SENSITIVE_NAME = re.compile(
    r"(?i)(^|/)(keys?\.txt|\.env(\..*)?|credentials?(\.json|\.txt|\.toml)?|"
    r"secrets?\.(json|txt|toml|ya?ml)|.*\.pem|id_rsa.*|.*\.p12|.*\.pfx|"
    r"token\.txt)$"
)
ALLOW = "secret-scan: allow"


def _entropy(text: str) -> float:
    counts = Counter(text)
    return -sum(c / len(text) * math.log2(c / len(text)) for c in counts.values())


def scan_line(line: str) -> list[tuple[str, str]]:
    """The (rule, masked value) of every secret-looking thing in ``line``."""
    if ALLOW in line:
        return []
    found = []
    for rule, pattern in RULES:
        for match in pattern.finditer(line):
            value = match.group(match.lastindex) if match.lastindex else match.group(0)
            if rule in _LOOSE and (_PLACEHOLDER.search(value) or _entropy(value) < 3.0):
                continue
            found.append((rule, value[:4] + "****"))
    return found


#: A key-like value: 16 or more letters, digits, ``_`` or ``-``.
_OWN_VALUE = re.compile(r"[A-Za-z0-9_\-]{16,}")


def own_values(text: str) -> set[str]:
    """The secret-looking values in a file of one's own keys, whatever its lines look
    like (``NAME=value``, ``host(/path?api_key=K&login=L)``): each run of 16 or more
    letters, digits, ``_`` or ``-`` holding both a letter and a digit. A host name or a
    login has neither the length nor the digits. The private project's export check
    (``check_public.py``) imports this, so the two never disagree on what a key is."""
    return {
        value
        for value in _OWN_VALUE.findall(text)
        if re.search(r"[0-9]", value) and re.search(r"[A-Za-z]", value)
    }


def _git(*args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(ROOT), "--no-optional-locks", *args], capture_output=True, check=True
    )
    return done.stdout.decode("utf-8", "replace")


def tracked() -> dict[str, str]:
    """Every tracked text file at the working tree, by its path."""
    out = {}
    for name in filter(None, _git("ls-files", "-z").split("\0")):
        try:
            out[name] = (ROOT / name).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):  # a binary file, or one deleted since
            continue
    return out


def added_lines() -> list[tuple[str, str]]:
    """Every line any commit on any branch added, labelled by commit and file."""
    lines, commit, current = [], "", ""
    log = _git(
        "log", "-p", "--all", "--full-history", "--no-color", "--no-ext-diff", "--format=commit %H"
    )
    for line in log.splitlines():
        if line.startswith("commit "):
            commit = line[7:15]
        elif line.startswith("+++ b/"):
            current = line[6:]
        elif line.startswith("+") and not line.startswith("+++"):
            lines.append((f"{commit}:{current}", line[1:]))
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--history", action="store_true", help="also every line every commit on every branch added"
    )
    parser.add_argument("--exact", type=Path, help="a file of your own keys to look for")
    parser.add_argument(
        "--root",
        type=Path,
        help="the repository to scan (default: BooruLab's, this script's own); the "
        "extensions' CI scans theirs with BooruLab's copy of this script",
    )
    args = parser.parse_args(argv)
    if args.root is not None:
        global ROOT  # one repository a run, chosen before anything is read
        ROOT = args.root.resolve()
    findings = []
    files = tracked()
    for name, text in files.items():
        for number, line in enumerate(text.splitlines(), 1):
            findings += [f"{name}:{number} [{rule}] {masked}" for rule, masked in scan_line(line)]
    findings += [
        f"{name} [a file named like a secret]" for name in files if SENSITIVE_NAME.search(name)
    ]
    history: list[tuple[str, str]] = []
    if args.history:
        history = added_lines()
        seen = set()
        for label, line in history:
            for rule, masked in scan_line(line):
                if (label, rule, masked) not in seen:
                    seen.add((label, rule, masked))
                    findings.append(f"{label} [{rule}] {masked} (history)")
        names = set(_git("log", "--all", "--name-only", "--format=").splitlines())
        findings += [
            f"{n} [a file named like a secret] (history)"
            for n in sorted(names)
            if n and SENSITIVE_NAME.search(n) and n not in files
        ]
    if args.exact is not None:
        values = own_values(args.exact.read_text(encoding="utf-8", errors="replace"))
        for i, value in enumerate(sorted(values), 1):
            where = [n for n, t in files.items() if value in t]
            where += sorted({label for label, line in history if value in line})
            if where:
                findings.append(f"your value #{i} (length {len(value)}) is in {where[:5]}")
        print(f"looked for {len(values)} of your own values (not shown)")
    for finding in findings:
        print(finding)
    scope = "the tracked files and their history" if args.history else "the tracked files"
    print(
        f"{len(findings)} possible secret(s) in {scope} ({len(files)} files"
        + (f", {len(history)} added lines" if args.history else "")
        + ")"
    )
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
