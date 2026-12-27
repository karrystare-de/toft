"""What Ctrl+K and screen 4, Search and commands, find in a level: the artifacts whose name,
description or tags hold the words (`artifacts.search`), and the documents whose text does
(`docs.search`), in one list.

The two rank by themselves, so their ranks don't compare: an artifact found by what it is called
comes before one that only says the words somewhere, and a short list keeps half its room for
those. A document found both ways is one line, with the words of its text around the match.

One of the two that fails (a damaged index) leaves the other's: the answer says what is missing,
as a warning with what to do about it. Both that fail are the first one's error.

What says the words elsewhere is asked for apart, each in a reader of its own, so that a slow or a
damaged one holds nobody up: the SQL of the saved queries (`sql`), the titles and descriptions of
the tasks (`tasks`), the columns of the lakes' tables (`columns`), and, when nothing is found, the
closest names (`closest`). Each gives artifacts too, in the lines that `search` gives, with the
line of the SQL, how far the task is, or the columns. The filters hold for them as for any
artifact: a query has no kind and no stage, so it is none of a kind's."""

from __future__ import annotations

import difflib
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from toft.console.columns import NAMES, Found, Known, Sought
from toft.console.screens.base import MOST, Asked, Report, Route, limit_of, of_personal
from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError, close_names
from toft.core.personal import PERSONAL, PREFIX, own_part, personal_part
from toft.core.search import bare, folded, highlighted, search_words
from toft.core.search.words import WORD
from toft.core.sql_text import condition_names

COUNTED = 100  # matches `matches` counts to
DOCUMENT, QUERY, TASK, TABLE = "document", "query", "task", "lake_table"
EXAMPLE = "customer ledger"
COLUMNS = 3  # of a table that was found, as many of its columns as show
CLOSEST, CLOSE_CHARS = 2, 3  # names that are close to a text of so many letters and digits, or more
CLOSE_WORD = 0.7  # how close a word is to one that was typed, from 0 to 1
FILTERS = (
    *("type", "kind", "tags", "level", "stage", "since", "before", "date", "unsorted"),
    *("text", "part"),
)
# a filter that no document can have: there is a kind only another artifact has
NO_DOCUMENT = "KIND_UNKNOWN"
# the filters that ask what `artifacts` alone knows of a query, a task or a table
OF_ARTIFACTS = ("kind", "tags", "stage", "since", "before", "date", "unsorted")
type Rows = list[Report]
type Search = Callable[..., Rows]  # of the level, at most so many, among `ids` when given


def search(asked: Asked) -> Report:
    """The best matches, each with where they matched (`**` around it), and `in_text` when that is a
    line of a document's text: the page opens it there."""
    limit = limit_of(asked)
    named, said = _both(asked, limit + 1, wide=True)
    rows = _merged(named, said, limit)
    return {"artifacts": rows, "more": len({one["id"] for one in [*named, *said]}) > len(rows)}


def matches(asked: Asked) -> Report:
    """How many match, counted to `COUNTED`: what Global shows of a level, never which. A word that
    few names hold is looked for in all the tasks too, so this holds no call of the level's up."""
    named, said = _both(asked, COUNTED + 1)
    found = {one["id"] for one in [*named, *said]}
    for what, type_, rows in ELSEWHERE:
        if len(found) > COUNTED:
            break  # that is known without them
        try:
            found |= {one["id"] for one in _matching(asked, type_, rows, COUNTED + 1)}
        except HandlerError as exc:
            asked.warnings.append(_without(what, exc))
    count = len(found)
    return {"artifacts": min(count, COUNTED), "more": count > COUNTED}


def _both(asked: Asked, limit: int, **more: Any) -> tuple[Rows, Rows]:
    """The artifacts by what they are called, and the documents by what they say."""
    named: Rows = []
    said: Rows = []
    failed: list[tuple[str, HandlerError]] = []
    try:
        found = asked.read("artifacts.search", **{**asked.given, **more, "limit": limit})
        named = found["artifacts"]
    except HandlerError as exc:
        failed.append(("what matches by its name, description or tags", exc))
    given = dict(asked.given)
    if given.pop("type", None) in (None, "", DOCUMENT):
        try:
            found = asked.read("docs.search", **{**given, "limit": limit})
            said = [_as_artifact(one) for one in found.get("documents", ())]
        except HandlerError as exc:
            if exc.code != NO_DOCUMENT:
                failed.append(("the documents that say it in their text", exc))
    elif failed:
        raise failed[0][1]
    if len(failed) == 2:
        raise failed[0][1]
    asked.warnings += [_without(what, error) for what, error in failed]
    return named, said


def _without(what: str, error: HandlerError) -> Issue:
    message = f"this list is without {what}: {error.message}"
    return Issue(error.code, message, error.hint, error.category)


def _as_artifact(one: Mapping[str, Any]) -> Report:
    """A document that was found, as `artifacts.search` gives an artifact."""
    return {
        "id": one["id"],
        "type": DOCUMENT,
        "name": one["title"],
        "level": one["level"],
        "status": one["status"],
        "snippet": one["snippet"],
        "kind": one["kind"],
        "stage": one["stage"],
        "tags": ", ".join(one["tags"]),
        "updated_at": one["updated"],
        "read_only": personal_part(one["id"]) is not None,
        "in_text": bool(one["snippet"]),
    }


def _merged(named: Rows, said: Rows, limit: int) -> Rows:
    texts = {one["id"]: one for one in said}
    first = [
        {**one, "snippet": text["snippet"], "in_text": text["in_text"]}
        if (text := texts.pop(one["id"], None))
        else one
        for one in named
    ]
    then = list(texts.values())
    room = max(limit - len(then), limit - limit // 2)
    kept = first[:room]
    return kept + then[: limit - len(kept)]


# -- what says the words elsewhere -----------------------------------------------------------------


def in_sql(asked: Asked) -> Report:
    """The saved queries whose SQL holds the words, each with the line that holds the most."""
    return _some(asked, QUERY, _queries)


def in_tasks(asked: Asked) -> Report:
    """The tasks whose title or description holds the words, those left to do first."""
    return _some(asked, TASK, _tasks)


def _some(asked: Asked, type_: str, search: Search) -> Report:
    limit = limit_of(asked)
    found = _matching(asked, type_, search, limit + 1)
    return {"artifacts": found[:limit], "more": len(found) > limit}


def _matching(asked: Asked, type_: str, search: Search, limit: int) -> Rows:
    """The best `limit` that `search` finds of one type of artifact, among those that the page's
    filters keep: they are asked first, so that a filter leaves out none of a thousand others."""
    if asked.given.get("type") not in (None, "", type_):
        return []
    if (kept := _kept(asked, type_)) is None:
        return search(asked, limit)
    return search(asked, limit, ids=kept) if kept else []


def _kept(asked: Asked, type_: str) -> list[str] | None:
    """The ids of what the page's filters keep, as `artifacts` reads them; None without one."""
    filters = {name: asked.given[name] for name in OF_ARTIFACTS if asked.given.get(name)}
    if not filters:
        return None
    kept = asked.read("artifacts.find", type=type_, limit=MOST * MOST, **filters)
    return [one["id"] for one in kept["artifacts"]]


def _words(asked: Asked) -> Report:
    """What is looked for, and in whose things: each of the searches takes the level itself."""
    return {name: asked.given[name] for name in ("text", "part", "level") if asked.given.get(name)}


def _queries(asked: Asked, limit: int, **more: Any) -> Rows:
    found = asked.read("query.search", **_words(asked), sql=True, wide=True, limit=limit, **more)
    return [
        _line(asked, QUERY, one, one["in_line"] or one["snippet"]) | {"line": one["line"]}
        for one in found.get("queries", ())
    ]


def _tasks(asked: Asked, limit: int, **more: Any) -> Rows:
    found = asked.read("work.search", **_words(asked), limit=limit, **more)
    return [
        _line(asked, TASK, {**one, "name": one["title"]}, one["snippet"])
        | {"task": {name: one[name] for name in ("status", "due", "late")}}
        for one in found.get("tasks", ())
    ]


# what a count adds to the names and the texts, in words, with its type and its search
ELSEWHERE: tuple[tuple[str, str, Search], ...] = (
    ("the SQL of the saved queries", QUERY, _queries),
    ("the tasks", TASK, _tasks),
)


def _line(asked: Asked, type_: str, one: Mapping[str, Any], snippet: str | None) -> Report:
    """What was found, as `artifacts.search` gives an artifact."""
    theirs = personal_part(one["id"] or one["name"]) is not None
    return {
        "id": one["id"],
        "type": type_,
        "name": one["name"],
        "level": PERSONAL if theirs or asked.level == PERSONAL else "tenant",
        "status": "active",
        "snippet": snippet or "",
        "kind": None,
        "stage": None,
        "tags": ", ".join(one.get("tags", ())),
        "updated_at": one.get("updated"),
        "read_only": theirs,
    }


def in_columns(asked: Asked) -> Report:
    """The lakes' tables that have a column which holds the words, each with those columns; and by
    its name alone one that no artifact names, as toft did not write it: nothing else finds that.

    As far as is known: `left` tables are still to be looked into (null: how many is not known yet),
    `lost` could not be, and the last look at all of them began `at`. Asked again until `left` is 0,
    it knows them all. With no text it only looks."""
    if asked.given.get("type") not in (None, "", TABLE):
        return {"artifacts": [], "more": False, "left": 0, "lost": 0, "at": None}
    level = asked.given.get("level") or None
    looks, levels = [], []
    if asked.level == PERSONAL or level != PERSONAL:
        looks.append(look_at_lakes(asked, asked.level, asked.read))
        levels.append(asked.level)
    if asked.level != PERSONAL and level in (None, PERSONAL):
        theirs = of_personal(asked, lambda read: [look_at_lakes(asked, PERSONAL, read)])
        looks += theirs
        levels += [PERSONAL] if theirs else []
    names, is_condition = _asked_names(asked)
    hits = asked.columns.find(levels, names, is_condition=is_condition)
    found = [_table(asked, one) for one in hits]
    if asked.given.get("text") and (over := sum(one.over for one in looks)):
        asked.warnings.append(_no_room(over))
    if found and (kept := _kept(asked, TABLE)) is not None:
        ids = {*kept}
        found = [one for one in found if one["id"] in ids]
    limit = limit_of(asked)
    return {
        "artifacts": found[:limit],
        "more": len(found) > limit,
        "left": _all_of([one.left for one in looks], sum),
        "lost": sum(one.lost for one in looks),
        "at": _all_of([one.at for one in looks], min) if looks else None,
    }


def _no_room(over: int) -> Issue:
    tables = "1 table is" if over == 1 else f"{over:,} tables are"
    return Issue(
        "COLUMNS_NOT_KEPT",
        f"the columns of {tables} not looked into: the console keeps {NAMES:,} at most",
        "Look for the table by its name, or on the Lakes page: its own page shows its columns.",
        ErrorCategory.RESOURCE,
    )


def _all_of[T](some: list[T | None], fold: Callable[[list[T]], T]) -> T | None:
    """What `fold` makes of them; None while one of them is not known."""
    known = [one for one in some if one is not None]
    return fold(known) if len(known) == len(some) else None


def look_at_lakes(asked: Asked, level: str, read: Callable[..., Report]) -> Known:
    """Look a moment at what changed in the lakes of `level`. What else is wrong with one of them
    is said on the Lakes page: here it names what nobody asked for."""
    before = [*asked.warnings]
    known = asked.columns.look(level, read)
    asked.warnings[:] = before
    return known


def _asked_names(asked: Asked) -> tuple[list[Sought], bool]:
    """The words that were typed, as names of tables and columns are looked for by them; and whether
    they are a condition's that was copied out of a query (`customer_id = 1`): its names alone then,
    none of its values."""
    text = str(asked.given.get("text", ""))
    if (names := condition_names(text)) is not None:
        parts = [[folded(part) for part in name.parts] for name in names]
        return [Sought(name, ".".join(of)) for *of, name in parts if name], True
    words = search_words(text, EXAMPLE) if text.strip() else ()
    return [name for word in words if (name := _sought(folded(word))).name], False


def _sought(word: str) -> Sought:
    """`word` with what stands before its last dot apart, each part without the signs that it was
    copied with; with no name when there is none in it."""
    parts = [bare(part) for part in word.split(".") if any(map(str.isalnum, part))]
    return Sought(parts[-1], ".".join(parts[:-1])) if parts else Sought("")


def _table(asked: Asked, found: Found) -> Report:
    table = found.table
    columns = found.columns or table.columns  # what it has, when it was found by its name alone
    shown = columns[:COLUMNS]
    prefix = "" if found.level == asked.level else PREFIX
    # a table that toft did not write has no artifact, and is opened by its name
    id_ = None if table.artifact_id is None else prefix + own_part(table.artifact_id)
    name = found.columns[0][0] if found.columns else ""
    return _line(
        asked,
        TABLE,
        {"id": id_, "name": prefix + table.name},
        highlighted(name, found.in_columns, starts=True) or name,
    ) | {
        "columns": [{"name": name, "type": type_} for name, type_ in shown],
        "more_columns": len(columns) - len(shown),
        "marks": {"name": [*found.in_name], "columns": [*found.in_columns]},
    }


# -- when nothing is found -------------------------------------------------------------------------


def closest(asked: Asked) -> Report:
    """The one or two things of the level that are called most like what was typed."""
    text = str(asked.given.get("text", ""))
    names = asked.read("artifacts.names")["artifacts"] if _is_enough(text) else ()
    found: Rows = []
    for name in _close(text, dict.fromkeys(str(one["name"]) for one in names)):
        told = asked.read("artifacts.find", name=name, exact=True, wide=True, limit=1)
        found += [{**one, "snippet": ""} for one in told["artifacts"]]
    return {"artifacts": found}


def _is_enough(text: str) -> bool:
    return sum(map(str.isalnum, text)) >= CLOSE_CHARS


def _close(text: str, names: Iterable[str]) -> list[str]:
    """Those of `names` that are close to `text` as a whole, and then those with the most words
    that are close to one of its words."""
    plain = {name: folded(name.removeprefix(PREFIX)) for name in names}
    whole = close_names(folded(text), plain.values(), CLOSEST)
    found = [name for near in whole for name, said in plain.items() if said == near]
    if len(found) < CLOSEST:
        having: dict[str, set[str]] = {}
        for name, said in plain.items():
            for word in WORD.findall(said):
                having.setdefault(word, set()).add(name)
        held: Counter[str] = Counter()
        for typed in set(WORD.findall(folded(text))):
            near = [typed] if typed in having else _near(typed, having)
            held.update(set().union(*(having[word] for word in near)))
        most = max(held.values(), default=0)
        found += sorted((name for name, n in held.items() if n == most), key=lambda n: (len(n), n))
    return [*dict.fromkeys(found)][:CLOSEST]


def _near(typed: str, words: Iterable[str]) -> list[str]:
    if len(typed) < CLOSE_CHARS:
        return []
    return difflib.get_close_matches(typed, words, n=CLOSEST, cutoff=CLOSE_WORD)


ROUTES = (
    Route("GET", "search", search, takes=(*FILTERS, "limit")),
    Route("GET", "search/matches", matches, takes=FILTERS, apart=True),
    Route("GET", "search/sql", in_sql, takes=(*FILTERS, "limit"), apart=True),
    Route("GET", "search/tasks", in_tasks, takes=(*FILTERS, "limit"), apart=True),
    Route("GET", "search/columns", in_columns, takes=(*FILTERS, "limit"), apart=True),
    Route("GET", "search/closest", closest, takes=("text",), apart=True),
)
