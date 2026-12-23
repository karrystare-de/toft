"""toft.core.sizes: sizes as people read them, and a copy's progress on a terminal."""

from __future__ import annotations

import io

import pytest

from toft.core.sizes import Progress, human_size, watched


@pytest.mark.parametrize(
    ("count", "shown"),
    [
        (0, "0 B"),
        (512, "512 B"),
        (1023, "1023 B"),
        (1024, "1.0 KiB"),
        (3 * 2**20, "3.0 MiB"),
        (1288490189, "1.2 GiB"),
        (3650722202, "3.4 GiB"),
        (3 * 2**40, "3.0 TiB"),
        (5 * 2**50, "5120.0 TiB"),  # TiB is the largest unit
    ],
)
def test_human_size(count, shown):
    assert human_size(count) == shown


class TTY(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_progress_at_most_once_a_second_then_a_final_line():
    now = [0.0]
    out = TTY()
    progress = Progress(4 * 2**20, stream=out, clock=lambda: now[0])
    for step in (0.4, 0.4, 0.4, 0.4):  # 1 MiB every 0.4 s
        now[0] += step
        progress.add(2**20)
    progress.finish()
    assert out.getvalue().splitlines() == [
        "copying 3.0 MiB of 4.0 MiB (75%)",  # at 1.2 s; the next is due at 2.2 s
        "copied 4.0 MiB",
    ]


def test_progress_says_what_is_done_and_counts_it_as_it_is_told():
    out = TTY()
    times = iter(range(100)).__next__
    verbs = ("linking documents:", "linked documents:")
    said = Progress(1200, stream=out, clock=times, verbs=verbs, counted="{:,}".format)
    said.add(1000)
    said.finish()
    assert out.getvalue().splitlines() == [
        "linking documents: 1,000 of 1,200 (83%)",
        "linked documents: 1,000",
    ]


def test_progress_is_silent_off_a_terminal():
    out = io.StringIO()  # a pipe or a file: no progress lines in it
    progress = Progress(10, stream=out, clock=iter(range(100)).__next__)
    progress.add(5)
    progress.finish()
    assert out.getvalue() == ""


def test_progress_writes_to_stderr_and_never_to_stdout(monkeypatch):
    err, out = TTY(), TTY()
    monkeypatch.setattr("sys.stderr", err)
    monkeypatch.setattr("sys.stdout", out)
    progress = Progress(10, clock=iter(range(100)).__next__)
    progress.add(5)
    progress.finish()
    assert err.getvalue().splitlines() == ["copying 5 B of 10 B (50%)", "copied 5 B"]
    assert out.getvalue() == ""


def test_progress_of_nothing_is_done():
    out = TTY()
    progress = Progress(0, stream=out, clock=iter(range(100)).__next__)
    progress.add(0)
    assert out.getvalue() == "copying 0 B of 0 B (100%)\n"


def test_whoever_watches_a_call_is_told_of_every_copy_in_it_off_a_terminal_too():
    told: list[tuple[int, int]] = []
    with watched(lambda done, total: told.append((done, total))):
        inside = Progress(10, stream=io.StringIO())
        inside.add(4)
        inside.add(6)
        texts = Progress(3, stream=io.StringIO(), counted="{:,}".format)
        texts.add(1)  # no copy: the console would show three texts as three bytes
    Progress(99, stream=io.StringIO()).add(1)  # after it: nobody watches

    assert told == [(4, 10), (10, 10)]


def test_a_watch_ends_with_its_block_also_when_the_call_fails():
    told: list[tuple[int, int]] = []
    with pytest.raises(OSError), watched(lambda *seen: told.append(seen)):
        raise OSError
    Progress(9, stream=io.StringIO()).add(1)

    assert told == []
