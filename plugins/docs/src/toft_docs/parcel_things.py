"""How a thing of docs is carried in a parcel, whichever it is (`toft.dispatch.carried`): what a
document (`parcel_documents`) and a library file (`parcel_library`) both have to say, and what
becomes of one that comes. The operations are in `parcels`.

What came is read as a stranger's word: every field by its rule, before anything is written."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from typing import Any, get_args

from toft.core.descriptions import checked_tags, description, refuse_secret
from toft.core.errors import HandlerError
from toft.core.titles import checked_title
from toft.dispatch import HandlerContext
from toft.dispatch.carried import (
    Came,
    Carry,
    Comes,
    Fields,
    Need,
    Thing,
    as_the_parcel_has_it,
    digest_of,
    not_as_it_should,
)
from toft_docs import clock
from toft_docs.documents import Documents, restore_by
from toft_docs.kinds import StageName

type About = Mapping[str, Any]  # what a parcel has of an artifact (`artifacts.carried`)


@dataclass(frozen=True, kw_only=True)
class Coming:
    """A thing that came, read and proved: what its artifact gets (`about`), and its files."""

    type: str
    id: str
    title: str
    about: About
    files: Mapping[str, Came]

    @property
    def archived(self) -> bool:
        return bool(self.about["archived"])

    def says(self) -> dict[str, Any]:
        """All that makes it the one it is, as this toft reads it: not what a newer toft says
        beside that, nor what it is called, nor when somebody touched it last."""
        said = asdict(replace(self, files={}))  # of a file that came the document has the hash
        for name in ("type", "id", "title", "files"):
            del said[name]
        about = {name: one for name, one in self.about.items() if name not in _CALLED}
        return {**said, "about": about}

    @property
    def digest(self) -> str:
        """What tells it, under the name that it gets, from one that somebody changed since."""
        return digest_of(self.says() | {"title": self.title})


class Carrier[C: Coming](ABC):
    """How the things of one type are carried. `ref` is an id, with `personal:` before one of
    personal's; `about` is what artifacts has of it."""

    def __init__(self, documents: Documents) -> None:
        self.documents = documents

    @property
    def context(self) -> HandlerContext:
        return self.documents.context

    @abstractmethod
    def need(self, ref: str, about: About, *, for_someone: bool) -> Need: ...

    @abstractmethod
    def out(self, ref: str, about: About, *, for_someone: bool) -> Thing[Carry]: ...

    @abstractmethod
    def read(self, came: Thing[Came], name: str | None) -> C:
        """What came, under another `name` when one is given: PARCEL_THING_INVALID when a field of
        it is not as it should be, and INVALID_PARAMS when the `name` that was given is none."""

    @abstractmethod
    def has_row(self, id_: str) -> bool:
        """Whether the docs catalog keeps the level's own one."""

    @abstractmethod
    def trashed_at(self, id_: str) -> str | None:
        """Since when it is in the trash; None: it is not."""

    @abstractmethod
    def taken(self, title: str, id_: str) -> bool:
        """Whether another one has the title, so that this one can't get it."""

    def prove_new(self, coming: C) -> None:  # noqa: B027 - most have nothing to say
        """Refuse one that is new here and that `take` would refuse, for the dry run."""

    @abstractmethod
    def take(self, coming: C) -> None: ...

    @abstractmethod
    def bring_back(self, id_: str, name: str | None) -> None:
        """Take it out of the trash, under another `name` when one is given."""

    @abstractmethod
    def to_trash(self, id_: str) -> None: ...

    @abstractmethod
    def delete(self, id_: str) -> None:
        """Delete what is there of one that was taken in, and that nobody had yet."""

    def comes(self, coming: C, here: About | None, name: str | None, *, for_someone: bool) -> Comes:
        """What becomes of it, where artifacts has `here` under its id. One that is in the trash
        comes back as it was called here, or under the `name` that is given."""
        kept = self.has_row(coming.id)
        if here is None and not kept:
            taken = not coming.archived and self.taken(coming.title, coming.id)
            return Comes.TAKEN if taken else Comes.NEW
        if here is None or not kept or here["type"] != coming.type:
            return Comes.OTHER  # half of one: its module's doctor says what it is
        trashed = self.trashed_at(coming.id)
        mine = self.mine(coming.id, here, for_someone=for_someone)
        if mine is None or _compared(mine, trashed) != _compared(coming, trashed):
            return Comes.OTHER
        if trashed is None:
            return Comes.HERE
        if clock.now() > restore_by(trashed):
            return Comes.OTHER
        called = here["name"] if name is None else coming.title
        return Comes.TAKEN if self.taken(called, coming.id) else Comes.BACK

    def mine(self, id_: str, here: About, *, for_someone: bool = False) -> C | None:
        """The one that is here, read as one that comes is; None when toft would take none like it
        in, as it is half of one, or has lost its file."""
        try:
            out = self.out(id_, here, for_someone=for_someone)
            return self.read(Thing(out.type, id_, out.name, out.document, {}), None)
        except HandlerError:
            return None


_CALLED = ("name", "updated_at")
_PUT_AWAY = ("archived", "stage", "prior_stage")


def _compared(coming: Coming, trashed: str | None) -> dict[str, Any]:
    """What makes it the same one; one in the trash here is archived for that alone."""
    said = coming.says()
    for name in _PUT_AWAY if trashed else ():
        said["about"].pop(name, None)
    return said


def about_of(about: About, *, for_someone: bool) -> dict[str, Any]:
    """What a document says of its artifact: that it waits in the inbox is the owner's alone."""
    said = {name: value for name, value in about.items() if name != "type"}
    return said | {"unsorted": about["unsorted"] and not for_someone}


def title_of(said: Fields, name: str | None) -> str:
    """What it is to be called: `name`, which the person gave, or as the parcel has it. By the rules
    that its artifact is registered by, so that a dry run hears of them too."""
    if name is not None:
        title = checked_title(name, "names", '--names ID="NEW NAME"')
        refuse_secret(title, "names")
        return title
    its = said.text("name")
    with as_the_parcel_has_it("name"):
        title = checked_title(its, "name", "")
        refuse_secret(title, "name")
    return title


def read_about(said: Fields, title: str, kind: str, *, staged: bool = False) -> dict[str, Any]:
    """What its artifact is registered with (`artifacts.take_in`), by the rules that it has for a
    description and for tags, so that a dry run hears of them too; `staged`: one of its kind has a
    stage."""
    stages = {name: said.maybe_text(name) for name in ("stage", "prior_stage")}
    if any(stage not in (None, *get_args(StageName)) for stage in stages.values()):
        raise not_as_it_should("`stage` is none that toft knows")
    about, tags = said.maybe_text("description"), said.texts("tags")
    with as_the_parcel_has_it("description"):
        about = description(about)
    with as_the_parcel_has_it("tags"):
        tags = checked_tags(tags) if tags else []
    return {
        "name": title,
        "kind": kind,
        "description": about,
        "tags": tags,
        "archived": said.yes("archived"),
        "unsorted": said.yes("unsorted"),
        "created_at": said.moment("created_at"),
        "updated_at": said.moment("updated_at"),
        **(stages if staged else {}),
    }
