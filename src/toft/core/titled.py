"""toft.core.titled: a thing that the owner calls by a title (a document, a task, a meeting), as a
call names it: by its title in any case, by its id, or with `personal:` before either, from a
tenant, for one of personal's (to read only).

Each is an artifact, which has its title, its tags and its links, and a row in its module's catalog
under the artifact's id, which has the rest. A module brings the two together in one class, and
says there what is its own: its type, its row and the `Words` that messages have for one. That class
is over `Titled`, where a title need not be one's own (tasks, meetings), or over `Reached` alone,
where it is and the module looks for it (documents). Initiatives are over `Titled` too, for what
artifacts keep of them: their names are their own, so they have a `titled` of their own.

No transaction covers both catalogs. So a change says first, in the module's own, what it does in
artifacts' (`toft.core.undo_store`), and what stopped in between is taken back, or ended when it was
an undo: by the call itself (`Making`), or by the module's doctor after a kill (`stopped`).

An error never says a title in its message, and what a title is given to (another module's
operation, a hint) is marked first, so run history keeps none (`Reached.unsaid`)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence, Set
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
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
from toft.core.undo_store import BegunRow, UndoStore

EVERY = 2**31  # as a limit of artifacts, all there are: a limit never changes what a name means
SHOWN = 10  # of those that a title names, how many a hint lists
MAKING_S = 60  # far more than making one takes
LINKS_CHANGED = "LINKS_CHANGED"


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

    def recovered(self, id_: str) -> str:
        """The title of one whose artifact is gone, and its own with it."""
        return f"Recovered {self.noun} {id_}"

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

    def recover(
        self, id_: str, made: Mapping[str, str], rekey: Callable[[C, str, str], object]
    ) -> None:
        """List one whose artifact is gone again, under a new id: only storage's artifacts keep an
        id they are given. The links to it follow, and `rekey` gives its row the new id last: until
        then repair finds it again, and goes on with the artifact that a stopped one `made` (those
        that have no row, by their title)."""
        title = self.words.recovered(id_)
        to = made.get(title) or self.register(title)
        move_links(self.context, id_, to)
        with self.to_write() as catalog, catalog.transaction():
            rekey(catalog, id_, to)

    def unregister(self, ids: Iterable[str]) -> list[HandlerError]:
        """Remove the artifacts of those that have no row (any more); why one can't be."""
        gone = [self.context.dispatch("artifacts.remove", check=False, id=id_) for id_ in ids]
        words = self.words
        return [
            HandlerError(
                e.category or ErrorCategory.CONFLICT,
                e.code,
                f"{words.a} that was taken away still has its {words.called}: {e.message}",
                f"Take that away too: {words.repair}",
            )
            for one in gone
            for e in one.errors
        ]

    def put_back(self, left: Any) -> None:
        """Put back what a module changes of an artifact beside its title and its links: nothing,
        by default."""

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


# -- a change that is written in two catalogs, and what becomes of one that stops in between -------


@dataclass
class Making[Its: Titled[Any, Any]]:
    """What the call `run_id` does in artifacts' catalog for a change of `its`: those it makes, the
    titles it gives, and the links it changes. All of it is taken back unless the change's rows are
    written. A module's own says in `begin` what is to come."""

    its: Its
    run_id: str
    # whose title, and which links (by one of their ends, or both), are as this call was asked for
    # once it is made, whether they were so already or not
    titled: Collection[str] = ()
    linked: Collection[Set[str]] = ()
    ids: list[str] = field(default_factory=list)
    links: dict[str, list[Any]] = field(default_factory=dict)  # as they were changed
    left: Any = None  # what is kept to do if the call stops
    # the parts of that which were not done: not come to yet, or refused, as someone else changed
    # the same meanwhile. So theirs is not taken back
    not_done: set[str] = field(default_factory=lambda: {"titles", "links"})
    # a call that takes far too long looks like one that was killed, and repair took it back
    refused: bool = False
    stopped_making: bool = False  # Ctrl-C came while one was made: it may be there or not

    def keep(self, left: Any) -> None:
        """Keep what is to come, before any of it is done: `left` to do if the call stops."""
        self.left = left
        with self.its.to_write() as catalog, catalog.transaction():
            catalog.begin(self.run_id, stamp(catalog.now()), left)

    def make(self, register: Callable[[], list[str]]) -> list[str]:
        """The ids of the artifacts of new ones, which `register` makes."""
        try:
            ids = register()
        except Exception:
            raise
        except BaseException:
            self.stopped_making = True
            raise
        self.ids += ids
        return ids

    def to_relink(self, **asked: Sequence[Any]) -> dict[str, list[Any]]:
        """What `relink` would change when it is `asked` this, to be kept before it does: the links
        to be made (`wanted`) and taken away (`dropped`), and what would leave the inbox (`sorted`);
        {} when that is nothing. Refused as the change itself would be."""
        would = self.its.context.dispatch("artifacts.relink", look=True, **asked).report
        wanted = [{"source": one["source_id"], "type": one["type"], "target": one["target"]}
                  for one in would["added"]]  # fmt: skip
        links = {"wanted": wanted, "dropped": would["dropped"], "sorted": would["sorted"]}
        return links if any(links.values()) else {}

    @contextmanager
    def doing(self, part: str) -> Iterator[None]:
        """The one step that does this `part` of what is kept, or, refused, none of it."""
        self.not_done.discard(part)
        try:
            yield
        except HandlerError:
            self.not_done.add(part)
            raise

    def rename(self, id_: str, title: str, was: str) -> list[str]:
        """Give one another title, as `Titled.rename` does."""
        with self.doing("titles"):
            return self.its.rename(id_, title, was)

    def relink(self, **asked: Sequence[Any]) -> None:
        """Change links as `artifacts.relink` is `asked`, all of them or none."""
        with self.doing("links"):
            done = self.its.context.dispatch("artifacts.relink", **asked).report
            self.links = {name: done[name] for name in ("added", "dropped", "sorted")}

    def end(self, catalog: UndoStore[Any, Any]) -> None:
        """The change is made, once the transaction that writes its rows ends: call it there. What
        an earlier call that stopped did of the same is not taken back any more."""
        if self.left is not None and not catalog.end(self.run_id):
            self.refused = True
            raise busy(self.its.words)
        if self.titled or self.linked:
            for row in catalog.begun():  # its record stays: it may be at it still, and end that
                left = self.others(row.left)
                catalog.begin(row.run_id, row.begun_at, left, back=bool(row.back))

    def others(self, left: Any) -> Any:
        """What is `left` to do of another call, but for what this one was asked for too."""
        whose = {id_ for ends in self.linked for id_ in ends}

        def asked(link: Any) -> bool:
            if isinstance(link, str):  # what left the inbox
                return link in whose
            ends = {link.get("source") or link.get("source_id"), link["target"]}
            return any(ends >= each for each in self.linked)

        links = {of: [one for one in each if not asked(one)] for of, each in left.links.items()}
        titles = {id_: each for id_, each in left.titles.items() if id_ not in self.titled}
        return replace(left, titles=titles, links=links)

    def take_back(self) -> None:
        """Take back what was begun. Nothing when its rows are written by now: then the change is
        made, whatever ended the call."""
        ids, self.ids = self.ids, []
        if self.left is None:
            return
        with self.its.to_write() as catalog, catalog.transaction():
            row = catalog.take_back(self.run_id)
        if row is not None or self.refused:
            done = {"links": self.links or self.left.links, **dict.fromkeys(self.not_done, {})}
            left = replace(self.left, gone=ids, **done)
            settle(self.its, self.run_id, left, all_=not self.stopped_making)


def busy(words: Words) -> HandlerError:
    return words.error(
        ErrorCategory.CONFLICT,
        "BUSY",
        f"something else keeps changing the same {words.many}, so nothing was changed",
        "Try it again in a moment.",
    )


def is_over(words: Words, code: str) -> bool:
    """Whether artifacts need not be asked again for what they refused by this code: someone else
    gave it a title, or gave its old one to another, or it or a link is gone."""
    return code.removeprefix(f"{words.code}_") in ("RENAMED", "EXISTS") or code in (
        "ARTIFACT_EXISTS", "ARTIFACT_NOT_FOUND", LINKS_CHANGED,
    )  # fmt: skip


def move_links(context: Context, id_: str, to: str) -> None:
    """Have the links to `id_`, whose artifact is gone, lead to `to`, all of them or none: each is
    as it was, also whose it is, as a module takes its own away one day."""
    links = context.dispatch("artifacts.linked", ids=[id_], direction="in").report["links"]
    drop = [link["link_id"] for link in links]
    if drop:
        was = context.dispatch("artifacts.relink", look=True, drop=drop).report["dropped"]
        again = [{**link, "target": to} for link in was]
        context.dispatch("artifacts.relink", drop=drop, restore=again)


def links_there(context: Context, links: Mapping[str, Any]) -> list[str]:
    """Those of the links a change made that are there, by their ids: the `added` ones, or those
    that were `wanted` when nobody can say any more whether they were made."""
    added = {link["id"]: link["source_id"] for link in links.get("added", ())}
    wanted = {(link["source"], link["type"], link["target"]) for link in links.get("wanted", ())}
    sources = {*added.values(), *(source for source, _, _ in wanted)}
    if not sources:
        return []
    here = context.dispatch("artifacts.linked", ids=sorted(sources), direction="out").report
    return [
        link["link_id"] for link in here["links"]
        if link["link_id"] in added or (link["of"], link["type"], link["id"]) in wanted
    ]  # fmt: skip


def put_links_back(context: Context, links: Mapping[str, Any], *, again: bool = False) -> None:
    """Take away the links a change made, make again those it took away, and put back into the inbox
    what left it; LINKS_CHANGED when one of them is not there to take or to make any more. `again`:
    a call that stopped may have done it already, so none that is gone says that it was changed."""
    if not any(links.values()):
        return
    there = links_there(context, links)
    try:
        context.dispatch("artifacts.relink", drop=there, restore=links["dropped"],
                         unsort=links.get("sorted", []))  # fmt: skip
        if again or len(there) >= len(links.get("added", ())):
            return
    except HandlerError as exc:
        if exc.category is ErrorCategory.RESOURCE:
            raise  # nobody changed them: the catalog is busy, and may not be later
    raise HandlerError(
        ErrorCategory.CONFLICT,
        LINKS_CHANGED,
        "its links were changed since, so not all are as they were",
        "See them on its page, and link what is missing.",
    )


def settle(
    its: Titled[Any, Any], run_id: str, left: Any, *, all_: bool = True, again: bool = False
) -> tuple[HandlerError, ...]:
    """Do what is `left` to do with artifacts for `run_id`, whose rows say already how it ended;
    what could not be done. Its record is forgotten when nothing is (`all_`: that is known).
    `again`: some of it may be done (`put_links_back`)."""
    failed = []
    for id_, (has, back) in left.titles.items():
        try:
            its.rename(id_, back, has, left.at.get(id_))
        except HandlerError as exc:
            failed.append(exc)
    its.put_back(left)
    try:
        put_links_back(its.context, left.links, again=again)
    except HandlerError as exc:
        failed.append(exc)
    failed += its.unregister(left.gone)
    if all_ and all(is_over(its.words, exc.code) for exc in failed):
        with its.to_write() as catalog, catalog.transaction():
            catalog.forget_begun(run_id)
            catalog.drop_change(run_id)  # there is one when an undo that has no rows stopped
    return tuple(exc for exc in failed if exc.code != "ARTIFACT_NOT_FOUND")


def links_left(run_id: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        LINKS_CHANGED,
        f"the links that the run {run_id} changed were changed since too, so they stay as they are",
        f"See what it was of: toft runs show {run_id}. Then link or unlink what is not as you "
        "want it.",
    )


@dataclass(frozen=True)
class Stopped:
    """A change that stopped halfway, and the artifacts it made that have no row. `all_`: there is
    no other that may be its own, or may be one that another call is just making: once that has its
    row, or is as old as these, the next repair can tell."""

    row: BegunRow[Any]
    ids: tuple[str, ...]
    all_: bool = True

    def put_right(self, its: Titled[Any, Any]) -> tuple[HandlerError, ...]:
        """End it, or take it back; what is to be said of what stays as it is."""
        with its.to_write() as catalog, catalog.transaction():
            row = catalog.take_back(self.row.run_id)
        if row is None:  # it was slow, not killed: its rows are written by now
            return ()
        left = replace(row.left, gone=[*row.left.gone, *self.ids])
        failed = settle(its, row.run_id, left, all_=self.all_, again=True)
        for exc in failed:
            if not is_over(its.words, exc.code):
                exc.hint = f"Run it again: {its.words.repair}. {exc.hint or ''}".rstrip()
                raise exc
        return (links_left(row.run_id),) if any(e.code == LINKS_CHANGED for e in failed) else ()


def stopped(
    begun: Iterable[BegunRow[Any]], without_row: Collection[Mapping[str, Any]], now: datetime
) -> Iterator[Stopped]:
    """The changes that stopped halfway, of those `begun`, each with its own of the artifacts that
    have no row."""
    for row in begun:
        if left_halfway(row.begun_at, now):
            made = made_by(row, without_row)
            its = [one["id"] for one in made if left_halfway(one["created_at"], now)]
            yield Stopped(row, tuple(its), all_=len(its) == len(made))


def made_by(
    row: BegunRow[Any], without_row: Collection[Mapping[str, Any]]
) -> list[Mapping[str, Any]]:
    """The artifacts with no row that a change may have made: of a title it was making, and made
    since it began."""
    making = set(row.left.making)
    return [
        one for one in without_row
        if one["name"] in making and one["created_at"] >= row.begun_at
    ]  # fmt: skip
