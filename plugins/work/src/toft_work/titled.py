"""What tasks and initiatives share. Each is an artifact, which has its title, its tags and its
links, and a row in the work catalog under the artifact's id, which has the rest. The two are
brought together here and nowhere else (`toft_work.tasks` and `toft_work.initiatives` say which
row, and how each is named).

An error never says a title in its message, and what a title is given to (another module's
operation, a hint) is marked first, so run history keeps none (`Titled.unsaid`)."""

from __future__ import annotations

import unicodedata
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, ClassVar, Self

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import (
    PREFIX,
    from_tenant,
    level_catalog,
    own_part,
    personal_part,
    refuse_change,
)
from toft.core.tenant import TenantContext
from toft.core.titles import of_title
from toft.dispatch import HandlerContext
from toft_work import clock
from toft_work.catalog import InitiativeRow, TaskRow, WorkCatalog

UPGRADE = "toft --tenant personal work list"
REPAIR = "toft work doctor --repair"
MAKING_S = 60  # far more than making a task takes
EVERY = 2**31  # as a limit of artifacts, all there are: a limit never changes what a name means


def key_of(name: str) -> str:
    """What a name is compared by, as artifacts does (`name_key`): in any case, and with a letter
    and its accent in one or apart."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", name).casefold())


@dataclass(frozen=True)
class Words:
    """How a kind of thing is spoken of: its error codes' first word, what it is ("a task", "an
    initiative"), what its title is called, and the commands that show one, list them and find
    one."""

    code: str
    a: str
    called: str
    show: str
    every: str
    find: str

    @property
    def noun(self) -> str:
        return self.a.split(" ", 1)[1]


@dataclass(frozen=True)
class Held[Row: (TaskRow, InitiativeRow)]:
    """A task or an initiative: what its artifact says of it (`name`, `status`, `tags`), its row
    in the work catalog (None: a change to it stopped halfway), and whether it is one of
    personal's, read from a tenant."""

    about: Mapping[str, Any]
    row: Row | None
    personal: bool

    words: ClassVar[Words]

    @property
    def ref(self) -> str:
        """Its id, as the call's level names it."""
        return str(self.about["id"])

    @property
    def id(self) -> str:
        """Its id at its own level."""
        return own_part(self.ref)

    @property
    def title(self) -> str:
        return str(self.about["name"])

    @property
    def whole(self) -> Row:
        """Its row; TASK_UNFINISHED (or INITIATIVE_) when it has none: a change stopped halfway, or
        it was lost."""
        if self.row is None:
            w = self.words
            raise HandlerError(
                ErrorCategory.CONFLICT,
                f"{w.code}_UNFINISHED",
                f"that {w.noun} has only its {w.called}: a change to it stopped halfway",
                f"Put it right: {REPAIR} (toft work doctor says first what it does).",
            )
        return self.row

    @property
    def to_change(self) -> Self:
        """Itself, refused before anything is worked out when it takes no change."""
        self.whole  # noqa: B018 - refused when it has no row
        refuse_archived(self.about, self.words)
        return self


def refuse_archived(about: Mapping[str, Any], words: Words) -> None:
    """TASK_ARCHIVED (or INITIATIVE_) for one its owner put away, which no list shows: a change of
    it would be seen by nobody."""
    if about["status"] != "active":
        raise HandlerError(
            ErrorCategory.CONFLICT,
            f"{words.code}_ARCHIVED",
            f"the {words.noun} {about['id']} is {about['status']}, so it takes no change",
            f"Make it active again first: toft artifacts set-status {about['id']} active",
        )


class Titled[Row: (TaskRow, InitiativeRow)]:
    """The tasks, or the initiatives, a call of `context` reaches: its level's own and, from a
    tenant, personal's."""

    TYPE: ClassVar[str]  # the artifact type
    HELD: ClassVar[type[Held[Any]]]
    ROW: ClassVar[type]

    def __init__(self, context: HandlerContext) -> None:
        self.context = context
        assert isinstance(context.tenant, TenantContext)  # every work operation needs one
        self.tenant: TenantContext = context.tenant

    @property
    def words(self) -> Words:
        return self.HELD.words

    # -- the catalog -------------------------------------------------------------------------

    def catalog(self, *, personal: bool = False) -> WorkCatalog | None:
        """The level's catalog, or personal's read-only; None when it has none yet. The caller
        closes it."""
        return level_catalog(WorkCatalog, self.tenant, UPGRADE, personal=personal)

    def to_write(self) -> WorkCatalog:
        """The level's own catalog, made when it is missing. The caller closes it."""
        return WorkCatalog.for_tenant(self.tenant)

    def rows(self, ids: Collection[str], *, personal: bool = False) -> dict[str, Row]:
        catalog = self.catalog(personal=personal)
        if catalog is None:
            return {}
        with catalog:
            return catalog.rows(self.ROW, ids)

    def read_only(self, personal: bool) -> bool:
        """Whether nothing here can be changed by this call's session: one of personal's from a
        tenant, or an archived tenant's."""
        return personal or self.tenant.read_only or self.tenant.archived

    def level(self, personal: bool) -> str:
        return "personal" if personal or not from_tenant(self.tenant) else "tenant"

    # -- which one -----------------------------------------------------------------------------

    def unsaid(self, *words: str) -> None:
        """Keep each of the owner's words out of this call's run history and log."""
        for text in words:
            self.context.mark_secret(text)

    def is_personal(self, ref: str) -> bool:
        return personal_part(ref) is not None and from_tenant(self.tenant)

    def refuse_personal(self, ref: str, operation: str) -> None:
        """PERSONAL_READ_ONLY when `ref` names one of personal's from a tenant."""
        refuse_change(self.is_personal(ref.strip()), operation)

    def by_id(self, id_: str, *, personal: bool = False) -> Held[Row] | None:
        """The one with the id `id_`, or None when no artifact has it."""
        ref, words = PREFIX + id_ if personal else id_, self.words
        got = self.context.dispatch("artifacts.get", check=False, id=ref)
        row = self.rows([id_], personal=personal).get(id_)
        if not got.ok:
            if got.errors[0].code != "ARTIFACT_NOT_FOUND":
                got.raise_for_error()
            if row is not None:
                raise HandlerError(
                    ErrorCategory.CONFLICT,
                    f"{words.code}_UNREGISTERED",
                    f"that {words.noun} is here, but toft's artifacts lost it, and its "
                    f"{words.called} with it",
                    f"Bring it back into the lists: {REPAIR}",
                )
            return None
        about = got.report
        if own_part(str(about["id"])) != id_:
            return None  # it named another one, by the first part of its name
        if about["type"] != self.TYPE:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                f"NOT_{words.a.upper().replace(' ', '_')}",
                f"that id is a {about['type']}'s, not {words.a}'s",
                f"Find the {words.noun}: {words.find}",
            )
        self.unsaid(str(about["name"]))
        return self.HELD(about, row, personal)

    # -- what artifacts keep of them -------------------------------------------------------------

    def find(self, personal: bool, **params: Any) -> list[dict[str, Any]]:
        """The artifacts of one level that `artifacts.find` finds, their titles kept out of run
        history."""
        if "name" in params:
            self.unsaid(params["name"])
            if personal:
                params["name"] = PREFIX + params["name"]
        level = self.level(personal)
        found = self.context.dispatch(
            "artifacts.find", type=self.TYPE, level=level, limit=EVERY, **params
        )
        return list(found.report["artifacts"])

    def about(self, ids: Collection[str], *, personal: bool = False) -> dict[str, dict[str, Any]]:
        """What the artifacts of `ids` say (their title in `name`), by their id."""
        if not ids:
            return {}
        rows = self.find(personal, ids=list(ids), status="all")
        self.unsaid(*(own_part(one["name"]) for one in rows))
        return {own_part(one["id"]): one for one in rows}

    def marks(self, ids: Collection[str]) -> dict[str, dict[str, Any]]:
        """What tells whether anyone did anything to each of `ids` by another door than this
        module's: a tag, a link, a description, a pin (`artifacts.marks`)."""
        if not ids:
            return {}
        found = self.context.dispatch("artifacts.marks", ids=list(ids)).report["artifacts"]
        return {one["id"]: dict(one) for one in found}

    def register(self, title: str, tags: str = "", *, unsorted: bool = False) -> str:
        """Make an artifact; its id. Its row is written after it, so what is in the work catalog
        always has its title (`toft_work.halfway`: one that gets no further)."""
        self.unsaid(title)
        try:
            made = self.context.dispatch(
                "artifacts.register", type=self.TYPE, name=title, tags=[tags] if tags else None,
                unsorted=unsorted,
            )  # fmt: skip
        except HandlerError as exc:
            raise self._refused(exc) from None
        return str(made.report["id"])

    def refused_title(self, error: HandlerError) -> HandlerError:
        """What artifacts refused of a title, as a person who gave it reads it."""
        return of_title(error)

    def _refused(self, error: HandlerError) -> HandlerError:
        """The same, with the param of the call it is about, when it is the title."""
        said = self.refused_title(error)
        if said is not error:
            said.param = self.words.called
        return said

    def rename(
        self, id_: str, title: str, was: str, takes_back: list[str] | None = None
    ) -> list[str]:
        """Give the one that has the title `was` another; when its artifact was last changed before
        that, and when now: what `takes_back` is of the rename that this one undoes. TASK_RENAMED
        (or INITIATIVE_) when someone else did meanwhile: theirs stays."""
        self.unsaid(title, was)
        try:
            done = self.context.dispatch(
                "artifacts.rename", id=id_, name=title, expected=was, takes_back=takes_back
            )
        except HandlerError as exc:
            if exc.code != "ARTIFACT_RENAMED":
                raise self._refused(exc) from None
            words = self.words
            raise HandlerError(
                ErrorCategory.CONFLICT,
                f"{words.code}_RENAMED",
                f"someone else gave the {words.noun} another {words.called} meanwhile, so it keeps "
                "that one",
                f"See the {words.called} it has: {words.show} {id_}",
            ) from None
        return list(done.report["times"])

    def unregister(self, ids: Iterable[str]) -> list[Issue]:
        """Remove the artifacts of those that have no row (any more); why one can't be."""
        gone = [self.context.dispatch("artifacts.remove", check=False, id=id_) for id_ in ids]
        words = self.words
        return [
            Issue(e.code, f"{words.a} that was taken away still has its {words.called}: "
                  f"{e.message}", f"Take that away too: {REPAIR}", e.category)
            for one in gone for e in one.errors
        ]  # fmt: skip

    def tell(
        self, ids: Sequence[str], run_id: str, takes_back: Mapping[str, list[str]] | None = None
    ) -> tuple[Issue, ...]:
        """Say that the run changed these, so each is the first of a list by its last change; or
        that it took back the change of the times `takes_back`, so each is where it was, when
        nothing else changed it since. They are changed already: a failure is a warning."""
        if not ids:
            return ()
        told = self.context.dispatch(
            "artifacts.touch", check=False, ids=list(ids), takes_back=dict(takes_back or {})
        )
        if takes_back is None and told.report.get("times"):
            with self.to_write() as catalog, catalog.transaction():
                catalog.keep_times(run_id, told.report["times"])
        return tuple(
            Issue(e.code, f"it is changed, but lists show its old time: {e.message}", e.hint,
                  e.category)
            for e in told.errors
        )  # fmt: skip


def left_halfway(created_at: str) -> bool:
    """Whether one with no row yet, made then, was left so: one that another process is making has
    its row within the second."""
    return created_at < stamp(clock.now() - timedelta(seconds=MAKING_S))
