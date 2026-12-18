"""is_terminal: a person types at it. On Windows the null device (`< NUL`) says it is a tty,
and only a console is a terminal."""

from __future__ import annotations

import io
import os

from toft.core.terminal import is_terminal


def test_a_stream_with_no_handle_is_a_terminal_when_it_says_so(monkeypatch):
    stream = io.StringIO()
    monkeypatch.setattr(stream, "isatty", lambda: True)
    assert is_terminal(stream)
    monkeypatch.setattr(stream, "isatty", lambda: False)
    assert not is_terminal(stream)


def test_the_null_device_is_no_terminal():
    with open(os.devnull, encoding="utf-8") as null:
        assert not is_terminal(null)
