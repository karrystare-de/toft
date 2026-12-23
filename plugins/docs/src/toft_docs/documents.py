"""A document as a call names it: by its title in any case, by its id, or with `personal:`
before either, from a tenant, for one of personal's (to read only).

Its artifact and its row in the docs catalog are looked up here and nowhere else. Two active
documents never have one title, but an archived one may have the title of another: a title names
the active one first, then the only one there is, and says so when it can't tell which.

An error never says a title in its message, and what a title is given to (another module's
operation, a hint) is marked first, so run history keeps none (`Documents.unsaid`)."""

from __future__ import annotations

import dataclasses
import unicodedata
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.ids import is_id
from toft.core.personal import (
    PREFIX,
    from_tenant,
    level_catalog,
    personal_part,
    refuse_change,
)
from toft.core.tenant import TenantContext
from toft.dispatch import HandlerContext
from toft_docs import clock
from toft_docs.catalog import DocsCatalog, DocumentRow, Left
from toft_docs.kinds import STAGE, Kind, kind_of
from toft_docs.params import DOCUMENT, invalid

UPGRADE = "toft --tenant personal docs list"
REPAIR = "toft docs doctor --repair"
TITLE_MAX = 200  # an artifact's name is no longer
TRASH_DAYS = 30  # how long a deleted document can be restored (the design)
RENAME = "Give this one another title first: toft docs rename {id} NEW-TITLE"
RESTORING_S = 3600  # far more than restoring one takes
MAKING_S = 60  # far more than making a document takes
EVERY = 2**31  # as a limit of artifacts, all there are: a limit never changes what a name means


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
class Document:
    """A document: its artifact as `artifacts.get` gives it, its row in the docs catalog (None:
    it was made only halfway), and whether it is one of personal's, read from a tenant."""

    about: Mapping[str, Any]
    row: DocumentRow | None
    personal: bool

    @property
    def ref(self) -> str:
        """Its id, as the call's level names it."""
        return str(self.about["id"])

    @property
    def id(self) -> str:
        """Its id at its own level."""
        return own_id(self.ref)

    @property
    def title(self) -> str:
        return str(self.about["name"])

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


def own_id(ref: str) -> str:
    part = personal_part(ref)
    return ref if part is None else part


def trashed_error(id_: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "DOCUMENT_TRASHED",
        "that document is in the trash",
        f"Bring it back first: toft docs restore {id_}",
    )


def exists_error(holder: str | None, otherwise: str) -> HandlerError:
    """DOCUMENT_EXISTS: another active document (`holder`, its id) has the title."""
    return HandlerError(
        ErrorCategory.CONFLICT,
        "DOCUMENT_EXISTS",
        "another document has that title already (titles are compared in any case)",
        f"See it: toft docs show {holder or 'TITLE'}. {otherwise}",
    )


class Documents:
    """The documents a call of `context` reaches: its level's own and, from a tenant,
    personal's."""

    def __init__(self, context: HandlerContext) -> None:
        self.context = context
        assert isinstance(context.tenant, TenantContext)  # every docs operation needs one
        self.tenant: TenantContext = context.tenant
        self.left = Left()  # by the versions this call kept (`toft_docs.linking`)

    @property
    def repair(self) -> str:
        """How to mend what is out of step in the level: an archived tenant takes no change, so
        it is brought back before."""
        if not self.tenant.archived:
            return REPAIR
        return (
            f"Bring the tenant back first: toft tenant unarchive {self.tenant.name}. Then: {REPAIR}"
        )

    # -- the catalog -------------------------------------------------------------------------

    def catalog(self, *, personal: bool = False) -> DocsCatalog | None:
        """The level's catalog, or personal's read-only; None when it has none yet. The caller
        closes it."""
        return level_catalog(DocsCatalog, self.tenant, UPGRADE, personal=personal)

    def to_write(self) -> DocsCatalog:
        """The level's own catalog, made when it is missing. The caller closes it."""
        catalog = DocsCatalog.for_tenant(self.tenant)
        catalog.left = self.left
        return catalog

    def row(self, id_: str, *, personal: bool = False) -> DocumentRow | None:
        catalog = self.catalog(personal=personal)
        if catalog is None:
            return None
        with catalog:
            return catalog.document(id_)

    # -- which document ----------------------------------------------------------------------

    def unsaid(self, *titles: str) -> None:
        """Keep each title out of this call's run history and log."""
        for title in titles:
            self.context.mark_secret(title)

    def to_change(self, doc: str, operation: str, *, trashed: bool = False) -> Document:
        """The document `doc` names, for `operation` to change: PERSONAL_READ_ONLY for one of
        personal's, before anything is looked up, and DOCUMENT_TRASHED for one in the trash
        (unless it may be: `trashed`)."""
        refuse_change(self.is_personal(doc), operation)
        found = self.named(doc, trashed=trashed)
        if not trashed and found.row is not None and found.row.trashed_at is not None:
            raise trashed_error(found.id)
        return found

    def new_title(self, title: str, operation: str, field: str = "title") -> str:
        """`checked_title` of what `operation` was given: from a tenant, `personal:TITLE` is
        PERSONAL_READ_ONLY, as it is where a document is named."""
        refuse_change(self.is_personal(title.strip()), operation)
        return checked_title(title, field)

    def is_personal(self, doc: str) -> bool:
        return personal_part(doc) is not None and from_tenant(self.tenant)

    def named(self, doc: str, *, trashed: bool = False) -> Document:
        """The document `doc` names. A title names one in the trash only when that is what the
        call looks for (`trashed`); an id names it always, so it can still be read."""
        personal, key = self.is_personal(doc), own_id(doc)
        if is_id(key) and (found := self.by_id(key, personal=personal)) is not None:
            return found
        self.unsaid(doc, key)
        ids = self.titled(key, personal=personal, trashed=trashed)
        found = self.by_id(ids[0], personal=personal)
        if found is None:  # it went between the two reads
            raise self.not_found(key, personal=personal)
        return found

    def by_id(self, id_: str, *, personal: bool = False) -> Document | None:
        """The document with the id `id_`, or None when no artifact has it."""
        ref = PREFIX + id_ if personal else id_
        got = self.context.dispatch("artifacts.get", check=False, id=ref)
        if not got.ok:
            if got.errors[0].code != "ARTIFACT_NOT_FOUND":
                got.raise_for_error()
            if self.row(id_, personal=personal) is not None:
                raise HandlerError(
                    ErrorCategory.CONFLICT,
                    "DOCUMENT_UNREGISTERED",
                    "that document has its text, but toft's artifacts lost it",
                    f"Bring it back into the lists: {REPAIR}",
                )
            return None
        about = got.report
        if own_id(str(about["id"])) != id_:
            return None  # it named another one, by the first part of its name
        if about["type"] != DOCUMENT:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "NOT_A_DOCUMENT",
                f"that id is a {about['type']}'s, not a document's",
                "Find the document: toft docs list",
            )
        self.unsaid(str(about["name"]))
        return Document(about, self.row(id_, personal=personal), personal)

    def titled(self, title: str, *, personal: bool, trashed: bool) -> list[str]:
        """The id of the document `title` names, in a list of one. Of several with that title:
        the active one, else the only one there is."""
        rows = self.with_title(title, personal=personal)
        catalog = self.catalog(personal=personal) if rows else None
        gone: set[str] = set()
        if catalog is not None:
            with catalog:
                gone = {i for i, d in catalog.documents([r["id"] for r in rows]).items()
                        if d.trashed_at is not None}  # fmt: skip
        if trashed:
            ids = [r["id"] for r in rows if r["id"] in gone]
            if not ids and rows:
                raise not_trashed()
        else:
            here = [r for r in rows if r["id"] not in gone]
            ids = [r["id"] for r in here if r["status"] == "active"] or [r["id"] for r in here]
            if not ids and len(gone) == 1:
                raise trashed_error(next(iter(gone)))
        if len(ids) == 1:
            return ids
        if ids or gone:
            several = ids or sorted(gone)
            what = "in the trash" if trashed or not ids else "archived"
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "DOCUMENT_AMBIGUOUS",
                f"{len(several)} documents {what} have that title",
                "Pass the id of the one you mean: "
                + ", ".join((PREFIX if personal else "") + i for i in several[:10]),
            )
        raise self.not_found(title, personal=personal)

    def with_title(self, title: str, *, personal: bool = False) -> list[dict[str, Any]]:
        """Every document with the title, in any case and of any status: its id, at its own
        level, and its artifact's status. No run of this call keeps the title after this, however
        one of them writes it, so call it before what may refuse it (`artifacts.register`)."""
        self.unsaid(title)
        found = self.context.dispatch(
            "artifacts.find",
            type=DOCUMENT,
            name=PREFIX + title if personal else title,
            exact=True,
            status="all",
            limit=EVERY,
        )
        rows = found.report["artifacts"]
        self.unsaid(*(own_id(r["name"]) for r in rows))
        return [{"id": own_id(r["id"]), "status": r["status"]} for r in rows]

    def titles(self, ids: Collection[str]) -> dict[str, str]:
        """The titles of the level's own documents with these ids."""
        if not ids:
            return {}
        level = "tenant" if from_tenant(self.tenant) else "personal"
        found = self.context.dispatch(
            "artifacts.find", type=DOCUMENT, level=level, status="all", ids=list(ids), wide=True,
            limit=len(ids),
        )  # fmt: skip
        return {str(one["id"]): str(one["name"]) for one in found.report["artifacts"]}

    def not_found(self, title: str, *, personal: bool) -> HandlerError:
        """DOCUMENT_NOT_FOUND, with the closest title there is: one that holds what was typed,
        or a letter away from it."""
        listed = self.context.dispatch("artifacts.names", check=False).report.get("artifacts", ())
        titles = [r["name"] for r in listed if r["type"] == DOCUMENT]
        level = [t for t in titles if t.startswith(PREFIX) == personal]
        other = [t for t in titles if t not in level] if not personal else []
        same = [t for t in other if own_id(t).casefold() == title.casefold()]
        near = next(filter(None, (closest(title, among) for among in (same, level, other))), "")
        self.unsaid(*(own_id(t) for t in titles if near and f"`{t}`" in near))
        return HandlerError(
            ErrorCategory.NOT_FOUND,
            "DOCUMENT_NOT_FOUND",
            "no document has that title or id",
            f"{near} List them: toft docs list (--status archived, or trashed, for the "
            "others).".lstrip(),
        )

    # -- telling the artifact ----------------------------------------------------------------

    def hide(self, id_: str) -> None:
        """Take a document in the trash out of every list of artifacts, as a trashed scope is,
        and free its title."""
        params = {"id": id_, "status": "archived", "because": "gone"}
        self.context.dispatch("artifacts.set_status", **params)

    def set_stage(self, found: Document, stage: str) -> None:
        """Set the document's stage, which makes an archived one active: DOCUMENT_EXISTS when
        another active one has its title."""
        self.with_title(found.title)  # a refusal would name the one that has it
        try:
            self.context.dispatch("artifacts.set_stage", id=found.id, stage=stage)
        except HandlerError as exc:
            if exc.code != "ARTIFACT_EXISTS":
                raise
            raise taken(self, found.title, RENAME.format(id=found.id)) from None

    def first_stage(self, found: Document) -> None:
        """Give a document whose kind has a stage and that has none yet the first one. An
        archived one gets it when it is active again: a stage would make it so."""
        stage, about = found.kind.field(STAGE), found.about
        if stage is not None and about["stage"] is None and about["status"] == "active":
            self.set_stage(found, stage.default)

    def tell(self, id_: str) -> tuple[Issue, ...]:
        """Say that the document's text changed, so it is the first of its list. The text is
        kept already: a failure is a warning."""
        told = self.context.dispatch("artifacts.update", check=False, id=id_)
        return tuple(
            dataclasses.replace(
                e,
                message=f"the text is kept, but lists show its old time: {e.message}",
            )
            for e in told.errors
        )


def rename(documents: Documents, id_: str, title: str, was: str) -> None:
    """Give the document that has the title `was` another. DOCUMENT_RENAMED when someone else
    did meanwhile: theirs stays."""
    documents.with_title(title)  # a refusal would name the one that has it
    try:
        documents.context.dispatch("artifacts.rename", id=id_, name=title, expected=was)
    except HandlerError as exc:
        if exc.code == "ARTIFACT_RENAMED":
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "DOCUMENT_RENAMED",
                "someone else gave the document another title meanwhile, so it was not renamed",
                f"See the title it has: toft docs show {id_}",
            ) from None
        if exc.code != "ARTIFACT_EXISTS":
            raise of_title(exc) from None
        raise taken(documents, title, "Pick another title.") from None


def of_title(error: HandlerError) -> HandlerError:
    """What artifacts refused, for the owner, who gave a title: it calls it a `name`."""
    if error.code != "SECRET_IN_TEXT":
        return error
    message = error.message.replace("`name`", "the title", 1)
    return HandlerError(error.category, error.code, message, error.hint)


def taken(documents: Documents, title: str, otherwise: str) -> HandlerError:
    active = [r["id"] for r in documents.with_title(title) if r["status"] == "active"]
    return exists_error(active[0] if active else None, otherwise)


def closest(title: str, titles: list[str]) -> str:
    """Which of `titles`, all of one level, may be meant: one that holds what was typed, else
    one a letter away from it; "" for none."""
    typed = title.casefold()
    if not typed:
        return ""
    holding = sorted((t for t in titles if typed in own_id(t).casefold()), key=len)
    if holding:
        return did_you_mean(holding[0], holding)
    start = PREFIX if titles and titles[0].startswith(PREFIX) else ""
    return did_you_mean(start + title, titles)


def not_trashed() -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "DOCUMENT_NOT_TRASHED",
        "that document is not in the trash",
        "List what is: toft docs list --status trashed. An archived one comes back with: "
        "toft docs unarchive DOC",
    )


def checked_title(title: str, field: str = "title") -> str:
    """The title without the blanks around it, in NFC. Refused when it is not one line of
    1-200 characters that show, or starts as what names a document otherwise does: personal's,
    or a shortcut."""
    title = unicodedata.normalize("NFC", title).strip()
    if not 0 < len(title) <= TITLE_MAX or not title.isprintable():
        raise invalid(
            f"`{field}` must be 1-{TITLE_MAX} characters on one line, each one that shows",
            'Pass a short one: toft docs new "Kafka naming"',
        )
    if title.startswith((PREFIX, "@")):
        start = PREFIX if title.startswith(PREFIX) else "@"
        raise invalid(
            f"`{field}` starts with {start}, which means something else where a document is named",
            "Start the title with another character.",
        )
    return title
