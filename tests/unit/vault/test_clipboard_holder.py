"""The program that keeps a secret on the clipboard (`types/clipboard/holder.py`), against
stand-ins of each system's clipboard. Nothing here reaches this machine's own: `FakeWin` does
what Windows' documentation says of the calls, `FakePasteboard` what Apple's does, `FakeTk` what
Tk's does. That the calls are right on a real machine only a person's own try can tell (the
vault's README, "Copy without showing")."""

from __future__ import annotations

import io
import json
import re
import subprocess
import sys
from collections.abc import Callable
from typing import Any

import pytest

from toft.vault.types.clipboard import holder
from toft.vault.types.clipboard.holder import (
    CHANGED,
    CLEARED,
    LEFT,
    NOTHING_COPIED,
    OURS,
    UNSURE,
    WINDOWS_MARKS,
    Holder,
    LinuxBoard,
    MacBoard,
    Refused,
    WindowsBoard,
    hold,
)

TEXT = "pä55 wörd-😀"
CF_UNICODETEXT = 13


class Clock:
    """A clock that stands still until somebody waits; `slept(s)` is a machine that slept."""

    def __init__(self) -> None:
        self.wall, self.steady = 1_000_000.0, 50.0

    def time(self) -> float:
        return self.wall

    def monotonic(self) -> float:
        return self.steady

    def sleep(self, seconds: float) -> None:
        self.wall += seconds
        self.steady += seconds

    def slept(self, seconds: float) -> None:
        self.wall += seconds


class Fake:
    """A board that is only a text."""

    step_s = 1.0

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.text: str | None = None
        self.refuses: dict[str, list[str]] = {}
        self.at: Callable[[], None] = lambda: None

    def _may(self, what: str) -> None:
        if self.refuses.get(what):
            raise Refused(self.refuses[what].pop(0))

    def open(self) -> None:
        self._may("open")

    def put(self, text: str) -> None:
        self._may("put")
        self.text = text

    def ours(self) -> bool:
        return self.text == TEXT

    def clear(self) -> bool:
        self._may("clear")
        if self.text != TEXT:
            return False
        self.text = None
        return True

    def wait(self, seconds: float) -> None:
        self.clock.sleep(seconds)
        self.at()


def run(board: Any, clock: Clock, sent: bytes | None = None, seconds: float = 30) -> Any:
    data = TEXT.encode()
    stdin = io.BytesIO(b"%d\n%b" % (len(data), data) if sent is None else sent)
    stdout = io.BytesIO()
    code = Holder(board, stdin, stdout, clock).run(seconds)
    return code, stdout.getvalue().decode().split()


# -- the text's thirty seconds ----------------------------------------------------------------


def test_it_says_ready_then_copied_then_takes_it_off_in_time():
    clock = Clock()
    board = Fake(clock)
    began = clock.monotonic()
    assert run(board, clock) == (CLEARED, ["ready", "copied"])
    assert board.text is None
    assert clock.monotonic() - began == 30


def test_what_was_copied_meanwhile_is_left_alone_and_it_ends_at_once():
    clock = Clock()
    board = Fake(clock)
    began = clock.monotonic()

    def copies() -> None:
        if clock.monotonic() - began >= 5:
            board.text = "mine"

    board.at = copies
    assert run(board, clock)[0] == CHANGED
    assert board.text == "mine"
    assert clock.monotonic() - began < 7


def test_what_was_copied_in_the_last_moment_is_left_alone_too():
    """Nobody saw it before the time was up: taking it off tells."""
    clock = Clock()
    board = Fake(clock)
    board.text = "mine"
    board.ours = lambda: True  # type: ignore[method-assign]
    assert hold(board, 30, clock) == CHANGED
    assert board.text == "mine"


def test_a_machine_that_slept_finds_the_time_up():
    clock = Clock()
    board = Fake(clock)
    began = clock.monotonic()
    board.at = lambda: clock.slept(3600)
    assert run(board, clock)[0] == CLEARED
    assert clock.monotonic() - began <= 1


def test_a_clock_set_back_does_not_make_it_stay():
    clock = Clock()
    board = Fake(clock)
    began = clock.monotonic()
    board.at = lambda: clock.slept(-3600)
    assert run(board, clock)[0] == CLEARED
    assert clock.monotonic() - began == 30


def test_it_goes_on_trying_while_another_program_is_in_the_way():
    clock = Clock()
    board = Fake(clock)
    board.refuses["clear"] = ["busy"] * 5
    assert run(board, clock)[0] == CLEARED
    assert board.text is None


def test_it_says_when_it_could_not_take_it_off():
    clock = Clock()
    board = Fake(clock)
    board.refuses["clear"] = ["busy"] * 1000
    assert run(board, clock)[0] == LEFT


def test_nobody_listening_any_more_is_no_reason_to_leave_it_there():
    """`toft vault copy` was stopped after it had sent the secret."""

    class Gone(io.BytesIO):
        def write(self, data: Any) -> int:
            raise BrokenPipeError

    clock = Clock()
    board = Fake(clock)
    data = TEXT.encode()
    stdin = io.BytesIO(b"%d\n%b" % (len(data), data))
    assert Holder(board, stdin, Gone(), clock).run(30) == CLEARED
    assert board.text is None


# -- what it refuses --------------------------------------------------------------------------


@pytest.mark.parametrize("sent", [b"", b"12\n", b"12\nhalf", b"x\nhalf", b"\n"])
def test_a_text_that_did_not_come_whole_is_never_copied(sent: bytes):
    clock = Clock()
    board = Fake(clock)
    assert run(board, clock, sent) == (NOTHING_COPIED, ["ready"])
    assert board.text is None


@pytest.mark.parametrize(
    ("what", "word", "said"),
    [
        ("open", "unusable", ["unusable"]),
        ("put", "busy", ["ready", "busy"]),
        ("put", "failed", ["ready", "failed"]),
    ],
)
def test_a_refusal_is_one_word(what: str, word: str, said: list[str]):
    clock = Clock()
    board = Fake(clock)
    board.refuses[what] = [word]
    assert run(board, clock) == (NOTHING_COPIED, said)


def test_one_that_can_not_tell_says_so_and_goes_on_trying_to_take_it_off():
    clock = Clock()
    board = Fake(clock)

    def put(text: str) -> None:
        board.text = text
        raise Refused(UNSURE)

    board.put = put  # type: ignore[method-assign]
    board.refuses["clear"] = ["busy"] * 3
    assert run(board, clock) == (CLEARED, ["ready", "unsure"])
    assert board.text is None


# -- Windows ----------------------------------------------------------------------------------


class FakeWin:
    """Windows' clipboard as its documentation has it: it is filled only while it is open, by
    the window that emptied it."""

    def __init__(self) -> None:
        self.formats: dict[str, int] = {}
        self.on: dict[int, bytes] = {}
        self.order: list[int] = []
        self.opened: int | str | None = None
        self.owner: int | None = None
        self.windows: set[int] = set()
        self.screen = True
        self.busy = 0  # how many times another program has it open
        self.refused: int | None = None  # a format Windows does not take
        self.empties = True
        self.log: list[str] = []

    def has_screen(self) -> bool:
        return self.screen

    def window(self) -> int:
        self.windows.add(7)
        return 7

    def destroy(self, window: int) -> None:
        assert self.opened is None, "destroyed while its clipboard is open"
        self.windows.remove(window)

    def open(self, window: int | None) -> bool:
        assert self.opened is None
        if self.busy:
            self.busy -= 1
            return False
        self.opened = window or "nobody"
        self.log.append("open")
        return True

    def close(self) -> None:
        assert self.opened is not None
        self.opened = None
        self.log.append("close")

    def empty(self) -> bool:
        assert self.opened is not None
        if not self.empties:
            return False
        self.on, self.order = {}, []
        self.owner = self.opened if isinstance(self.opened, int) else None
        return True

    def format(self, name: str) -> int:
        return self.formats.setdefault(name, 0xC000 + len(self.formats))

    def has(self, format: int) -> bool:
        return format in self.on

    def set(self, format: int, data: bytes) -> bool:
        assert self.opened is not None
        if self.owner is None or format == self.refused:
            return False
        self.on[format] = data
        self.order.append(format)
        return True

    def get(self, format: int) -> bytes | None:
        assert self.opened is not None
        found = self.on.get(format)
        return None if found is None else found + b"\0" * 8  # Windows rounds a size up

    def text(self) -> str | None:
        found = self.on.get(CF_UNICODETEXT)
        return None if found is None else found.decode("utf-16-le").split("\0")[0]

    def someone_copies(self, text: str) -> None:
        self.on = {CF_UNICODETEXT: (text + "\0").encode("utf-16-le")}


@pytest.fixture
def win() -> FakeWin:
    return FakeWin()


def on_windows(win: FakeWin, clock: Clock) -> WindowsBoard:
    return WindowsBoard(win, clock.sleep)


def test_windows_gets_the_text_with_every_mark_while_it_is_open_once(win: FakeWin):
    clock = Clock()
    on_windows(win, clock).put(TEXT)
    assert win.text() == TEXT
    assert set(WINDOWS_MARKS) >= {
        "ExcludeClipboardContentFromMonitorProcessing",
        "CanIncludeInClipboardHistory",
        "CanUploadToCloudClipboard",
    }
    for name in WINDOWS_MARKS:
        assert win.on[win.formats[name]] == b"\0\0\0\0", name  # a DWORD of 0: no
    assert win.order[-1] == CF_UNICODETEXT  # nobody sees the text before its marks
    assert win.log == ["open", "close"]
    assert win.windows == set()  # none is left: who empties the clipboard would wait for it


def test_windows_takes_it_off_when_nothing_else_was_copied(win: FakeWin):
    clock = Clock()
    assert run(on_windows(win, clock), clock) == (CLEARED, ["ready", "copied"])
    assert win.on == {}
    assert win.opened is None


def test_windows_leaves_what_somebody_copied(win: FakeWin):
    clock = Clock()
    board = on_windows(win, clock)
    board.put(TEXT)
    win.someone_copies("mine")
    assert not board.ours()
    assert board.clear() is False
    assert win.text() == "mine"


def test_windows_leaves_a_second_copy_to_its_own_holder(win: FakeWin):
    clock = Clock()
    first, second = on_windows(win, clock), on_windows(win, clock)
    first.put("the first")
    second.put("the second")
    assert first.clear() is False
    assert win.text() == "the second"
    assert second.clear() is True


@pytest.mark.parametrize("mark", [*WINDOWS_MARKS, OURS, None])
def test_windows_has_nothing_when_one_part_is_refused(win: FakeWin, mark: str | None):
    """A text without its marks would stay in the clipboard's history."""
    win.refused = CF_UNICODETEXT if mark is None else win.format(mark)
    with pytest.raises(Refused, match="failed"):
        on_windows(win, Clock()).put(TEXT)
    assert win.on == {}
    assert win.opened is None and win.windows == set()


def test_windows_has_nothing_when_a_call_breaks_half_way(win: FakeWin, monkeypatch):
    real = win.set

    def breaks(format: int, data: bytes) -> bool:
        real(format, data)
        if format == CF_UNICODETEXT:
            raise OSError
        return True

    monkeypatch.setattr(win, "set", breaks)
    with pytest.raises(OSError):
        on_windows(win, Clock()).put(TEXT)
    assert win.on == {} and win.opened is None


def test_windows_waits_a_moment_for_a_program_that_has_it_open(win: FakeWin):
    win.busy = 3
    on_windows(win, Clock()).put(TEXT)
    assert win.text() == TEXT


def test_windows_is_busy_when_that_program_keeps_it(win: FakeWin):
    win.someone_copies("mine")
    win.busy = 10_000
    clock = Clock()
    assert run(on_windows(win, clock), clock) == (NOTHING_COPIED, ["ready", "busy"])
    assert win.text() == "mine" and win.windows == set()


def test_windows_without_a_screen_is_no_place_to_copy_to(win: FakeWin):
    win.screen = False
    clock = Clock()
    assert run(on_windows(win, clock), clock) == (NOTHING_COPIED, ["unusable"])


def test_windows_that_does_not_empty_it_is_asked_again(win: FakeWin):
    clock = Clock()
    board = on_windows(win, clock)
    board.put(TEXT)
    win.empties = False
    with pytest.raises(Refused, match="busy"):
        board.clear()
    assert win.opened is None
    assert hold(board, 30, clock) == LEFT  # never that it was taken off
    win.empties = True
    assert board.clear() is True


def test_windows_never_gets_half_a_text(win: FakeWin):
    win.someone_copies("mine")
    with pytest.raises(Refused, match="failed"):
        on_windows(win, Clock()).put("before\0after")  # Windows ends a text at the first zero
    assert win.text() == "mine"


class RecordingUser32:
    """user32 as `Win32` calls it, each clipboard call answered here and kept."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.answers: dict[str, Any] = {}

    def __getattr__(self, name: str) -> Any:
        def call(*args: Any) -> Any:
            self.calls.append((name, *args))
            answer = self.answers.get(name, 1)
            return answer(*args) if callable(answer) else answer

        setattr(self, name, call)  # one function a name, which takes argtypes and restype
        return call


class CountingKernel32:
    """The real kernel32, with what `GlobalFree` was given."""

    def __init__(self, real: Any) -> None:
        self.real = real
        self.freed: list[int] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(self.real, name)

    def GlobalFree(self, memory: int) -> Any:
        self.freed.append(memory)
        return self.real.GlobalFree(memory)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' memory calls")
def test_the_memory_windows_gets_holds_the_data_and_is_freed_by_its_owner():
    """`Win32` against the real kernel32 and a user32 that never reaches the clipboard."""
    user32 = RecordingUser32()
    win = holder.Win32(user32)
    win.kernel32 = kernel32 = CountingKernel32(win.kernel32)
    assert win.set(CF_UNICODETEXT, b"abc\0")
    name, format, memory = user32.calls[-1]
    assert (name, format) == ("SetClipboardData", CF_UNICODETEXT)
    user32.answers["GetClipboardData"] = memory
    assert (win.get(CF_UNICODETEXT) or b"")[:4] == b"abc\0"
    assert kernel32.freed == []  # it is Windows' now
    kernel32.GlobalFree(memory)
    user32.answers["SetClipboardData"] = 0  # refused: it is still toft's
    assert not win.set(CF_UNICODETEXT, b"abc\0")
    assert kernel32.freed == [memory, user32.calls[-1][2]]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' user32")
def test_windows_has_every_call_by_its_name():
    """Finding each function in the real user32 calls none of them."""
    holder.Win32()


@pytest.fixture
def user32() -> RecordingUser32:
    if sys.platform != "win32":
        pytest.skip("Windows' calls")
    return RecordingUser32()


@pytest.mark.parametrize(
    ("answers", "flags", "screen"),
    [(1, 0x0001, True), (1, 0x0000, False), (1, 0x0002, False), (0, 0x0001, False)],
)
def test_windows_tells_a_station_with_a_screen(
    user32: RecordingUser32, answers: int, flags: int, screen: bool
):
    """WSF_VISIBLE of the third of USEROBJECTFLAGS, and only when Windows filled it in."""

    def tell(station: int, what: int, into: Any, size: int, needed: Any) -> int:
        assert (station, what, size) == (77, 1, 12)
        into[2] = flags
        return answers

    user32.answers |= {"GetProcessWindowStation": 77, "GetUserObjectInformationW": tell}
    assert holder.Win32(user32).has_screen() is screen


@pytest.mark.parametrize(
    ("call", "name", "given"),
    [
        (lambda win: win.open(7), "OpenClipboard", (7,)),
        (lambda win: win.empty(), "EmptyClipboard", ()),
        (lambda win: win.has(13), "IsClipboardFormatAvailable", (13,)),
    ],
)
def test_windows_no_is_no(user32: RecordingUser32, call: Any, name: str, given: tuple[int, ...]):
    win = holder.Win32(user32)
    assert call(win) is True
    user32.answers[name] = 0
    assert call(win) is False
    assert user32.calls == [(name, *given)] * 2


def test_windows_makes_a_window_that_nobody_sees_and_no_other_program_hears(
    user32: RecordingUser32,
):
    win = holder.Win32(user32)
    user32.answers["CreateWindowExW"] = 4711
    assert win.window() == 4711
    name, _, of_class, *_, parent, _, _, _ = user32.calls[-1]
    assert (name, of_class, parent) == ("CreateWindowExW", "STATIC", -3)  # HWND_MESSAGE
    win.destroy(4711)
    assert user32.calls[-1] == ("DestroyWindow", 4711)


def test_windows_handles_are_as_wide_as_a_pointer(user32: RecordingUser32):
    """ctypes takes an int for 32 bits unless it is told: half a handle is another's, or none."""
    import ctypes
    from ctypes import wintypes

    holder.Win32(user32)
    wide = ctypes.sizeof(ctypes.c_void_p)
    for name in (
        "CreateWindowExW", "GetClipboardData", "SetClipboardData", "GetProcessWindowStation",
    ):  # fmt: skip
        assert ctypes.sizeof(getattr(user32, name).restype) == wide, name
    takes = {"OpenClipboard": 0, "DestroyWindow": 0, "SetClipboardData": 1, "CreateWindowExW": 8}
    for name, at in takes.items():
        assert ctypes.sizeof(getattr(user32, name).argtypes[at]) == wide, name
    assert user32.RegisterClipboardFormatW.argtypes == [wintypes.LPCWSTR]


# -- macOS ------------------------------------------------------------------------------------


class FakePasteboard:
    """`osascript` for the three scripts `MacBoard` runs: it does what each one says, line by
    line, to a pasteboard that counts its changes."""

    def __init__(self) -> None:
        self.count = 41
        self.types: dict[str, str] = {"public.utf8-plain-text": "what was there"}
        self.here_only = False
        self.refused: str | None = None
        self.works = True
        self.late: int | None = None  # what puts a text is ended after so many of its steps
        self.after: Callable[[], None] = lambda: None  # what happens once it was

    def run(self, script: str) -> str | None:
        if not self.works:
            return None
        assert "ObjC.import('AppKit');" in script
        if "prepareForNewContentsWithOptions(1)" in script:
            said = self._put(script)
            if self.late is not None:
                self.after()
                return None
            return said
        if "clearContents" in script:
            return self._clear(script)
        return f"count {self.count}"

    def _put(self, script: str) -> str | None:
        given = {
            name: json.loads(value)
            for name, value in re.findall(r"^const (text|mark) = (.*);$", script, re.M)
        }
        sets = re.findall(r"setStringForType\((.*?), (.*?)\)", script)
        steps = [None, *((given.get(v, ""), given.get(k, k.strip("'"))) for v, k in sets)]
        for step in steps[: self.late]:
            if step is None:
                self.count += 1
                self.types, self.here_only = {}, True
            elif step[1] == self.refused:
                if "if (!kept) board.clearContents;" in script:
                    self._empty()
                return "failed"
            else:
                self.types[step[1]] = step[0]
        return f"copied {self.count}"

    def _clear(self, script: str) -> str:
        found = re.search(r"^const \[count, before, mark\] = (.*);$", script, re.M)
        count, before, mark = json.loads(found[1])  # type: ignore[index]
        now = str(self.count)
        if now == count if count else mark in self.types:
            self._empty()
            return "cleared"
        return "untouched" if now == before else "changed"

    def _empty(self) -> None:
        self.count += 1
        self.types = {}

    def someone_copies(self, text: str) -> None:
        self.count += 1
        self.types, self.here_only = {"public.utf8-plain-text": text}, False


def test_macos_keeps_it_on_this_mac_and_marks_it_a_secret():
    pasteboard, clock = FakePasteboard(), Clock()
    board = MacBoard(pasteboard.run, clock.sleep)
    board.put(TEXT)
    assert pasteboard.types == {
        board.mark: "",
        "org.nspasteboard.ConcealedType": "",
        "org.nspasteboard.TransientType": "",
        "public.utf8-plain-text": TEXT,
    }
    assert list(pasteboard.types)[-1] == "public.utf8-plain-text"
    assert pasteboard.here_only


def test_macos_takes_it_off_or_leaves_what_somebody_copied():
    pasteboard, clock = FakePasteboard(), Clock()
    assert run(MacBoard(pasteboard.run, clock.sleep), clock) == (CLEARED, ["ready", "copied"])
    assert pasteboard.types == {}
    board = MacBoard(pasteboard.run, clock.sleep)
    board.put(TEXT)
    pasteboard.someone_copies("mine")
    assert not board.ours()
    assert board.clear() is False
    assert pasteboard.types == {"public.utf8-plain-text": "mine"}


def test_macos_that_does_not_answer():
    pasteboard, clock = FakePasteboard(), Clock()
    pasteboard.works = False
    board = MacBoard(pasteboard.run, clock.sleep)
    assert run(board, clock) == (NOTHING_COPIED, ["unusable"])
    assert board.ours()  # not told: only taking it off tells
    with pytest.raises(Refused, match="busy"):
        board.clear()


def test_macos_has_nothing_when_one_part_is_refused():
    pasteboard, clock = FakePasteboard(), Clock()
    pasteboard.refused = "org.nspasteboard.TransientType"
    assert run(MacBoard(pasteboard.run, clock.sleep), clock)[1] == ["ready", "failed"]
    assert pasteboard.types == {}


STEPS = 5  # of what puts a text there: its own beginning, the three marks and the text


@pytest.mark.parametrize("late", range(STEPS + 1))
def test_macos_that_was_ended_as_it_put_the_text_there_has_it_taken_off(late: int):
    """`osascript` gets ten seconds. It may have done all of it, or some, and nobody was told."""
    pasteboard, clock = FakePasteboard(), Clock()
    pasteboard.late = late
    said = run(MacBoard(pasteboard.run, clock.sleep), clock)
    assert TEXT not in pasteboard.types.values()
    if late == 1:  # emptied for the text, and no mark of toft's there yet: whose it is, who knows
        assert said == (CHANGED, ["ready", "unsure"])
    else:
        assert said == (NOTHING_COPIED, ["ready", "failed"])
    untouched = {"public.utf8-plain-text": "what was there"}
    assert pasteboard.types == (untouched if late == 0 else {})


def test_macos_that_can_not_be_asked_whether_it_is_there_does_not_say_that_it_is_not():
    pasteboard, clock = FakePasteboard(), Clock()
    pasteboard.late = STEPS

    def breaks() -> None:
        pasteboard.works = False

    pasteboard.after = breaks
    board = MacBoard(pasteboard.run, clock.sleep)
    real, slept = clock.sleep, [0]

    def sleep(seconds: float) -> None:
        real(seconds)
        slept[0] += 1
        pasteboard.works = slept[0] >= 3

    board.sleep = sleep
    assert run(board, clock) == (CLEARED, ["ready", "unsure"])  # it went on trying
    assert pasteboard.types == {}


def test_macos_leaves_what_somebody_copied_as_it_was_ended():
    pasteboard, clock = FakePasteboard(), Clock()
    pasteboard.late = STEPS
    pasteboard.after = lambda: pasteboard.someone_copies("mine")
    assert run(MacBoard(pasteboard.run, clock.sleep), clock) == (CHANGED, ["ready", "unsure"])
    assert pasteboard.types == {"public.utf8-plain-text": "mine"}


def test_macos_gets_the_script_over_stdin_alone(monkeypatch):
    """Any program can read the arguments of another."""
    ran: list[tuple[list[str], dict[str, Any]]] = []
    done = subprocess.CompletedProcess([], 0, stdout=b"copied 42\n")

    def runs(argv: list[str], **options: Any) -> Any:
        ran.append((argv, options))
        return done

    monkeypatch.setattr(holder.subprocess, "run", runs)
    board = MacBoard()
    board.put(TEXT)
    assert board.count == "42"
    ((argv, options),) = ran
    assert argv == ["/usr/bin/osascript", "-l", "JavaScript", "-"]
    assert json.dumps(TEXT).encode() in options["input"]
    assert "env" not in options and options["stderr"] is subprocess.DEVNULL
    done.returncode = 1
    assert holder.osascript("x") is None

    def late(argv: list[str], **options: Any) -> Any:
        raise subprocess.TimeoutExpired(argv, options["timeout"])

    monkeypatch.setattr(holder.subprocess, "run", late)
    assert holder.osascript("x") is None


def test_a_text_can_say_nothing_to_macos_script():
    """Quotes, line ends and the rest of JavaScript stay the text's own."""
    pasteboard, clock = FakePasteboard(), Clock()
    nasty = "a'b\"c\\d\ne\u2028f`${1}`</script>;board.clearContents"
    MacBoard(pasteboard.run, clock.sleep).put(nasty)
    assert pasteboard.types["public.utf8-plain-text"] == nasty


# -- Linux ------------------------------------------------------------------------------------


class FakeTk:
    """The part of a Tk window that owns an X11 selection."""

    def __init__(self) -> None:
        self.handlers: dict[str, Callable[[str, str], str]] = {}
        self.lost: Callable[[], None] | None = None
        self.owner: Any = None
        self.shown, self.there = True, True
        self.waiting: list[Callable[[], None]] = []

    def withdraw(self) -> None:
        self.shown = False

    def selection_handle(self, command: Any, *, selection: str, type: str) -> None:
        assert selection == "CLIPBOARD"
        self.handlers[type] = command

    def selection_own(self, *, selection: str, command: Any) -> None:
        assert selection == "CLIPBOARD"
        self.lost, self.owner = command, self

    def selection_clear(self, *, selection: str) -> None:
        assert selection == "CLIPBOARD"
        self._lose(None)

    def _lose(self, owner: Any) -> None:
        self.owner = owner
        assert self.lost is not None
        self.lost()

    def update(self) -> None:
        while self.waiting:
            self.waiting.pop(0)()

    def destroy(self) -> None:
        self.there = False

    def someone_copies(self) -> None:
        self.waiting.append(lambda: self._lose("somebody"))

    def paste(self, type: str = "STRING", most: int = 4) -> str:
        assert self.owner is self
        whole = ""
        while part := self.handlers[type](str(len(whole)), str(most)):
            whole += part
        return whole


def test_linux_hands_the_text_to_who_pastes_and_marks_it_a_secret():
    tk, clock = FakeTk(), Clock()
    board = LinuxBoard(lambda: tk, clock.sleep)
    board.open()
    board.put(TEXT)
    assert tk.paste() == TEXT
    assert tk.paste("x-kde-passwordManagerHint") == "secret"
    assert not tk.shown


def test_linux_lets_go_of_it_in_time():
    tk, clock = FakeTk(), Clock()
    assert run(LinuxBoard(lambda: tk, clock.sleep), clock) == (CLEARED, ["ready", "copied"])
    assert tk.owner is None and not tk.there


def test_linux_leaves_what_somebody_copied():
    tk, clock = FakeTk(), Clock()
    board = LinuxBoard(lambda: tk, clock.sleep)
    board.open()
    board.put(TEXT)
    tk.someone_copies()
    assert board.clear() is False  # told only as it was about to
    assert tk.owner == "somebody"


def test_linux_sees_it_as_it_waits():
    tk, clock = FakeTk(), Clock()
    began = clock.monotonic()
    real = tk.update

    def update() -> None:
        if clock.monotonic() - began > 3 and tk.owner is tk:
            tk.someone_copies()
        real()

    tk.update = update  # type: ignore[method-assign]
    assert run(LinuxBoard(lambda: tk, clock.sleep), clock)[0] == CHANGED
    assert clock.monotonic() - began < 4


def test_linux_without_a_screen_is_no_place_to_copy_to():
    clock = Clock()
    assert run(LinuxBoard(lambda: None, clock.sleep), clock) == (NOTHING_COPIED, ["unusable"])


def test_linux_without_a_display_has_no_window(monkeypatch):
    import tkinter

    def refuse(**_: Any) -> Any:
        raise tkinter.TclError("no display name and no $DISPLAY environment variable")

    monkeypatch.setattr(tkinter, "Tk", refuse)
    assert holder.tk_window() is None
    monkeypatch.setitem(sys.modules, "tkinter", None)  # a Python without it
    assert holder.tk_window() is None


def test_each_system_has_its_board(monkeypatch):
    monkeypatch.setattr(holder, "Win32", FakeWin)
    assert isinstance(holder.board_of("win32"), WindowsBoard)
    assert isinstance(holder.board_of("darwin"), MacBoard)
    assert isinstance(holder.board_of("linux"), LinuxBoard)
