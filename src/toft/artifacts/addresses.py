"""The pages of the console that a level keeps among its pins and in Recent, each by
its address without the level: `runs`, `runs?status=failed`, `lakes/sales.orders`.

**An address that is kept holds nothing that somebody typed.** A filter is in it when it is picked
from what there is (`FILTERS`). What is typed to look for something, a filter over a table's rows,
the day a calendar shows and the tab of a thing's page are not: an address that has one is
refused, without a word of what it had. So these two tables are all that can be kept, and the
console's own (`keeps.ts`, `address.ts`) are held to them by a test on each side
(`console/tests/kept.json`).

An address is written in one way (`Address.text`), however it came, so one page is one: as
`encodeURIComponent` writes each part, and its filters in the order of the table."""

from __future__ import annotations

import re
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import date
from typing import NoReturn
from urllib.parse import parse_qsl, quote, unquote

from toft.artifacts.fields import invalid
from toft.core.days import day_text
from toft.core.descriptions import refuse_secret
from toft.core.ids import is_id
from toft.core.personal import own_part

ADDRESS_MAX = 2000  # characters: several tags, say
_SAFE = "!*'()"  # what `encodeURIComponent` leaves as it is, beside what `quote` does
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_WEEK = re.compile(r"([0-9]{4})-W([0-9]{2})")
HOW = (
    "Pass it as the console's address has it after the level, with filters that are picked from "
    "a list and none that was typed: --page runs?status=failed, or --page lakes/sales.orders."
)

# the screens, by their address, each with the filters of its list that can be kept. Two are left
# out, as they go on to the document or design that was changed last
FILTERS: Mapping[str, tuple[str, ...]] = {
    "artifacts": (
        "type", "kind", "without_kind", "stage", "level", "tags", "status", "broken", "since",
        "before", "unsorted",
    ),
    "capture": (),
    "daily": (),
    "designs": ("stages", "initiative", "project", "implemented", "level"),
    "designs/new": (),
    "graph": ("level", "kinds", "tags", "links", "linked"),
    "inbox": ("kind",),
    "initiatives": ("status", "personal"),
    "knowledge": ("kind", "without_kind", "stage", "level", "tags", "status"),
    "lakes": ("show",),
    "library": ("type", "level", "tags", "status"),
    "notebooks": (),
    "pipelines": ("show",),
    "presets": (),
    "projects": ("kind", "stage"),
    "promote": ("type",),
    "queries": ("tag",),
    "review": (),
    "review-queue": ("why",),
    "runs": (
        "started", "status", "runtime", "module", "in_environment", "opened_by", "artifact",
    ),
    "runtimes": ("status", "made"),
    "schedule": ("personal",),
    "scratch": (),
    "search": ("type", "kind", "level", "stage", "tags", "since", "unsorted"),
    "sessions": (),
    "storage": ("kind", "status", "classification"),
    "storage/backups": (),
    "storage/doctor": ("of",),
    "storage/trash": ("which",),
    "storage/usage": (),
    "tasks": ("priority", "initiative", "personal", "due"),
    "templates": (),
    "tenants": (),
    "today": (),
    "tools": ("does",),
    "vault": ("show",),
}  # fmt: skip
NAMES_ONE = ("artifact", "initiative")  # the filters whose value is the id of an artifact
NO_ONE = "none"  # as an initiative: in none


@dataclass(frozen=True)
class Thing:
    """What the page of one thing is of. `type`: of its row in the lists; `artifacts`: the types of
    the artifact that it may be, none for what is no artifact; `by_name`: its address has its name,
    which is free for another once it is archived, and not its id. `named`: how the artifact's name
    is made of the one in the address."""

    type: str
    artifacts: tuple[str, ...] = ()
    by_name: bool = False
    named: str = "{}"


ANY = ("*",)  # an artifact of whatever type
RUN, DAY, WEEK, TENANT, OPERATION = "run", "day", "week", "tenant", "operation"
THINGS: Mapping[str, Thing] = {
    "artifacts": Thing("artifact", ANY),
    "commands": Thing(OPERATION),
    "daily": Thing(DAY),
    "design": Thing("document", ("document",)),
    "documents": Thing("document", ("document",)),
    "initiatives": Thing("initiative", ("initiative",)),
    "lakes": Thing("lake_table", ("lake_table",), by_name=True),
    "library": Thing("library_file", ("library_file",)),
    "pipelines": Thing("pipeline", ("pipeline",), by_name=True),
    "presets": Thing("preset", ("preset",), by_name=True),
    "projects": Thing("project", ("project",), by_name=True),
    "queries": Thing("query", ("query",), by_name=True),
    "review": Thing(WEEK),
    "runs": Thing(RUN),
    "runtimes": Thing("runtime", ("runtime",), by_name=True),
    "schedule": Thing("schedule_entry", ("schedule_entry",)),
    "storage/scopes": Thing("scope", ("scope", "lake", "project"), by_name=True),
    "tasks": Thing("task", ("task",)),
    # `decision` is the page of `decision template`, of decisions
    "templates": Thing("template", ("template",), by_name=True, named="{} template"),
    "tenants": Thing(TENANT),
    "vault": Thing("profile", ("profile",), by_name=True),
}


@dataclass(frozen=True)
class Address:
    """A page: of a screen (`name` is None), with the `filters` of its list, or of one thing."""

    at: str
    name: str | None = None
    filters: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def read(cls, page: str) -> Address:
        """The address `page`; INVALID_PARAMS for one that is none of a level, or has what is not
        kept."""
        if len(page) > ADDRESS_MAX:
            _refuse(f"an address that is kept has at most {ADDRESS_MAX:,} characters")
        path, _, query = page.partition("?")
        parts = [unquote(part) for part in path.split("/")]
        if not all(part.isprintable() for part in parts):
            _refuse("that is no address of a page in the console")
        if (at := "/".join(parts)) in FILTERS:
            return cls(at, filters=_filters(at, query))
        *there, name = parts
        if (at := "/".join(there)) not in THINGS or not name.strip():
            _refuse("that is no address of a page in the console")
        if query:
            _refuse("the page of one thing is kept without the tab, the search or the day it shows")
        refuse_secret(name, "page")
        return cls(at, name)

    @property
    def thing(self) -> Thing | None:
        return None if self.name is None else THINGS[self.at]

    @property
    def type(self) -> str:
        """What its row is: a `screen`, a `list` with a filter, or what its thing is."""
        return self.thing.type if self.thing else "list" if self.filters else "screen"

    @property
    def text(self) -> str:
        path = [*self.at.split("/"), *([] if self.name is None else [self.name])]
        picked = "&".join(f"{name}={_encoded(value)}" for name, value in self.filters.items())
        return "/".join(map(_encoded, path)) + (f"?{picked}" if picked else "")

    @property
    def names(self) -> tuple[str, ...]:
        """The ids of the artifacts that its filters name."""
        return tuple(v for k, v in self.filters.items() if k in NAMES_ONE and v != NO_ONE)

    def dated(self) -> str:
        """What the page of a day or a week is called: by its date, whatever day today is."""
        name = self.name or ""
        with suppress(ValueError):
            if self.type == DAY and _DAY.fullmatch(name):
                return f"Daily log, {day_text(date.fromisoformat(name))}"
            if self.type == WEEK and (week := _WEEK.fullmatch(name)):
                year, number = map(int, week.groups())
                date.fromisocalendar(year, number, 1)
                return f"Weekly review, week {number} of {year}"
        _refuse("that is no day, or no week, that there is")


def _filters(at: str, query: str) -> dict[str, str]:
    """The filters of the screen `at`, in the order of its table."""
    try:
        given = dict(parse_qsl(query, keep_blank_values=True, strict_parsing=bool(query)))
    except ValueError:
        _refuse("the filters of that address can't be read")
    takes = FILTERS[at]
    if set(given) - set(takes):
        kept = f": {', '.join(takes)}" if takes else " but its page alone"
        _refuse(f"a filter in that address is not kept. Of {at} these are{kept}")
    for name, value in given.items():
        if not value.isprintable():
            _refuse("a filter in that address is no line of text")
        if name in NAMES_ONE and value not in ("", NO_ONE) and not is_id(own_part(value)):
            _refuse(f"`{name}` in that address is no id")
        refuse_secret(value, "page")
    return {name: given[name] for name in takes if given.get(name)}


def _encoded(part: str) -> str:
    return quote(part, safe=_SAFE)


def _refuse(why: str) -> NoReturn:
    raise invalid(why, HOW)
