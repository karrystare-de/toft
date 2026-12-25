"""`storage.since_made`: whether a project that another module had storage make is still as toft
made it, for that module to ask before it takes the project back. It is known by its id, whatever
it is called by now, and what toft wrote in it by what each file held (`StorageCatalog.made_files`):
never by a name or a time."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from toft.core.checkout import LOCK
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import Outcome, Request
from toft.storage import scopes, trash
from toft.storage.base import StorageHandler
from toft.storage.catalog import read_catalog
from toft.storage.context import is_own
from toft.storage.lifecycle import CACHE, TOP_CACHES
from toft.storage.projects import digest
from toft.storage.template import CONTEXT_FOLDER

GIT = ".git"


@dataclass(frozen=True, kw_only=True)
class SinceMadeParams(Params):
    id: str = field(metadata={"help": "The id the project was made under."})


class SinceMade(StorageHandler):
    """What the owner did in a project since toft made it: the files that are theirs."""

    name = "storage.since_made"
    params_cls = SinceMadeParams
    safety_tier = "S0"
    reads_only = True
    recorded = False
    hidden = True
    child_only = True

    def on_handle(self, request: Request[SinceMadeParams]) -> Outcome:
        id_ = request.params.id
        with read_catalog(self.tenant) as cat:
            row = None if cat is None else cat.scope_with_id(id_)
            made = {} if cat is None else cat.made_files(id_)
            trashed = cat is not None and row is None and trash.holds_scope(cat, id_)
        report: dict[str, Any] = {
            "id": id_,
            "there": row is not None,
            "trashed": trashed,
            "name": row and row.name,
            "kind": row and row.kind,
            "status": row and row.status,
            "yours": [],
        }
        if row is not None:
            files = scopes.scoped(self.tenant, row, writable=False)
            try:
                report["yours"] = sorted(yours(files, made)) if files.is_dir() else []
            except OSError as exc:
                raise scopes.unreadable(row.name) from exc
        return Outcome(report=report)


def yours(files: ScopedPath, made: Mapping[str, str]) -> list[str]:
    """The paths in a project's folder that hold something of the owner's: each file that toft did
    not write or that was changed since, a link as itself, and git's folder once it has more than
    toft's first commit. What programs make again is nobody's: the venv, uv's lock and caches."""
    found = []
    pending = [(files, "")]
    while pending:
        folder, at = pending.pop()
        for entry in folder.iterdir():
            path = f"{at}/{entry.name}" if at else entry.name
            if entry.note or entry.is_link():
                found.append(path)
            elif entry.is_dir():
                if path == GIT:
                    found += [path] if has_work(entry) else []
                elif path not in TOP_CACHES and entry.name != CACHE:
                    pending.append((entry, path))
            elif not (path == LOCK or is_tofts(entry, path, made)):
                found.append(path)
    return found


def is_tofts(file: ScopedPath, path: str, made: Mapping[str, str]) -> bool:
    if path.startswith(f"{CONTEXT_FOLDER}/") and is_own(file):
        return True
    try:
        return path in made and digest(file.read_bytes()) == made[path]
    except HandlerError:
        return False


def has_work(git: ScopedPath) -> bool:
    """Whether a repository has more than the one commit toft made: git's own log of where it stood
    has a line for each commit and each switch, and a file for what was stashed."""
    log = git / "logs/HEAD"
    lines = log.read_bytes().count(b"\n") if log.is_file() else 0
    return lines > 1 or (git / "refs/stash").lexists()


HANDLERS = (SinceMade,)
