"""The commit of a write: which version a run made, and an append whose commit came too late.

deltalake lets an append go through beside other appends only: it takes one for a reader of
the whole table. So when a merge, an overwrite or a delete commits while an append's rows are
still being read, the append is refused, though nothing in it depends on what changed. Its
rows may come once only, but by then they are in the table's folder, in files no version
names. `Append` finds these, by a mark that only they have, and commits them on the table as
it is now.

This module opens tables by their folder, and raises what deltalake and the file system do:
`tables` makes errors of that. Everything it is told of a table is in the table's log."""

from __future__ import annotations

import contextlib
import functools
import hashlib
import io
import json
import os
import re
import time
import unicodedata
from collections.abc import Iterable, Iterator
from pathlib import PurePath
from typing import TYPE_CHECKING, Any, NamedTuple
from urllib.parse import unquote

from toft.core.errors import HandlerError
from toft.core.ids import new_id
from toft.core.scoped_paths import ReadOnlyPath, ScopedPath
from toft_dataset.refs import DELTA_LOG

if TYPE_CHECKING:
    import pyarrow as pa

RUN_ID_KEY = "toft.run_id"  # the commit's custom metadata: which toft run wrote it
# and, of a table with a contract: the id of the one that the run tested its rows by, with the
# rules that they broke (`rulesets.broken`). It is known of this version, and of no other
CONTRACT_KEY, BROKEN_KEY = "toft.contract", "toft.broken"
ENTRY_HEAD = 2**20  # bytes of a log entry that tell it from another, with its size
MARK = "toft.write"  # in an append's files, on a column: which append made them
NO_VALUE = "__HIVE_DEFAULT_PARTITION__"  # a partition folder's name for null
CLOCKS_S = 3600.0  # the most a file system's clock may be behind this computer's
TRIES = 50  # an append's commits, each on a table that changed again: a few ms apart
_COMMIT = re.compile(r"(\d{20})\.json")
_CHECKPOINT = re.compile(r"(\d{20})\.checkpoint\..*parquet")  # in one file, or in parts


def newest(folder: ScopedPath) -> int:
    """The table's newest version, by the names in its log alone; -1 when it has none."""
    try:
        found = [_COMMIT.fullmatch(path.name) for path in (folder / DELTA_LOG).iterdir()]
    except (FileNotFoundError, NotADirectoryError):
        return -1
    return max((int(commit[1]) for commit in found if commit), default=-1)


def stamp(folder: ScopedPath) -> str:
    """The table's newest version and when its entry was written, by the log's folder alone;
    "" when it has none. A table made anew in another's place has another."""
    try:
        with os.scandir((folder / DELTA_LOG).os_path_to_read()) as listing:
            return _stamp_of(listing)
    except (FileNotFoundError, NotADirectoryError):
        return ""


def has_stamp(log: ReadOnlyPath, mark: str) -> bool:
    """Whether `mark` is still the table's `stamp`, by the log's own folder (`refs.log_of`): for who
    asks of thousands of tables. A folder that can't be looked into has none; `stamp` says why."""
    try:
        return _stamp_of(log.glob("*.json")) == mark
    except OSError:
        return False


def _stamp_of(log: Iterable[os.DirEntry[str] | ReadOnlyPath]) -> str:
    commits = (entry for entry in log if _COMMIT.fullmatch(entry.name))
    newest = max(commits, key=lambda entry: entry.name, default=None)
    if newest is None:
        return ""
    return f"{int(newest.name[:20])}.{newest.stat(follow_symlinks=False).st_mtime_ns}"


def info(folder: ScopedPath, version: int) -> tuple[dict[str, Any], str] | None:
    """What the commit of `version` says of itself, which may be nothing, and an id that is no
    other commit's: numbers come again when a table is made anew, or an older copy of it is
    written on, but its log entry names files that no other does. None when the entry is not
    there. A log that can't be read is an OSError or a ValueError."""
    log = (folder / DELTA_LOG).os_path_to_read()
    try:
        (entry,) = log.glob(f"{version:020}.json")  # not by a path of its own: see `made_by`
    except ValueError:
        return None
    return _entry_told(entry)


def _entry_told(entry: ReadOnlyPath) -> tuple[dict[str, Any], str]:
    """`info`'s answer from an entry's file, opened once: nearly each is a few KB."""
    with entry.open("rb", buffering=0) as raw:
        size = os.fstat(raw.fileno()).st_size
        head = raw.read(min(size, ENTRY_HEAD))
        lines: Iterable[bytes] = head.splitlines()
        if size > len(head):
            raw.seek(0)
            lines = io.BufferedReader(raw)
        found = next(filter(None, map(_commit_info, lines)), {})
    told = hashlib.sha256(head)
    told.update(str(size).encode())
    return found, told.hexdigest()[:16]


class Told(NamedTuple):
    """A version as its log entry tells of it: its number, the time its commit gives, as it gives
    it, and `info`'s id."""

    version: int
    timestamp: Any
    id: str


def told(log: ReadOnlyPath, version: int | None = None) -> Told | None:
    """The table's newest version, or `version`, by one look at the log's folder and at that entry:
    for who asks of hundreds of tables. `log` is the table's own folder, and no link
    (`refs.log_of`). None when it has no such entry. One that says nothing, as it was cut short, is
    a ValueError."""
    entries = {entry.name: entry for entry in log.glob("*.json") if _COMMIT.fullmatch(entry.name)}
    name = max(entries, default="") if version is None else f"{version:020}.json"
    if name not in entries:
        return None
    written = entries[name].stat(follow_symlinks=False)
    return Told(int(name[:20]), *_read_once(entries[name], written.st_mtime_ns, written.st_size))


@functools.lru_cache(maxsize=4096)
def _read_once(entry: ReadOnlyPath, mtime_ns: int, size: int) -> tuple[Any, str]:
    """When an entry says it was committed, and its id. An entry is written once, so a list that is
    asked for again opens only those that are new since: `mtime_ns` and `size` tell another file in
    its place."""
    said, id_ = _entry_told(entry)
    if not said:  # another tool may leave its commitInfo out, and never all of it
        with entry.open("rb") as lines:
            json.loads(lines.readline())
    return said.get("timestamp"), id_


def _commit_info(line: bytes) -> dict[str, Any] | None:
    if b'"commitInfo"' not in line or not isinstance(said := json.loads(line), dict):
        return None
    found = said.get("commitInfo")
    return found if isinstance(found, dict) else None


def has_none(folder: ScopedPath) -> bool:
    """Whether the table's log names no version, as a first write that was killed leaves it."""
    names = [path.name for path in (folder / DELTA_LOG).iterdir()]
    return not any(_COMMIT.fullmatch(name) or _CHECKPOINT.fullmatch(name) for name in names)


def gone(folder: ScopedPath, version: int) -> int | None:
    """The newest log entry that is not there, of those the older version `version` is made of:
    its own and those before it, back to a checkpoint. None when they are all there."""
    names = [path.name for path in (folder / DELTA_LOG).iterdir()]
    entries = {int(name[1]) for name in map(_COMMIT.fullmatch, names) if name}
    since = _checkpoint(names, version)
    return next((v for v in range(version, since, -1) if v not in entries), None)


def emptied(folder: ScopedPath, version: int, since: int | None = None) -> int | None:
    """The newest log entry of no bytes, of those `version` is made of, or of those later than
    `since`; None when there is none. deltalake takes one for a version that changed nothing."""
    log = (folder / DELTA_LOG).os_path_to_read()
    with os.scandir(log) as listing:
        entries = {entry.name: entry for entry in listing}
    first = _checkpoint(entries, version) if since is None else since
    found = {int(name[1]): name[0] for name in map(_COMMIT.fullmatch, entries) if name}
    empty = (v for v in found if first < v <= version and not entries[found[v]].stat().st_size)
    # a listing may tell the size a file had before it was closed: the file itself has the word
    sure = (v for v in empty if not (log / found[v]).stat().st_size)
    return max(sure, default=None)


def made_of_gone(folder: ScopedPath, versions: Iterable[int]) -> set[int]:
    """Those of `versions` that `gone` finds an entry missing of, by one look at the log."""
    names = [path.name for path in (folder / DELTA_LOG).iterdir()]
    entries = {int(name[1]) for name in map(_COMMIT.fullmatch, names) if name}
    whole = {int(name[1]) for name in map(_CHECKPOINT.fullmatch, names) if name}
    asked, found, is_whole = set(versions), set(), True
    for version in range(max(asked, default=-1) + 1):
        is_whole = version in whole or (is_whole and version in entries)
        if version in asked and not is_whole:
            found.add(version)
    return found


def files_changed(entry: ReadOnlyPath) -> tuple[set[str], set[str]]:
    """The data files that a log entry adds and those that it lets go, by their paths in it."""
    changed: dict[str, set[str]] = {"add": set(), "remove": set()}
    with entry.open("rb") as lines:
        for line in lines:
            for kind in changed:
                if f'"{kind}"'.encode() in line and (action := json.loads(line).get(kind)):
                    changed[kind].add(str(action["path"]))
    return changed["add"], changed["remove"]


def _checkpoint(names: Iterable[str], version: int) -> int:
    """The newest checkpoint at or before `version`, which needs no entry up to it; -1: none."""
    whole = (int(name[1]) for name in map(_CHECKPOINT.fullmatch, names) if name)
    return max((v for v in whole if v <= version), default=-1)


def is_another(folder: ScopedPath, table: Any) -> bool:
    """Whether the table in `folder` is not the one that was opened as `table`, but a new one in
    its place. False when its log can't be read."""
    from deltalake import DeltaTable
    from deltalake.exceptions import DeltaError

    try:
        now = DeltaTable(str(folder.os_path_to_read()))
    except (DeltaError, OSError):
        return False
    return now.metadata().id != table.metadata().id


def made_by(folder: ScopedPath, run_id: str, *, after: int) -> int | None:
    """The version later than `after` that run `run_id` committed; None when it made none. A
    log that can't be read is an OSError or a ValueError, never None."""
    if (last := newest(folder)) <= after:
        return None
    log = (folder / DELTA_LOG).os_path_to_read()
    for version in range(last, after, -1):
        # not by a path of its own: deltalake gives an entry a second name for a moment, as it
        # commits it, and a file with two is refused
        (entry,) = log.glob(f"{version:020}.json")
        with entry.open(encoding="utf-8") as lines:
            infos = (json.loads(line).get("commitInfo") for line in lines if run_id in line)
            if any(info and info.get(RUN_ID_KEY) == run_id for info in infos):
                return version
    return None


class Append:
    """An append of run `run_id` to `table`, in `folder`, whose files can be told from others'."""

    def __init__(self, folder: ScopedPath, table: Any, run_id: str) -> None:
        self._folder = folder
        self._run_id = run_id
        self._after = table.version()
        self._made_for = _what_rows_must_keep(table)
        self._partitions: list[str] = table.metadata().partition_columns
        self._texts: dict[str, set[str]] = {}  # a text partition's values
        self._mark, self._began = new_id(), time.time()  # noqa: TID251  # as files have it

    def marked(self, schema: pa.Schema, rows: Iterator[pa.RecordBatch]) -> pa.RecordBatchReader:
        """The rows for deltalake, with the mark on a column: it keeps that in each file it
        writes for them, and in an append nowhere else. A partition's column is in no file."""
        import pyarrow as pa

        kept = [i for i, name in enumerate(schema.names) if name not in self._partitions]
        for at in kept[:1]:
            column = schema.field(at)
            mark = {**(column.metadata or {}), MARK: self._mark}
            schema = schema.set(at, column.with_metadata(mark))
        texts = [name for name in self._partitions if pa.types.is_string(schema.field(name).type)]
        self._texts = {name: set() for name in texts}
        return pa.RecordBatchReader.from_batches(schema, self._seen(rows) if texts else rows)

    def _seen(self, rows: Iterator[pa.RecordBatch]) -> Iterator[pa.RecordBatch]:
        import pyarrow.compute as pc

        for batch in rows:
            for name, values in self._texts.items():
                values.update(pc.unique(batch.column(name)).drop_null().to_pylist())
            yield batch

    def again(self, rows: int) -> int | None:
        """Commit the files of the append's `rows` rows on the table as it is now: the version.
        None when that can't be: the table has other columns, partitions or rules of its own, or
        not every file was found."""
        from deltalake import CommitProperties, DeltaTable
        from deltalake.exceptions import CommitFailedError

        kept = {RUN_ID_KEY: self._run_id, "operationMetrics": {"num_added_rows": rows}}
        adds = self._adds(rows)
        if adds is None:
            return None
        for _ in range(TRIES):
            table = DeltaTable(str(self._folder.os_path_to_write()))
            if _what_rows_must_keep(table) != self._made_for:
                return None
            try:
                table.create_write_transaction(
                    adds,
                    "append",
                    table.schema(),
                    partition_by=self._partitions,
                    commit_properties=CommitProperties(kept),
                )
            except CommitFailedError:
                version = made_by(self._folder, self._run_id, after=self._after)
                if version is not None:
                    return version
            else:  # `table` is then at this version, or a later one
                return made_by(self._folder, self._run_id, after=self._after) or table.version()
        return None

    def discard(self) -> None:
        """Remove the append's files, if the log can say that no version has them. One that
        can't be removed is left."""
        with contextlib.suppress(OSError, ValueError, HandlerError):
            if made_by(self._folder, self._run_id, after=self._after) is None:
                for path, _ in self._files():
                    with contextlib.suppress(OSError, HandlerError):  # a name toft can't serve
                        self._folder.joinpath(*path.parts).unlink()

    def _adds(self, rows: int) -> list[Any] | None:
        """The append's files as a commit names them; None when they lack a row, or a file's
        partition can't be told."""
        from deltalake.transaction import AddAction

        files = self._files()
        if sum(count for _, count in files) != rows:
            return None
        partitions = {path.parent: self._partition(path.parent) for path, _ in files}
        if None in partitions.values():
            return None
        root = self._folder.os_path_to_read()
        return [
            AddAction(
                path.as_posix(),
                (stat := (root / path).stat()).st_size,
                partitions[path.parent],
                int(stat.st_mtime * 1000),
                True,
                json.dumps({"numRecords": count}),
            )
            for path, count in files
        ]

    def _files(self) -> list[tuple[PurePath, int]]:
        """Each file with the append's mark, by its path in the table's folder, and its rows. Of
        the folder's files only those written since it began are opened."""
        import pyarrow.parquet as pq

        root, since = self._folder.os_path_to_read(), self._began - CLOCKS_S
        found: list[tuple[PurePath, int]] = []
        for path in root.glob("*/" * len(self._partitions) + "*.parquet"):
            inside = PurePath(path.relative_to(root))
            if inside.parts[0] == DELTA_LOG or path.stat().st_mtime < since:
                continue
            with contextlib.suppress(OSError, ValueError), path.open("rb") as raw:  # half a file
                file = pq.ParquetFile(raw)
                marks = [(column.metadata or {}).get(MARK.encode()) for column in file.schema_arrow]
                if self._mark.encode() in marks:
                    found.append((inside, file.metadata.num_rows))
        return found

    def _partition(self, folder: PurePath) -> dict[str, str | None] | None:
        """The partition values of the files in `folder`, by its name; None when two of the
        rows' own texts would have that name (`_as_a_folder`)."""
        values: dict[str, str | None] = {}
        for part in folder.parts:
            name, _, value = part.partition("=")
            name, value = unquote(name), unquote(value)
            if value == NO_VALUE:
                values[name] = None
            elif name in self._texts:
                texts = _as_a_folder(self._texts[name]).get(_folded(value), [])
                if len(texts) != 1:
                    return None
                values[name] = texts[0]
            else:
                values[name] = value
        return values


def _as_a_folder(texts: Iterable[str]) -> dict[str, list[str]]:
    """The texts by the name each has as a folder, on a file system that knows no case."""
    named: dict[str, list[str]] = {}
    for text in texts:
        named.setdefault(_folded(text), []).append(text)
    return named


def _folded(name: str) -> str:
    """`name` as Windows and macOS compare it: no case, one form of an accent, and no dot or
    space at its end."""
    return unicodedata.normalize("NFC", name).casefold().rstrip(". ")


def _what_rows_must_keep(table: Any) -> tuple[Any, ...]:
    """What the table asks of rows, and that it is still the same one: new rows were fitted to
    its columns, partitions and rules of its own (its properties)."""
    about = table.metadata()
    return (
        about.id,
        about.partition_columns,
        about.configuration,
        table.schema().to_json(),
        table.protocol(),
    )
