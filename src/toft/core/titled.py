"""toft.core.titled: a thing that the owner calls by a title (a document, a task, a meeting), as a
call names it: by its title in any case, by its id, or with `personal:` before either, from a
tenant, for one of personal's (to read only).

Each is an artifact, which has its title, its tags and its links, and a row in its module's catalog
under the artifact's id, which has the rest. A module brings the two together in one class, and
says there what is its own: its type, its row and the `Words` that messages have for one. That class
is over `Titled`, where a title need not be one's own (tasks, meetings), or over `Reached` alone,
where it is and the module looks for it (documents). Initiatives are over `Titled` too, for what
artifacts keep of them: their names are their own, so they have a `titled` of their own.

An error never says a title in its message, and what a title is given to (another module's
operation, a hint) is marked first, so run history keeps none (`Reached.unsaid`)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, ClassVar, Protocol, Self

from toft.core.ages import stamp
from toft.core.catalog import Catalog
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id
from toft.core.personal import (
    PREFIX,
    from_tenant,
    level_catalog,
    own_part,
    personal_part,
    refuse_change,
)
from toft.core.tenant import TenantContext
from toft.core.titles import checked_title, closest, of_title

EVERY = 2**31  # as a limit of artifacts, all there are: a limit never changes what a name means
SHOWN = 10  # of those that a title names, how many a hint lists
MAKING_S = 60  # far more than making one takes


class Answer(Protocol):
    """What is read of an operation's answer (`toft.contracts.ExecutionResult`). Each of its
    `errors` has a `code`."""

    @property
    def ok(self) -> bool: ...

    @property
    def errors(self) -> Sequence[Any]: ...

    @property
    def report(self) -> Mapping[str, Any]: ...

    def raise_for_error(self) -> Any: ...


class Context(Protocol):
    """What is asked of the call's context (`toft.dispatch.HandlerContext`)."""

    @property
    def tenant(self) -> Any: ...

    def dispatch(self, operation: str, /, *, check: bool = True, **params: Any) -> Answer: ...

    def mark_secret(self, value: str) -> None: ...


@dataclass(frozen=True, kw_only=True)
class Words:
    """How a kind of thing is spoken of: the start of its error codes (`code`), what one is ("a
    task") and `many` are, what its title is `called`, and the commands, each as it is typed, that
    show one, list `every` one (with what the list leaves out to say of the `others`), find one,
    make one with a good title (`example`), mend what is out of step (`repair`) and bring personal's
    catalog up to date (`upgrade`)."""

    code: str
    a: str
    many: str
    called: str = "title"
    show: str
    every: str
    others: str = ""
    find: str
    example: str
    repair: str
    upgrade: str

    @property
    def noun(self) -> str:
        return self.a.split(" ", 1)[1]

    @property
    def lost(self) -> str:
        """What is wrong with one that has a row and no artifact."""
        return (
            f"that {self.noun} is here, but toft's artifacts lost it, and its {self.called} with it"
        )

    def error(self, category: ErrorCategory, what: str, message: str, hint: str) -> HandlerError:
        """The error `what` of this kind: TASK_`what`."""
        return HandlerError(category, f"{self.code}_{what}", message, hint)

    def not_found(self, near: str = "") -> HandlerError:
        """No one is named so; `near`: which may be meant."""
        return self.error(
            ErrorCategory.NOT_FOUND,
            "NOT_FOUND",
            f"no {self.noun} has that {self.called} or id",
            f"{near} List them: {self.every}{self.others}".lstrip(),
        )

    def ambiguous(self, message: str, ids: Collection[str]) -> HandlerError:
        """Several are named so: these, each with what tells it from the others."""
        return self.error(
            ErrorCategory.INVALID_INPUT,
            "AMBIGUOUS",
            message,
            f"Pass the id of the one you mean: {', '.join(ids)}",
        )


@dataclass(frozen=True)
class Held:
    """One of them: what its artifact says of it (`name`, `status`, `tags`), and whether it is one
    of personal's, read from a tenant."""

    about: Mapping[str, Any]
    personal: bool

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


@dataclass(frozen=True)
class HeldRow[Row](Held, ABC):
    """One of them with its `row` of the module's catalog, None when a change to it stopped
    halfway."""

    row: Row | None

    words: ClassVar[Words]

    @property
    def whole(self) -> Row:
        """Its row; `..._UNFINISHED` when it has none: a change stopped halfway, or it was lost."""
        if self.row is None:
            w, doctor = self.words, self.words.repair.removesuffix(" --repair")
            raise w.error(
                ErrorCategory.CONFLICT,
                "UNFINISHED",
                f"that {w.noun} has only its {w.called}: a change to it stopped halfway",
                f"Put it right: {w.repair} ({doctor} says first what it does).",
            )
        return self.row

    @property
    def to_change(self) -> Self:
        """Itself, refused before anything is worked out when it takes no change."""
        self.whole  # noqa: B018 - refused when it has no row
        self.refuse_away()
        return self

    @abstractmethod
    def refuse_away(self) -> None:
        """Refuse one that its owner put away, which no list shows: a change of it would be seen by
        nobody."""


class Reached[T: Held, C: Catalog](ABC):
    """Those of one type that a call of `context` reaches, by their id: its level's own and, from a
    tenant, personal's."""

    TYPE: ClassVar[str]  # the artifact type
    CATALOG: type[C]
    words: ClassVar[Words]

    def __init__(self, context: Context) -> None:
        self.context = context
        assert isinstance(context.tenant, TenantContext)  # each of the module's operations needs it
        self.tenant: TenantContext = context.tenant

    # -- the catalog -------------------------------------------------------------------------

    def catalog(self, *, personal: bool = False) -> C | None:
        """The level's catalog, or personal's read-only; None when it has none yet. The caller
        closes it."""
        return level_catalog(self.CATALOG, self.tenant, self.words.upgrade, personal=personal)

    def to_write(self) -> C:
        """The level's own catalog, made when it is missing. The caller closes it."""
        return self.CATALOG.for_tenant(self.tenant)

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

    def is_personal(self, given: str) -> bool:
        return personal_part(given) is not None and from_tenant(self.tenant)

    def refuse_personal(self, given: str, operation: str) -> None:
        """PERSONAL_READ_ONLY when `given` names one of personal's from a tenant."""
        refuse_change(self.is_personal(given.strip()), operation)

    @abstractmethod
    def by_id(self, id_: str, *, personal: bool = False) -> T | None:
        """The one with the id `id_`, or None when no artifact has it: what is `said` of it, with
        its row."""

    def got(self, id_: str, *, personal: bool = False) -> Answer:
        """The answer of artifacts to what it has under an id."""
        ref = PREFIX + id_ if personal else id_
        return self.context.dispatch("artifacts.get", check=False, id=ref)

    def said(self, got: Answer, id_: str, is_kept: Callable[[], bool]) -> Mapping[str, Any] | None:
        """What the artifact that was `got` for `id_` says, or None when there is none. Refused when
        the module's catalog has one all the same (`is_kept`), and when it is of another type."""
        words = self.words
        if not got.ok:
            if got.errors[0].code != "ARTIFACT_NOT_FOUND":
                got.raise_for_error()
            if is_kept():
                raise words.error(
                    ErrorCategory.CONFLICT,
                    "UNREGISTERED",
                    words.lost,
                    f"Bring it back into the lists: {words.repair}",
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
        return about


class Titled[T: Held, C: Catalog](Reached[T, C]):
    """Those that a title names too, and what artifacts keep of them. A title need not be one's own
    here: a module whose titles are has a `titled` of its own."""

    NAMES: ClassVar[tuple[str, str]]  # what lists every title there is, and where in its report

    # -- which one -----------------------------------------------------------------------------

    def new_title(self, title: str, operation: str) -> str:
        """`checked_title` of what `operation` was given, kept out of run history: from a tenant,
        `personal:TITLE` is PERSONAL_READ_ONLY, as it is where one is named."""
        self.refuse_personal(title, operation)
        title = checked_title(title, self.words.called, self.words.example)
        self.unsaid(title)
        return title

    def named(self, given: str) -> T:
        """The one that `given` names."""
        personal, key = self.is_personal(given), own_part(given)
        if is_id(key) and (found := self.by_id(key, personal=personal)) is not None:
            return found
        self.unsaid(given, key)
        found = self.by_id(self.titled(key, personal=personal), personal=personal)
        if found is None:  # it went between the two reads
            raise self.not_found(key, personal=personal)
        return found

    def apart(self, ids: Collection[str], *, personal: bool) -> Mapping[str, tuple[bool, str]]:
        """Of those with one title, by their id: whether one is still to come or to do, as a title
        names the one that is alone in that; and what a hint says of it. Nothing, by default."""
        return {}

    def titled(self, title: str, *, personal: bool) -> str:
        """The id of the one that `title` names: the one that has it alone, or alone among those
        not put away, or those still to come or to do (`apart`). `..._AMBIGUOUS` lists several."""
        with_title = self.find(personal, name=title, exact=True, status="all")
        here = [one for one in with_title if one["status"] == "active"] or with_title
        if not here:
            raise self.not_found(title, personal=personal)
        ids = [own_part(one["id"]) for one in here]
        apart = self.apart(ids, personal=personal)
        left = [id_ for id_, (is_left, _) in apart.items() if is_left]
        ids = left if len(left) == 1 else ids
        if len(ids) == 1:
            return ids[0]
        first = sorted(ids, key=lambda id_: id_ in left, reverse=True)[:SHOWN]
        raise self.words.ambiguous(
            f"{len(ids)} {self.words.many} have that {self.words.called}",
            [(PREFIX if personal else "") + id_ + apart.get(id_, (False, ""))[1] for id_ in first],
        )

    def not_found(self, title: str, *, personal: bool) -> HandlerError:
        """`..._NOT_FOUND`, with the closest title there is at that level."""
        operation, key = self.NAMES
        listed = self.context.dispatch(operation, check=False).report.get(key, ())
        titles = [one["name"] for one in listed]
        near = closest(title, [t for t in titles if t.startswith(PREFIX) == personal])
        if not near and not personal:  # is it one of personal's?
            near = closest(title, [t for t in titles if t.startswith(PREFIX)])
        return self.words.not_found(near)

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

    def put_away(self, *, personal: bool = False) -> set[str]:
        """Those that no list shows: archived, by their owner or as they were removed, or
        superseded."""
        away = [
            one for status in ("archived", "superseded")
            for one in self.find(personal, status=status)
        ]  # fmt: skip
        return {own_part(one["id"]) for one in away}

    def marks(self, ids: Collection[str]) -> dict[str, dict[str, Any]]:
        """What tells whether anyone did anything to each of `ids` by another door than this
        module's: a tag, a link, a description, a pin (`artifacts.marks`)."""
        if not ids:
            return {}
        found = self.context.dispatch("artifacts.marks", ids=list(ids)).report["artifacts"]
        return {one["id"]: dict(one) for one in found}

    def register(self, title: str, **its: Any) -> str:
        """Make an artifact, with what else `artifacts.register` is told of it; its id. Its row is
        written after it, so what is in the module's catalog always has its title
        (`toft.core.undo_store`: one that gets no further)."""
        self.unsaid(title)
        try:
            made = self.context.dispatch("artifacts.register", type=self.TYPE, name=title, **its)
        except HandlerError as exc:
            raise self.refused(exc) from None
        return str(made.report["id"])

    def rename(
        self, id_: str, title: str, was: str, takes_back: list[str] | None = None
    ) -> list[str]:
        """Give the one that has the title `was` another; when its artifact was last changed before
        that, and when now: what `takes_back` is of the rename that this one undoes. `..._RENAMED`
        when someone else did meanwhile: theirs stays."""
        self.unsaid(title, was)
        try:
            done = self.context.dispatch(
                "artifacts.rename", id=id_, name=title, expected=was, takes_back=takes_back
            )
        except HandlerError as exc:
            if exc.code != "ARTIFACT_RENAMED":
                raise self.refused(exc) from None
            words = self.words
            raise words.error(
                ErrorCategory.CONFLICT,
                "RENAMED",
                f"someone else gave the {words.noun} another {words.called} meanwhile, so it keeps "
                "that one",
                f"See the {words.called} it has: {words.show} {id_}",
            ) from None
        return list(done.report["times"])

    def refused(self, error: HandlerError) -> HandlerError:
        """What artifacts refused of a title, as a person who gave it reads it, with the param of
        the call it is about when it is the title."""
        said = of_title(error)
        if said is not error:
            said.param = self.words.called
        return said


def left_halfway(created_at: str, now: datetime) -> bool:
    """Whether one with no row yet, made then, was left so: one that another process is making has
    its row within the second."""
    return created_at < stamp(now - timedelta(seconds=MAKING_S))
