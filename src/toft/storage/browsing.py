"""`storage.browse`: what is in one folder of a scope, for the owner to look through (the
console's Storage screen, `toft storage browse`). Every path goes through a scoped path, so
nothing outside the scope is ever listed. A link is listed as one, and a path through it is taken
as every operation takes one: only to a place inside the scope. An entry toft can't look at, or
can't open by its name, is listed as that: one bad entry breaks only itself."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from itertools import islice
from typing import Any

from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.scoped_paths import ScopedPath, unservable
from toft.dispatch import Outcome, Request
from toft.storage.base import SCOPE_FIELD, StorageHandler
from toft.storage.catalog import read_catalog
from toft.storage.reading import name_matches
from toft.storage.scopes import (
    file_not_found,
    find_scope,
    folder_missing,
    refuse_temp,
    scoped,
    unreadable,
    validate_scope_name,
)

SHOWN = 200
MOST = 1000  # entries in one answer: more are found by part of a name
COUNTED = 1000  # entries counted of a folder that is listed: it may hold millions


class Entry(StrEnum):
    """What an entry of a folder is. `other`: a pipe or a device."""

    FOLDER = "folder"
    FILE = "file"
    LINK = "link"
    OTHER = "other"


@dataclass(frozen=True, kw_only=True)
class BrowseParams(Params):
    scope: str = field(metadata=SCOPE_FIELD)
    dir: str = field(
        default="",
        metadata={
            "help": "The folder in the scope (default: its top folder).",
            "positional": True,
            "complete": "scope_path",
        },
    )
    name: str | None = field(
        default=None,
        metadata={
            "help": "Only entries with these words in the name, or a glob (*.csv); any case."
        },
    )
    limit: int = field(
        default=SHOWN, metadata={"help": f"At most this many entries, up to {MOST:,}."}
    )


class Browse(StorageHandler):
    """List what is in a folder of a scope.

    Its folders come first, then its files, each with its size and when it changed. Any scope but
    a temp scope is listed, whoever owns it. A link is listed as one, and followed only to a place
    in the scope. A folder has no size here (storage show --size counts a whole scope), but how
    many entries it has: 1,000 stands for any more."""

    name = "storage.browse"
    params_cls = BrowseParams
    safety_tier = "S0"
    reads_only = True
    history_keys = ("total", "more")
    tables = {
        "entries": {
            "name": str, "kind": str, "bytes": int, "entries": int, "modified": str, "why": str,
        }
    }  # fmt: skip

    def on_handle(self, request: Request) -> Outcome:
        p: BrowseParams = request.params
        if not 1 <= p.limit <= MOST:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"`limit` must be from 1 to {MOST}",
                "To find an entry among more, give part of its name: --name orders",
            )
        with read_catalog(self.tenant) as cat:
            row = find_scope(cat, validate_scope_name(p.scope), self.requester(request).reserved)
            refuse_temp(row, "browsing it")
        folder = scoped(self.tenant, row, p.dir, writable=False)
        entries = sorted(listed_in(folder, row.name), key=place_of)
        if p.name:
            entries = [e for e in entries if name_matches(e.name, p.name)]
        report = {
            "scope": row.name,
            "dir": folder.relative,
            "entries": [shown_entry(e) for e in entries[: p.limit]],
            "total": len(entries),
            "more": len(entries) > p.limit,
        }
        return Outcome(report=report)


def listed_in(folder: ScopedPath, scope: str) -> list[os.DirEntry[str]]:
    """What is right in `folder`; the refusal that says why when it can't be listed."""
    if not folder.is_dir():
        if not folder.relative:
            raise folder_missing(scope)
        if folder.exists():
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "NOT_A_FOLDER",
                "the path is a file, not a folder",
                f"List the folder it is in: toft storage browse {scope}",
            )
        raise file_not_found(folder.parent.os_path_to_read(), folder.name, scope)
    try:
        with os.scandir(folder.os_path_to_read()) as listing:
            return list(listing)
    except OSError:  # no right to it, or the disk fails
        raise unreadable(scope) from None


def _is_link(entry: os.DirEntry[str]) -> bool:
    return entry.is_symlink() or entry.is_junction()


def _is_folder(entry: os.DirEntry[str]) -> bool:
    return entry.is_dir(follow_symlinks=False) and not entry.is_junction()


def place_of(entry: os.DirEntry[str]) -> tuple[bool, str, str]:
    """Where an entry stands in its list: folders first, by name in any case."""
    return not _is_folder(entry), entry.name.casefold(), entry.name


def shown_entry(entry: os.DirEntry[str]) -> dict[str, Any]:
    kind = Entry.LINK if _is_link(entry) else Entry.FOLDER if _is_folder(entry) else Entry.FILE
    size = modified = None
    try:
        # the file's own word: on Windows its folder's entry (`entry.stat`) has the size it had
        # when it was last closed, so one that is being written would show 0 B
        found = os.lstat(entry.path)
    except OSError:  # gone meanwhile, or toft may not look at it: its name is all there is
        pass
    else:
        modified = _moment(found.st_mtime)
        if kind is Entry.FILE:
            size = found.st_size
            if not stat.S_ISREG(found.st_mode):
                kind, size = Entry.OTHER, None
    why = unservable(entry.name)
    return {
        "name": entry.name,
        "kind": kind,
        "bytes": size,
        "entries": _held(entry.path) if kind is Entry.FOLDER else None,
        "modified": modified,
        "why": None if why is None else f"toft can't open it: its name {why}",
    }


def _held(folder: str) -> int | None:
    """How many entries a folder has, COUNTED at most; None for one toft may not read."""
    try:
        with os.scandir(folder) as listing:
            return sum(1 for _ in islice(listing, COUNTED))
    except OSError:
        return None


def _moment(seconds: float) -> str | None:
    """A file's time as toft writes one; None for one no calendar has (a damaged disk's)."""
    try:
        return stamp(datetime.fromtimestamp(seconds, UTC))
    except (ValueError, OverflowError, OSError):
        return None


HANDLERS = (Browse,)
