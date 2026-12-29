"""toft-inbox: quick capture, and the Inbox where what was captured waits to be sorted. It keeps
nothing of its own but what its undo needs: a capture is a document, a task or a library file."""

from __future__ import annotations

from toft.core.config import ModuleConfig
from toft.dispatch import ModuleSpec, NameSource, to_undo
from toft_inbox.capturing import HANDLERS as CAPTURING
from toft_inbox.catalog import InboxCatalog
from toft_inbox.listing import HANDLERS as LISTING
from toft_inbox.params import WAITING
from toft_inbox.sorting import HANDLERS as SORTING
from toft_inbox.undo import HANDLERS as UNDOING

MODULE = ModuleSpec(
    "inbox",
    ModuleConfig,
    (*CAPTURING, *LISTING, *SORTING, *UNDOING),
    catalog=InboxCatalog,
    # the titles of what waits in the level's own Inbox
    names={
        WAITING: NameSource("inbox.list", key="captures", said="capture that waits"),
        "inbox_change": to_undo("inbox"),
    },
)

__all__ = ["MODULE"]
