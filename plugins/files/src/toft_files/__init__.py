"""toft-files: files into Arrow and back. CSV, JSON, JSON Lines, Parquet, Excel and XML files
read from a storage scope, a pattern of files or a path outside toft, through the fetch verbs;
a table written as any of them, in main."""

from __future__ import annotations

from toft.dispatch import ModuleSpec
from toft_files import handlers, packing, showing, unpacking, writing
from toft_files.configs import FilesConfig
from toft_files.facade import FilesFacade

# owns_scope=False: files reads the scopes a person names, through storage, and keeps nothing
MODULE = ModuleSpec(
    "files",
    FilesConfig,
    (
        *handlers.HANDLERS,
        *showing.HANDLERS,
        *writing.HANDLERS,
        *packing.HANDLERS,
        *unpacking.HANDLERS,
    ),
    loads=tuple(
        f"toft_files.types.{package}.reader"
        for package in ("csv", "json", "parquet", "excel", "xml")
    ),
    facade=FilesFacade,  # s.files.write(table, ...)
)

__all__ = ["MODULE"]
