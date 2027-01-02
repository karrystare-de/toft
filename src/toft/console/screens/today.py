"""Screen 1, Today: today's schedule, the tasks due or carried over, today's log, what runs, what
failed and was not seen, and what else needs a look (`day.show`).

Each part is asked for by itself, and answered beside the level's session (`Route.apart`): a slow
one, or one whose catalog another program holds, is waited for alone. One that can't be read says so
in its own place and never looks empty. Looking makes nothing and is no run; a tick in the plan,
"Seen" and a line for the log are one run each, with one undo.

**Whether "Start here" was dismissed** the level keeps as it keeps how its screens were left
(`artifacts.keep_screen`), and so do its backups: it is about the page and no work of the level's,
so it is no run either. While that can't be read, the card shows."""

from __future__ import annotations

from toft.console.screens.asleft import WAIT_MS
from toft.console.screens.base import Action, Asked, Report, Route
from toft.console.screens.fields import invalid
from toft.contracts import Issue
from toft.core.catalog import brief_waits
from toft.core.errors import HandlerError

TICK = ("line", "day", "key", "closes")
SCREEN, CARD, AWAY = "today", "start", "away"  # what is kept of "Start here" once it is dismissed


def part(asked: Asked) -> Report:
    """`back_to`: how far back the failures went when this page was opened (`day.show`)."""
    return asked.read("day.show", parts=[asked.path["part"]], wide=True, **asked.given)


def start(asked: Asked) -> Report:
    """The card "Start here" of a tenant, and whether it was dismissed (`put_away`)."""
    said = asked.read("day.show", parts=[CARD], wide=True)
    if CARD in said:
        said[CARD] = {**said[CARD], "put_away": _is_away(asked)}
    return said


def _is_away(asked: Asked) -> bool:
    try:
        with brief_waits(WAIT_MS):
            kept = asked.read("artifacts.screen", from_cli=False, screen=SCREEN)["kept"]
    except HandlerError:
        return False
    return kept.get(CARD) == AWAY


def start_counts(asked: Asked) -> Report:
    """How much of it is there, and never what: a tenant's page stands in other levels too."""
    said = start(asked)
    card = said.get(CARD)
    if card is None:
        return {}
    asked.warnings = []  # each may name something of the level; `not_known` counts them
    return {
        **{key: card[key] for key in ("shows", "there", "total", "put_away")},
        "not_known": sum(line["state"] == "not_known" for line in card["lines"]),
        "lacking": sum(line["lacks"] is not None for line in card["lines"]),
    }


def put_away(asked: Action) -> Report:
    """Dismiss it, or have it back."""
    is_away = asked.given.get("put_away")
    if not isinstance(is_away, bool):
        raise invalid("put_away is true or false", "Reload the page.")
    changed = {CARD: AWAY if is_away else ""}
    said = asked.do("artifacts.keep_screen", from_cli=False, screen=SCREEN, changed=changed)
    return {"put_away": said["kept"].get(CARD) == AWAY}


def counts(asked: Asked) -> Report:
    """What Global says of a level: how many, never which; None of what is not known. Personal's
    tasks count in Personal alone, though each tenant's page shows them too. The failures are those
    to look at, as the level's own page counts them: none that ran well since."""
    tasks = part_known(asked, "day.show", "tasks", own=True)
    return {
        "due": tasks.get("total"),
        "late": tasks.get("late"),
        "running": part_known(asked, "day.show", "running", own=True).get("total"),
        "failures": part_known(asked, "day.show", "failures", own=True).get("total"),
        "waiting": part_known(asked, "day.show", "inbox", own=True).get("total"),
    }


def part_known(asked: Asked, operation: str, name: str, **given: bool) -> Report:
    """That part of a day or a week; an empty one, with why, when not all of it can be read."""
    return with_part(asked, operation, name, **given).get(name) or {}


def with_part(asked: Asked, operation: str, name: str, **given: bool) -> Report:
    """All that is said of a day or a week with that part of it alone. A part that is not whole is
    left out: there may be more than it counts."""
    try:
        said = asked.read(operation, parts=[name], **given)
    except HandlerError as exc:  # the other counts stand
        asked.warnings.append(Issue.from_error(exc))
        return {}
    return {key: value for key, value in said.items() if key not in said.get("not_whole", ())}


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
    Route("GET", "today/start", start, apart=True),
    Route("GET", "today/start/counts", start_counts, apart=True),  # it looks into folders too
    Route("POST", "today/start", put_away, takes=("put_away",)),
    Route("GET", "today/{part}", part, takes=("back_to",), apart=True),
    Route("POST", "today/visit", visit, takes=("at",)),
    Route("POST", "today/seen", seen, takes=("runs", "back_to")),
    Route("POST", "today/tick", tick, takes=TICK),
    Route("POST", "today/line", line, takes=("text",)),
)
