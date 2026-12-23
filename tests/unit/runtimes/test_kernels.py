"""The kernels of these tests (`kernels.py`) hold up no test: one that never says what a test waits
for is ended, and the test fails with what it said."""

from __future__ import annotations

import subprocess
import sys

import pytest

from toft.testing import ok

from . import kernels
from .kernels import SLOW_WORKER, Kernel, session

SILENT = [sys.executable, "-c", "import time; time.sleep(300)"]


def test_a_kernel_that_never_halts_is_ended(create, process_watch, monkeypatch):
    create("acme")
    with session() as s:
        ok(s.dispatch("storage.create", scope="raw"))
    kernel = Kernel(process_watch, "echo.stage", scope="raw", halts="unread", worker=SLOW_WORKER)
    monkeypatch.setattr(kernels, "WAIT_S", 3)
    with pytest.raises(AssertionError, match="it was ended after 3 s"):
        kernel.workers()
    assert kernel.said is not None


def test_a_collector_that_never_ends_is_ended(process_watch, monkeypatch):
    real = subprocess.Popen
    monkeypatch.setattr(kernels, "WAIT_S", 1)
    monkeypatch.setattr(kernels.subprocess, "Popen", lambda argv, **how: real(SILENT, **how))
    with pytest.raises(AssertionError, match="it was ended after 1 s"):
        kernels.collector_killed_before("a.txt", process_watch)
