"""What the owner calls by a title: a document, a library file (`toft.core.titled`). Here is what
the two have beside the core's: a trash, whose things only an id names, and a title that no two
active ones of a type share.

An archived one may have the title of another: a title names the active one first, then the only one
there is, and says so when it can't tell which. A document and a library file may have one title:
each has operations of its own."""

from __future__ import annotations

import dataclasses
from abc import abstractmethod
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any, ClassVar

from toft.contracts import Issue
from toft.core import titled
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id
from toft.core.personal import OUTDATED, PREFIX, own_part, refuse_change
from toft.core.titled import EVERY, SHOWN, Held, Reached
from toft.core.titles import checked_title, closest
from toft.dispatch import HandlerContext
from toft_docs.catalog import DocsCatalog

UPGRADE = "toft --tenant personal docs list"
REPAIR = "toft docs doctor --repair"


@dataclass(frozen=True, kw_only=True)
class Words(titled.Words):
    """The words of a document or a library file, with the commands that take one out of the trash
    (`restore`) and make an archived one active again (`unarchive`)."""

    others: str = " (--status archived, or trashed, for the others)."
    repair: str = REPAIR
    upgrade: str = UPGRADE
    restore: str
    unarchive: str

    @property
    def lost(self) -> str:
        return f"that {self.noun} is kept, but toft's artifacts lost it"

    def trashed(self, id_: str) -> HandlerError:
        return self.error(
            ErrorCategory.CONFLICT,
            "TRASHED",
            f"that {self.noun} is in the trash",
            f"Bring it back first: {self.restore} {id_}",
        )

    def exists(self, holder: str | None, otherwise: str, status: str = "active") -> HandlerError:
        """Another one (`holder`, its id) has the title."""
        away = "" if status == "active" else f", one that is {status}"
        return self.error(
            ErrorCategory.CONFLICT,
            "EXISTS",
            f"another {self.noun} has that title already{away} (titles are compared in any case)",
            f"See it: {self.show} {holder or 'TITLE'}. {otherwise}",
        )

    def not_trashed(self) -> HandlerError:
        return self.error(
            ErrorCategory.CONFLICT,
            "NOT_TRASHED",
            f"that {self.noun} is not in the trash",
            f"List what is: {self.every} --status trashed. An archived one comes back with: "
            f"{self.unarchive}",
        )


@dataclass(frozen=True)
class Named(Held):
    """A document or a library file."""

    @property
    def trashed(self) -> bool:
        raise NotImplementedError


class Titled[T: Named](Reached[T, DocsCatalog]):
    """Those of one type that a call reaches: its level's own and, from a tenant, personal's."""

    CATALOG = DocsCatalog
    words: ClassVar[Words]
    context: HandlerContext

    # -- what each type says of its own ------------------------------------------------------

    @abstractmethod
    def of(self, about: Mapping[str, Any], *, personal: bool) -> T:
        """The one whose artifact is `about`, with what the docs catalog keeps of it."""

    @abstractmethod
    def has_row(self, id_: str, *, personal: bool) -> bool:
        """Whether the docs catalog keeps one under this id."""

    @abstractmethod
    def in_trash(self, catalog: DocsCatalog, ids: Collection[str]) -> set[str]:
        """Those of `ids` that are in the trash."""

    # -- the catalog -------------------------------------------------------------------------

    @property
    def repair(self) -> str:
        """How to mend what is out of step in the level: an archived tenant takes no change, so
        it is brought back before."""
        if not self.tenant.archived:
            return REPAIR
        return (
            f"Bring the tenant back first: toft tenant unarchive {self.tenant.name}. Then: {REPAIR}"
        )

    # -- which one ---------------------------------------------------------------------------

    def to_change(self, given: str, operation: str, *, trashed: bool = False) -> T:
        """The one that `given` names, for `operation` to change: PERSONAL_READ_ONLY for one of
        personal's, before anything is looked up, and `..._TRASHED` for one in the trash (unless
        it may be: `trashed`)."""
        refuse_change(self.is_personal(given), operation)
        found = self.named(given, trashed=trashed)
        if not trashed and found.trashed:
            raise self.words.trashed(found.id)
        return found

    def new_title(self, title: str, operation: str, field: str = "title") -> str:
        """`checked_title` of what `operation` was given: from a tenant, `personal:TITLE` is
        PERSONAL_READ_ONLY, as it is where one is named."""
        refuse_change(self.is_personal(title.strip()), operation)
        return checked_title(title, field, self.words.example)

    def named(self, given: str, *, trashed: bool = False) -> T:
        """The one that `given` names. A title names one in the trash only when that is what the
        call looks for (`trashed`); an id names it always, so it can still be read."""
        personal, key = self.is_personal(given), own_part(given)
        if is_id(key) and (found := self.by_id(key, personal=personal)) is not None:
            return found
        self.unsaid(given, key)
        found = self.by_id(self.titled(key, personal=personal, trashed=trashed), personal=personal)
        if found is None:  # it went between the two reads
            raise self.not_found(key, personal=personal)
        return found

    def by_id(self, id_: str, *, personal: bool = False) -> T | None:
        got = self.got(id_, personal=personal)
        about = self.said(got, id_, lambda: self.has_row(id_, personal=personal))
        return None if about is None else self.of(about, personal=personal)

    def titled(self, title: str, *, personal: bool, trashed: bool = False) -> str:
        """The id of the one that `title` names. Of several with that title: the active one, else
        the only one there is."""
        words = self.words
        rows = self.with_title(title, personal=personal)
        catalog = self.catalog(personal=personal) if rows else None
        gone: set[str] = set()
        if catalog is not None:
            with catalog:
                gone = self.in_trash(catalog, [r["id"] for r in rows])
        if trashed:
            ids = [r["id"] for r in rows if r["id"] in gone]
            if not ids and rows:
                raise words.not_trashed()
        else:
            here = [r for r in rows if r["id"] not in gone]
            ids = [r["id"] for r in here if r["status"] == "active"] or [r["id"] for r in here]
            if not ids and len(gone) == 1:
                raise words.trashed(next(iter(gone)))
        if len(ids) == 1:
            return ids[0]
        if ids or gone:
            several = ids or sorted(gone)
            what = "in the trash" if trashed or not ids else "archived"
            raise words.ambiguous(
                f"{len(several)} {words.many} {what} have that title",
                [(PREFIX if personal else "") + id_ for id_ in several[:SHOWN]],
            )
        raise self.not_found(title, personal=personal)

    def with_title(self, title: str, *, personal: bool = False) -> list[dict[str, Any]]:
        """Each one with the title, in any case and of any status: its id, at its own level, and
        its artifact's status. No run of this call keeps the title after this, however one of them
        writes it, so call it before what may refuse it (`artifacts.register`). CATALOG_OUTDATED
        when personal's can't be read yet: it may well have one."""
        self.unsaid(title)
        found = self.context.dispatch(
            "artifacts.find",
            type=self.TYPE,
            name=PREFIX + title if personal else title,
            exact=True,
            status="all",
            limit=EVERY,
        )
        for left_out in found.warnings if personal else ():
            if left_out.code == OUTDATED:
                raise HandlerError(
                    ErrorCategory.UNSUPPORTED, OUTDATED, left_out.message, left_out.hint
                )
        rows = found.report["artifacts"]
        self.unsaid(*(own_part(r["name"]) for r in rows))
        return [{"id": own_part(r["id"]), "status": r["status"]} for r in rows]

    def active_with(self, title: str) -> str | None:
        """The id of the active one of the level that has the title."""
        rows = self.with_title(title)
        return next((str(r["id"]) for r in rows if r["status"] == "active"), None)

    # one that is put away keeps its title: no other gets it (else another may have it by then)
    keeps_title: ClassVar[bool] = False

    def holder(self, title: str, *, but: str | None = None) -> dict[str, Any] | None:
        """The one of the level, its id and its status, that keeps every other from the title;
        `but`: the one that is to get it."""
        rows = self.with_title(title)
        return next((r for r in rows if r["status"] == "active" and r["id"] != but), None)

    def instead_of(self, title: str) -> list[str] | None:
        """What `artifacts.register` and `rename` are told of a title that is one's alone: those
        that have it and give it up. None where one that is put away does without a word."""
        return None

    def not_found(self, title: str, *, personal: bool) -> HandlerError:
        """`..._NOT_FOUND`, with the closest title there is: one that holds what was typed, or a
        letter away from it."""
        listed = self.context.dispatch("artifacts.names", check=False).report.get("artifacts", ())
        titles = [r["name"] for r in listed if r["type"] == self.TYPE]
        level = [t for t in titles if t.startswith(PREFIX) == personal]
        other = [t for t in titles if t not in level] if not personal else []
        same = [t for t in other if own_part(t).casefold() == title.casefold()]
        near = next(filter(None, (closest(title, among) for among in (same, level, other))), "")
        self.unsaid(*(own_part(t) for t in titles if near and f"`{t}`" in near))
        return self.words.not_found(near)

    # -- telling the artifact ----------------------------------------------------------------

    def tell(self, id_: str) -> tuple[Issue, ...]:
        """Say that what the artifact stands for changed, so it is the first of its list. The
        change is kept already: a failure is a warning."""
        told = self.context.dispatch("artifacts.update", check=False, id=id_)
        return tuple(
            dataclasses.replace(
                e,
                message=f"the {self.kept} is kept, but lists show its old time: {e.message}",
            )
            for e in told.errors
        )

    kept: ClassVar[str] = "change"  # what `tell` tells of
