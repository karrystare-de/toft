"""The command a hint gives to run a kit without toft works as it is written: pasted into each
shell, from a folder that is not the checkout's."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from .toolkit_helpers import error, make_kit

pytestmark = pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv on PATH")

SHELLS = {
    "sh": ["-c"],
    "pwsh": ["-NoProfile", "-NonInteractive", "-Command"],
    "powershell": ["-NoProfile", "-NonInteractive", "-Command"],
}
MAIN = """
import pathlib, sys
print("standalone", pathlib.Path(__file__).name, pathlib.Path.cwd().name, sys.argv[1:])
"""


@pytest.fixture(params=["my kits", "a $HOME & more"])
def kits(request, tmp_path) -> Path:
    """The checkout, in a folder whose name a shell reads something into."""
    return tmp_path / request.param


@pytest.mark.parametrize("shell", SHELLS)
def test_a_hints_command_runs_from_another_folder(kits, start, tmp_path, shell):
    program = shutil.which(shell)
    if program is None:
        pytest.skip(f"there is no {shell} here")
    make_kit(kits, "later", MAIN, interface=None)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    hint = error(start().dispatch("toolkit.later"), "KIT_NOT_READY").hint
    command = hint.removeprefix("Run it standalone: ")
    assert command != hint

    env = {k: v for k, v in os.environ.items() if not k.startswith(("TOFT_", "UV_", "VIRTUAL"))}
    env |= {
        "UV_OFFLINE": "1",
        "UV_PYTHON": sys.executable,
        "UV_PYTHON_DOWNLOADS": "never",
        "UV_CACHE_DIR": str(tmp_path / "uv"),
    }
    done = subprocess.run(
        [program, *SHELLS[shell], command],
        cwd=elsewhere,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "standalone later.py elsewhere ['--help']"
