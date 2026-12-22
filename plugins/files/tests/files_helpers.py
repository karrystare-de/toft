"""What the files plugin's tests share: files put straight into a scope's folder, checks on a
result, and the check that no cell value reached a message, a hint or run history."""

from __future__ import annotations

import contextlib
import io
import json
import tarfile
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import openpyxl
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from openpyxl.utils.datetime import CALENDAR_MAC_1904

import toft_files
from toft.contracts import Issue, Status
from toft.session import Session
from toft.testing import inline_session
from toft_files.configs import FilesConfig


def ok(res: Any) -> Any:
    assert res.status is Status.SUCCESS, res.errors
    return res


def error(res: Any) -> Issue:
    assert res.status is Status.FAILED, res.report
    (e,) = res.errors
    assert e.hint, e.code
    return e


@contextlib.contextmanager
def capped(**limits: int) -> Iterator[Session]:
    """A session whose files module has these limits, with the scope `raw` (made by the
    first session of a test)."""
    with inline_session(modules=(toft_files.MODULE,), files=FilesConfig(**limits)) as s:
        made = s.dispatch("storage.create", scope="raw")
        assert made.status is Status.SUCCESS or made.errors[0].code == "SCOPE_EXISTS"
        yield s


def folder(s: Session, scope: str = "raw") -> Path:
    return Path(ok(s.dispatch("storage.path", scope=scope)).report["path"])


def put(s: Session, relative: str, content: str | bytes, scope: str = "raw") -> Path:
    """A file at `relative` (a/b.csv) in the scope's folder, as a person would drop it there;
    text is written as UTF-8 bytes, line ends as given."""
    path = folder(s, scope).joinpath(*relative.split("/"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
    return path


def put_parquet(s: Session, relative: str, table: pa.Table, scope: str = "raw") -> Path:
    path = put(s, relative, b"", scope)
    pq.write_table(table, path)
    return path


def fetch(s: Session, name: str, *, scope: str = "raw", verb: str = "fetch_all", **params: Any):
    """files.<verb> of `name` (DIR/NAME is split, as the CLI does)."""
    folder_, _, file = name.rpartition("/")
    return s.dispatch(f"files.{verb}", scope=scope, dir=folder_, name=file, **params)


def explain(s: Session, operation: str = "files.fetch_all", **params: Any):
    return s.dispatch("runtimes.explain", operation=operation, params=params)


def never_shown(s: Session, res: Any, *values: str) -> None:
    """None of `values` (cells of the file) is in the result, its messages and hints, or in
    any run history kept."""
    shown = as_json(res)
    history = as_json(s.dispatch("runs.list", all=True, limit=200))
    for value in values:
        assert value not in shown, value
        assert value not in history, value


def as_json(res: Any) -> str:
    """The whole result as JSON text, as it is kept and shown."""
    return json.dumps(res.to_dict(), default=str)


CLOSE_IT = "Close the program that has it open (Excel holds a file it shows), then read it again."
READ_IT = "Make the file readable to you, then read it again."


def cannot_open(monkeypatch: Any, name: str, winerror: int | None) -> None:
    """Opening the file `name` fails: with `winerror` 32 as Windows says of a file another
    program holds open, or with errno 13 alone as a file the user may not read. Every reader
    opens its file through its scoped path, which opens it with os.open."""
    import errno
    import os
    import pathlib

    def refuse(path: Any) -> None:
        exc = PermissionError(errno.EACCES, "Permission denied", os.fspath(path))
        if winerror is not None:
            exc.winerror = winerror
        raise exc

    real_os_open = os.open

    def os_open(path: Any, *args: Any, **kw: Any) -> int:
        if isinstance(path, (str, os.PathLike)) and pathlib.Path(path).name == name:
            refuse(path)
        return real_os_open(path, *args, **kw)

    monkeypatch.setattr(os, "open", os_open)


def book(s, name, rows, *, title="Data", epoch_1904=False, extra=None) -> Path:
    """A workbook at `name` in `raw`, its first sheet `title` holding `rows`."""
    wb = openpyxl.Workbook()
    if epoch_1904:
        wb.epoch = CALENDAR_MAC_1904
    ws = wb.active
    ws.title = title
    for row in rows:
        ws.append(row)
    if extra:
        extra(wb, ws)
    path = folder(s).joinpath(*name.split("/"))
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def rewrite(path: Path, member: str, change) -> None:
    """The workbook at `path` with one of its XML parts changed, as a tool might write it."""
    with zipfile.ZipFile(path) as z:
        parts = [(info, z.read(info)) for info in z.infolist()]
    with zipfile.ZipFile(path, "w") as z:
        for info, data in parts:
            z.writestr(info, change(data.decode()).encode() if info.filename == member else data)


def spy_rows(monkeypatch: Any, seen: Any) -> None:
    """Every `iter_rows` call on a workbook openpyxl loads, its keywords passed to `seen`
    first (which may raise): through openpyxl's public `load_workbook`, as the reader loads
    one."""
    load = openpyxl.load_workbook

    def spied(*args: Any, **kwargs: Any) -> Any:
        wb = load(*args, **kwargs)
        for ws in wb.worksheets:

            def iter_rows(*a: Any, _real: Any = ws.iter_rows, **k: Any) -> Any:
                seen(k)
                return _real(*a, **k)

            ws.iter_rows = iter_rows
        return wb

    monkeypatch.setattr(openpyxl, "load_workbook", spied)


def three_tar(content: bytes) -> bytes:
    """A plain tar of a.csv, b.csv and c.csv, each holding `content` (at most 512 bytes): each
    member a header block and a data block, then the end's zero blocks from byte 3,072."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT) as t:
        for name in ("a.csv", "b.csv", "c.csv"):
            info = tarfile.TarInfo(name)
            info.size = len(content)
            t.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


def bad_checksum(data: bytes) -> bytes:
    broken = bytearray(data)
    broken[1024 + 148] ^= 0x01  # b.csv's header checksum
    return bytes(broken)


# a `three_tar` broken in each way tarfile lists the first members of without a word
BROKEN_TARS = [
    pytest.param(bad_checksum, id="bad-checksum-on-the-second-header"),
    pytest.param(lambda d: d[: 1024 + 100], id="cut-in-a-header"),
    pytest.param(lambda d: d[:1024], id="cut-on-a-block-boundary"),
    pytest.param(lambda d: d[:1024] + b"\x01" * 2048, id="junk-after-the-first-member"),
    pytest.param(lambda d: d[:3072], id="no-end-marker"),
    pytest.param(lambda d: d[:3072] + b"\0" * 512 + b"\x01", id="junk-after-the-end"),
]


def zipped(members: dict[str, bytes | str], method: int = zipfile.ZIP_DEFLATED) -> bytes:
    """A zip of `members`, by name."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", method) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buffer.getvalue()


def tarred(members: dict[str, bytes | None], mode: str = "w:gz") -> bytes:
    """A tar of `members`; None makes a folder."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode=mode) as t:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            if data is None:
                info.type = tarfile.DIRTYPE
                t.addfile(info)
            else:
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def unpack(s: Session, name: str, *, scope: str = "raw", **params: Any) -> Any:
    """files.unpack of `name` (DIR/NAME is split, as the CLI does) into `work`."""
    folder_, _, file = name.rpartition("/")
    params.setdefault("to_scope", "work")
    return s.dispatch("files.unpack", scope=scope, dir=folder_, name=file, **params)


def temp_scopes(s: Session) -> list[str]:
    return [r["name"] for r in ok(s.dispatch("storage.list", kind="temp")).report["scopes"]]


def tree(path: Path) -> dict[str, bytes]:
    """Every file under `path`, by its path from there."""
    return {
        p.relative_to(path).as_posix(): p.read_bytes()
        for p in sorted(path.rglob("*"))
        if p.is_file()
    }


HIDDEN = "hunter2"  # in a member's content: never in a message or run history


def failing_look(monkeypatch: Any, name: str, exc: OSError) -> None:
    """A look (lstat) at the file `name` of a folder just listed fails with `exc`."""
    import os

    real = os.lstat

    def lstat(path: Any, *args: Any, **kwargs: Any) -> Any:
        if Path(path).name == name:
            raise exc
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "lstat", lstat)


def refused(
    s: Session, res: Any, code: str, target: Path, before: dict[str, bytes] | None = None
) -> Issue:
    """The call failed with `code`, wrote nothing into `target`, left no temp scope and showed
    no member's content; its error."""
    e = error(res)
    assert e.code == code, (e.code, e.message)
    assert tree(target) == (before or {})
    assert temp_scopes(s) == []
    never_shown(s, res, HIDDEN)
    return e


def children(s: Session, run_id: str) -> list[str]:
    """The operations of a run's child runs, by name."""
    runs = ok(s.dispatch("runs.list", all=True, limit=1000)).report["runs"]
    return sorted(r["operation"] for r in runs if r["parent"] == run_id)
