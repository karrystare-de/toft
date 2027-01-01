"""`artifacts.linkable`: what a `[[` that is typed in a text may go on with, as an editor offers it:
the artifacts whose name holds the words behind it, each with the link that leads to it.

**In which order.** The nearest to what is typed first (`toft.artifacts.nearness`: the name itself,
one that begins so, one with words that begin so, one that has it inside a word). Of the same
nearness what was opened last here, then what is the level's own, then a document, then the newest
change. So with nothing typed it is what was opened last, and then the level's documents.

**The link leads to that one.** What `[[name]]` means is `Names`' to say, so each link is asked
there before it is offered: of two artifacts with one name the second is offered as
`[[type:name]]`, and one that no link leads to (the later of two entries with one name) not at
all. What is in the trash is as if it wasn't there: a link to it leads nowhere.

It is asked at every letter, so it is never recorded, and the text is the owner's: no message has
it."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass, field

from toft.artifacts.base import Report
from toft.artifacts.catalog import Filter, NearRow
from toft.artifacts.filters import known_types
from toft.artifacts.levels import Found, Levels, Where
from toft.artifacts.mentions import DOCUMENT, SHOWN, Names
from toft.artifacts.reads import Read
from toft.core.errors import HandlerError
from toft.core.mentions import SHOWS, Reading, escaped, plain, readings, shown_as
from toft.core.params import Params
from toft.core.personal import PREFIX, personal_part
from toft.core.search import check_limit
from toft.core.titles import checked_title
from toft.dispatch import Request


@dataclass(frozen=True, kw_only=True)
class LinkableParams(Params):
    text: str = field(
        default="", metadata={"help": "What is typed behind the [[ so far.", "unrecorded": True}
    )
    shown: bool = field(
        default=False, metadata={"help": "Behind ![[, which shows a file: only library files."}
    )
    but: str | None = field(
        default=None, metadata={"help": "The id of the text's own artifact, which is not offered."}
    )
    limit: int = field(default=12, metadata={"help": "At most this many (default 12)."})


class Linkable(Read):
    """Say which artifacts a [[ in a text may name, by what is typed behind it (screens only).

    `new` is the title a new document would have, and the link that would lead to it, when nothing
    is called what is typed."""

    name = "artifacts.linkable"
    params_cls = LinkableParams
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: LinkableParams, r: Request) -> Report:
        check_limit(p.limit)
        typed = Typed.read(p.text, known_types(self.context.dispatcher), levels.from_tenant)
        # the text's own artifact, and those that no link leads to, are left out below
        near = offered(levels, typed, SHOWN if p.shown else typed.type, 2 * p.limit)
        near = [one for one in near if one.ref != p.but]
        leads = Leads(levels, p.shown)
        leads.ask([p.text, *(link for one in near for link in ways(one))])  # all at once
        its = leads.typed(p.text)
        names = [line(levels, found, link) for found, link in leads.links(near)][: p.limit]
        if its is None or its[0].row.archived_because == "gone":
            title = None if p.shown else new_title(p.text)
            new = None if title is None else {"title": title, "link": escaped(title)}
            return {"names": names, "new": new}
        found, more = its
        if found.ref == p.but or (p.shown and found.row.type != SHOWN):
            return {"names": names, "new": None}
        if more:  # a section, or other words: it stays as it is typed
            names = [line(levels, found, p.text.strip())]
        elif found.ref not in [one["id"] for one in names]:  # put away, or called so once
            names = [*(line(levels, *one) for one in leads.links([found])), *names[: p.limit - 1]]
        return {"names": names, "new": None}


def line(levels: Levels, found: Found, link: str) -> Report:
    level = levels.level_of(found)
    return found.shown() | {"level": level, "read_only": found.personal, "link": link}


def new_title(text: str) -> str | None:
    """The title of a document that `[[text]]` would lead to; None for a text that may name a
    section or have other words behind a name (`#`, `|`), and for one that is no title."""
    if not text.strip() or len(list(readings(text))) > 1:
        return None
    try:
        return checked_title(plain(text), "text", "Ora plan")
    except HandlerError:
        return None


@dataclass(frozen=True)
class Typed:
    """What is typed behind the brackets, read as a name that is not finished: its words, the type
    before them, and whether it is one of personal's."""

    words: str
    type: str | None
    personal: bool

    @classmethod
    def read(cls, text: str, types: Collection[str], from_tenant: bool) -> Typed:
        part = personal_part(text.lstrip())
        rest = plain(text if part is None else part)
        type_, colon, name = rest.partition(":")
        is_type = bool(colon) and type_ in types
        return cls(
            words=name.strip() if is_type else rest,
            type=type_ if is_type else None,
            personal=part is not None and from_tenant,
        )


def offered(levels: Levels, typed: Typed, type_: str | None, limit: int) -> list[Found]:
    """The active artifacts whose name holds the words, the best first: of the level and, in a
    tenant, of personal's."""
    if typed.type not in (None, type_):  # a file is shown, and another type is typed
        return []
    recent = levels.own.pages("recent") if levels.own is not None else []
    opened = {one.artifact: place for place, one in enumerate(recent) if one.artifact is not None}
    found: list[tuple[tuple[int, int, bool, bool], Found]] = []
    for at in levels.readable("personal" if typed.personal else None):
        for one in near(at, typed.words, Filter(type=type_), opened, limit):
            its = Found(one.row, personal=at.personal)
            place = opened.get(its.ref, len(opened))
            found.append(((one.near, place, at.personal, one.row.type != DOCUMENT), its))
    # the newest change of both levels first, and what else is before that
    found.sort(key=lambda pair: pair[1].row.updated_at, reverse=True)
    found.sort(key=lambda pair: pair[0])
    return [its for _, its in found[:limit]]


def near(
    at: Where, words: str, only: Filter, opened: Iterable[str], limit: int
) -> Iterable[NearRow]:
    """The nearest of one level, and what was opened last there, which is never cut off."""
    assert at.catalog is not None  # it is one that can be read
    here = [ref for ref in opened if (personal_part(ref) is not None) == at.personal]
    ids = tuple(ref.removeprefix(PREFIX) for ref in here)
    last = at.catalog.near(words, among(only, ids), limit) if ids else []
    return {one.row.id: one for one in (*last, *at.catalog.near(words, only, limit))}.values()


def among(only: Filter, ids: tuple[str, ...]) -> Filter:
    return Filter(type=only.type, ids=ids)


def ways(found: Found) -> Iterator[str]:
    """What a link to it may have between its brackets, the shortest first."""
    start, name = PREFIX if found.personal else "", escaped(found.row.name)
    yield f"{start}{name}"
    yield f"{start}{found.row.type}:{name}"


class Leads:
    """What a link of a text of the level leads to (`Names`). Each question looks at every name, so
    `ask` takes many at once."""

    def __init__(self, levels: Levels, shown: bool) -> None:
        self._levels, self._shown = levels, shown
        self._means: dict[str, tuple[Found, Reading] | None] = {}

    def ask(self, targets: Iterable[str]) -> None:
        new = (one for one in targets if one not in self._means)
        as_link = {one: shown_as(one) if self._shown else one for one in new}
        if not as_link:
            return
        asked = {(link, False): list(readings(link)) for link in as_link.values()}
        names = Names(self._levels, asked, {}, {})
        for one, link in as_link.items():
            self._means[one] = names.means(asked[link, False], False, shown=self._shown)

    def links(self, found: Iterable[Found]) -> Iterator[tuple[Found, str]]:
        """Each with what is between the brackets of a link that leads to it, its name alone where
        that does; without those that none leads to."""
        found = list(found)
        self.ask(link for one in found for link in ways(one))
        for one in found:
            for link in ways(one):
                its = self._means[link]
                if its is not None and its[0].ref == one.ref:
                    yield one, link
                    break

    def typed(self, text: str) -> tuple[Found, bool] | None:
        """What the text leads to as it is typed, and whether more than a name is typed."""
        self.ask([text])
        its = self._means[text]
        if its is None:
            return None
        found, reading = its
        end = reading.end - (len(SHOWS) if self._shown else 0)
        return found, end < len(text.rstrip())
