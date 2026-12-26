"""Screen 1, Today: the tasks that are due or carried over, today's log, what runs, what failed and
was not seen, and what else needs a look (`day.show`).

Each part is asked for by itself, so a slow one holds up no other, and one that can't be read says
so in its own place and never looks empty. Those that read every pipeline or backup, or a long
history, are answered beside the level's session (`Route.apart`). Looking makes nothing and is no
run; a tick in the plan, "Seen" and a line for the log are one run each, with one undo."""

from __future__ import annotations

from toft.console.screens.base import Action, Asked, Report, Route
from toft.console.screens.fields import invalid
from toft.contracts import Issue
from toft.core.errors import HandlerError

SLOW = ("failures", "pipelines", "backup")
TICK = ("line", "day", "key", "closes")


def part(asked: Asked) -> Report:
    return asked.read("day.show", parts=[asked.path["part"]], wide=True)


def slow(name: str) -> Route:
    def answer(asked: Asked) -> Report:
        return asked.read("day.show", parts=[name], wide=True)

    return Route("GET", f"today/{name}", answer, apart=True)


def counts(asked: Asked) -> Report:
    """What Global says of a level: how many, never which; None of what is not known. Personal's
    tasks count in Personal alone, though each tenant's page shows them too."""
    tasks = _part(asked, "tasks")
    return {
        "due": tasks.get("total"),
        "late": tasks.get("late"),
        "running": _part(asked, "running").get("total"),
        "failures": _part(asked, "failures").get("total"),
        "waiting": _part(asked, "inbox").get("total"),
    }


def _part(asked: Asked, name: str) -> Report:
    try:
        said = asked.read("day.show", parts=[name], own=True)
    except HandlerError as exc:  # the other counts stand
        asked.warnings.append(Issue.from_error(exc))
        return {}
    # of a part that is not whole there may be more than it counts
    return {} if name in said.get("not_whole", ()) else said.get(name) or {}


def visit(asked: Action) -> Report:
    """The page is looked at: `at` is when what it shows was read."""
    return asked.do("day.visit", from_cli=False, **asked.given)


def seen(asked: Action) -> Report:
    return asked.do("day.seen", from_cli=False, **asked.given)


def tick(asked: Action) -> Report:
    """Tick a line of the plan. The page says how it had the line, and which task a tick closes."""
    if set(asked.given) != set(TICK) or asked.given["closes"] is None:  # an empty text: none
        raise invalid("a tick says its line as the page has it", "Reload the page.")
    return asked.do("day.tick", from_cli=False, **asked.given)


def line(asked: Action) -> Report:
    return asked.do("docs.daily_line", from_cli=False, **asked.given)


ROUTES = (
    Route("GET", "today/counts", counts, opens=False),
    *map(slow, SLOW),
    Route("GET", "today/{part}", part),
    Route("POST", "today/visit", visit, takes=("at",)),
    Route("POST", "today/seen", seen, takes=("runs",)),
    Route("POST", "today/tick", tick, takes=TICK),
    Route("POST", "today/line", line, takes=("text",)),
)
