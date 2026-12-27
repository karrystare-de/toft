"""What a plugin needs of the things it keeps by name, each with revisions of its own (a saved
query, a pipeline): their names and statuses are their artifacts', in the artifacts catalog, so a
rename, an archive or a tag changes one catalog, and the plugin's own never disagrees with it.

`NamedArtifacts` finds those of one artifact type at the call's level and, from a tenant, at
personal's (`personal:NAME`, read-only), by child dispatch of `artifacts.find`; a name that is
none is refused with the plugin's own code, saying what became of an archived one, or with the
closest name. `next_rev` gives the number a new revision takes, and `ranges` says revision numbers
in a few words.

**Copy to use.** A tenant reads personal's and runs none of them: `NamedArtifacts.not_copied` is the
refusal of all that keep something by name, with the command that takes a copy (`toft use`), and
`to_run` says whether a read by another module is for a run.

**A save is two steps, and never goes back.** `for_save` gives the artifact, registered when
there is none of its name, and then the plugin keeps the revision under its id, in its own
catalog's transaction. The first step is operations, which write to catalogs of their own, so it
comes before the transaction, never in it (`toft.core.catalog`). Between the two another save may
find the artifact, so no save removes one: a save that fails, or whose process dies, leaves it
with no revision. A listing says so, and the next save of the name completes it."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from toft.contracts import Issue
from toft.core.catalog import Catalog
from toft.core.descriptions import description
from toft.core.errors import ErrorCategory, HandlerError, add_hint, did_you_mean
from toft.core.personal import (
    MISSING,
    NOT_READ,
    PERSONAL,
    PREFIX,
    LevelName,
    from_tenant,
    personal_part,
    refuse_change,
)
from toft.core.tenant import TenantContext
from toft.dispatch.gateway import GATEWAY_MODULE

if TYPE_CHECKING:
    from toft.dispatch.handler import HandlerContext

_EVERY_ARTIFACT = 1_000_000  # artifacts.find's limit: more than a level has
_TRIES = 5  # of a step that fails only when another call gave the name, or took it, meanwhile


def refuse_unread(warnings: Iterable[Issue]) -> None:
    """Raise what a list's `warnings` say it left personal out for (`NOT_READ`), for a call that is
    about one of personal's things: without it, that thing would be told as not there."""
    for why in warnings:
        if why.code in NOT_READ:
            category = ErrorCategory.NOT_FOUND if why.code == MISSING else ErrorCategory.UNSUPPORTED
            raise HandlerError(category, why.code, why.message, why.hint)


@dataclass(frozen=True, kw_only=True)
class NamedArtifact:
    """One of them as `artifacts.find` gives it: its id, as the catalogs of its own level keep
    it, its name, with whether it is one of personal's, read from a tenant, its status, and
    what the owner says of it."""

    id: str
    name: LevelName
    status: str
    description: str | None
    tags: tuple[str, ...]

    @classmethod
    def read(cls, line: dict[str, Any]) -> NamedArtifact:
        """From a line of `artifacts.find`, which puts `personal:` before the id and the name."""
        theirs, id_ = personal_part(line["name"]), str(line["id"])
        return cls(
            id=personal_part(id_) or id_,
            name=LevelName(line["name"] if theirs is None else theirs, theirs is not None),
            status=line["status"],
            description=line["description"],
            tags=tuple(line["tags"].split(", ")) if line["tags"] else (),
        )

    @property
    def shown_id(self) -> str:
        """The id as the call's level names it."""
        return LevelName(self.id, self.name.personal).shown

    @property
    def artifacts(self) -> str:
        """The command that changes its artifact, at its own level."""
        return f"toft {f'--tenant {PERSONAL} ' if self.name.personal else ''}artifacts"

    @property
    def where(self) -> str:
        """Where it can be saved, after the name to save it by: a tenant only reads
        personal's."""
        return f"`{self.name.name}`{' in a personal session' if self.name.personal else ''}"


def to_run(caller: str | None) -> bool:
    """Whether a read of one of them is for what another module or a job runs. The owner's own is
    not, and neither is the tenants module's: that takes the copy which runs."""
    return caller not in (None, GATEWAY_MODULE)


type Found = tuple[list[NamedArtifact], tuple[Issue, ...]]


@dataclass(frozen=True)
class NamedArtifacts:
    """The artifacts of `type` a handler reaches from its call's level. `code` is the refusal
    of a name that is none (QUERY_NOT_FOUND), and `listing` the command that lists them.
    `quiet`: finding them leaves no run, for an operation that is not recorded itself.
    `personal_listing`: the command that lists personal's from a tenant, when `listing` lists the
    call's own level alone."""

    context: HandlerContext
    type: str
    code: str
    listing: str
    quiet: bool = False
    personal_listing: str | None = None

    @property
    def from_tenant(self) -> bool:
        return from_tenant(cast(TenantContext, self.context.tenant))

    def every(self, *, personal: bool, status: str = "active") -> Found:
        """Every one of the call's level, or of personal read from a tenant, that has the `status`
        (`all`: any), with a warning when personal's artifacts catalog is outdated, which leaves
        them out."""
        return self._find(name=PREFIX if personal else None, status=status)

    def _called(self, name: LevelName) -> list[NamedArtifact]:
        """Those called `name`, whatever their status, the newest change first;
        CATALOG_OUTDATED when personal's artifacts catalog, which has them, is, and LEVEL_MISSING
        when personal's folder is gone."""
        found, warnings = self._find(name=name.shown, exact=True, status="all")
        refuse_unread(warnings)
        return found

    def active(self, name: LevelName) -> NamedArtifact | None:
        """The active one called `name`: a name is that of one active artifact at most."""
        return _active(self._called(name))

    def found(self, name: LevelName) -> NamedArtifact:
        """The active one `name` names, or its refusal."""
        called = self._called(name)
        found = _active(called)
        if found is None:
            raise self._inactive(called[0]) if called else self._unknown(name)
        return found

    def not_copied(self, name: LevelName) -> HandlerError:
        """PERSONAL_NOT_COPIED: a run or a job's plan in a tenant asked for personal's `name`. The
        command that takes a copy says the type when personal has another thing of that name."""
        shown = LevelName(name.name, personal=True).shown
        found = self.context.read("artifacts.find", check=False, name=name.shown, exact=True)
        several = found.ok and len(found.report["artifacts"]) > 1
        return HandlerError(
            ErrorCategory.PERMISSION,
            "PERSONAL_NOT_COPIED",
            f"`{shown}` is personal's {self.type}, and a tenant's runs and jobs use only the "
            "tenant's own",
            "Use here takes a copy into this tenant, and the copy runs: toft use "
            f"{shown}{f' --type {self.type}' if several else ''}",
        )

    def not_found(self, message: str, hint: str) -> HandlerError:
        return HandlerError(ErrorCategory.NOT_FOUND, self.code, message, hint)

    @contextmanager
    def for_save(self, name: LevelName, text: str | None = None) -> Iterator[NamedArtifact]:
        """The active one called `name`, for the block to keep a revision under: when there is
        none, one is registered with the description `text`. A text no artifact takes is refused
        before that, and so is one of personal's names from a tenant, which only reads them.

        Open the plugin's own catalog first, so that one that can't open registers no name, and
        take its lock in the block. A refusal from the block then says that the name stays
        registered, and that saving again completes it: raise one for which that is false, as
        another save has completed it, after the block. Call `describe` after it too: only a
        save that kept something may change what is said of one that was there."""
        refuse_change(name.personal, f"{self.context.module}.save")
        found, made = self._find_or_register(name, description(text))
        try:
            yield found
        except HandlerError as exc:
            if made:
                add_hint(
                    exc,
                    f"The {self.type} `{name.name}` is registered all the same, as artifact "
                    f"{found.id}: saving it again completes it.",
                )
            raise

    def look(self, name: LevelName, text: str | None = None) -> NamedArtifact | None:
        """What `for_save` would find, for a save that is only tried: the active one called
        `name`, or None for a name it would register. It registers none, and refuses the same."""
        refuse_change(name.personal, f"{self.context.module}.save")
        said, found = description(text), self.active(name)
        if found is None:
            self.context.dispatch(
                "artifacts.register", type=self.type, name=name.name, description=said, dry_run=True
            )
        return found

    def _find_or_register(self, name: LevelName, text: str | None) -> tuple[NamedArtifact, bool]:
        """The active one called `name`, and whether this call registered it. When another call
        takes the name between the two steps (a save, a rename), that one is it."""
        for left in reversed(range(_TRIES)):
            found = self.active(name)
            if found is not None:
                return found, False
            try:
                made = self.context.dispatch(
                    "artifacts.register", type=self.type, name=name.name, description=text
                )
                break
            except HandlerError as exc:
                if exc.code != "ARTIFACT_EXISTS" or not left:
                    raise
        id_ = str(made.report["id"])
        return NamedArtifact(id=id_, name=name, status="active", description=text, tags=()), True

    def rename(self, name: LevelName, to: LevelName) -> NamedArtifact:
        """Give the active one called `name` the name `to`; what it was. One another call
        renames meanwhile is no longer called `name`: that is the same refusal as for a name
        that is none, unless another one got the name. ARTIFACT_EXISTS when `to` is taken."""
        refuse_change(name.personal or to.personal, f"{self.context.module}.rename")
        for left in reversed(range(_TRIES)):
            found = self.found(name)
            try:
                self.context.dispatch(
                    "artifacts.rename", id=found.id, name=to.name, expected=found.name.name
                )
                break
            except HandlerError as exc:
                if exc.code != "ARTIFACT_RENAMED" or not left:
                    raise
        return found

    def describe(self, one: NamedArtifact, text: str | None) -> tuple[Issue, ...]:
        """Say what `one`, just saved, is for ('' clears it, None leaves it), unless it says so
        already: as it is now, since another save may have changed it. So of two saves at once
        the last description given wins, whichever revision is the latest. What was saved stays
        when that fails: the failure is a warning."""
        if text is None:
            return ()
        wanted = description(text)
        try:
            now = self.context.dispatch("artifacts.get", id=one.id).report["description"]
            if now != wanted:
                self.context.dispatch("artifacts.describe", id=one.id, text=text)
        except HandlerError as exc:
            return (
                Issue(
                    "DESCRIPTION_NOT_KEPT",
                    f"the {self.type} `{one.name.shown}` is saved, but its description is not "
                    f"changed: {exc.message}",
                    f"Give it once more: {one.artifacts} describe {one.id} TEXT",
                ),
            )
        return ()

    def _find(self, **options: Any) -> Found:
        find = self.context.read if self.quiet else self.context.dispatch
        found = find("artifacts.find", type=self.type, limit=_EVERY_ARTIFACT, **options)
        return [NamedArtifact.read(line) for line in found.report["artifacts"]], found.warnings

    def _inactive(self, one: NamedArtifact) -> HandlerError:
        """It is archived or superseded, so its name is free: it is found again once it is
        active."""
        see = f"{one.artifacts} get {one.id} shows what replaced it. "
        return self.not_found(
            f"the {self.type} `{one.name.shown}` is {one.status}",
            (see if one.status == "superseded" else "")
            + f"Make it active again: {one.artifacts} set_status {one.id} active",
        )

    def _unknown(self, name: LevelName) -> HandlerError:
        theirs = LevelName(name.name, personal=True)
        if self.from_tenant and not name.personal and theirs in self._names(personal=True):
            near = f"Did you mean `{theirs.shown}`?"
        else:
            near = did_you_mean(name.shown, [n.shown for n in self._names(personal=name.personal)])
        where = "in personal" if name.personal else "here"
        listing = (name.personal and self.personal_listing) or self.listing
        return self.not_found(
            f"there is no {self.type} `{name.shown}` {where}",
            f"{near} List them: {listing}".lstrip(),
        )

    def _names(self, *, personal: bool) -> list[LevelName]:
        """A level's names, for a hint: none when personal's catalog, outdated, can't be read."""
        return [one.name for one in self.every(personal=personal)[0]]


def _active(called: Iterable[NamedArtifact]) -> NamedArtifact | None:
    return next((one for one in called if one.status == "active"), None)


class RevNumbers(NamedTuple):
    """Where a plugin's catalog tells numbers of revisions: a column of a table, and the one with
    the id of what they are revisions of."""

    table: str
    id: str
    number: str


def next_rev(catalog: Catalog, id_: str, told: Iterable[RevNumbers]) -> int:
    """The number a new revision of `id_` takes: one more than any that its `catalog` tells of
    (`told`: the latest's, each revision's, each run's), and 1 when it tells of none, or of one
    below 1, which only a hand writes. So a number whose row was lost never comes to mean another
    text. Asked in the transaction that keeps the revision, two saves at once take two numbers."""
    each = [f"SELECT max({at.number}) AS rev FROM {at.table} WHERE {at.id} = ?" for at in told]
    found = catalog.one(
        f"SELECT max(0, coalesce(max(rev), 0)) AS last FROM ({' UNION ALL '.join(each)})",
        [id_] * len(each),
    )
    assert found is not None  # an aggregate gives one row
    return found["last"] + 1


def ranges(numbers: Iterable[int]) -> str:
    """Revision numbers in a few words: `1-7, 9`."""
    runs: list[list[int]] = []
    for number in numbers:
        if runs and number == runs[-1][1] + 1:
            runs[-1][1] = number
        else:
            runs.append([number, number])
    return ", ".join(f"{a}-{b}" if b > a else str(a) for a, b in runs)
