"""`storage.tally`: what the global view shows of a level's scopes."""

from __future__ import annotations

from typing import NamedTuple

from toft.core.errors import HandlerError
from toft.dispatch import Held, Span, Tallied, Tally, TallyHandler
from toft.storage.base import StorageHandler
from toft.storage.catalog import ScopeRow, read_catalog
from toft.storage.scopes import folder_missing, sized, unreadable

MISSING, UNREADABLE = folder_missing("").code, unreadable("").code


class _Size(NamedTuple):
    """What a scope takes; how many of its folders could not be read, and why."""

    bytes: int
    unread: int
    why: str | None


class TallyScopes(TallyHandler, StorageHandler):
    """Count the level's scopes and projects and, when asked, what they take (modules only).

    No temp scope is one of them, nor what is in the trash. A project that is archived is put away,
    so it is not told; its scope is. A folder that can't be read is one of `unread_folders`, and
    `bytes` is what the others take. Nothing is known of the bytes when all of them are such, nor of
    the lakes' when one of theirs is."""

    name = "storage.tally"

    def tally(self, span: Span, *, sizes: bool) -> Tally:
        with read_catalog(self.tenant) as catalog:
            rows = [] if catalog is None else catalog.scopes()
        held = {
            Held.SCOPES: len(rows),
            Held.PROJECTS: sum(row.kind == "project" and row.status != "archived" for row in rows),
        }
        if not sizes:
            return Tally(held)
        each = [(row.is_lake, self._size(row)) for row in rows]  # reads them whole, no catalog open
        unread = sum(one.unread for _, one in each)
        all_, lakes = (
            sum(one.bytes for _, one in each),
            sum(one.bytes for lake, one in each if lake),
        )
        lakes_unread = any(one.unread for lake, one in each if lake)
        return Tally(
            {
                **held,
                Held.BYTES: None if unread and not all_ else all_,
                Held.LAKE_BYTES: None if lakes_unread or (unread and not all_) else lakes,
                Held.UNREAD: unread,
            },
            unread=next((one.why for _, one in each if one.why), None),
        )

    def _size(self, row: ScopeRow) -> _Size:
        """Its own folder is one that can't be read when it is gone, or a link in its place."""
        try:
            size, said = sized(self.tenant, row)
        except (HandlerError, OSError):
            return _Size(0, 1, UNREADABLE)
        if any(one.code == MISSING for one in said):
            return _Size(0, 1, MISSING)
        return _Size(size["bytes"], size["unread"], UNREADABLE if size["unread"] else None)


TALLIED = Tallied(
    TallyScopes.name,
    held=(Held.SCOPES, Held.PROJECTS, Held.BYTES, Held.LAKE_BYTES, Held.UNREAD),
)
