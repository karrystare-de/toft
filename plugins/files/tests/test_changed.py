"""A file that changes while it is read is never taken as all of it: SOURCE_CHANGED, in every
format, whether it grew, was cut, or was written again at its old size."""

from __future__ import annotations

import io
import os
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from toft_files import reading
from toft_files.sources import Input
from toft_files.types.csv import reader as csv_reader

from .files_helpers import error, fetch, folder, ok, put, put_parquet

ROWS = 40_000
LINES = [f"{n},some text {n}" for n in range(ROWS)]
FORMATS = ("csv", "csv read twice", "jsonl", "json", "xml", "parquet", "xlsx")


def _grown(path: Path) -> None:
    with path.open("ab") as file:
        file.write(b"\n")


def _emptied(path: Path) -> None:
    os.truncate(path, 0)


def _written_again(path: Path) -> None:
    size = path.stat().st_size
    with path.open("r+b") as file:  # the same size, and the reader's file still
        file.truncate(0)
        file.write(b"7" * size)


CHANGES = {"grown": _grown, "emptied": _emptied, "written again": _written_again}


class _Meddled(io.FileIO):
    """A file that `change` alters once `part` of it was read."""

    change: Callable[[Path], None]
    part = 0.5

    def readinto(self, into: Any) -> int:
        got = super().readinto(into) or 0
        enough = self.tell() >= self.part * os.fstat(self.fileno()).st_size
        if enough and (change := self.__dict__.pop("change", None)) is not None:
            change(Path(self.name))
        return got

    def readall(self) -> bytes:
        parts = []
        while part := self.read(1 << 16):
            parts.append(part)
        return b"".join(parts)

    def read(self, size: int = -1) -> bytes:
        into = bytearray(size)
        return bytes(into[: self.readinto(into)])


def _made(s: Any, fmt: str) -> str:
    """A file of ROWS rows in `fmt`; its name."""
    kind = fmt.split()[0]
    name = f"a.{kind}"
    match kind:
        case "csv":
            put(s, name, "id,v\n" + "\n".join(LINES) + "\n")
        case "jsonl":
            put(s, name, "".join(f'{{"id": {n}}}\n' for n in range(ROWS)))
        case "json":
            put(s, name, "[" + ",".join(f'{{"id": {n}}}' for n in range(ROWS)) + "]")
        case "xml":
            put(s, name, "<all>" + "".join(f"<r><id>{n}</id></r>" for n in range(ROWS)) + "</all>")
        case "parquet":
            put_parquet(s, name, pa.table({"id": range(ROWS), "v": LINES}))
        case "xlsx":
            table = pa.table({"id": range(4000)})
            ok(s.dispatch("files.write", table, to_scope="raw", to_name=name, format=kind))
    return name


@pytest.fixture
def meddle(monkeypatch):
    """`meddle(change)`: the next file read is altered so, once `part` of it was read."""

    def arm(change: Callable[[Path], None], opening: int = 1, part: float = 0.5) -> None:
        opened = []

        def open_(self: Input) -> Any:
            opened.append(self)
            file = _Meddled(self.os_path())
            if len(opened) == opening:
                file.change, file.part = change, part
            return io.BufferedReader(file)

        monkeypatch.setattr(Input, "open", open_)

    return arm


@pytest.mark.parametrize("how", CHANGES)
@pytest.mark.parametrize("fmt", FORMATS)
def test_a_file_that_changes_while_it_is_read_is_refused(s, meddle, monkeypatch, fmt, how):
    name = _made(s, fmt)
    records = {"records": "all/r"} if fmt == "xml" else None
    options = {"xml": records} if records else {}
    if fmt == "csv read twice":
        monkeypatch.setattr(csv_reader, "KEPT_BYTES", 0)
    ok(fetch(s, name, **options))
    meddle(CHANGES[how], opening=2 if fmt == "csv read twice" else 1)
    e = error(fetch(s, name, **options))
    assert (e.code, e.message) == ("SOURCE_CHANGED", f"{name} changed while it was read")


def test_a_file_that_changes_between_its_two_reads_is_refused(s, monkeypatch):
    name = _made(s, "csv")
    monkeypatch.setattr(csv_reader, "KEPT_BYTES", 0)
    decide = csv_reader._Plan.decide

    def changed(self: Any, warn: Any) -> Any:
        put(s, name, "id,v\n1,2\n")
        return decide(self, warn)

    monkeypatch.setattr(csv_reader._Plan, "decide", changed)
    assert error(fetch(s, name)).code == "SOURCE_CHANGED"


@pytest.mark.parametrize("fmt", FORMATS)
def test_a_file_saved_twice_within_a_step_of_its_disk_s_clock_is_refused(
    s, meddle, monkeypatch, coarse_disk, fmt
):
    """Its size and its time are as they were, on a disk that keeps times in whole seconds."""
    name = _made(s, fmt)
    path = folder(s, "raw") / name
    text = path.read_bytes()
    coarse_disk.save(path, text)
    if fmt == "csv read twice":
        monkeypatch.setattr(csv_reader, "KEPT_BYTES", 0)
    meddle(lambda path: coarse_disk.save(path, text), opening=2 if fmt == "csv read twice" else 1)
    options = {"xml": {"records": "all/r"}} if fmt == "xml" else {}
    assert error(fetch(s, name, **options)).code == "SOURCE_CHANGED"


def test_files_that_were_saved_a_moment_ago_are_waited_for_once(s, coarse_disk):
    for n in range(5):
        coarse_disk.keep_time(put(s, f"{n}.csv", f"id\n{n}\n"))
    assert ok(s.dispatch("files.fetch_all", scope="raw", name="*.csv")).value.num_rows == 5
    assert coarse_disk.waited == [1.5]


def test_a_read_that_stops_before_the_end_does_not_ask_about_it(s, meddle):
    """A log that is written to can be looked at: its first rows are what they are."""
    name = _made(s, "jsonl")
    meddle(_grown, part=0)
    res = fetch(s, name, max_rows=10)
    assert (res.errors, res.value.num_rows) == ((), 10)


def test_a_file_that_ends_before_its_size_is_refused(s, monkeypatch):
    """A share can give a file's old size and time while its content is gone."""
    name = _made(s, "csv")
    put(s, name, "id,v\n1,2\n")
    real = os.fstat

    def longer(fd: int) -> Any:
        found = real(fd)
        fields = {k: getattr(found, k) for k in dir(found) if k.startswith("st_")}
        return SimpleNamespace(**{**fields, "st_size": found.st_size + 1})

    monkeypatch.setattr(reading.os, "fstat", longer)
    assert error(fetch(s, name)).code == "SOURCE_CHANGED"
