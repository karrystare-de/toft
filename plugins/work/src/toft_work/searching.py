"""`work.search`: the tasks whose title or description holds the words that were typed, each with
the words around them in its description.

A word is looked for as part of a title, as a list's filter does, and as a word of a description,
or as the start of one while it is typed, as the search of documents does: in any case, with or
without its marks, and without the signs around it (`"customer_id",`). What is left to do comes
first; then what has the marks as they were typed, then what is called so, then the order of a
list.

The descriptions are read as they are, with no search index: 2,000 of them take about 40 ms
and 20,000 about 0.7 s, or 2 s for a word that was typed with its marks and stands in nearly all of
them. The done ones are read only when those left to do are too few.

A description is the owner's text: it is in the answer and nowhere else, and a search is no run."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import islice
from typing import Any, Literal

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.personal import own_part, personal_part
from toft.core.search import (
    Typed,
    bare,
    check_limit,
    folded,
    highlighted,
    search_words,
    snippet_of,
)
from toft.core.search.words import WORD
from toft.dispatch import Outcome, Request
from toft_work import clock
from toft_work.base import WorkRead
from toft_work.lateness import TOLD, lateness
from toft_work.listing import Line, order, refuse_no_level
from toft_work.tasks import Tasks

EXAMPLE = 'toft work search "customer ledger"'
HIT = {
    "title": str,
    "status": str,
    "due": str,
    **TOLD,
    "priority": str,
    "snippet": str,
    "tags": list,
    "closed_at": str,
    "updated": str,
    "level": str,
    "read_only": bool,
    "id": str,
}
type Rank = tuple[Any, ...]


@dataclass(frozen=True, kw_only=True)
class SearchParams(Params):
    text: str = field(
        metadata={
            "help": "Words of the title or the description, in any case, with or without their "
            "marks, in any order.",
            "positional": True,
            "unrecorded": True,
        }
    )
    part: bool = field(
        default=False,
        metadata={"help": "The start of a word of the description is enough, as while you type."},
    )
    level: Literal["tenant", "personal"] | None = field(
        default=None,
        metadata={"help": "Only this level's (default: from a tenant, personal's too)."},
    )
    limit: int = field(default=20, metadata={"help": "At most this many (default 20)."})
    ids: list[str] | None = field(
        default=None,
        metadata={"help": "Look among these tasks alone, by their ids (default: all of them)."},
    )


class Search(WorkRead):
    """Search the tasks' titles and descriptions for words, those left to do first.

    Each word must be in the task: part of its title, or a word of its description, in any case
    and with or without its marks (doi soat finds Đối soát). What has the marks as you typed them
    comes first, and what is done or dropped last. Subtasks are found too."""

    name = "work.search"
    params_cls = SearchParams
    tables = {"tasks": HIT}

    def on_handle(self, request: Request[SearchParams]) -> Outcome:
        p, tasks = request.params, self.tasks
        words = search_words(p.text, EXAMPLE)
        check_limit(p.limit)
        warnings: list[Issue] = []
        ranked: list[tuple[Rank, Line]] = []
        for personal in (False, True) if refuse_no_level(tasks, p.level) else (False,):
            if p.level not in (None, tasks.level(personal)):
                continue
            try:
                ranked += level_hits(tasks, words, p, personal)
            except HandlerError as exc:
                if not personal or p.level == "personal":
                    raise
                message = f"personal's tasks are left out: {exc.message}"
                warnings.append(Issue(exc.code, message, exc.hint, exc.category))
        ranked.sort(key=lambda one: one[0])
        found = [line for _, line in ranked[: p.limit]]
        return Outcome(report={"tasks": found}, warnings=tuple(warnings))


@dataclass
class Said:
    """A task that may hold every word: its description, and how many of them its title holds."""

    id: str
    text: str
    called: int
    as_typed: bool = True

    @property
    def rank(self) -> Rank:
        return (not self.as_typed, -self.called)


class Words:
    """The words that were typed, and which of one level's tasks hold them."""

    def __init__(self, tasks: Tasks, words: Sequence[str], starts: bool, personal: bool) -> None:
        self.tasks, self.words, self.starts, self.personal = tasks, words, starts, personal
        self.typed = Typed(words, starts=starts)
        # what a description holds, when it holds the word: `customer_id` is two, `C#` is `c`
        self.pieces = {word: WORD.findall(folded(word)) for word in words}
        self._called: dict[str, set[str]] = {}

    def in_title(self, word: str) -> set[str]:
        """The tasks whose title holds `word`."""
        if word not in self._called:
            found = self.tasks.find(self.personal, name=bare(word))
            self._called[word] = {own_part(one["id"]) for one in found}
        return self._called[word]

    def may_hold(self, rows: Sequence[tuple[str, str]]) -> list[Said]:
        """Those of `rows` (an id, a description) that may hold every word, the best first."""
        left = [(id_, text, folded(text)) for id_, text in rows]
        for word in self.words:
            if left:
                named, pieces = self.in_title(word), self.pieces[word]
                left = [
                    one for one in left
                    if one[0] in named or pieces and all(piece in one[2] for piece in pieces)
                ]  # fmt: skip
        found = [
            Said(id_, text, sum(id_ in self.in_title(word) for word in self.words))
            for id_, text, _ in left
        ]
        if self.typed:
            about = self.tasks.about([one.id for one in found], personal=self.personal)
            for one in found:
                title = about[one.id]["name"] if one.id in about else ""
                one.as_typed = self.typed.in_text(f"{title}\n{one.text}")
        found.sort(key=lambda one: one.rank)  # stable: the rows are in the order of a list
        return found

    def holds(self, one: Said) -> bool:
        """Whether it holds every word: a description as words, or the start of one."""
        return all(
            one.id in self.in_title(word)
            or highlighted(one.text, [word], starts=self.starts) is not None
            for word in self.words
        )


def level_hits(
    tasks: Tasks, words: Sequence[str], p: SearchParams, personal: bool
) -> list[tuple[Rank, Line]]:
    """The best `p.limit` of one level, each with its rank."""
    catalog = tasks.catalog(personal=personal)
    only = None if p.ids is None else {
        own_part(id_) for id_ in p.ids if (personal_part(id_) is not None) == personal
    }  # fmt: skip
    if catalog is None or only is not None and not only:
        return []
    asked = Words(tasks, words, p.part, personal)
    best: list[Said] = []
    with catalog:
        away = tasks.put_away(personal=personal)
        for closed in (False, True):
            if len(best) < p.limit:
                rows = catalog.described(closed=closed, but=away)
                if only is not None:
                    rows = [row for row in rows if row[0] in only]
                said = asked.may_hold(rows)
                best += islice(filter(asked.holds, said), p.limit - len(best))
        made = catalog.tasks([one.id for one in best])
    told = tasks.find(personal, ids=list(made), status="all", wide=True) if made else []
    tasks.unsaid(*(own_part(one["name"]) for one in told))
    about = {own_part(one["id"]): one for one in told}
    level, read_only, today = tasks.level(personal), tasks.read_only(personal), clock.today()
    found = []
    for one in best:
        if one.id not in made or one.id not in about:
            continue  # it went meanwhile, or artifacts lost it, which a list says
        row, artifact = made[one.id], about[one.id]
        line = {
            "title": artifact["name"],
            "status": row.status,
            "due": row.due,
            **lateness(row, today),
            "priority": row.priority,
            "snippet": snippet_of(one.text, words, starts=p.part),
            "tags": artifact["tags"].split(", ") if artifact["tags"] else [],
            "closed_at": row.closed_at,
            "updated": artifact["updated_at"],
            "level": level,
            "read_only": read_only,
            "id": artifact["id"],
        }
        found.append(((row.closed, one.rank, order(line)), line))
    return found


HANDLERS = (Search,)
