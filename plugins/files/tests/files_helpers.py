"""What the files plugin's tests share: files put straight into a scope's folder, checks on a
result, and the check that no cell value reached a message, a hint or run history."""

from __future__ import annotations

import contextlib
import json
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import openpyxl
import pyarrow as pa
import pyarrow.parquet as pq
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
