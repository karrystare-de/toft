"""What the docs catalog keeps of the library files: which stored file each one is, and what it was
when it was added.

A library file is kept under its artifact's id, which has its title, tags, description and status.
Here are the things only a file has: where in the library it is stored (`stored`, under `files/` of
the module's own scope), the name it had, its type by its bytes, its size and SHA-256 (so the same
file is stored once), where it came from, and since when it is in the trash."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from toft.core.catalog import Catalog
from toft_docs.library_types import FileType

_TRASHED_OK = """(trashed_at IS NULL OR (trashed_at LIKE '____-__-__T__:__:__%+00:00'
    AND datetime(trashed_at) IS NOT NULL))"""
MIGRATION = f"""
    CREATE TABLE library_files (
        id TEXT NOT NULL PRIMARY KEY,
        stored TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        media TEXT NOT NULL,
        bytes INTEGER NOT NULL CHECK (bytes >= 0),
        sha256 TEXT NOT NULL CHECK (length(sha256) = 64),
        source TEXT,
        added_at TEXT NOT NULL,
        trashed_at TEXT CHECK ({_TRASHED_OK})
    ) STRICT;
    CREATE INDEX library_files_same ON library_files (bytes, sha256);
    """
_COLUMNS = "id, stored, name, media, bytes, sha256, source, added_at, trashed_at"


@dataclass(frozen=True, kw_only=True)
class LibraryRow:
    """A library file as the docs catalog keeps it."""

    id: str
    stored: str  # KEY/NAME, under the library's `files/`
    name: str
    media: str
    bytes: int
    sha256: str
    source: str | None
    added_at: str
    trashed_at: str | None = None

    @property
    def type(self) -> FileType:
        return FileType(self.media)


class LibraryTable(Catalog):
    """The part of `DocsCatalog` that has the library files."""

    def library_file(self, id_: str) -> LibraryRow | None:
        found = self.library_files("id = ?", id_)
        return found[0] if found else None

    def library_files(self, where: str = "TRUE", *args: Any) -> list[LibraryRow]:
        sql = f"SELECT {_COLUMNS} FROM library_files WHERE {where} ORDER BY id"
        return self.query(sql, args, row=LibraryRow)

    def has_library_size(self, size: int) -> bool:
        return (
            self.one("SELECT 1 AS one FROM library_files WHERE bytes = ? LIMIT 1", (size,))
            is not None
        )

    def library_trash(self, ids: Collection[str]) -> set[str]:
        """Those of `ids` that are in the trash."""
        gone = self.library_files("trashed_at IS NOT NULL")
        return {row.id for row in gone} & set(ids)

    def library_trashed_before(self, at: str) -> list[LibraryRow]:
        """Those that were in the trash by `at`; none whose date can't be read."""
        return self.library_files(f"trashed_at <= ? AND {_TRASHED_OK}", at)

    def add_library_file(self, row: LibraryRow) -> None:
        marks = ", ".join("?" * len(_COLUMNS.split(", ")))
        self.execute(
            f"INSERT INTO library_files ({_COLUMNS}) VALUES ({marks})",
            (row.id, row.stored, row.name, row.media, row.bytes, row.sha256, row.source,
             row.added_at, row.trashed_at),
        )  # fmt: skip

    def set_library_source(self, id_: str, source: str | None) -> None:
        self.execute("UPDATE library_files SET source = ? WHERE id = ?", (source, id_))

    def set_library_trashed(self, id_: str, at: str | None) -> None:
        self.execute("UPDATE library_files SET trashed_at = ? WHERE id = ?", (at, id_))

    def set_library_contents(self, id_: str, media: str, size: int, sha256: str) -> None:
        sql = "UPDATE library_files SET media = ?, bytes = ?, sha256 = ? WHERE id = ?"
        self.execute(sql, (media, size, sha256, id_))

    def rekey_library_file(self, id_: str, to: str) -> None:
        """Keep it under another id."""
        self.execute("UPDATE library_files SET id = ? WHERE id = ?", (to, id_))

    def forget_library_file(self, id_: str) -> None:
        self.execute("DELETE FROM library_files WHERE id = ?", (id_,))
