"""is_terminal: a person types at it. On Windows the null device (`< NUL`) says it is a tty,
and only a console is a terminal. hidden_lines: what is typed or pasted there, shown nowhere."""

from __future__ import annotations

import getpass
import io
import os
import subprocess
import sys

import pytest

from toft.core.terminal import hidden_lines, is_terminal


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
