"""Giving a document or a library file a title, or taking it from one: made, renamed, listed again,
put away. `names` says which of the two (`toft_docs.titled`), a document when it is left out.

Every one of these is made here, as each has two things beside it that no operation may forget:

- **Before** a title is given, the texts that still say it for the document that had it are changed
  (`renaming.finish`). A rename that stopped halfway left them so, and they would be links to the
  one that gets the title now.
- **After** it, each text that can mean the title is linked again: it is noted (`Documents.left`),
  and `base.DocsChange` does it as the operation ends."""

from __future__ import annotations

from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.titles import of_title
from toft_docs.documents import RENAME, Document, Documents
from toft_docs.kinds import STAGE
from toft_docs.renaming import finish
from toft_docs.titled import Titled


def give(documents: Documents, title: str) -> None:
    """What comes before a document gets `title`, however it does. Refused with the reason when a
    text can't be changed that says it for another: its link would be this one's."""
    finish(documents, saying=title)
    documents.left.titles.add(title)


def rename(
    documents: Documents,
    id_: str,
    title: str,
    was: str,
    *,
    active: bool = False,
    names: Titled[Any] | None = None,
    otherwise: str = "Pick another title.",
) -> None:
    """Give the one that has the title `was` another, and list it again with it when `active`: in
    one change, so one that is refused leaves nothing. DOCUMENT_EXISTS when another one has it,
    which says what to do `otherwise`. DOCUMENT_RENAMED when someone else did
    meanwhile: theirs stays."""
    names = names or documents
    names.with_title(title)  # a refusal would name the one that has it
    give(documents, title)
    documents.left.titles.add(was)
    try:
        documents.context.dispatch(
            "artifacts.rename", id=id_, name=title, expected=was, active=active,
            instead_of=names.instead_of(title),
        )  # fmt: skip
    except HandlerError as exc:
        if exc.code == "ARTIFACT_RENAMED":
            words = names.words
            raise words.error(
                ErrorCategory.CONFLICT,
                "RENAMED",
                f"someone else gave the {words.one} another title meanwhile, so it was not renamed",
                f"See the title it has: {words.show} {id_}",
            ) from None
        if exc.code != "ARTIFACT_EXISTS":
            raise of_title(exc) from None
        raise taken(names, title, otherwise, but=id_) from None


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


def set_stage(documents: Documents, found: Document, stage: str) -> tuple[Issue, ...]:
    """Set the document's stage, which makes an archived one active: DOCUMENT_EXISTS when
    another active one has its title. What is still open of a design that is moved ahead comes
    back as warnings."""
    documents.with_title(found.title)  # a refusal would name the one that has it
    if found.about["status"] != "active":
        give(documents, found.title)
    try:
        moved = documents.context.dispatch("artifacts.set_stage", id=found.id, stage=stage)
    except HandlerError as exc:
        if exc.code != "ARTIFACT_EXISTS":
            raise
        raise taken(documents, found.title, RENAME.format(id=found.id)) from None
    documents.unsaid(*(one["name"] for one in moved.report["unfinished"]))
    return moved.warnings


def first_stage(documents: Documents, found: Document) -> None:
    """Give a document whose kind has a stage and that has none yet the first one. An archived one
    gets it when it is active again: a stage would make it so."""
    stage, about = found.kind.field(STAGE), found.about
    if stage is not None and about["stage"] is None and about["status"] == "active":
        set_stage(documents, found, stage.default)


def put_away(documents: Documents, id_: str, title: str, *, trashed: bool = False) -> None:
    """Take one out of every list of artifacts, which frees its title: archived, or
    `trashed`, as a scope in the trash is."""
    because = {"because": "gone"} if trashed else {}
    documents.context.dispatch("artifacts.set_status", id=id_, status="archived", **because)
    documents.left.titles.add(title)


def taken(
    names: Titled[Any], title: str, otherwise: str, *, but: str | None = None
) -> HandlerError:
    """What refuses a title that another one has: one that is put away says so."""
    holder = names.holder(title, but=but) or {"id": None, "status": "active"}
    return names.words.exists(holder["id"], otherwise, holder["status"])
