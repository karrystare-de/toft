"""The kernels of these tests (`kernels.py`) hold up no test: one that never says what a test waits
for is ended, and the test fails with what it said."""

from __future__ import annotations

import subprocess
import sys

import pytest

from . import kernels

SILENT = [sys.executable, "-c", "import time; time.sleep(300)"]


@pytest.fixture
def silent(monkeypatch):
    """Each process these tests start says nothing, and never ends by itself."""
    real = subprocess.Popen
    monkeypatch.setattr(kernels, "WAIT_S", 1)
    monkeypatch.setattr(kernels.subprocess, "Popen", lambda argv, **how: real(SILENT, **how))


def test_a_kernel_that_never_halts_is_ended(silent, process_watch):
    kernel = kernels.Kernel(process_watch, "echo.wait", halts="unsent", name="w1")
    with pytest.raises(AssertionError, match="it was ended after 1 s"):
        kernel.workers()
    assert kernel._process.poll() is not None


def test_a_collector_that_never_ends_is_ended(silent, process_watch):
    with pytest.raises(AssertionError, match="it was ended after 1 s"):
        kernels.collector_killed_before("a.txt", process_watch)
