"""What `storage.create` is killed in the middle of: a project that another module has it make under
an id it chose. No scope has the files that are there by then, so nothing else would tell them from
the owner's.

So what it is about to write is kept by that id before the first of it is written: the files that
are not there yet, with what each will hold, and the folders. The next call of that id takes away
exactly those and makes the project anew, and the hidden, child-only `storage.clear_begun` takes
them away when there is to be none. What was there before, or is changed since, is the owner's and
stays."""

from __future__ import annotations

import contextlib
import os
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import IO

from toft.core.ids import is_id
from toft.core.params import Params
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.dispatch import Outcome, Request
from toft.storage import projects, scopes, tree
from toft.storage.base import SCOPE_FIELD, StorageHandler
from toft.storage.catalog import ScopeRow, StorageCatalog
from toft.storage.configs import ProjectConfig

GIT = ".git"
FOLDER = "."  # the project's own
NEW = ""  # in the place of a file's SHA-256: a folder that was not there


def begin(
    cat: StorageCatalog,
    tenant: TenantContext,
    row: ScopeRow,
    config: ProjectConfig,
    source: dict[str, str] | None,
) -> projects.ToWrite:
    """What project `row` is made of, kept before any of it is written. What an earlier call began
    for it goes first."""
    clear(cat, tenant, row.name, row.id)
    what = projects.to_write(tenant, row, config, projects.new_debug_port(cat), source)
    root = scopes.scoped(tenant, row, writable=False)
    new = {rel: projects.digest(text.encode()) for rel, text in what.files.items()}
    new |= dict.fromkeys((GIT, *folders_of(what.files)), NEW)
    begun = {rel: held for rel, held in new.items() if not (root / rel).lexists()}
    if not root.is_dir():
        begun[FOLDER] = NEW
    with cat.transaction():
        cat.keep_made_files(row.id, begun)
    return what


def clear(cat: StorageCatalog, tenant: TenantContext, name: str, id_: str) -> bool:
    """Take away what a call for `id_` began in folder `name` and did not end; whether a folder that
    it made stays, as it holds something of the owner's."""
    begun = cat.made_files(id_)
    if not begun or cat.scope_with_id(id_) is not None:
        return False
    stays = False
    if cat.scope(name) is None and cat.nested(name) is None:  # else it is that one's by now
        folder = scopes.checked_folder(tenant, name)
        root = ScopedPath(scope=name, folder=folder, relative="", writable=True)
        try:
            if root.is_dir():
                take_away(root, begun)
                if FOLDER in begun:
                    scopes.undo_folders([folder])
                    stays = os.path.lexists(folder)
        except OSError as exc:
            if (busy := scopes.busy_error(exc, f"the folder of {name}")) is None:
                raise
            busy.hint = f"{scopes.CLOSE_HINT}, then retry: the rest of it goes then."
            raise busy from exc
    with cat.transaction():
        cat.forget_made_files(id_)
    return stays


def folders_of(files: Iterable[str]) -> set[str]:
    """The folders within the project's that these files are in."""
    every = {parent.as_posix() for rel in files for parent in PurePosixPath(rel).parents}
    return every - {FOLDER}


def take_away(root: ScopedPath, begun: dict[str, str]) -> None:
    for rel, sha256 in begun.items():
        if sha256 != NEW and (file := root / rel).is_file() and not file.is_link():
            file.unlink_if(_holds(sha256))
    if GIT in begun and (git := root / GIT).is_dir() and not git.is_link() and not has_work(git):
        tree.remove_tree(root, GIT)
    files = [rel for rel, held in begun.items() if held != NEW]
    for rel in sorted(folders_of(files), key=len, reverse=True):  # what is within goes first
        if (folder := root / rel).is_dir() and not folder.is_link():
            drop_staged(folder)
            if rel in begun:
                with contextlib.suppress(OSError):  # one that holds a file of someone else's
                    folder.rmdir()
    drop_staged(root)


def drop_staged(folder: ScopedPath) -> None:
    """Take away what a killed write left in a folder."""
    for entry in folder.iterdir():
        if entry.note is None and is_staged(entry.name) and entry.is_file():
            entry.unlink(missing_ok=True)


def is_staged(name: str) -> bool:
    """Whether a file has the name that a write gives it until it is whole
    (`toft.core.scoped_paths`)."""
    return name.startswith(".") and name.endswith(".tmp") and is_id(name[1:-4])


def _holds(sha256: str) -> Callable[[IO[bytes]], bool]:
    def same(file: IO[bytes]) -> bool:
        return projects.digest(file.read()) == sha256

    return same


def has_work(git: ScopedPath) -> bool:
    """Whether a repository has more than the one commit toft made: git's own log of where it stood
    has a line for each commit and each switch, and a file for what was stashed."""
    log = git / "logs/HEAD"
    lines = log.read_bytes().count(b"\n") if log.is_file() else 0
    return lines > 1 or (git / "refs/stash").lexists()


@dataclass(frozen=True, kw_only=True)
class ClearBegunParams(Params):
    scope: str = field(metadata=SCOPE_FIELD)
    id: str = field(metadata={"help": "The id the project was to be made under."})


class ClearBegun(StorageHandler):
    """Take away what a killed `storage.create` left of a project that is not to be made."""

    name = "storage.clear_begun"
    params_cls = ClearBegunParams
    hidden = True
    child_only = True

    def on_handle(self, request: Request[ClearBegunParams]) -> Outcome:
        p = request.params
        with StorageCatalog.for_tenant(self.tenant) as cat:
            stays = clear(cat, self.tenant, p.scope, p.id)
        return Outcome(report={"scope": p.scope, "stays": stays})


HANDLERS = (ClearBegun,)
