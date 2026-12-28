"""The moves out of a temp scope that a session took over (`temp_take_over`): the files of the
job it finishes for a session that is gone. Each is kept on the temp scope's row just before it
is made, so when this session dies too, before its write is recorded, the next one tells a file
that was moved from one that never was: it writes neither twice, nor calls the first missing or
in the way. Every other temp scope dies with its session, and keeps none, but for a part of a job's
files (`storage.write_staged`): it may be killed with half of them moved, so it notes them all
before the first (`Notes`), and the session that goes on finds them, whether it writes a part or a
file alone."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from typing import Any

from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.storage.catalog import StorageCatalog


def left_for(staged: ScopedPath, to: ScopedPath) -> bool:
    """Whether a file whose move from `staged` to `to` was noted is moved: it left the temp scope,
    or (POSIX adds the new name, then drops the old) has both names."""
    if not staged.lexists():
        return True
    return to.is_file() and os.path.samestat(staged.stat(), to.stat())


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
        noted_to, report = _each(kept).get(staged.relative, (None, None))
        if noted_to == to:
            self.kept = {"": report}

    def made_of(self, names: Sequence[str], staged: ScopedPath, to: ScopedPath) -> dict[str, Any]:
        """The files among `names`, each at its name in the folders `staged` and `to`, that a
        session that died had moved: what was kept of each."""
        found = (n for n in names if n in self.kept)
        return {n: self.kept[n] for n in found if self.made(n, staged / n, to / n)}

    def made(self, name: str, staged: ScopedPath, to: ScopedPath) -> bool:
        """Whether file `name` was moved from `staged` to `to` by a session that died."""
        return name in self.kept and left_for(staged, to)

    def keep(self, files: Mapping[str, Any]) -> None:
        """Keep the moves about to be made, by name."""
        if self.on:
            with StorageCatalog.for_tenant(self.tenant) as cat:
                cat.moving(self.scope, json.dumps({"way": self.way, "files": dict(files)}))


class Notes:
    """The moves of a part of a job's files, each from its staged file to its place in a scope. All
    of a part are noted before the first is made, those of a session that died in the middle of
    this one included: none of the part was told yet. Those of the part before stay beside them, as
    what became of it may not be kept yet; not those of all, which would be written again for each
    part."""

    def __init__(self, cat: StorageCatalog | None, tenant: TenantContext) -> None:
        self._cat, self._tenant = cat, tenant
        self._left: dict[str, dict[str, Any]] = {}  # by temp scope: the row's notes before
        self._ours: dict[str, dict[str, Any]] = {}  # what this one notes

    def moved(self, staged: ScopedPath, to: ScopedPath, where: str) -> dict[str, Any] | None:
        """What the report says of `staged` when a session that died had moved it to `to`, called
        `where` (`SCOPE:PATH`); None for one that is still to be moved."""
        if staged.scope not in self._left:
            row = None if self._cat is None else self._cat.temp(staged.scope)
            self._left[staged.scope] = json.loads(row.moving or "{}") if row is not None else {}
        noted_to, report = _each(self._left[staged.scope]).get(staged.relative, (None, None))
        if noted_to != where or not left_for(staged, to):
            return None
        self.add(staged, where, report)
        return dict(report)

    def add(self, staged: ScopedPath, where: str, report: Mapping[str, Any]) -> None:
        self._ours.setdefault(staged.scope, {})[staged.relative] = (where, dict(report))

    def keep(self) -> None:
        """Keep the notes, in place of any there but the last part's."""
        with StorageCatalog.for_tenant(self._tenant) as cat, cat.transaction():
            for scope, each in self._ours.items():
                before = self._left[scope].get("each", {})
                cat.moving(scope, json.dumps({"each": each, "before": before}))


def _each(noted: Mapping[str, Any]) -> dict[str, Any]:
    """The moves that `Notes` noted, by the name of the staged file: of a part and the one before
    it."""
    return {**noted.get("before", {}), **noted.get("each", {})}
