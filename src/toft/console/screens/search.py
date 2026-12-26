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

from toft.console.columns import Found, Known
from toft.console.screens.base import MOST, Asked, Report, Route, limit_of, of_personal
from toft.contracts import Issue
from toft.core.errors import HandlerError, close_names
from toft.core.personal import PERSONAL, PREFIX, own_part, personal_part
from toft.core.search import folded, highlighted, search_words
from toft.core.search.words import WORD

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


def search(asked: Asked) -> Report:
    """The best matches, each with where they matched (`**` around it)."""
    limit = limit_of(asked)
    named, said = _both(asked, limit + 1, wide=True)
    rows = _merged(named, said, limit)
    return {"artifacts": rows, "more": len({one["id"] for one in [*named, *said]}) > len(rows)}


def matches(asked: Asked) -> Report:
    """How many match, counted to `COUNTED`: what Global shows of a level, never which. A word that
    few names hold is looked for in all the tasks too, so this holds no call of the level's up."""
    named, said = _both(asked, COUNTED + 1)
    found = {one["id"] for one in [*named, *said]}
    for what, rows in (("the SQL of the saved queries", _queries), ("the tasks", _tasks)):
        if len(found) > COUNTED:
            break  # that is known without them
        try:
            found |= {one["id"] for one in rows(asked, COUNTED + 1)}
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
    }


def _merged(named: Rows, said: Rows, limit: int) -> Rows:
    texts = {one["id"]: one for one in said}
    first = [{**one, "snippet": texts.pop(one["id"], one)["snippet"]} for one in named]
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


def _some(asked: Asked, type_: str, rows: Callable[[Asked, int], Rows]) -> Report:
    """What `rows` finds of one type of artifact, those that the filters keep."""
    if asked.given.get("type") not in (None, "", type_):
        return {"artifacts": [], "more": False}
    limit = limit_of(asked)
    found = _kept(asked, type_, rows(asked, MOST if _filters(asked) else limit + 1))
    return {"artifacts": found[:limit], "more": len(found) > limit}


def _filters(asked: Asked) -> Report:
    return {name: asked.given[name] for name in OF_ARTIFACTS if asked.given.get(name)}


def _kept(asked: Asked, type_: str, rows: Rows) -> Rows:
    """Those of `rows` that the page's filters keep, as `artifacts` reads them."""
    if not rows or not (filters := _filters(asked)):
        return rows
    kept = asked.read("artifacts.find", type=type_, limit=MOST * MOST, **filters)
    ids = {one["id"] for one in kept["artifacts"]}
    return [one for one in rows if one["id"] in ids]


def _words(asked: Asked) -> Report:
    """What is looked for, and in whose things: each of the searches takes the level itself."""
    return {name: asked.given[name] for name in ("text", "part", "level") if asked.given.get(name)}


def _queries(asked: Asked, limit: int) -> Rows:
    found = asked.read("query.search", **_words(asked), sql=True, wide=True, limit=limit)
    return [
        _line(asked, QUERY, one, one["in_line"] or one["snippet"]) | {"line": one["line"]}
        for one in found.get("queries", ())
    ]


def _tasks(asked: Asked, limit: int) -> Rows:
    found = asked.read("work.search", **_words(asked), limit=limit)
    return [
        _line(asked, TASK, {**one, "name": one["title"]}, one["snippet"])
        | {"task": {name: one[name] for name in ("status", "due", "late")}}
        for one in found.get("tasks", ())
    ]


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
    """The lakes' tables that have a column which holds the words, each with those columns, as far
    as is known: `left` tables are still to be looked into (null: how many is not known yet), `lost`
    could not be, and the last look at all of them began `at`. Asked again until `left` is 0, it
    knows them all. With no text it only looks."""
    if asked.given.get("type") not in (None, "", TABLE):
        return {"artifacts": [], "more": False, "left": 0, "lost": 0, "at": None}
    level = asked.given.get("level") or None
    looks, found = [], []
    if asked.level == PERSONAL or level != PERSONAL:
        looks.append(_look(asked, asked.level, asked.read))
        found += _tables(asked, asked.level, "")
    if asked.level != PERSONAL and level in (None, PERSONAL):
        theirs = of_personal(asked, lambda read: [_look(asked, PERSONAL, read)])
        looks += theirs
        found += _tables(asked, PERSONAL, PREFIX) if theirs else []
    kept, limit = _kept(asked, TABLE, found), limit_of(asked)
    return {
        "artifacts": kept[:limit],
        "more": len(kept) > limit,
        "left": _all_of([one.left for one in looks], sum),
        "lost": sum(one.lost for one in looks),
        "at": _all_of([one.at for one in looks], min) if looks else None,
    }


def _all_of[T](some: list[T | None], fold: Callable[[list[T]], T]) -> T | None:
    """What `fold` makes of them; None while one of them is not known."""
    known = [one for one in some if one is not None]
    return fold(known) if len(known) == len(some) else None


def _look(asked: Asked, level: str, read: Callable[..., Report]) -> Known:
    """Look a moment at what changed in the lakes of `level`. What else is wrong with one of them
    is said on the Lakes page: here it names what nobody asked for."""
    before = [*asked.warnings]
    known = asked.columns.look(level, read)
    asked.warnings[:] = before
    return known


def _tables(asked: Asked, level: str, prefix: str) -> Rows:
    text = str(asked.given.get("text", ""))
    if not text.strip():
        return []
    words = [part for word in search_words(text, EXAMPLE) for part in folded(word).split(".")]
    words = [word for word in words if any(map(str.isalnum, word))]
    return [_table(asked, one, words, prefix) for one in asked.columns.find(level, words)]


def _table(asked: Asked, found: Found, words: list[str], prefix: str) -> Report:
    table, shown = found.table, found.columns[:COLUMNS]
    # a table that toft did not write has no artifact, and is opened by its name
    id_ = None if table.artifact_id is None else prefix + own_part(table.artifact_id)
    name = shown[0][0]
    return _line(
        asked,
        TABLE,
        {"id": id_, "name": prefix + table.name},
        highlighted(name, words, starts=True) or name,
    ) | {
        "columns": [{"name": name, "type": type_} for name, type_ in shown],
        "more_columns": len(found.columns) - len(shown),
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
