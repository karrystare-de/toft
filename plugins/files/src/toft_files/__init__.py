"""toft-files: files into Arrow. CSV, JSON, JSON Lines, Parquet, Excel and XML files read
from a storage scope, a pattern of files or a path outside toft, through the fetch verbs."""

from __future__ import annotations

from toft.dispatch import ModuleSpec
from toft_files import handlers
from toft_files.configs import FilesConfig

# owns_scope=False: files reads the scopes a person names, through storage, and keeps nothing
MODULE = ModuleSpec("files", FilesConfig, handlers.HANDLERS)

__all__ = ["MODULE"]
