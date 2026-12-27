"""A test that never ends is ended itself and named, so that a run on CI says which one it was
and does the others, instead of standing still until its runner is taken away."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[3]

TESTS = """
import threading

def test_before(): pass

def test_waits_for_nobody():
    threading.Event().wait()

def test_after(): pass
"""


def test_a_test_that_stands_still_is_ended_and_named(tmp_path: Path) -> None:
    (tmp_path / "test_some.py").write_text(TESTS, encoding="utf-8")
    ini = [
        "-c",
        str(ROOT / "pyproject.toml"),
        "--rootdir",
        str(tmp_path),
        "-o",
        "faulthandler_timeout=4",
    ]
    run = subprocess.run(
        [sys.executable, "-m", "pytest", *ini, "-n", "1", "-p", "no:cacheprovider", "test_some.py"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert "crashed while running 'test_some.py::test_waits_for_nobody'" in run.stdout, run.stdout
    assert "1 failed, 2 passed" in run.stdout
    assert "in test_waits_for_nobody" in run.stderr  # where it stood


def test_the_limit_is_far_above_any_test_and_below_the_runners(pytestconfig) -> None:
    assert float(pytestconfig.getini("faulthandler_timeout")) == 180
