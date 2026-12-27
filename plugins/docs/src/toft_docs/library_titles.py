"""Which title a library file gets. Two rules hold, however it comes by one: added, renamed, brought
back from the trash, listed again by the doctor.

**A title belongs to one file.** It stays that file's until the file is in the trash: also while it
is archived, or another one took its place. So a `![[title]]` shows one file, wherever that is.

**A document never turns to another file by itself.** One in the trash gives its title up, but
documents may still show it, and say so. A title that a file gets by itself, of its name, is never
such a one: it has a number then. One the owner asks for is refused with how many documents would
show another file, unless that is what they mean (`take_over`)."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from itertools import batched
from typing import Any

from toft.core.descriptions import refuse_secret
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.mentions import escaped
from toft.core.personal import from_tenant
from toft.core.titles import TITLE_MAX, checked_title, of_title
from toft_docs.documents import Documents
from toft_docs.library import WORDS, LibraryFiles, title_of
from toft_docs.library_params import LIBRARY_FILE
from toft_docs.library_types import ending_of
from toft_docs.linking import AT_ONCE
from toft_docs.renaming import naming_texts
from toft_docs.titles import give, put_away, taken

ANOTHER = "Pick another title with --title, or leave it out: the file's name is numbered then."
type Links = dict[tuple[str, str], dict[str, Any] | None]


@dataclass(frozen=True)
class Shown:
    """The library file that documents show, or name, by a title it does not have now, or has in the
    trash."""

    id: str
    trashed: bool
    documents: int  # how many do; some may be in the trash
    documents_trashed: int
    tenants: bool  # one of personal's: tenants' documents may too, which can't be seen from there

    @property
    def by(self) -> str:
        """How many documents, in words."""
        many = f"{self.documents} document{'' if self.documents == 1 else 's'}"
        if self.documents_trashed:
            many += f" ({self.documents_trashed} in the trash)"
        if self.tenants:
            others = "documents of tenants, which can't be seen from here,"
            return f"{many} and maybe {others}" if self.documents else f"maybe {others}"
        return many

    def refused(self, otherwise: str) -> HandlerError:
        which = "one that is in the trash" if self.trashed else "one that had it before"
        show = "shows" if self.documents == 1 and not self.tenants else "show"
        return WORDS.error(
            ErrorCategory.CONFLICT,
            "TITLE_SHOWN",
            f"{self.by} {show} another library file by that title, {which}: this one would be "
            "shown instead",
            f"If that is what you want: --take-over. If not, {otherwise}"
            + (f", or bring the other one back: {WORDS.restore} {self.id}" if self.trashed else
               f". The other one: {WORDS.show} {self.id}"),
        )  # fmt: skip


class LibraryTitles:
    """The titles of a level's own library files. `documents` notes what a change of one leaves to
    be done."""

    def __init__(self, library: LibraryFiles, documents: Documents) -> None:
        self.library, self.documents = library, documents

    def refuse_taken(self, title: str, otherwise: str = ANOTHER, *, but: str | None = None) -> None:
        """LIBRARY_FILE_EXISTS when another one has the title (`but`: the one that is to get it)."""
        if self.library.holder(title, but=but) is not None:
            raise taken(self.library, title, otherwise, but=but)

    def refuse_shown(
        self,
        title: str,
        *,
        take_over: bool,
        otherwise: str = "pick another title (--title)",
        of: str | None = None,
    ) -> None:
        """LIBRARY_FILE_TITLE_SHOWN when documents show another one by the title and would show
        this one (`of`, its id; None: a new one), unless the owner knows (`take_over`)."""
        if not take_over and (other := self.shown_by(title, of)) is not None:
            raise other.refused(otherwise)

    def shown_by(self, title: str, of: str | None = None) -> Shown | None:
        """What documents show by the title now, when that is another library file, and would show
        the one with the id `of` once it has it (None: a new one)."""
        mine = of or "NEW"
        as_: dict[str, Any] = {"as_if": {of: title}} if of else {"as_new": {LIBRARY_FILE: title}}
        others: dict[str, set[str]] = {}
        texts, _ = naming_texts(self.documents, title, trashed=True)
        for some in batched(texts, AT_ONCE):
            asked = {one: list(texts[one]) for one in some}
            now, then = self.means(asked), self.means(asked, **as_)
            for link, its in now.items():
                after = then.get(link)
                if its is None or its["type"] != LIBRARY_FILE or its["id"] == mine:
                    continue
                if after is not None and after["id"] == mine:
                    others.setdefault(str(its["id"]), set()).add(link[0])
        tenants = self.maybe_tenants(title, mine) if not others else None
        if not others and tenants is None:
            return None
        id_ = min(others) if others else str(tenants)
        documents = set().union(*others.values())
        row, catalog = self.library.row(id_), self.documents.catalog()
        gone: Collection[str] = ()
        if catalog is not None:
            with catalog:
                gone = catalog.trashed()
        return Shown(
            id=id_,
            trashed=row is not None and row.trashed_at is not None,
            documents=len(documents),
            documents_trashed=len(documents.intersection(gone)),
            tenants=self.at_personal,
        )

    @property
    def at_personal(self) -> bool:
        """Whether these are personal's, which the documents of every tenant can show."""
        return not from_tenant(self.library.tenant)

    def maybe_tenants(self, title: str, mine: str) -> str | None:
        """The one of personal's that a tenant's `![[personal:title]]` shows, if not `mine`."""
        if not self.at_personal:
            return None
        some = self.library.context.dispatch(
            "artifacts.find", type=LIBRARY_FILE, status="all", limit=1
        ).report["artifacts"]
        if not some:
            return None
        its = self.means({str(some[0]["id"]): [f"![[{escaped(title)}]]"]})
        found = next(iter(its.values()), None)
        if found is None or found["type"] != LIBRARY_FILE or found["id"] == mine:
            return None
        return str(found["id"])

    def means(self, texts: dict[str, list[str]], **as_: Any) -> Links:
        """What each link of these texts names."""
        said = self.library.context.dispatch("artifacts.mentioned", texts=texts, **as_).report
        return {
            (str(text["id"]), link): means
            for text in said["texts"]
            for link, means in text["means"].items()
        }

    def free(self, title: str, beside: Collection[str] = (), *, take_over: bool = False) -> str:
        """`title`, or `a (2).pdf` of it: with the first number that leaves it free, also of the
        titles `beside` it (casefolded) and, unless `take_over`, of those by which documents show
        another one."""

        def is_free(one: str) -> bool:
            return one.casefold() not in has and (take_over or self.shown_by(one) is None)

        has = {*beside} | ({title.casefold()} if self.library.holder(title) is not None else set())
        if is_free(title):
            return title
        ending = ending_of(title)
        stem = title.removesuffix(ending)
        has |= self.library.held(stem[:100])
        number, free = 1, title
        while not is_free(free):
            number += 1
            after = f" ({number}){ending}"
            free = stem[: TITLE_MAX - len(after)] + after
        self.library.unsaid(free)
        return free

    def register(
        self,
        title: str,
        kind: str,
        *,
        tags: list[str] | None = None,
        description: str | None = None,
        take_over: bool = False,
        unsorted: bool = False,
    ) -> tuple[str, str, bool]:
        """Make a library file's artifact: its id, its title, and whether that is numbered, as
        another file got the one it was to have since that was looked at."""
        numbered = False
        while True:
            instead_of = self.library.instead_of(title)
            half = self.library.active_with(title)
            if half is not None and half in instead_of:  # its delete stopped halfway
                put_away(self.documents, half, title, trashed=True)
            give(self.documents, title)
            made = self.library.context.dispatch(
                "artifacts.register", check=False, type=LIBRARY_FILE, name=title, kind=kind,
                tags=tags, description=description, instead_of=instead_of, unsorted=unsorted,
            )  # fmt: skip
            if made.ok:
                return str(made.report["id"]), title, numbered
            error = made.errors[0]
            if error.code != "ARTIFACT_EXISTS":
                raise of_title(HandlerError(error.category, error.code, error.message, error.hint))
            title, numbered = self.free(title, take_over=take_over), True


def own_title(name: str) -> str:
    """The title a file gets of its name. One that looks like a secret can't be a title."""
    title = title_of(name)
    try:
        refuse_secret(title, "title")
        return checked_title(title, "title", WORDS.example)
    except HandlerError as exc:
        hint = "Give the file a title: --title 'Kafka slides'"
        message = exc.message.replace("`title`", "the file's name, which is its title,", 1)
        raise HandlerError(exc.category, exc.code, message, hint) from None
