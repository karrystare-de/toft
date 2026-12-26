"""How large a table was at a moment gone by, by its log alone: the files that its version of that
moment is made of. The files of older versions, which the table's folder may still hold, are in no
newer one, so they are not in the size.

The log is read as `commits` reads it, without deltalake: no table is opened, and nothing is
written. A cleaned-up log tells of no moment before its oldest checkpoint; what it can't tell is
None, never 0."""

from __future__ import annotations

import json
import re
from bisect import bisect_left
from collections.abc import Mapping, Sequence
from typing import Any

from toft.core.scoped_paths import ReadOnlyPath

_COMMIT = re.compile(r"(\d{20})\.json")
_CHECKPOINT = re.compile(r"(\d{20})\.checkpoint(?:\.\d{10}\.(\d{10}))?\.parquet")


def sizes_at(log: ReadOnlyPath, moments: Sequence[float]) -> list[int | None]:
    """The bytes of the table, whose own log this is, at each of `moments` (in seconds since 1970,
    the earliest first), of what was committed before it: 0 before its first version, and None
    before the oldest one that a cleaned-up log still tells of. An OSError or a ValueError for a log
    that can't be read, or misses an entry."""
    entries = {entry.name: entry for entry in log.glob("*")}
    commits = {
        int(found[1]): entries[found[0]] for found in map(_COMMIT.fullmatch, entries) if found
    }
    parts = _checkpoints(entries)
    newest = max((*commits, *parts), default=-1)
    base = None if newest < 0 else _base(commits, parts, newest, moments[0])
    if base is None:
        raise ValueError("an entry of the table's log is not there")
    files = {} if base < 0 else _checkpoint(parts[base])
    # from when each version counts, and how large it is; before the first of them nothing is known,
    # but where that is the version the table was made by
    since: list[float] = [] if base < 0 else [_written(parts[base], commits.get(base))]
    size: list[int] = [] if base < 0 else [sum(files.values())]
    for version in range(base + 1, newest + 1):
        at, grew = _replay(commits[version], files)
        since.append(max(at, since[-1]) if since else at)  # a clock may have been set back
        size.append(grew + (size[-1] if size else 0))
    before = 0 if base < 0 else None
    return [size[n - 1] if (n := bisect_left(since, one)) else before for one in moments]


def _checkpoints(entries: Mapping[str, ReadOnlyPath]) -> dict[int, list[ReadOnlyPath]]:
    """The files of each version's checkpoint. One of several files says in their names how many
    there are, and is none while one of them is missing: who writes it may have been stopped."""
    found: dict[tuple[int, int], list[ReadOnlyPath]] = {}
    for name in map(_CHECKPOINT.fullmatch, entries):
        if name:
            found.setdefault((int(name[1]), int(name[2] or 1)), []).append(entries[name[0]])
    return {version: files for (version, many), files in found.items() if len(files) == many}


def _base(
    commits: dict[int, ReadOnlyPath], parts: dict[int, Any], newest: int, first: float
) -> int | None:
    """The version to begin at: a checkpoint, or -1 for a log that is there from its first entry.
    The last that is older than `first`, else the oldest there is; None when an entry is missing
    after each."""
    after = newest  # each entry later than this one is there
    while after in commits:
        after -= 1
    whole = [version for version in sorted(parts) if version >= after]
    if after < 0:
        whole = [-1, *whole]
    old = [v for v in whole if v < 0 or _written(parts[v], commits.get(v)) <= first]
    return old[-1] if old else (whole[0] if whole else None)


def _written(parts: Sequence[ReadOnlyPath], commit: ReadOnlyPath | None) -> float:
    """When the version of a checkpoint was committed: by its own entry, or as late as the
    checkpoint was written, when that is gone."""
    if commit is not None:
        return _replay(commit, {})[0]
    return max(part.stat().st_mtime for part in parts)


def _checkpoint(parts: Sequence[ReadOnlyPath]) -> dict[str, int]:
    """The files of a checkpoint's version, each with its bytes."""
    import pyarrow.parquet as pq

    files = {}
    for part in parts:
        with part.open("rb") as raw:
            adds = pq.ParquetFile(raw).read(columns=["add.path", "add.size"]).column("add")
        files |= {add["path"]: add["size"] for add in adds.to_pylist() if add is not None}
    return files


def _replay(entry: ReadOnlyPath, files: dict[str, int]) -> tuple[float, int]:
    """Change `files` as this commit did: when it was made, and by how many bytes they grew. A path
    that it both takes out and puts in is there after it, whichever line comes first."""
    at, grew, adds = None, 0, []
    with entry.open("rb") as lines:
        for line in lines:
            if line.isspace():
                continue
            said = json.loads(line)
            if not isinstance(said, dict):
                raise ValueError("an entry of a table's log holds something else")
            if add := said.get("add"):
                adds.append(add)
            elif remove := said.get("remove"):
                grew -= files.pop(remove["path"], 0)
            elif info := said.get("commitInfo"):
                at = info.get("timestamp")
    for add in adds:
        grew += int(add["size"]) - files.get(add["path"], 0)
        files[add["path"]] = int(add["size"])
    return (at / 1000 if isinstance(at, int | float) else entry.stat().st_mtime), grew
