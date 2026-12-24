"""What the library's tests share: files of each type, and how one is added."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from toft.core.tenant import toft_home
from toft.session import Session

from .conftest import catalog_file, ok, rows

PNG = (
    b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR\0\0\0\2\0\0\0\2\x08\2\0\0\0\xfd\xd4\x9as"
    b"\0\0\0\x0fIDATx\x9cc\xf8\x0f\4\x0c\x10\n\0\x18\xef\3\xfd\xc6\xab\xac\xb5\0\0\0\0IEND\xaeB`\x82"
)
PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"
SLIDES = b"PK\3\4\x14\0\6\0\x08\0" + b"slides" * 40


def add(s: Session, file: Path | str, **params: Any) -> dict[str, Any]:
    """Add the file, as `docs.library_add` reports it."""
    return ok(s.dispatch("docs.library_add", file=str(file), **params))


def folder(level: str = "t") -> Path:
    """Where the level's library files are."""
    return toft_home() / "tenants" / level / "files" / "library" / "files"


def stored(level: str = "t") -> list[bytes]:
    """The bytes of each stored file, in no order that means anything."""
    return sorted(path.read_bytes() for path in folder(level).rglob("*") if path.is_file())


def files(columns: str = "*", level: str = "t") -> list[tuple[Any, ...]]:
    """What the docs catalog keeps of the library files."""
    if not catalog_file(level).exists():
        return []
    return rows(f"SELECT {columns} FROM library_files ORDER BY id", level=level)


def put(s: Session, name: str, data: bytes, **params: Any) -> dict[str, Any]:
    """Add the bytes under a name, as a page does."""
    return ok(s.dispatch("docs.library_put", value=data, name=name, **params))
