"""How the console's screens were left: a page asks for its own as it is opened, and keeps what is
picked on it (`console/src/asleft.ts`). The level's own catalog has it (`artifacts.screen`), and
personal's what every level shares: whether the menu is folded.

**A filter on what is gone is left out here**, before the page asks for its list with it: a tag that
nothing has any more, an initiative that was put away, a kind that an update took away. The page
says which (`gone`), and drops it from what is kept. What can't be told is not gone: it stays, and
the list says what is wrong with it. So does what is not found while personal is left out, as after
an update until Personal is opened: it may be a tag, or a thing, that only personal has.

**None of it is worth waiting for** what another process has locked (`WAIT_MS`): the level's next
lists would wait with it. The open page still knows what it could not have kept.

A filter that holds an id says what that is called (`names`), so the page can say it at once.

**A level's menu comes with the two lists at its top** (`pages`): what is pinned there, and Recent.
The page waits for how the menu was left before it draws anything, so it has them by then, and
nothing in the menu moves when they would come. Without them it opens all the same."""

from __future__ import annotations

from collections.abc import Callable, Container
from typing import Any

from toft.console.screens.base import Action, Asked, Report, Route
from toft.core.catalog import brief_waits
from toft.core.errors import HandlerError
from toft.core.personal import PERSONAL
from toft.dispatch.named import refuse_unread

EVERYWHERE = "everywhere"  # the screen, in personal, of what every level shares
MENU = "menu"
MENUS = (MENU, "global-menu")  # a level's, and Global's, which personal has
PAGES = 100  # of Recent, all that is kept: the console's other lists of it are of the same answer
NONE = "none"  # as an initiative: in none
WAIT_MS = 100  # for a catalog that another process has locked, not the 5 s of a change

type Went = str | None  # why a thing is gone: `gone`, or `archived`; None while it is there


def left(asked: Asked) -> Report:
    """What the screen was left with, without what is gone since, and what that was."""
    with brief_waits(WAIT_MS):
        return _left(asked)


def _left(asked: Asked) -> Report:
    screen = asked.path["screen"]
    kept = asked.read("artifacts.screen", screen=screen)["kept"]
    if screen in MENUS:
        return {
            "kept": kept,
            EVERYWHERE: _shared(asked),
            **(_lists(asked) if screen == MENU else {}),
        }
    gone: list[Report] = []
    names: dict[str, str] = {}
    for name, value in list(kept.items()):
        if (still := STILL.get((screen, name))) is None:
            continue
        try:
            rest, went, called = still(asked, value)
        except HandlerError:  # its module does not answer, or never heard of it: the list says so
            continue
        gone += [{"filter": name, **one} for one in went]
        if called is not None and rest:
            names[name] = called
        kept[name] = rest
    return {"kept": {name: value for name, value in kept.items() if value}, "names": names,
            "gone": gone}  # fmt: skip


def _lists(asked: Asked) -> Report:
    try:
        return {"pages": asked.read("artifacts.pages", limit=PAGES)}
    except HandlerError:  # the page asks for them again, and says what is wrong with them
        return {}


def keep(asked: Action) -> Report:
    """Keep what changed on the screen, by its name; an empty value is the default."""
    screen = asked.path["screen"]
    with brief_waits(WAIT_MS):
        return asked.do("artifacts.keep_screen", from_cli=False, screen=screen, **asked.given)


def _shared(asked: Asked) -> dict[str, str]:
    try:
        said = (asked.read if asked.level == PERSONAL else asked.personal)(
            "artifacts.screen", screen=EVERYWHERE
        )
    except HandlerError:  # personal's catalog is of an older toft: it is at its default
        return {}
    return dict(said["kept"])


# -- what a filter names, and whether it is there -------------------------------------------------

# what is left of a filter's value, what went of it, and what the rest is called when it is an id
type Still = Callable[[Asked, str], tuple[str, list[Report], str | None]]


def _each(
    why: Callable[[Asked, str], Went], some: Callable[[Asked], Container[str]] | None = None
) -> Still:
    """Of a filter that holds one value or several, split by commas. `some`: many that are there, by
    one question, so that of several only the others are asked for one by one."""

    def still(asked: Asked, value: str) -> tuple[str, list[Report], None]:
        there, gone = [], []
        named = [one for one in value.split(",") if one]
        known = some(asked) if some is not None and len(named) > 1 else ()
        for one in named:
            if one in known or (went := why(asked, one)) is None:
                there.append(one)
            else:
                gone.append({"value": one, "name": one, "why": went})
        return ",".join(there), gone, None

    return still


def _gone(asked: Asked) -> Went:
    """Of what was looked for and not found: it is gone, unless personal may have it, which was left
    out: that is an error here, as `left` takes those."""
    refuse_unread(asked.warnings)
    return "gone"


EVERY = {"status": "all", "level": "all"}  # of any status, here or in personal


def _found(asked: Asked, **by: Any) -> Went:
    """Whether any artifact is found so."""
    said = asked.read("artifacts.find", from_cli=False, limit=1, **EVERY, **by)
    return None if said["artifacts"] else _gone(asked)


def _tag(type_: str | None = None) -> Still:
    """Of 20,000 artifacts a tag that few have takes 0.1 s to find, and the most used ones 0.04 s
    all together: a page waits 0.3 s."""

    def used(asked: Asked) -> set[str]:
        said = asked.read("artifacts.counts", from_cli=False, type=type_, **EVERY)
        return {one["value"] for one in said["counts"] if one["filter"] == "tag"}

    return _each(lambda asked, tag: _found(asked, type=type_, tags=[tag]), used)


def _types(asked: Asked) -> set[str]:
    return {each["type"] for each in asked.read("artifacts.types")["types"]}


def _type(asked: Asked, value: str) -> Went:
    return None if value in _types(asked) else "gone"


def _kind(asked: Asked, value: str) -> Went:
    return _found(asked, kind=value)


def _kind_or_type(asked: Asked, value: str) -> Went:
    return None if value in _types(asked) else _kind(asked, value)


def _document_kind(asked: Asked, value: str) -> Went:
    kinds = asked.read("docs.kinds")["kinds"]
    return None if value in {one["name"] for one in kinds} else _gone(asked)


def _captured_as(asked: Asked, value: str) -> Went:
    """Of the Inbox, which has tasks and files too, each by a word of its own."""
    return None if value in ("task", "file") else _document_kind(asked, value)


def _project(asked: Asked, value: str) -> Went:
    projects = asked.read("docs.design_list", limit=1)["projects"]
    return None if value in {one["name"] for one in projects} else _gone(asked)


def _doctor(asked: Asked, value: str) -> Went:
    return None if any(op.name == f"{value}.doctor" for op in asked.operations()) else "gone"


def _initiative(asked: Asked, value: str) -> tuple[str, list[Report], str | None]:
    if value == NONE:
        return value, [], None
    one = asked.read("artifacts.named", ids=[value])["artifacts"][0]
    if one["status"] == "active":
        return value, [], one["name"]
    why = _gone(asked) if one["status"] == "missing" else "archived"
    return "", [{"value": value, "name": one["name"], "why": why}], None


# by the screen and its filter: those that name a thing of the level, or of an update of toft
STILL: dict[tuple[str, str], Still] = {
    ("artifacts", "type"): _each(_type),
    ("artifacts", "kind"): _each(_kind),
    ("artifacts", "tags"): _tag(),
    ("designs", "initiative"): _initiative,
    ("designs", "project"): _each(_project),
    ("graph", "kinds"): _each(_kind_or_type),
    ("graph", "tags"): _tag(),
    ("inbox", "kind"): _each(_captured_as),
    ("knowledge", "kind"): _each(_document_kind),
    ("knowledge", "tags"): _tag("document"),
    ("library", "tags"): _tag("library_file"),
    ("promote", "type"): _each(_type),
    ("queries", "tag"): _tag("query"),
    ("search", "type"): _each(_type),
    ("search", "kind"): _each(_kind),
    ("search", "tags"): _tag(),
    ("storage/doctor", "of"): _each(_doctor),
    ("tasks", "initiative"): _initiative,
}

ROUTES = (
    Route("GET", "screens/{screen}", left),
    Route("POST", "screens/{screen}", keep, takes=("changed",)),
)
