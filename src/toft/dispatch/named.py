"""What a plugin needs of the things it keeps by name, each with revisions of its own (a saved
query): their names and statuses are their artifacts', in the artifacts catalog, so a rename,
an archive or a tag changes one catalog, and the plugin's own never disagrees with it.

`NamedArtifacts` finds those of one artifact type at the call's level and, from a tenant, at
personal's (`personal:NAME`, read-only), by child dispatch of `artifacts.find`; a name that is
none is refused with the plugin's own code, saying what became of an archived one, or with the
closest name. `ranges` says revision numbers in a few words.

The pipeline plugin's `saved.py` and `catalog.py` came first and still hold their own copy of
these rules, with the numbering of revisions under the catalog's lock that `toft_query.catalog`
has too: ticket 83 holds the plugin's files. Whoever edits them next takes the names from here.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.personal import OUTDATED, PERSONAL, PREFIX, LevelName, from_tenant, personal_part
from toft.core.tenant import TenantContext

if TYPE_CHECKING:
    from toft.dispatch.handler import HandlerContext

_EVERY_ARTIFACT = 1_000_000  # artifacts.find's limit: more than a level has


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


type Found = tuple[list[NamedArtifact], tuple[Issue, ...]]


@dataclass(frozen=True)
class NamedArtifacts:
    """The artifacts of `type` a handler reaches from its call's level. `code` is the refusal
    of a name that is none (QUERY_NOT_FOUND), and `listing` the command that lists them."""

    context: HandlerContext
    type: str
    code: str
    listing: str

    @property
    def from_tenant(self) -> bool:
        return from_tenant(cast(TenantContext, self.context.tenant))

    def every(self, *, personal: bool) -> Found:
        """Every active one of the call's level, or of personal read from a tenant, with a
        warning when personal's artifacts catalog is outdated, which leaves them out."""
        return self._find(name=PREFIX if personal else None, status="active")

    def called(self, name: LevelName) -> list[NamedArtifact]:
        """Those called `name`, whatever their status, the newest change first;
        CATALOG_OUTDATED when personal's artifacts catalog, which has them, is."""
        found, warnings = self._find(name=name.shown, exact=True, status="all")
        for w in warnings:
            if w.code == OUTDATED:
                raise HandlerError(ErrorCategory.UNSUPPORTED, OUTDATED, w.message, w.hint)
        return found

    def active(self, name: LevelName) -> NamedArtifact | None:
        """The active one called `name`: a name is that of one active artifact at most."""
        return _active(self.called(name))

    def found(self, name: LevelName) -> NamedArtifact:
        """The active one `name` names, or its refusal."""
        called = self.called(name)
        found = _active(called)
        if found is None:
            raise self._inactive(called[0]) if called else self._unknown(name)
        return found

    def not_found(self, message: str, hint: str) -> HandlerError:
        return HandlerError(ErrorCategory.NOT_FOUND, self.code, message, hint)

    def register(self, name: str, description: str | None) -> str:
        """Register a new one; its id."""
        made = self.context.dispatch(
            "artifacts.register", type=self.type, name=name, description=description
        )
        return str(made.report["id"])

    def describe(self, one: NamedArtifact, text: str) -> None:
        """Say what it is for ('' clears it), unless it says so already."""
        if text != (one.description or ""):
            self.context.dispatch("artifacts.describe", id=one.id, text=text)

    def take_back(self, made: str) -> None:
        """Remove the artifact a first save `made` and then failed."""
        self.context.dispatch("artifacts.remove", id=made)

    def _find(self, **options: Any) -> Found:
        found = self.context.dispatch(
            "artifacts.find", type=self.type, limit=_EVERY_ARTIFACT, **options
        )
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
        return self.not_found(
            f"there is no {self.type} `{name.shown}` {where}",
            f"{near} List them: {self.listing}".lstrip(),
        )

    def _names(self, *, personal: bool) -> list[LevelName]:
        """A level's names, for a hint: none when personal's catalog, outdated, can't be read."""
        return [one.name for one in self.every(personal=personal)[0]]


def _active(called: Iterable[NamedArtifact]) -> NamedArtifact | None:
    return next((one for one in called if one.status == "active"), None)


def ranges(numbers: Iterable[int]) -> str:
    """Revision numbers in a few words: `1-7, 9`."""
    runs: list[list[int]] = []
    for number in numbers:
        if runs and number == runs[-1][1] + 1:
            runs[-1][1] = number
        else:
            runs.append([number, number])
    return ", ".join(f"{a}-{b}" if b > a else str(a) for a, b in runs)
