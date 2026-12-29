"""is_terminal: a person types at it. On Windows the null device (`< NUL`) says it is a tty,
and only a console is a terminal. hidden_lines: what is typed or pasted there, shown nowhere."""

from __future__ import annotations

import ctypes
import getpass
import io
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from toft.core import terminal
from toft.core.terminal import hidden_lines, interactive, is_read, is_seen, is_terminal


def test_a_stream_with_no_handle_is_a_terminal_when_it_says_so(monkeypatch):
    stream = io.StringIO()
    monkeypatch.setattr(stream, "isatty", lambda: True)
    assert is_terminal(stream)
    monkeypatch.setattr(stream, "isatty", lambda: False)
    assert not is_terminal(stream)


def test_the_null_device_is_no_terminal():
    with open(os.devnull, encoding="utf-8") as null:
        assert not is_terminal(null)


def test_a_line_is_hidden_by_getpass_where_there_is_no_terminal_to_change(monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO())
    monkeypatch.setattr(getpass, "getpass", lambda label="": f"typed at {label}")
    with hidden_lines() as read:
        assert read("secret: ") == "typed at secret: "


READS_FOUR = """
from toft.core.terminal import hidden_lines
with hidden_lines() as read:
    lines = [read("secret: ")]
    while len(lines) < 4:
        lines.append(read(""))
print("read", [len(line) for line in lines])
"""


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no pseudo-terminal in Python")
def test_every_line_of_a_paste_is_read_and_none_is_shown():
    """getpass throws away what was pasted after the line it read, and shows what comes while
    no call of it is waiting: a private key's lines would be lost, or on the screen."""
    import pty

    ours, theirs = pty.openpty()
    child = subprocess.Popen(
        [sys.executable, "-c", READS_FOUR], stdin=theirs, stdout=theirs, stderr=theirs
    )
    os.close(theirs)
    said = b""
    try:
        while b"secret: " not in said:
            said += os.read(ours, 1024)
        os.write(ours, b"MARK-1\nMARK-22\nMARK-333\n\n")
        while b"read [" not in said or not said.endswith(b"\n"):
            said += os.read(ours, 1024)
        assert child.wait(30) == 0
    finally:
        child.kill()
        child.wait()
        os.close(ours)
    assert b"read [6, 7, 8, 0]" in said and b"MARK" not in said


# -- whether somebody sees the terminal -----------------------------------------------------------


@pytest.mark.parametrize(
    ("window", "on_a_screen", "seen"),
    [
        (("ConsoleWindowClass", True), True, True),  # the console of old
        (("ConsoleWindowClass", True), False, False),  # of a service, or a task of nobody's
        (("ConsoleWindowClass", False), True, False),  # started hidden
        (("PseudoConsoleWindow", False), True, True),  # behind Windows Terminal, VS Code or SSH
        (("PseudoConsoleWindow", False), False, True),  # SSH's server is a service
        (("", False), True, False),  # started without a window
    ],
)
def test_a_console_that_nobody_sees_is_told_from_a_terminal(monkeypatch, window, on_a_screen, seen):
    for name in ("TERM_PROGRAM", "TERMINAL_EMULATOR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(terminal, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(terminal, "_console_window", lambda: window)
    monkeypatch.setattr(terminal, "_is_on_a_screen", lambda: on_a_screen)
    assert is_seen() is seen
    monkeypatch.setattr(terminal, "is_terminal", lambda _: True)
    monkeypatch.setattr(terminal, "sys", SimpleNamespace(platform="win32", stdin=0, stderr=0))
    assert interactive() is seen  # a question nobody sees would wait for ever


@pytest.mark.parametrize(
    ("said", "window", "on_a_screen", "seen"),
    [
        (("TERM_PROGRAM", "mintty"), ("ConsoleWindowClass", False), True, True),  # Git Bash's
        (("TERMINAL_EMULATOR", "JetBrains-JediTerm"), ("ConsoleWindowClass", False), True, True),
        (("TERM_PROGRAM", "another"), ("ConsoleWindowClass", False), True, False),
        (("TERM_PROGRAM", "mintty"), ("ConsoleWindowClass", False), False, False),
        (("TERM_PROGRAM", "mintty"), ("", False), True, False),  # a program started it without one
    ],
)
def test_the_hidden_console_of_winpty_is_somebodys(monkeypatch, said, window, on_a_screen, seen):
    """winpty copies what stands in it to a terminal that is no console, which names itself."""
    for name in ("TERM_PROGRAM", "TERMINAL_EMULATOR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(*said)
    monkeypatch.setattr(terminal, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(terminal, "_console_window", lambda: window)
    monkeypatch.setattr(terminal, "_is_on_a_screen", lambda: on_a_screen)
    assert is_seen() is seen


SCHEDULER, EXPLORER, SHELL, TOFT = 3000, 40, 71, 72


@pytest.mark.parametrize(
    ("on_the_console", "started_by", "scheduler", "read"),
    [
        ([TOFT], {TOFT: SCHEDULER}, SCHEDULER, False),  # a task that is `toft ...`
        ([TOFT, SHELL], {TOFT: SHELL, SHELL: SCHEDULER}, SCHEDULER, False),  # one that is a script
        ([TOFT, SHELL], {TOFT: SHELL, SHELL: EXPLORER}, SCHEDULER, True),
        # what can't be told is taken for typed: the service doesn't answer, or a program is gone
        ([TOFT], {TOFT: 0}, 0, True),
        ([TOFT, SHELL], {TOFT: SHELL, SHELL: 0}, SCHEDULER, True),
        ([], {}, SCHEDULER, True),
    ],
)
@pytest.mark.parametrize("kind", ["ConsoleWindowClass", "PseudoConsoleWindow"])
def test_a_window_that_task_scheduler_opened_can_be_asked_in_and_is_read_by_nobody(
    monkeypatch, kind, on_the_console, started_by, scheduler, read
):
    """Its usual kind of task opens a window on the desktop, at two in the morning too. It may also
    be a person's shell, so a question comes there: without one, a deletion would just run."""
    monkeypatch.setattr(terminal, "is_terminal", lambda _: True)
    monkeypatch.setattr(terminal, "sys", SimpleNamespace(platform="win32", stdin=0, stderr=0))
    monkeypatch.setattr(terminal, "_console_window", lambda: (kind, True))
    monkeypatch.setattr(terminal, "_is_on_a_screen", lambda: True)
    monkeypatch.setattr(terminal, "_on_this_console", lambda: on_the_console)
    monkeypatch.setattr(terminal, "_starter_of", started_by.__getitem__)
    monkeypatch.setattr(terminal, "_process_of_service", lambda name: scheduler)
    assert (is_seen(), interactive(), is_read()) == (True, True, read)


@pytest.mark.parametrize(("count", "found"), [(2, [71, 72]), (64, [71, 72, *[0] * 62]), (65, [])])
def test_a_console_with_more_programs_than_are_looked_at_tells_none(monkeypatch, count, found):
    """Windows says how many there are then, and names none: no pid is made up of that."""

    def listed(into: ctypes.Array, size: int) -> int:
        if count <= size:
            into[0], into[1] = 71, 72
        return count

    kernel32 = SimpleNamespace(GetConsoleProcessList=listed)
    monkeypatch.setattr(ctypes, "WinDLL", {"kernel32": kernel32}.__getitem__, raising=False)
    assert terminal._on_this_console() == found


def test_what_opened_a_terminal_is_asked_of_windows_alone(monkeypatch):
    monkeypatch.setattr(terminal, "is_terminal", lambda _: True)
    monkeypatch.setattr(terminal, "sys", SimpleNamespace(platform="linux", stdin=0, stderr=0))
    monkeypatch.setattr(terminal, "_opened_by_a_task", lambda: pytest.fail("asked of Windows"))
    assert (is_seen(), interactive(), is_read()) == (True, True, True)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' consoles")
def test_windows_says_what_is_on_a_console_what_started_it_and_where_a_service_runs(tmp_path):
    assert terminal._starter_of(os.getpid()) == os.getppid()
    assert terminal._starter_of(0) == 0  # one that can't be looked at
    assert terminal._process_of_service("Schedule") > 0
    assert terminal._process_of_service("no-such-service") == 0
    said = tmp_path / "said"
    code = (
        "import os, pathlib, sys\n"
        "from toft.core import terminal\n"
        "pathlib.Path(sys.argv[1]).write_text(str(os.getpid() in terminal._on_this_console()))"
    )
    subprocess.run(
        [sys.executable, "-c", code, str(said)],
        creationflags=subprocess.CREATE_NO_WINDOW,
        check=True,
    )
    assert said.read_text() == "True"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' consoles")
def test_a_command_that_windows_starts_without_a_window_is_seen_by_nobody(tmp_path):
    said = tmp_path / "said"
    code = (
        "import pathlib, sys\n"
        "from toft.core.terminal import interactive, is_read, is_seen, is_terminal\n"
        "assert is_terminal(sys.stdin) and is_terminal(sys.stderr)\n"
        "pathlib.Path(sys.argv[1]).write_text(f'{interactive()} {is_seen()} {is_read()}')"
    )
    subprocess.run(
        [sys.executable, "-c", code, str(said)],
        creationflags=subprocess.CREATE_NO_WINDOW,
        check=True,
    )
    assert said.read_text() == "False False False"


@pytest.mark.skipif(sys.platform == "win32", reason="not Windows' consoles")
def test_elsewhere_a_terminal_is_somebodys():
    assert is_seen()  # what runs by itself has none
