"""Nothing outside code builds on disappears unannounced: every Python name, operation and
its arguments, agent tool and its arguments, command and flag, and the extension API's
version and registries that ``tests/contracts.json`` records are still there.

A new name is free. One removed or renamed is a breaking change: note it in the
CHANGELOG under the version that makes it, then record the surfaces again
(``python tests/contracts.py --write``) -- see CONTRIBUTING, "Compatibility".
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def test_no_public_name_has_gone(tmp_path):
    env = {**os.environ, "BOORULAB_CONFIG_DIR": str(tmp_path / "config")}
    done = subprocess.run(
        [sys.executable, str(HERE / "contracts.py")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        env=env,
        cwd=HERE.parent,
    )
    now = json.loads(done.stdout)
    recorded = json.loads((HERE / "contracts.json").read_text(encoding="utf-8"))
    gone = []
    for surface, names in recorded.items():
        for name, inner in names.items():
            if name not in now.get(surface, {}):
                gone.append(f"{surface}: {name}")
                continue
            gone += [
                f"{surface}: {name} {item}" for item in inner if item not in now[surface][name]
            ]
    assert gone == [], "removed or renamed -- a breaking change: " + "; ".join(gone)
