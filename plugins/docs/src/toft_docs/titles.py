"""Giving a document a title, or taking it from one: made, renamed, listed again, put away.

Every one of these is made here, as each has two things beside it that no operation may forget:

- **Before** a title is given, the texts that still say it for the document that had it are changed
  (`renaming.finish`). A rename that stopped halfway left them so, and they would be links to the
  one that gets the title now.
- **After** it, each text that can mean the title is linked again: it is noted (`Documents.left`),
  and `base.DocsChange` does it as the operation ends."""

from __future__ import annotations

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.titles import of_title
from toft_docs.documents import RENAME, Document, Documents, exists_error
from toft_docs.kinds import STAGE
from toft_docs.renaming import finish


def give(documents: Documents, title: str) -> None:
    """What comes before a document gets `title`, however it does. Refused with the reason when a
    text can't be changed that says it for another: its link would be this one's."""
    finish(documents, saying=title)
    documents.left.titles.add(title)


def rename(documents: Documents, id_: str, title: str, was: str, *, active: bool = False) -> None:
    """Give the document that has the title `was` another, and list it again with it when
    `active`: in one change, so one that is refused leaves nothing. DOCUMENT_RENAMED when someone
    else did meanwhile: theirs stays."""
    documents.with_title(title)  # a refusal would name the one that has it
    give(documents, title)
    documents.left.titles.add(was)
    try:
        documents.context.dispatch(
            "artifacts.rename", id=id_, name=title, expected=was, active=active
        )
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


def activate(documents: Documents, id_: str, title: str, otherwise: str) -> None:
    """List a document that was put away again, under its title: DOCUMENT_EXISTS when another
    active one has that by now, which says what to do `otherwise`."""
    documents.with_title(title)  # a refusal would name the one that has it
    give(documents, title)
    try:
        documents.context.dispatch("artifacts.set_status", id=id_, status="active")
    except HandlerError as exc:
        if exc.code != "ARTIFACT_EXISTS":
            raise
        raise taken(documents, title, otherwise) from None


def set_stage(documents: Documents, found: Document, stage: str) -> None:
    """Set the document's stage, which makes an archived one active: DOCUMENT_EXISTS when
    another active one has its title."""
    documents.with_title(found.title)  # a refusal would name the one that has it
    if found.about["status"] != "active":
        give(documents, found.title)
    try:
        documents.context.dispatch("artifacts.set_stage", id=found.id, stage=stage)
    except HandlerError as exc:
        if exc.code != "ARTIFACT_EXISTS":
            raise
        raise taken(documents, found.title, RENAME.format(id=found.id)) from None


def first_stage(documents: Documents, found: Document) -> None:
    """Give a document whose kind has a stage and that has none yet the first one. An archived one
    gets it when it is active again: a stage would make it so."""
    stage, about = found.kind.field(STAGE), found.about
    if stage is not None and about["stage"] is None and about["status"] == "active":
        set_stage(documents, found, stage.default)


def put_away(documents: Documents, id_: str, title: str, *, trashed: bool = False) -> None:
    """Take a document out of every list of artifacts, which frees its title: archived, or
    `trashed`, as a scope in the trash is."""
    because = {"because": "gone"} if trashed else {}
    documents.context.dispatch("artifacts.set_status", id=id_, status="archived", **because)
    documents.left.titles.add(title)


def taken(documents: Documents, title: str, otherwise: str) -> HandlerError:
    active = [r["id"] for r in documents.with_title(title) if r["status"] == "active"]
    return exists_error(active[0] if active else None, otherwise)
