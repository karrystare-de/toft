"""The moves out of a temp scope that a session took over (`temp_take_over`): the files of the
job it finishes for a session that is gone. Each is kept on the temp scope's row just before it
is made, so when this session dies too, before its write is recorded, the next one tells a file
that was moved from one that never was: it writes neither twice, nor calls the first missing or
in the way. Every other temp scope dies with its session, and keeps none."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from typing import Any

from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.storage.catalog import StorageCatalog


class Moves:
    """The moves of one write from `staged` (a file or a folder in a temp scope) to `to`
    (`SCOPE:PATH`): of each file, by name, what its report says of it."""

    def __init__(
        self, cat: StorageCatalog | None, tenant: TenantContext, staged: ScopedPath, to: str
    ) -> None:
        self.tenant, self.scope = tenant, staged.scope
        self.way = [staged.relative, to]
        row = None if cat is None else cat.temp(staged.scope)
        self.on = row is not None and row.moving is not None
        kept = json.loads(row.moving or "{}") if row is not None else {}
        self.kept: dict[str, Any] = kept["files"] if kept.get("way") == self.way else {}

    def made_of(self, names: Sequence[str], staged: ScopedPath, to: ScopedPath) -> dict[str, Any]:
        """The files among `names`, each at its name in the folders `staged` and `to`, that a
        session that died had moved: what was kept of each."""
        found = (n for n in names if n in self.kept)
        return {n: self.kept[n] for n in found if self.made(n, staged / n, to / n)}

    def made(self, name: str, staged: ScopedPath, to: ScopedPath) -> bool:
        """Whether file `name` was moved from `staged` to `to` by a session that died: it left
        the temp scope, or (POSIX adds the new name, then drops the old) has both names."""
        if name not in self.kept:
            return False
        if not staged.lexists():
            return True
        return to.is_file() and os.path.samestat(staged.stat(), to.stat())

    def keep(self, files: Mapping[str, Any]) -> None:
        """Keep the moves about to be made, by name."""
        if self.on:
            with StorageCatalog.for_tenant(self.tenant) as cat:
                cat.moving(self.scope, json.dumps({"way": self.way, "files": dict(files)}))
