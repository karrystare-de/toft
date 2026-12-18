"""The suite's guard (root `conftest.py`): no test starts the owner's real VS Code, through
`toft.core.jupyter.launch` or by spawning a `code` command, while a test's own fake runs.

Each `code` here is a path that does not exist: without the guard, nothing could start."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from toft.core import jupyter


def test_the_real_vs_code_launcher_fails_the_test(tmp_path):
    with pytest.raises(pytest.fail.Exception, match="VS Code"):
        jupyter.launch([str(tmp_path / "code.cmd"), "."], cwd=tmp_path)


@pytest.mark.parametrize("name", ["code", "code.cmd", "Code.exe"])
def test_spawning_a_code_command_fails_the_test(tmp_path, name):
    with pytest.raises(pytest.fail.Exception, match="VS Code"):
        subprocess.run([str(tmp_path / "bin" / name), "."], check=False)
    with pytest.raises(pytest.fail.Exception, match="VS Code"):
        subprocess.Popen(str(tmp_path / "bin" / name))


def test_a_test_s_own_fake_launcher_still_runs(monkeypatch, tmp_path):
    launched: list[list[str]] = []

    def fake(argv: list[str], *, cwd: Path, env=None) -> int:
        launched.append(argv)
        return 0

    monkeypatch.setattr(jupyter, "launch", fake)
    assert jupyter.launch(["code", "."], cwd=tmp_path) == 0 and launched == [["code", "."]]


def test_every_other_program_still_runs():
    done = subprocess.run([sys.executable, "-c", "print('ran')"], capture_output=True, text=True)
    assert done.returncode == 0 and done.stdout.strip() == "ran"
