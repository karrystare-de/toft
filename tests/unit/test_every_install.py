"""One command installs toft, and each text that says how names that one. uv removes what a command
leaves out: `uv sync --extra main` in a checkout that has everything takes JupyterLab away."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from toft.core.checkout import SYNC

ROOT = Path(__file__).parents[2]
SAID = re.compile(r"\buv sync(?: --?[a-z-]+(?: [a-z]+)?)*")
# what is said about uv's own command, a project's, or by a doctor of what was installed (its tests
# hold it: tests/unit/notebook/test_drift.py)
NOT_TOFTS = (
    "src/toft/storage/",
    "src/toft/notebook/drift.py",
    "src/toft/console/screens/fixes.py",
)


def texts() -> list[str]:
    listed = subprocess.run(
        ["git", "ls-files", "src", "plugins", "README.md", "docs/developing.md", "run.*"],
        cwd=ROOT,
        capture_output=True,
        encoding="utf-8",
        check=True,
    ).stdout.split()
    kept = [f for f in listed if f.endswith((".py", ".md", ".bat", ".sh")) and "/tests/" not in f]
    return [f for f in kept if not f.startswith(NOT_TOFTS)]


@pytest.mark.parametrize("name", ["README.md", "src/toft/modules.py", "run.bat"])
def test_the_texts_that_are_read_are_those_that_say_how_to_install(name):
    assert name in texts()


def test_each_text_that_says_how_to_install_toft_names_the_one_command():
    other = []
    for name in texts():
        text = re.sub(r"\"\s*\n\s*f?\"", "", (ROOT / name).read_text(encoding="utf-8"))
        other += [
            f"{name}: {said}" for said in SAID.findall(text) if len(said) > 7 and said != SYNC
        ]
    assert other == []
