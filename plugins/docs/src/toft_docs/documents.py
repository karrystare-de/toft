"""The documents that a call reaches (`toft_docs.titled` says how one is named): each one's
artifact, with its row in the docs catalog.

Until when one that is in the trash can be restored is here too, and when one that is being made
counts as left halfway."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import from_tenant
from toft.dispatch import HandlerContext
from toft_docs import clock
from toft_docs.catalog import DocsCatalog, DocumentRow, Left
from toft_docs.kinds import Kind, kind_of
from toft_docs.params import DOCUMENT
from toft_docs.titled import EVERY, REPAIR, UPGRADE, Named, Titled, Words

__all__ = ["EVERY", "REPAIR", "UPGRADE", "Document", "Documents"]
EXAMPLE = 'toft docs new "Kafka naming"'
WORDS = Words(
    type=DOCUMENT,
    one="document",
    many="documents",
    code="DOCUMENT",
    list="toft docs list",
    show="toft docs show",
    restore="toft docs restore",
    unarchive="toft docs unarchive DOC",
    example=EXAMPLE,
)
trashed_error, exists_error, not_trashed = WORDS.trashed, WORDS.exists, WORDS.not_trashed
TRASH_DAYS = 30  # how long a deleted document can be restored (the design)
RENAME = "Give this one another title first: toft docs rename {id} NEW-TITLE"
RESTORING_S = 3600  # far more than restoring one takes
MAKING_S = 60  # far more than making a document takes


def restore_by(trashed_at: str) -> datetime:
    """Until when a document put in the trash then can be restored: 30 times 24 hours, in UTC,
    so no clock change makes it more or less. With no date to read (`DocsCatalog.damaged`), for
    ever."""
    try:
        return datetime.fromisoformat(trashed_at).astimezone(UTC) + timedelta(days=TRASH_DAYS)
    except (ValueError, OverflowError):
        return datetime.max.replace(tzinfo=UTC)


def left_halfway(created_at: str) -> bool:
    """Whether a document with no text yet, made then, was left so: one that another process is
    making has its text within the second."""
    return created_at < stamp(clock.now() - timedelta(seconds=MAKING_S))


def past_restoring() -> str:
    """The stamp a document that was in the trash by then can be deleted for good at: later than
    it can be restored, so a restore that began in time ends first."""
    return stamp(clock.now() - timedelta(days=TRASH_DAYS, seconds=RESTORING_S))


@dataclass(frozen=True)
class Document(Named):
    """A document: its artifact, whether it is one of personal's, and its row in the docs catalog
    (None: it was made only halfway)."""

    row: DocumentRow | None

    @property
    def trashed(self) -> bool:
        return self.row is not None and self.row.trashed_at is not None

    @property
    def kind(self) -> Kind:
        return kind_of(self.about["kind"])

    @property
    def fields(self) -> dict[str, str]:
        """The values of its kind's own fields."""
        kept = self.row.fields if self.row is not None else {}
        return self.kind.values(kept, self.about["stage"])

    @property
    def whole(self) -> DocumentRow:
        """Its row; DOCUMENT_UNFINISHED when making it stopped before it had a text."""
        if self.row is None:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "DOCUMENT_UNFINISHED",
                "that document has no text: making it stopped halfway",
                f"Give it its kind's template: {REPAIR}. Or make it again under its title: "
                "toft docs new TITLE.",
            )
        return self.row


class Documents(Titled[Document]):
    """The documents a call of `context` reaches: its level's own and, from a tenant,
    personal's."""

    words = WORDS
    kept = "text"

    def __init__(self, context: HandlerContext) -> None:
        super().__init__(context)
        # by the versions this call kept, and the titles it gave (`toft_docs.linking`)
        self.left = Left()

    def of(self, about: Mapping[str, Any], *, personal: bool) -> Document:
        id_ = Named(about, personal).id
        return Document(about, personal, self.row(id_, personal=personal))

    def has_row(self, id_: str, *, personal: bool) -> bool:
        return self.row(id_, personal=personal) is not None

    def in_trash(self, catalog: DocsCatalog, ids: Collection[str]) -> set[str]:
        return {i for i, d in catalog.documents(ids).items() if d.trashed_at is not None}

    def to_write(self) -> DocsCatalog:
        catalog = super().to_write()
        catalog.left = self.left
        return catalog

    def row(self, id_: str, *, personal: bool = False) -> DocumentRow | None:
        catalog = self.catalog(personal=personal)
        if catalog is None:
            return None
        with catalog:
            return catalog.document(id_)

    def titles(self, ids: Collection[str]) -> dict[str, str]:
        """The titles of the level's own documents and library files with these ids."""
        if not ids:
            return {}
        level = "tenant" if from_tenant(self.tenant) else "personal"
        found = self.context.dispatch(
            "artifacts.find", level=level, status="all", ids=list(ids), wide=True,
            limit=len(ids),
        )  # fmt: skip
        return {str(one["id"]): str(one["name"]) for one in found.report["artifacts"]}
