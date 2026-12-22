"""The SQL files of saved queries, in the module's own scope: `query/<artifact id>/<rev>.sql`,
each holding one revision's text exactly as it was saved, in UTF-8.

A query's folder is named by its id, so a rename moves no file and no name can be one that a
file system refuses or takes for another (`con`, `orders.`). A file is written whole before its
revision's row (`toft_query.saved`), so a row always had its file; one that a save left with no
row (its process died) is written over by the next. What is read is not trusted: `read` gives a
revision's text only when its size and its sha256 are the row's."""

from __future__ import annotations

import contextlib
import errno
import hashlib

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.scoped_paths import ScopedPath
from toft_query.catalog import RevisionRow


def digest(sql: bytes) -> str:
    return hashlib.sha256(sql).hexdigest()


class SqlFiles:
    """The files in `folder`, the scope's own."""

    def __init__(self, folder: ScopedPath) -> None:
        self._folder = folder

    def read(self, row: RevisionRow) -> str | None:
        """The text of revision `row`, or None when its file is gone or is not the one saved."""
        try:
            with self._file(row.query_id, row.rev).open("rb") as file:
                sql = file.read(row.bytes + 1)  # no more: another file may be any size
            if len(sql) == row.bytes and digest(sql) == row.sha256:
                return sql.decode("utf-8")
        except (HandlerError, OSError, UnicodeDecodeError):
            pass  # gone, a folder, a link, a pipe: not the file that was saved
        return None

    def write(self, query_id: str, rev: int, sql: bytes) -> None:
        """Write a revision's text; DISK_FULL or WRITE_FAILED, never in the system's words."""
        file: ScopedPath = self._file(query_id, rev)
        folder: ScopedPath = file.parent
        try:
            folder.mkdir(parents=True, exist_ok=True)
            file.write_bytes(sql)
        except OSError as exc:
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
