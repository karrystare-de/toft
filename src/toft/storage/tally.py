"""`storage.tally`: what the global view shows of a level's scopes."""

from __future__ import annotations

from toft.core.errors import HandlerError
from toft.dispatch import Held, Span, Tallied, Tally, TallyHandler
from toft.storage.base import StorageHandler
from toft.storage.catalog import ScopeRow, read_catalog
from toft.storage.scopes import sized


class TallyScopes(TallyHandler, StorageHandler):
    """Count the level's scopes and projects and, when asked, what they take (modules only).

    No temp scope is one of them, nor what is in the trash. A project that is archived is put away,
    so it is not told; its scope is."""

    name = "storage.tally"

    def tally(self, span: Span, *, sizes: bool) -> Tally:
        with read_catalog(self.tenant) as catalog:
            rows = [] if catalog is None else catalog.scopes()
        held = {
            Held.SCOPES: len(rows),
            Held.PROJECTS: sum(row.kind == "project" and row.status != "archived" for row in rows),
        }
        if sizes:  # each reads a whole folder, with no catalog open
            held |= dict.fromkeys((Held.BYTES, Held.LAKE_BYTES, Held.UNREAD), 0)
            for row in rows:
                bytes_, unread = self._size(row)
                held[Held.BYTES] += bytes_
                held[Held.LAKE_BYTES] += bytes_ if row.is_lake else 0
                held[Held.UNREAD] += unread
        return Tally(held)

    def _size(self, row: ScopeRow) -> tuple[int, int]:
        """What a scope takes, and how many of its folders could not be read: its own is one, when
        it is gone or a link stands in its place."""
        try:
            size, said = sized(self.tenant, row)
        except (HandlerError, OSError):
            return 0, 1
        return size["bytes"], size["unread"] or len(said)


TALLIED = Tallied(
    TallyScopes.name,
    held=(Held.SCOPES, Held.PROJECTS, Held.BYTES, Held.LAKE_BYTES, Held.UNREAD),
)
