"""What is pinned in a level, and Recent, what was opened last there: things and pages of the
console alike.

A thing is kept by its artifact's id, so it is one whatever address it was opened at, and has the
name it has now. Any other page (a screen, a list with a filter, a run, a day) is kept by its
address without the level, which holds nothing that somebody typed (`toft.artifacts.addresses`).

`artifacts.pages` gives both lists in one call, as the console's menu, Ctrl+K and its Knowledge home
show them. It says of each pin whether its thing is still there, and opens none:

- what is in the trash is in neither list. Its row stays, so it is back with its Restore;
- what is gone for good is in Recent no more, and a pin of it stays, marked `gone`, until it is
  taken off: who opens it is told once;
- what can't be told (personal's, while personal can't be read) is not gone.

`artifacts.visit` puts a page first in Recent: the console tells of one that was open for two
seconds (`console/src/recent.ts`). It is there once for each day that it was open, by its owner's
own time, so what was open on Monday is known although it was open again today; the menu has each
once. Neither is a run: history holds work. Pins are changed by `artifacts.views`, as the saved
views are, and Recent is emptied by it: the console reads it just before (`artifacts.visits`) and
has it back for an hour (`artifacts.visit_again`). No catalog keeps what was forgotten.

**Each level has its own**, in its own catalog, so a backup has it and a restore brings it back.
What was opened in personal is not told to a tenant that reads personal's things, and the name of
one of those is in no tenant's catalog: only its id is."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any

from toft.artifacts.addresses import ANY, DAY, OPERATION, RUN, TENANT, WEEK, Address
from toft.artifacts.base import ArtifactsHandler, Report
from toft.artifacts.catalog import ArtifactCatalog, PageList, PageRow, now
from toft.artifacts.fields import NAME_MAX, Naming, invalid, name_key
from toft.artifacts.levels import UNREAD, Found, Levels
from toft.artifacts.reads import Read
from toft.artifacts.whereabouts import Asked, refuse_not_there
from toft.core.ages import stamp
from toft.core.descriptions import one_line
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id, new_id
from toft.core.params import Params
from toft.core.personal import PERSONAL, own_part, personal_part
from toft.core.search import check_limit, folded_words, holds_words
from toft.dispatch import HandlerContext, Request, Where

RECENT_KEPT = 100  # in a level
RECENT_SHOWN = 20  # of them, when nothing else is asked for
PINS_MOST = 12  # that are in sight: what is in the trash takes no place
PIN_NAME_MAX = 60  # characters of a pin's own name: it stands in a menu
GONE = "(gone)"  # the name of what is gone for good and left none here
HIDDEN = "(not readable now)"  # and of one of personal's, while that is so
LIST = "list"  # the type of a list with a filter (`Address.type`)
NEW = 0  # the place of a pin that has none yet
NOT_THERE = ("ARTIFACT_NOT_FOUND", "ARTIFACT_ID_AMBIGUOUS")  # of what an address names

PAGE: dict[str, Any] = {
    "help": "A page of the console, by its address after the level: runs?status=failed, or "
    "lakes/sales.orders. Only filters that are picked from a list are kept.",
    "unrecorded": True,
}
TITLE: dict[str, Any] = {
    "help": "What that page calls itself (its address, when nothing is given). A thing has its "
    "own name.",
    "unrecorded": True,
}


# -- one page --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Kept:
    """A page as it is to be kept: of an artifact (`found`), or by its address. `title`: what it is
    called; `at`: the address it was given by, if it was."""

    type: str
    title: str
    found: Found | None = None
    at: str | None = None

    @property
    def key(self) -> str:
        return self.found.ref if self.found is not None else str(self.at)

    def row(self, of: PageList, **more: Any) -> PageRow:
        at = now()
        return PageRow(
            id=new_id(), list=of, artifact=self.key if self.found is not None else None,
            page=None if self.found is not None else self.at, type=self.type, title=self.name_here,
            at=at, day=day_of(at) if of == "recent" else None, **more,
        )  # fmt: skip

    @property
    def name_here(self) -> str:
        """Its title as the catalog has it: the name of one of personal's stays in personal."""
        return "" if self.found is not None and self.found.personal else self.title

    def told(self) -> Report:
        """What a change says that it was of."""
        return {"id" if self.found is not None else "page": self.key, "name": self.title}


def of_artifact(found: Found, at: str | None = None) -> Kept:
    return Kept(found.row.type, found.name, found, at)


def page_kept(context: HandlerContext, levels: Levels, page: str, title: str | None) -> Kept:
    """What the page at the address `page` is, which calls itself `title`. PAGE_NOT_FOUND for the
    page of a thing that is not there: what stands in its address is what somebody typed."""
    address = Address.read(page)
    title = None if title is None else one_line(title, "title", NAME_MAX)
    thing, at = address.thing, address.text
    if thing is None:
        return Kept(address.type, title or at, at=at)
    name = str(address.name)
    if thing.type in (DAY, WEEK):
        return Kept(thing.type, address.dated(), at=at)
    if thing.type == TENANT and name != levels.tenant.name:
        raise invalid(
            "the page of another level is not kept in this one",
            "Pin it in its own level: what one level keeps says nothing of another.",
        )
    if thing.type == RUN:
        run = runs_of(context, [name]).get(name) if is_id(own_part(name)) else None
        if run is None or not run["operation"]:
            raise nothing_there()
        return Kept(thing.type, run["operation"], at=at)
    found = artifact_at(levels, address)
    if found is not None:
        return of_artifact(found, at)
    if title is None or personal_part(name) is not None:
        raise nothing_there()
    if by_address(context, address, Asked(context, named=asked_for([address]))) is not Where.THERE:
        raise nothing_there()
    return Kept(thing.type, title, at=at)


def artifact_at(levels: Levels, address: Address) -> Found | None:
    """The artifact that the page of one thing shows; None when it is of none: a table that no write
    of toft made, a template that is built in."""
    thing, name = address.thing, str(address.name)
    assert thing is not None
    if not thing.artifacts:
        return None
    if thing.by_name and not is_id(own_part(name)):
        at = levels.where(thing.named.format(name))
        levels.stop_if_left_out(at)
        rows = at.catalog.named(name_key(at.key)) if at.catalog is not None else []
        # the name of one that is archived is free: the page is of what has it now
        there = [row for row in rows if row.type in thing.artifacts and row.status != "archived"]
        return Found(there[0], personal=at.personal) if there else None
    try:
        found = levels.resolve(name, thing.artifacts[0] if thing.artifacts != ANY else None)
    except HandlerError as exc:
        if exc.code not in NOT_THERE:
            raise
        return None
    return found if thing.artifacts == ANY or found.row.type in thing.artifacts else None


def asked_for(addresses: Iterable[Address]) -> list[tuple[str, str]]:
    """What their modules are asked for, of the things that are no artifact."""
    return [
        (address.thing.artifacts[0], str(address.name))
        for address in addresses
        if address.thing is not None and address.thing.by_name
    ]


def by_address(context: HandlerContext, address: Address, asked: Asked) -> Where:
    """Where the thing is that a page is kept for by its address. A day, a week, a run and a level
    are always there: what history has lost of a run is told by its name (`Look`)."""
    thing, name = address.thing, str(address.name)
    if thing is None or thing.type in (DAY, WEEK, RUN, TENANT):
        return Where.THERE
    if (
        thing.by_name
    ):  # no module says where a query, a pipeline or a preset is: each is an artifact
        at = asked.named(thing.artifacts[0], name)
        return Where.GONE if at is None else at.state
    handlers = (one.name for module in context.dispatcher.modules() for one in module.handlers)
    return Where.THERE if thing.type == OPERATION and name in handlers else Where.GONE


def nothing_there() -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND, "PAGE_NOT_FOUND",
        "nothing is known at that address, so its page is not kept",
        "Open it in the console first: what it is of may have another name now, or be gone.",
    )  # fmt: skip


def runs_of(context: HandlerContext, ids: list[str]) -> dict[str, Mapping[str, Any]]:
    """What run history says of each of `ids`."""
    if not ids:
        return {}
    return {run["run_id"]: run for run in context.dispatch("runs.named", ids=ids).report["runs"]}


# -- both lists ------------------------------------------------------------------------------------


class Look:
    """What is to be said of each of some rows now: its name, and whether it is still there. What it
    asks of other modules it asks as it is made, before a change locks the catalog."""

    def __init__(self, context: HandlerContext, levels: Levels, rows: Iterable[PageRow]) -> None:
        self._context = context
        self._levels = levels
        rows = {row.key: row for row in rows}
        self._found = {key: levels.find(key) for key, row in rows.items() if row.artifact}
        self._addresses = {key: self._address(row) for key, row in rows.items() if row.page}
        self._asked = Asked(
            context,
            [found for found in self._found.values() if found is not None],
            asked_for(filter(None, self._addresses.values())),
        )
        ids = [str(row.page).partition("/")[2] for row in rows.values() if row.type == RUN]
        try:
            self._runs = runs_of(context, ids)
        except HandlerError:  # what can't be told is not gone
            self._runs = {}
        self._lines = {key: self._line(row) for key, row in rows.items()}

    def line(self, row: PageRow) -> Report | None:
        """What a list says of it; None for what is in the trash, which is in none."""
        return self._lines[row.key]

    def name(self, row: PageRow) -> str:
        """What it is called, in the trash too, or when another process pinned it meanwhile."""
        if row.name is not None:
            return row.name
        if (line := self._lines.get(row.key)) is not None:
            return str(line["name"])
        found = self._levels.find(row.key) if row.artifact is not None else None
        return found.name if found is not None else row.title or GONE

    @staticmethod
    def _address(row: PageRow) -> Address | None:
        try:
            return Address.read(str(row.page))
        except HandlerError:  # a screen that only another toft has
            return None

    def _line(self, row: PageRow) -> Report | None:
        return self._page(row) if row.artifact is None else self._thing(row, row.artifact)

    def _thing(self, row: PageRow, artifact: str) -> Report | None:
        found = self._found[artifact]
        if found is not None:
            there = self._where(found)
            if there is None or there is Where.TRASH:
                return None
            return {**found.shown(), "page": None, "gone": there is not Where.THERE}
        line = {"id": artifact, "type": row.type or "-", "kind": None, "page": None}
        if self._levels.unread(artifact):
            return {**line, "name": HIDDEN, "status": UNREAD, "gone": False}
        return {**line, "name": row.title or GONE, "status": "missing", "gone": True}

    def _where(self, found: Found) -> Where | None:
        """Where its thing is: None for one that is not there while its module can't say more."""
        at, why_not = self._asked.told(found)
        return None if at.state is Where.AWAY and why_not is not None else at.state

    def _page(self, row: PageRow) -> Report | None:
        name, gone = row.title, False
        address = self._addresses[row.key]
        if address is None:
            gone = True
        else:
            there = self._there(address)
            if there is Where.TRASH:
                return None
            gone = there is Where.GONE
            for ref in address.names:
                name = name.replace(ref, self._called(ref))
            if run := self._runs.get(str(address.name)) if row.type == RUN else None:
                gone = run["status"] == "missing"
                name = " ".join(filter(None, (run["operation"], run["about"]))) or name
        return {
            "id": None, "type": row.type, "name": name,
            "status": "missing" if gone else "active", "kind": None, "page": row.page, "gone": gone,
        }  # fmt: skip

    def _there(self, address: Address) -> Where:
        try:
            return by_address(self._context, address, self._asked)
        except HandlerError:  # what can't be told is not gone
            return Where.THERE

    def _called(self, ref: str) -> str:
        found = self._levels.find(ref)
        if found is not None:
            return found.name
        return HIDDEN if self._levels.unread(ref) else GONE


def both_lists(
    context: HandlerContext,
    levels: Levels,
    *,
    limit: int = RECENT_SHOWN,
    text: str | None = None,
    by_day: bool = False,
) -> Report:
    """The pins in their order, and the `limit` newest of Recent whose names have the words of
    `text`: each once, at its newest time, without what is pinned; or, `by_day`, each once for
    each day that it was open, what is pinned too. `all`: how many that is, whatever is asked
    for."""
    cat = levels.own
    if cat is None:
        return {"pins": [], "recent": [], "all": 0}
    pins, recent = cat.pages("pin"), cat.pages("recent")
    look = Look(context, levels, (*pins, *recent))
    there = [(row, line) for row in pins if (line := look.line(row)) is not None]
    was = [(row, line) for row in recent if (line := look.line(row)) and not line["gone"]]
    pinned, words = {row.key for row in pins}, folded_words(text or "")
    newest = {row.key: row.id for row, _ in reversed(was) if row.key not in pinned}
    asked = [
        {**line, "at": row.at, "day": row.day, "pinned": row.key in pinned}
        for row, line in was
        if (by_day or newest.get(row.key) == row.id) and holds_words(line["name"], words)
    ]
    return {
        "pins": [
            {
                **line,
                "name": row.name or line["name"],
                "own_name": row.name,
                "title": line["name"],
                "place": place,
                "at": row.at,
            }  # fmt: skip
            for place, (row, line) in enumerate(there, 1)
        ],
        "recent": asked[:limit],
        "all": len(was),
    }


def day_of(moment: str) -> str:
    """The day that a moment was on at this computer."""
    return datetime.fromisoformat(moment).astimezone().date().isoformat()


# -- a change of them ------------------------------------------------------------------------------


def visit(cat: ArtifactCatalog, one: Kept) -> None:
    """First in Recent, at this moment, and once for this day. The oldest past `RECENT_KEPT` go."""
    with cat.transaction():
        if one.found is not None and one.at is not None:
            _has_become(cat, one.at, one)
        row = one.row("recent")
        for old in cat.visits(one.key):
            if old.day == row.day:
                cat.drop_page(old.id)
        cat.add_page(row)
        cat.keep_recent(RECENT_KEPT)
        if (pin := cat.pin(one.key)) is not None:
            cat.change_page(pin.id, type=one.type, title=one.name_here)


def put_back(cat: ArtifactCatalog, rows: Iterable[PageRow]) -> int:
    """What was forgotten, the newest first, each at the time it was opened and behind all that was
    opened since; of one day of a page that is there again, that is the newer. Gives how many of
    them are there now."""
    with cat.transaction():
        since = cat.pages("recent")
        every: dict[tuple[str, str | None], PageRow] = {}
        for row in (*since, *rows):
            every.setdefault((row.key, row.day), row)
        cat.keep_recent(0)  # what was opened last is what was added last
        newest = list(every.values())[:RECENT_KEPT]
        for row in reversed(newest):
            cat.add_page(row)
    return len(newest) - len(since)


def _has_become(cat: ArtifactCatalog, at: str, one: Kept) -> None:
    """What was kept by its address, while it was no artifact, is kept as the artifact it is now."""
    days = {row.day for row in cat.visits(one.key)}
    for old in cat.visits(at):
        if old.day in days:
            cat.drop_page(old.id)
        else:
            cat.change_page(old.id, artifact=one.key, page=None, type=one.type, title=one.name_here)
    if (pin := cat.pin(at)) is not None:
        if cat.pin(one.key) is not None:
            cat.drop_page(pin.id)
        else:
            cat.change_page(pin.id, artifact=one.key, page=None)


class Pins:
    """The pins of a level, to be changed. Each change is one transaction, so two at once lose
    nothing."""

    def __init__(self, context: HandlerContext, levels: Levels, cat: ArtifactCatalog) -> None:
        self._context, self._levels, self._cat = context, levels, cat
        rows = cat.pages("pin")
        self._look = Look(context, levels, rows)
        self._away = {row.key for row in rows if self._look.line(row) is None}

    def add(self, one: Kept, place: int | None, name: str | None, dry_run: bool) -> Report:
        """Pin it, last or at its `place`; one that is pinned stays as it is."""
        name = own_name(name, one.type)
        if one.found is not None and self._cat.pin(one.key) is None:
            refuse_not_there(one.found, Asked(self._context, [one.found]).told(one.found)[0])
        with self._cat.transaction():
            rows = self._cat.pages("pin")
            there = [row.key for row in self._in_sight(rows)]
            if self._cat.pin(one.key) is not None:
                number = there.index(one.key) + 1 if one.key in there else None
            elif len(there) >= PINS_MOST:
                raise full()
            else:
                number = self._put(rows, one.row("pin", place=NEW, name=name), place, dry_run)
        return {**one.told(), "place": number}

    def move(self, key: str, place: int, dry_run: bool) -> Report:
        with self._cat.transaction():
            row = self._row(key)
            number = self._put(self._cat.pages("pin"), row, place, dry_run)
        return {**self._told(row), "place": number}

    def rename(self, key: str, name: str | None, dry_run: bool) -> Report:
        """Give it a name of its own; with none it is called by its page and its filter again."""
        with self._cat.transaction():
            row = self._row(key)
            if row.type != LIST:
                raise no_own_name()
            own = own_name(name, row.type)
            if not dry_run:
                self._cat.change_page(row.id, name=own)
        return {**self._told(replace(row, name=own)), "own_name": own}

    def take_off(self, key: str, dry_run: bool) -> Report:
        with self._cat.transaction():
            row = self._row(key)
            if not dry_run:
                self._cat.drop_page(row.id)
        return self._told(row)

    def key(self, id_: str | None, page: str | None) -> str:
        """What tells the pin of an artifact or of a page from the others, its thing gone or not."""
        if id_ is not None:
            return id_ if self._cat.pin(id_) else self._levels.resolve(id_).ref
        address = Address.read(str(page))
        for own in (address.text, str(address.name)):
            if self._cat.pin(own) is not None:
                return own
        found = artifact_at(self._levels, address) if address.thing is not None else None
        return address.text if found is None else found.ref

    def _row(self, key: str) -> PageRow:
        row = self._cat.pin(key)
        if row is None:
            found = self._levels.find(key) if is_id(own_part(key)) else None
            said = Naming(
                ErrorCategory.NOT_FOUND, "VIEW_NOT_FOUND",
                f"{'that page' if found is None else found.label} is not pinned",
                "See what is: toft artifacts views",
            )  # fmt: skip
            raise said if found is None else said.of(found.called)
        return row

    def _told(self, row: PageRow) -> Report:
        return {"id" if row.page is None else "page": row.key, "name": self._look.name(row)}

    def _in_sight(self, rows: list[PageRow]) -> list[PageRow]:
        return [row for row in rows if row.key not in self._away]

    def _put(self, rows: list[PageRow], row: PageRow, place: int | None, dry_run: bool) -> int:
        """Put `row` at `place` among those in sight, or last; gives its place there. What is in the
        trash keeps the one before it, and comes back beside that."""
        rest = [one for one in rows if one.key != row.key]
        there = self._in_sight(rest)
        number = min(place or len(there) + 1, len(there) + 1)
        at = rest.index(there[number - 1]) if number <= len(there) else len(rest)
        for n, one in enumerate([*rest[:at], row, *rest[at:]], 1):
            if dry_run or one.place == n:
                continue
            if one.place == NEW:
                self._cat.add_page(replace(one, place=n))
            else:
                self._cat.change_page(one.id, place=n)
        return number


def own_name(name: str | None, type_: str) -> str | None:
    """A pin's own name, as it is kept: only that of a list with a filter has one."""
    if name is None or not name.strip():
        return None
    if type_ != LIST:
        raise no_own_name()
    return one_line(name, "name", PIN_NAME_MAX)


def no_own_name() -> HandlerError:
    return invalid(
        "only the pin of a list with a filter takes a name of its own",
        "Any other has the name of its page or its thing, and follows when that is renamed.",
    )


def full() -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT, "PINS_FULL",
        f"at most {PINS_MOST} can be pinned, and more is no shortcut",
        "Take one off first: toft artifacts views unpin --id ID, or --page PAGE. All of them: "
        "toft artifacts views",
    )  # fmt: skip


# -- the console's own -----------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class PagesParams(Params):
    limit: int = field(
        default=RECENT_SHOWN,
        metadata={"help": f"At most this many of Recent, of {RECENT_KEPT} kept."},
    )
    text: str | None = field(
        default=None,
        metadata={
            "help": "Only what of Recent has these words in its name, in any case and with or "
            "without their marks."
        },
    )
    by_day: bool = field(
        default=False,
        metadata={
            "help": "Recent with each once for each day it was open, and with what is pinned too. "
            "Else each is there once, at its newest time, and what is pinned is not."
        },
    )


@dataclass(frozen=True, kw_only=True)
class VisitAgainParams(Params):
    visits: list[dict[str, Any]] = field(
        metadata={
            "help": "What was opened, as artifacts.visits gave it before it was forgotten.",
            "unrecorded": True,
        }
    )


@dataclass(frozen=True, kw_only=True)
class VisitParams(Params):
    page: str = field(metadata=PAGE)
    title: str | None = field(default=None, metadata=TITLE)


class Pages(Read):
    """What is pinned in the level, and Recent, as the console shows both."""

    name = "artifacts.pages"
    params_cls = PagesParams
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: PagesParams, r: Request) -> Report:
        check_limit(p.limit)
        refuse_elsewhere(levels)
        return both_lists(self.context, levels, limit=p.limit, text=p.text, by_day=p.by_day)


class Visit(ArtifactsHandler):
    """Put a page of the console first in Recent: it was open for two seconds."""

    name = "artifacts.visit"
    params_cls = VisitParams
    safety_tier = "S0"  # as `views visit` is; refused where a change is (`changes`)
    hidden = True
    recorded = False
    touches = False

    def changes(self, params: Any) -> bool:
        return True

    def run(self, levels: Levels, p: VisitParams, r: Request) -> Report:
        one = page_kept(self.context, levels, p.page, p.title)
        visit(self.catalog(levels), one)
        return {"id": None, "page": None, "type": one.type, **one.told()}


def refuse_elsewhere(levels: Levels) -> None:
    if levels.tenant.read_only:
        raise HandlerError(
            ErrorCategory.PERMISSION, "PAGES_OF_PERSONAL",
            "what is pinned and was opened in personal is not told to another level",
            f"See it in personal itself: toft --tenant {PERSONAL} artifacts views",
        )  # fmt: skip


class Visits(Read):
    """Recent as the level keeps it, with what is in the trash: what the console reads before it is
    forgotten, so that its Undo can put it back."""

    name = "artifacts.visits"
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: Params, r: Request) -> Report:
        refuse_elsewhere(levels)
        rows = levels.own.pages("recent") if levels.own is not None else []
        return {
            "visits": [
                {
                    "id": row.artifact,
                    "page": row.page,
                    "title": row.title,
                    "at": row.at,
                    "day": row.day,
                }
                for row in rows
            ]
        }


class VisitAgain(ArtifactsHandler):
    """Put back into Recent what was forgotten: the console's Undo."""

    name = "artifacts.visit_again"
    params_cls = VisitAgainParams
    hidden = True
    touches = False
    history_keys = ("visits",)

    def run(self, levels: Levels, p: VisitAgainParams, r: Request) -> Report:
        rows = [row for one in p.visits if (row := self.row(levels, one)) is not None]
        return {"visits": put_back(self.catalog(levels), rows)}

    @staticmethod
    def row(levels: Levels, one: Mapping[str, Any]) -> PageRow | None:
        """It as a row again, held to what a page that is opened is. None for what is gone for good
        since, and for a page that only another toft has."""
        artifact, page, title, at, day = map(one.get, ("id", "page", "title", "at", "day"))
        try:
            at, day = stamp(datetime.fromisoformat(at)), date.fromisoformat(day).isoformat()
        except (TypeError, ValueError):
            raise not_visits() from None
        if isinstance(artifact, str) and page is None and is_id(own_part(artifact)):
            found = levels.find(artifact)
            if found is not None:
                kept = of_artifact(found)
            elif not levels.unread(artifact):
                return None
            else:
                return PageRow(new_id(), "recent", artifact, None, "", "", at, day=day)
        elif isinstance(page, str) and artifact is None and isinstance(title, str):
            try:
                address = Address.read(page)
            except HandlerError:
                return None
            kept = Kept(address.type, one_line(title, "title", NAME_MAX), at=address.text)
        else:
            raise not_visits()
        return replace(kept.row("recent"), at=at, day=day)


def not_visits() -> HandlerError:
    return invalid(
        "what is to be put back into Recent is not as it was kept",
        "Only the console's Undo passes it, and it reads it from artifacts.visits.",
    )


HANDLERS = (Pages, Visit, Visits, VisitAgain)
