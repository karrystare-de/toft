"""What the tests of damaged lake tables share: the kinds of damage, `FILES` and `LOGS`, each with
what it is answered with, and the operations, `READS`, `OF_THE_LOG` and `OF_NO_FILE`. Each kind is
tried in every one of them, on one table (the fixture `one_file`)."""

from __future__ import annotations

import contextlib
import functools
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, NamedTuple

import deltalake
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from toft.contracts import Status
from toft.core.errors import ErrorCategory
from toft.core.tenant import toft_home
from toft.session import Session

from .conftest import MARK, as_json, error, lake_folder, rows, write

FETCHES = ["fetch_one", "fetch_all", "fetch_many"]


def files(s: Session, table: str = "t") -> list[Path]:
    """The table's data files, the oldest first."""
    found = (lake_folder(s) / table).rglob("*.parquet")
    kept = [path for path in found if "_delta_log" not in path.parts]
    return sorted(kept, key=lambda path: path.stat().st_mtime_ns)


# -- the kinds of damage -----------------------------------------------------------------------


class Answer(NamedTuple):
    category: ErrorCategory
    said: str  # in the message
    advice: str  # in the hint


MISSING = Answer(ErrorCategory.EXTERNAL, "is missing", "backup")
RESIZED = Answer(ErrorCategory.EXTERNAL, "does not have the size its log says", "backup")
DAMAGED = Answer(ErrorCategory.EXTERNAL, "can't be read (", "backup")
LOCKED = Answer(ErrorCategory.RESOURCE, "held open by another program", "Close the program")
DENIED = Answer(ErrorCategory.PERMISSION, "you may not read", "toft storage show work/sales")
NO_LOG = Answer(ErrorCategory.EXTERNAL, "the Delta log of sales.t could not be read", "backup")

Undo = Callable[[], object] | None  # what lets go of a file again
Damage = Callable[[Path], Undo]
WINDOWS = pytest.mark.skipif(sys.platform != "win32", reason="Windows' sharing modes and locks")
NOT_ROOT = pytest.mark.skipif(
    sys.platform != "win32" and os.geteuid() == 0, reason="root may read every file"
)


def put(change: Callable[[bytes], bytes]) -> Damage:
    def damage(file: Path) -> None:
        file.write_bytes(change(file.read_bytes()))

    return damage


def folder_instead(file: Path) -> None:
    file.unlink()
    file.mkdir()


def a_page_zeroed(file: Path) -> None:
    page = pq.read_metadata(file).row_group(0).column(1).data_page_offset + 20
    data = file.read_bytes()
    file.write_bytes(data[:page] + b"\0" * 200 + data[page + 200 :])


def other_types(file: Path) -> None:
    """A Parquet file of its own, and its size in the log: lists where the log has texts."""
    was = file.stat().st_size
    pq.write_table(pa.table({"id": [MARK], "note": [[1]], "u": [[1]]}), file)
    (log,) = (file.parents[1] / "_delta_log").glob("*.json")
    text = log.read_text(encoding="utf-8")
    now = text.replace(f'"size":{was},', f'"size":{file.stat().st_size},')
    assert now != text
    log.write_text(now, encoding="utf-8")


def held(path: Path) -> Undo:
    """`path` open with no sharing, as Excel has a file it shows."""
    import _winapi

    a_folder_too = 0x02000000  # FILE_FLAG_BACKUP_SEMANTICS
    handle = _winapi.CreateFile(
        str(path), _winapi.GENERIC_READ, 0, 0, _winapi.OPEN_EXISTING, a_folder_too, 0
    )
    return lambda: _winapi.CloseHandle(handle)


def a_part_locked(path: Path) -> Undo:
    """The first bytes of `path` locked by a program that lets others open it."""
    import msvcrt

    holder = path.open("r+b")
    msvcrt.locking(holder.fileno(), msvcrt.LK_NBLCK, 100)
    return holder.close


def denied(path: Path, rights: str = "(RD)") -> Undo:
    """`path` as a file or folder this user may not read. `rights`: what Windows denies."""
    if sys.platform != "win32":
        mode = path.stat().st_mode
        path.chmod(0)
        return lambda: path.chmod(mode)
    if path.is_dir() and _may_all_the_same("(RD)", os.listdir):
        pytest.skip("this user may list every folder, as an administrator's backup may")
    undo = _deny(path, rights)
    try:
        with pytest.raises(PermissionError):
            os.listdir(path) if path.is_dir() else path.open("rb").close()
    except BaseException:
        undo()
        raise
    return undo


def unwritable(folder: Path) -> Undo:
    """`folder`, which this user may read and make no file in."""
    if sys.platform != "win32":
        mode = folder.stat().st_mode
        folder.chmod(0o555)
        return lambda: folder.chmod(mode)
    if _may_all_the_same("(WD,AD)", _add_a_file):
        pytest.skip("this user may write in every folder, as an administrator may")
    return _deny(folder, "(WD,AD)")


def _deny(path: Path, rights: str) -> Callable[[], None]:
    def icacls(*args: str) -> None:
        subprocess.run(["icacls", str(path), *args], check=True, capture_output=True)

    icacls("/deny", f"*S-1-1-0:{rights}")
    return lambda: icacls("/remove:d", "*S-1-1-0")


def _add_a_file(folder: str) -> None:
    (Path(folder) / "new").touch()


@functools.cache
def _may_all_the_same(rights: str, act: Callable[[str], object]) -> bool:
    """Whether Windows lets this user `act` in a folder that denies the `rights` to it, tried on
    one made for that: some of GitHub's own may."""
    with tempfile.TemporaryDirectory() as folder:
        undo = _deny(Path(folder), rights)
        try:
            act(folder)
        except PermissionError:
            return False
        finally:
            undo()
    return True


def table_denied(folder: Path) -> Undo:
    """The table's folder, which this user may not look into: not even whether a log is there."""
    return denied(folder, "(OI)(CI)(RD,RA)")


FILES: dict[str, tuple[Damage, Answer] | tuple[Damage, Answer, pytest.MarkDecorator]] = {
    "gone": (Path.unlink, MISSING),
    "its folder gone": (lambda file: shutil.rmtree(file.parent), MISSING),
    "a folder at its name": (folder_instead, MISSING),
    "cut at the footer": (put(lambda data: data[:-20]), RESIZED),
    "cut in the middle": (put(lambda data: data[: len(data) // 2]), RESIZED),
    "empty": (put(lambda data: b""), RESIZED),
    "longer": (put(lambda data: data + MARK.encode()), RESIZED),
    "zeros": (put(lambda data: b"\0" * len(data)), DAMAGED),
    "not Parquet": (put(lambda data: (MARK.encode() * len(data))[: len(data)]), DAMAGED),
    "a page zeroed": (a_page_zeroed, DAMAGED),
    "other types": (other_types, DAMAGED),
    "locked": (held, LOCKED, WINDOWS),
    "a part locked": (a_part_locked, LOCKED, WINDOWS),
    "not yours to read": (denied, DENIED, NOT_ROOT),
}


def entry(folder: Path) -> Path:
    """The log's entry of version 1, of three."""
    return folder / "_delta_log" / f"{1:020}.json"


def checkpoint(folder: Path) -> Path:
    deltalake.DeltaTable(str(folder)).create_checkpoint()
    (made,) = (folder / "_delta_log").glob("*.checkpoint.parquet")
    return made


NOISE = put(lambda data: MARK.encode())
LOGS: dict[str, tuple[Damage, Answer] | tuple[Damage, Answer, pytest.MarkDecorator]] = {
    "an entry gone": (lambda folder: entry(folder).unlink(), NO_LOG),
    "an entry not JSON": (lambda folder: NOISE(entry(folder)), NO_LOG),
    "an entry cut": (lambda folder: put(lambda data: data[:90])(entry(folder)), NO_LOG),
    "an entry of zeros": (lambda folder: put(lambda d: b"\0" * len(d))(entry(folder)), NO_LOG),
    "a folder for an entry": (lambda folder: folder_instead(entry(folder)), NO_LOG),
    "the checkpoint damaged": (lambda folder: NOISE(checkpoint(folder)), NO_LOG),
    "the checkpoint gone": (lambda folder: checkpoint(folder).unlink(), NO_LOG),
    "an entry locked": (lambda folder: held(entry(folder)), LOCKED, WINDOWS),
    "the checkpoint locked": (lambda folder: held(checkpoint(folder)), LOCKED, WINDOWS),
    "the log locked": (lambda folder: held(folder / "_delta_log"), LOCKED, WINDOWS),
    "an entry not yours": (lambda folder: denied(entry(folder)), DENIED, NOT_ROOT),
    "the log not yours": (lambda folder: denied(folder / "_delta_log"), DENIED, NOT_ROOT),
    "the table not yours": (table_denied, DENIED, NOT_ROOT),
}


def cases(kinds: dict[str, Any]) -> list[Any]:
    return [
        pytest.param(damage, answer, id=name, marks=marks)
        for name, (damage, answer, *marks) in kinds.items()
    ]


# -- the operations ----------------------------------------------------------------------------


def merge(s: Session, **more: Any) -> Any:
    return write(s, "sales.t", rows(1, first=3), mode="merge", keys=["id"], **more)


def by_name(verb: str, table: str = "sales.t", **more: Any) -> Callable[[Session], Any]:
    return lambda s: s.dispatch(f"dataset.{verb}", table=table, **more)


READS_ALL = [{"type": "sql", "sql": "SELECT * FROM data WHERE length(note) + length(u) + id < 0"}]
IN_T = [{"type": "relationship", "column": "note", "to": "sales.t", "to_column": "note"}]
READS: dict[str, Callable[[Session], Any]] = {
    **{verb: by_name(verb) for verb in FETCHES},
    "fetch @N": by_name("fetch_all", "sales.t@0"),
    "fetch into a table": by_name("fetch_all", to="sales.copy"),
    "stats": by_name("stats"),
    "check": by_name("check", rules=READS_ALL),
    "check another table by it": by_name("check", "sales.good", rules=IN_T),
    "reconcile": lambda s: s.dispatch(
        "dataset.reconcile", left="sales.good", right="sales.t", keys=["id"]
    ),
    "merge": merge,
}
OF_THE_LOG = READS | {
    "show": by_name("show"),
    "history": by_name("history"),
    "append": lambda s: write(s, "sales.t", rows(1)),
    "overwrite": lambda s: write(s, "sales.t", rows(1), mode="overwrite"),
    "dry run": lambda s: write(s, "sales.t", rows(1), dry_run=True),
}
OF_NO_FILE: dict[str, Callable[[Session], Any]] = {
    "annotate": by_name("annotate", note="ours"),
    "tables": lambda s: s.dispatch("dataset.tables"),
    "inspect_tables": lambda s: s.dispatch("dataset.inspect_tables", lake="sales"),
    "doctor": lambda s: s.dispatch("dataset.doctor", deep=True),
}
WRITES = {name: OF_THE_LOG[name] for name in ("append", "overwrite", "merge", "dry run")}


@contextlib.contextmanager
def damaged(damage: Damage, path: Path) -> Iterator[None]:
    undo = damage(path)
    try:
        yield
    finally:
        if undo is not None:
            undo()


def says(name: str, res: Any, answer: Answer, folder: Path) -> None:
    """`res` failed with this answer, and with nothing of the file, its place or its rows."""
    e = error(res)
    assert (e.code, e.category) == ("TABLE_UNREADABLE", answer.category), (name, e)
    assert answer.said in e.message and "sales.t" in e.message, (name, e)
    assert answer.advice in e.hint and "to_file" not in e.hint, (name, e)
    said = as_json(res)
    for never in (MARK, "part-0", ".parquet", folder.name + os.sep, folder.parent.as_posix()):
        assert never not in said, (name, never)


def in_the_lake(folder: Path) -> list[Path]:
    """Every file and folder of the lake, but toft's locks."""
    return sorted(p for p in folder.rglob("*") if "toft.locks" not in p.relative_to(folder).parts)


def ended(s: Session, first: Any) -> Any:
    """The last result of a cursor whose first batch is `first`, which is then no more."""
    res = first
    while res.status is Status.SUCCESS:
        res = s.next_batch(first.run_id)
    assert error(s.next_batch(first.run_id)).code == "CURSOR_NOT_FOUND"
    return res


def nothing_left(s: Session) -> bool:
    """Whether no temp scope is, of the session's or of a call's."""
    return not [p for p in toft_home().rglob("temp/scopes/*/*") if p.is_file()]


def before(patch: pytest.MonkeyPatch, method: str, act: Callable[[], Any]) -> None:
    """Run `act` once, right before the next call of this method of sales.t as deltalake has it."""
    real, waiting = getattr(deltalake.DeltaTable, method), [act]

    def acting(self: Any, *args: Any, **kwargs: Any) -> Any:
        if waiting and self.table_uri.rstrip("/\\").endswith("t"):
            waiting.pop()()
        return real(self, *args, **kwargs)

    patch.setattr(deltalake.DeltaTable, method, acting)
