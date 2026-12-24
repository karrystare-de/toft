"""toft's side of the clipboard (`types/clipboard/system.py`) with a real program at the other
end: `holder.py`'s own code, whose board here is a file of the test's."""

from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from toft.core.errors import HandlerError
from toft.vault import clipboard as clipboards
from toft.vault.clipboard import CopyState
from toft.vault.types.clipboard import holder, system
from toft.vault.types.clipboard.system import SystemClipboard

TEXT = "pä55 wörd-😀\nof two lines"
SCRIPT = """
import importlib.util, os, sys
spec = importlib.util.spec_from_file_location("holder", {holder!r})
holder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(holder)
BOARD, HOW = {board!r}, {how!r}

class Board:
    step_s = 0.02
    wait = staticmethod(holder.time.sleep)

    def open(self):
        if HOW == "silent":
            holder.time.sleep(60)
        if HOW == "dies":
            os._exit(1)
        if HOW == "unusable":
            raise holder.Refused("unusable")

    def put(self, text):
        if HOW == "dies later":
            os._exit(1)
        if HOW in ("busy", "failed"):
            raise holder.Refused(HOW)
        self.text = text
        with open(BOARD, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        if HOW == "slow":
            holder.time.sleep(2)

    def read(self):
        with open(BOARD, encoding="utf-8", newline="") as f:
            return f.read()

    def ours(self):
        if HOW == "killed":
            os._exit(9)
        return self.read() == self.text

    def clear(self):
        if self.read() != self.text:
            return False
        with open(BOARD, "w") as f:
            pass
        return True

sys.exit(holder.main(sys.argv[1:], Board()))
"""


class Machine:
    """A clipboard of the test's own, in the file `board`."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.board = folder / "board.txt"
        self.board.write_text("what was there", encoding="utf-8")
        self.started: list[subprocess.Popen[bytes]] = []

    def clipboard(self, how: str = "", answer_s: float = 20) -> SystemClipboard:
        script = self.folder / f"holder-{how or 'plain'}.py"
        text = SCRIPT.format(holder=holder.__file__, board=str(self.board), how=how)
        script.write_text(text, encoding="utf-8")
        return SystemClipboard(str(script), answer_s)

    def text(self) -> str:
        return self.board.read_bytes().decode()


@pytest.fixture
def machine(tmp_path: Path, monkeypatch) -> Iterator[Machine]:
    machine = Machine(tmp_path)
    real = system.start_script

    def start(script: str, *args: str) -> subprocess.Popen[bytes]:
        machine.started.append(real(script, *args))
        return machine.started[-1]

    monkeypatch.setattr(system, "start_script", start)
    yield machine
    for process in machine.started:
        process.kill()
        process.wait(timeout=20)


def ended(held: system.HeldByProgram) -> CopyState:
    held.process.wait(timeout=20)
    return held.state()


def test_it_is_there_for_its_time_and_then_taken_off(machine: Machine):
    held = machine.clipboard().hold(lambda: TEXT, 2.0)
    assert machine.text() == TEXT
    assert held.state() is CopyState.ON
    assert 0 < held.left_s() <= 2.0
    assert ended(held) is CopyState.CLEARED
    assert (machine.text(), held.left_s()) == ("", 0)


def test_what_somebody_copied_since_stays(machine: Machine):
    held = machine.clipboard().hold(lambda: TEXT, 30.0)
    machine.board.write_text("mine", encoding="utf-8")
    assert ended(held) is CopyState.CHANGED
    assert machine.text() == "mine"


def test_nobody_says_cleared_of_one_that_was_killed(machine: Machine):
    assert ended(machine.clipboard("killed").hold(lambda: TEXT, 30.0)) is CopyState.UNKNOWN


def test_the_secret_is_in_no_argument_and_no_variable(machine: Machine, monkeypatch):
    given: list[object] = []
    real = system.start_script

    def start(*args: str) -> subprocess.Popen[bytes]:
        given.extend(args)
        return real(*args)

    monkeypatch.setattr(system, "start_script", start)
    machine.clipboard().hold(lambda: TEXT, 0.1)
    assert [str(a) for a in given][1:] == ["0.1"]


def never() -> str:
    pytest.fail("the secret was read, and there is nowhere to put it")


@pytest.mark.parametrize("how", ["unusable", "dies"])
def test_the_secret_is_not_read_when_nobody_could_paste_it(machine: Machine, how: str):
    with pytest.raises(HandlerError) as refused:
        machine.clipboard(how).hold(never, 30.0)
    assert refused.value.code == "CLIPBOARD_UNAVAILABLE" and refused.value.hint
    assert machine.text() == "what was there"


def test_one_that_says_nothing_is_ended(machine: Machine):
    with pytest.raises(HandlerError) as refused:
        machine.clipboard("silent", answer_s=1.0).hold(never, 30.0)
    assert refused.value.code == "CLIPBOARD_UNAVAILABLE"
    machine.started[0].wait(timeout=20)


def test_a_program_that_does_not_start(monkeypatch):
    def refuse(*_: str) -> None:
        raise FileNotFoundError(2, "no such file")

    monkeypatch.setattr(system, "start_script", refuse)
    with pytest.raises(HandlerError) as refused:
        SystemClipboard("x.py").hold(never, 30.0)
    assert refused.value.code == "CLIPBOARD_UNAVAILABLE"


@pytest.mark.parametrize(
    ("how", "code"),
    [
        ("busy", "CLIPBOARD_BUSY"),
        ("failed", "CLIPBOARD_FAILED"),
        ("dies later", "CLIPBOARD_FAILED"),
    ],
)
def test_a_clipboard_that_does_not_take_it(machine: Machine, how: str, code: str):
    with pytest.raises(HandlerError) as refused:
        machine.clipboard(how).hold(lambda: TEXT, 30.0)
    assert refused.value.code == code and refused.value.hint
    assert TEXT not in str(refused.value) + refused.value.hint
    machine.started[0].wait(timeout=20)


def test_one_that_answers_late_still_takes_it_off(machine: Machine):
    """toft can't tell whether it is there: it says so, and leaves the program to its work."""
    with pytest.raises(HandlerError) as refused:
        machine.clipboard("slow", answer_s=1.0).hold(lambda: TEXT, 0.1)
    assert refused.value.code == "CLIPBOARD_FAILED"
    assert "can't tell" in str(refused.value)
    machine.started[0].wait(timeout=20)
    assert machine.text() == ""


def test_a_secret_that_can_not_be_read_leaves_the_clipboard_alone(machine: Machine):
    def gone() -> str:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        machine.clipboard().hold(gone, 30.0)
    assert machine.started[0].wait(timeout=20) == holder.NOTHING_COPIED
    assert machine.text() == "what was there"


def test_the_holder_needs_the_standard_library_alone():
    """It is started with `-I -S`, in which toft can't be imported."""
    code = f"import runpy; runpy.run_path({holder.__file__!r}, run_name='no main')"
    done = subprocess.run([sys.executable, "-I", "-S", "-c", code], capture_output=True, timeout=60)
    assert done.returncode == 0, done.stderr


def test_the_last_copy_can_be_told_while_it_waits(machine: Machine):
    clipboard = machine.clipboard()
    began = time.monotonic()
    copy = clipboards.copy(clipboard, lambda: TEXT, tenant="t", profile="erp", field="secret")
    assert time.monotonic() - began < 15, "copying waits for the thirty seconds"
    latest = clipboards.latest(clipboard)
    assert latest is copy and latest.held.state() is CopyState.ON
    assert TEXT not in repr(latest)


def test_no_test_reaches_the_owners_clipboard(tmp_path: Path):
    """The suite's guard (root `conftest.py`). The program named here does not exist: without
    the guard, nothing could start."""
    script = tmp_path / "clipboard" / "holder.py"
    with pytest.raises(pytest.fail.Exception, match="real clipboard"):
        SystemClipboard(str(script)).hold(never, 30.0)
    assert Path(SystemClipboard().script).parts[-2:] == script.parts[-2:]
