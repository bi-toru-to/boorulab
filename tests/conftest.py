"""Every test runs this tree's BooruLab, in this process and in any it starts.

A subprocess -- ``python -m boorulab``, a recipe run as a script -- imports whichever
BooruLab its Python finds first. Without this, one started outside this folder would test
an installed copy instead (an editable install of another checkout, say) and pass or fail
for that copy's code.

And no command a test runs in this process loads the extensions this computer has. It
would for a person; here they would stay for every test after it, and the filters and
settings those count would not be the ones BooruLab came with. (One run in a process of
its own does load them, and takes them with it.)

Nor does any test reach this computer's keychain, here or in a process it starts.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

ROOT = str(Path(__file__).resolve().parents[1])

os.environ["PYTHONPATH"] = os.pathsep.join(
    [ROOT, *(p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p and p != ROOT)]
)

# Nor does any test reach this computer's keychain, where `keyring` is installed: storing
# a key in the file removes the keychain's copy, as BooruLab does, so a test would delete
# the developer's own keys, or read them first. keyring's "fail" backend is no keychain,
# here and in any process a test starts; a test that needs one sets a stand-in.
os.environ["PYTHON_KEYRING_BACKEND"] = "keyring.backends.fail.Keyring"
try:
    import keyring
    from keyring.backends import fail
except ImportError:  # the keyring extra is not installed: there is no keychain to reach
    pass
else:
    keyring.set_keyring(fail.Keyring())


@pytest.fixture(autouse=True)
def _no_site_is_waiting():
    """No stand-in site has asked for time yet. What one asked for is remembered for the
    whole process, by host and port, and a later test's server may get the same port."""
    from boorulab import site_waits

    site_waits.clear()


@pytest.fixture(scope="session", autouse=True)
def _without_this_computers_extensions():
    """The commands find nothing installed, and have loaded what there is: nothing. A test
    of loading them sets ``cli_app._configured`` to None and names a config folder."""
    from boorulab import cli_app, extensions

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(extensions, "ENTRY_POINT_GROUP", "boorulab.extensions, not in tests")
        patch.setattr(cli_app, "_configured", [])
        yield
