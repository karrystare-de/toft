"""The SQL files of saved queries, in the module's own scope: `query/<artifact id>/<rev>.sql`,
each holding one revision's text exactly as it was saved, in UTF-8.

A query's folder is named by its id, so a rename moves no file and no name can be one that a
file system refuses or takes for another (`con`, `orders.`). A file is written whole before its
revision's row (`toft_query.saving`), so a row always had its file. A file can have no row: its
save died, or the catalog was lost. Nothing writes over one (`unlisted`). What is read is not
trusted: `read` gives a revision's text only when its size and its sha256 are the row's."""

from __future__ import annotations

import contextlib
import errno
import re
from collections.abc import Collection
from datetime import UTC, datetime

from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.scoped_paths import ScopedPath
from toft.dispatch.files import too_long
from toft_query.catalog import RevisionRow, digest

_NAME = re.compile(r"([1-9][0-9]{0,8})\.sql")  # a revision's file; no name of ours is longer


class SqlFiles:
    """The files in `folder`, the scope's own."""

    def __init__(self, folder: ScopedPath) -> None:
        self._folder = folder

    def read(self, row: RevisionRow) -> str | None:
        """The text of revision `row`, or None when its file is gone or is not the one saved."""
        sql = self.text(row.query_id, row.rev, row.bytes)
        if sql is not None and len(sql) == row.bytes and digest(sql) == row.sha256:
            return sql.decode("utf-8")
        return None

    def text(self, query_id: str, number: int, most: int) -> bytes | None:
        """What file `number` of a query holds, whatever it is; None for more than `most` bytes,
        or for one that is gone or no file (a folder, a link, a pipe)."""
        try:
            with self._file(query_id, number).open("rb") as file:
                held = file.read(most + 1)  # no more: another file may be any size
        except (HandlerError, OSError):
            return None
        return held if len(held) <= most else None

    def unlisted(self, query_id: str, listed: Collection[int]) -> list[int]:
        """The numbers of a query's files that are not among those `listed`, in order."""
        try:
            names = [entry.name for entry in (self._folder / query_id).iterdir()]
        except (HandlerError, OSError):
            return []  # no folder yet
        found = (_NAME.fullmatch(name) for name in names)
        return sorted({int(m[1]) for m in found if m is not None} - set(listed))

    def written_at(self, query_id: str, number: int) -> str:
        """When file `number` of a query was last written, as a revision says when it was
        saved."""
        moment = self._file(query_id, number).stat().st_mtime
        return stamp(datetime.fromtimestamp(moment, UTC))

    def write(self, query_id: str, rev: int, sql: bytes) -> None:
        """Write a revision's text; DISK_FULL, PATH_TOO_LONG or WRITE_FAILED, never in the
        system's words."""
        file: ScopedPath = self._file(query_id, rev)
        folder: ScopedPath = file.parent
        try:
            folder.mkdir(parents=True, exist_ok=True)
            file.write_bytes(sql)
        except OSError as exc:
            if long := too_long(exc, f"the file of revision {rev} could not be written"):
                raise long from None
            full = exc.errno == errno.ENOSPC
            raise HandlerError(
                ErrorCategory.RESOURCE,
                "DISK_FULL" if full else "WRITE_FAILED",
                f"the file of revision {rev} could not be written ({type(exc).__name__}): "
                "nothing was saved",
                "Free space on the disk that holds TOFT_HOME, then save it again."
                if full
                else f"Make sure that nothing but a file is at {file.relative} in the scope "
                "query and that no program holds it open, then save it again.",
            ) from None

    def discard(self, query_id: str, rev: int) -> None:
        """Remove what a save that failed wrote, and the query's folder when that leaves it
        empty; what can't be removed is written over by the next save."""
        file: ScopedPath = self._file(query_id, rev)
        folder: ScopedPath = file.parent
        with contextlib.suppress(HandlerError, OSError):
            file.unlink(missing_ok=True)
            folder.rmdir()

    def _file(self, query_id: str, rev: int) -> ScopedPath:
        return self._folder / query_id / f"{rev}.sql"
