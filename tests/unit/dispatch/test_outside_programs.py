"""The computer's programs as toft finds them and runs them to their end, real ones
(`sys.executable`, which in this repository's venv is the Windows venv launcher), and a test's in
their place (`toft.testing.FakePrograms`). What storage makes of what one prints, and Ctrl-C at each
moment of a start, are in `tests/unit/storage/`."""

from __future__ import annotations

import contextlib
import gc
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from toft.dispatch import outside_programs
from toft.testing import FakePrograms

from ..conftest import PARENT, WAIT_S, ticks_after

# -- the computer's own --------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["uv", "git", "code"])
def test_a_program_is_the_one_on_path_or_none(tmp_path, monkeypatch, name):
    program = tmp_path / (name + (".cmd" if os.name == "nt" else ""))
    program.touch(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    found = outside_programs.current().find(name)
    assert found is not None and Path(found).samefile(program)
    monkeypatch.setenv("PATH", "")
    assert outside_programs.current().find(name) is None


def test_an_end_that_comes_before_the_program_started_ends_it(tmp_path):
    """A cancel may come at any moment: whoever waits is told how to end it first."""

    @contextlib.contextmanager
    def cancelled(end: Callable[[], None]) -> Iterator[None]:
        end()
        yield

    waits = [sys.executable, "-I", "-c", "import time; time.sleep(30)"]
    given = {"cwd": tmp_path, "env": dict(os.environ), "read": lambda stream: stream.read()}
    assert outside_programs.current().run(waits, **given, waits_for=cancelled) != 0


def test_a_question_is_answered_as_it_was_printed_or_takes_too_long():
    """Byte for byte: a file's text is not toft's to change. Nothing given is the end at once."""
    asks = "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read() + b'.'); sys.exit(4)"
    argv, env = [sys.executable, "-I", "-c", asks], dict(os.environ)
    for given in (b"", b"a\r\nb\xff\n"):
        done = outside_programs.current().ask(argv, env=env, given=given, timeout=60)
        assert (done.returncode, done.stdout) == (4, given + b".")
    with pytest.raises(subprocess.TimeoutExpired):
        waits = [sys.executable, "-I", "-c", "import time; time.sleep(30)"]
        outside_programs.current().ask(waits, env=env, timeout=0.2)


# -- with what it starts ------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="Windows has job objects")
def test_a_program_runs_nothing_before_it_is_in_its_job(monkeypatch):
    """What it started before would be in no job, and outlive a cancel."""
    let_run = outside_programs.job_objects.run
    held: list[int] = []
    monkeypatch.setattr(outside_programs.job_objects, "run", held.append)
    process = outside_programs.Together().start([sys.executable, "-I", "-c", "pass"])
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            process.wait(1)
        let_run(held[0])
        assert process.wait(WAIT_S) == 0
    finally:
        process.kill()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows has job objects")
def test_a_program_that_can_not_be_let_run_is_no_process_left(monkeypatch):
    started = []
    popen = subprocess.Popen

    def starts(*args: Any, **options: Any) -> Any:
        started.append(popen(*args, **options))
        return started[0]

    def refuses(process: int) -> None:
        raise OSError("Windows refused")

    monkeypatch.setattr(outside_programs.subprocess, "Popen", starts)
    monkeypatch.setattr(outside_programs.job_objects, "run", refuses)
    with pytest.raises(OSError, match="refused"):
        outside_programs.Together().start([sys.executable, "-I", "-c", "pass"])
    assert started[0].wait(WAIT_S) != 0


# starts `LEFT` with the flags it is given, and ends at once
LEAVES = """
import subprocess, sys
flags = int(sys.argv[1])
nothing = subprocess.DEVNULL
subprocess.Popen([sys.executable, "-I", "-c", sys.argv[2], sys.argv[3]], stdin=nothing,
                 stdout=nothing, stderr=nothing, creationflags=flags)
"""
LEFT = """
import sys, time
from pathlib import Path
folder, until = Path(sys.argv[1]), time.monotonic() + 60
while not (folder / "asks").exists() and time.monotonic() < until:
    time.sleep(0.02)
(folder / "answer").write_text("here")
"""


@pytest.mark.skipif(sys.platform != "win32", reason="Windows has job objects")
@pytest.mark.parametrize("flag", ["", "CREATE_BREAKAWAY_FROM_JOB"])
def test_what_a_program_leaves_running_goes_on_as_in_a_terminal(tmp_path, flag):
    """A server a task started, say; and one that asks to leave the job object may."""
    base = getattr(sys, "_base_executable", sys.executable)  # a venv's one has a job of its own
    flags = str(getattr(subprocess, flag) if flag else 0)
    program = outside_programs.Together()
    process = program.start([base, "-I", "-c", LEAVES, flags, LEFT, str(tmp_path)])
    assert process.wait(WAIT_S) == 0
    del program, process  # and the handle of its job object
    gc.collect()
    (tmp_path / "asks").touch()
    until = time.monotonic() + WAIT_S
    while not (tmp_path / "answer").exists():
        assert time.monotonic() < until, "it ended with the program"
        time.sleep(0.02)


# a stand-in for main: runs PARENT as a program of a project, says what it printed, and is gone
# without warning once it is told to be
RUNS = """
import os, signal, sys
from toft.dispatch import outside_programs
program = outside_programs.Together()
process = program.start([sys.executable, "-I", "-c", sys.argv[1]], stdout=-1)
print(process.stdout.readline().decode().strip(), flush=True)
sys.stdin.readline()
os.kill(os.getpid(), signal.SIGTERM)
"""


@pytest.mark.skipif(sys.platform != "win32", reason="Windows has job objects")
def test_a_program_ends_with_a_main_that_is_killed(tmp_path, process_watch):
    """A kernel that crashes, say. History says that its call was interrupted, and to run it again:
    the program must not still be at it, with no window to see it in."""
    main = subprocess.Popen(
        [sys.executable, "-c", RUNS, PARENT],
        cwd=tmp_path, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    )  # fmt: skip
    try:
        assert main.stdout is not None
        watches = [process_watch(int(pid)) for pid in main.stdout.readline().split()]
        ticks_after(tmp_path)
        assert [w.gone_within(0) for w in watches] == [False, False]
        main.communicate(b"now\n", timeout=WAIT_S)
        assert main.returncode != 0
        assert [w.gone_within(WAIT_S) for w in watches] == [True, True]
    finally:
        main.kill()


def test_a_program_that_was_to_end_before_it_started_ends():
    program = outside_programs.Together()
    program.end()
    process = program.start([sys.executable, "-I", "-c", "import time; time.sleep(600)"])
    try:
        assert process.wait(WAIT_S) != 0
    finally:
        process.kill()


# -- a test's ------------------------------------------------------------------------------------


def test_what_a_test_says_nothing_of_fails_it_when_no_real_ones_were_given(tmp_path):
    fake = FakePrograms(uv="C:/uv.exe", git=None)
    assert fake.find("uv") == "C:/uv.exe" and fake.find("git") is None
    with pytest.raises(AssertionError, match="code"):
        fake.find("code")
    with pytest.raises(AssertionError, match="uv"):
        fake.run(["uv", "sync"], cwd=tmp_path, env={}, read=lambda stream: None)
    with pytest.raises(AssertionError, match="git"):
        fake.ask(["git", "status"], env={}, timeout=1)


def test_a_wait_that_does_not_say_what_a_cancel_may_end_fails_the_test(tmp_path):
    """Else `keeps` would be None, as for a program that can be ended."""
    fake = FakePrograms()
    fake.runs = lambda run: 0
    given = {"cwd": tmp_path, "env": {}, "read": lambda stream: None}
    with pytest.raises(AttributeError, match="keywords"):
        fake.run(["uv"], **given, waits_for=lambda end: contextlib.nullcontext())
