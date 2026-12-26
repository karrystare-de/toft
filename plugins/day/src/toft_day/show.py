"""`day.show`, which `toft today` and the console's Today show: the parts of the day.

**A part that can't be read is never an empty one.** Each is read by itself: one that fails is
left out, named in `not_known`, and told as an error, and the others stand. One of which something
could not be read, such as Personal's tasks, is there, named in `not_whole`, with a warning that
says what: it never says that there is nothing. Either makes the call `partial`. A part whose module
this toft does not have is named in `not_here`. When only one part was asked for, as the console
does, which asks for each by itself so that a slow one holds up no other, its failure is the call's.

Another part is a line in `PARTS`: a function that reads what another module has, by child
dispatch, and gives a report with a `hint` when it has nothing to show."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from toft.contracts import Issue, Status
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Handler, Outcome, Request
from toft_day import clock
from toft_day.asked import Asked, Report
from toft_day.failures import failures
from toft_day.log import log
from toft_day.rest import backup, inbox, pipelines
from toft_day.running import running
from toft_day.tasks import tasks

# the parts of the day, in the order that a terminal prints them
PARTS: dict[str, Callable[[Asked], Report]] = {
    "tasks": tasks,
    "log": log,
    "running": running,
    "failures": failures,
    "inbox": inbox,
    "pipelines": pipelines,
    "backup": backup,
}
NAMES = ", ".join(PARTS)


@dataclass(frozen=True, kw_only=True)
class ShowParams(Params):
    parts: list[str] = field(
        default_factory=list,
        metadata={
            "help": f"Only these parts (default: every one): {NAMES}.",
            "positional": True,
        },
    )
    wide: bool = field(
        default=False, metadata={"help": "All there is of each line, as the console's page has it."}
    )
    own: bool = field(
        default=False,
        metadata={"help": "This level's own tasks alone, without Personal's beside them."},
    )


def parts_wanted(asked: Sequence[str], parts: Mapping[str, Any], of: str) -> list[str]:
    """The parts that were asked for, each once: every one when none was named."""
    if not set(asked) <= parts.keys():
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"`parts` names a part the {of} has not",
            f"The parts are {', '.join(parts)}.",
        )
    return list(dict.fromkeys(asked)) or list(parts)


def gathered(
    asked: Asked, report: Report, reads: Mapping[str, Callable[[Asked], Report]]
) -> Outcome:
    """`report` with each of these parts, or with why one is not in it, or not whole. When only one
    was asked for, its failure is the call's."""
    errors: list[Issue] = []
    warnings = list(asked.warnings)
    not_known, not_whole, not_here = [], [], []
    for name, read in reads.items():
        mine = replace(asked, warnings=[], left_out=[])
        try:
            report[name] = read(mine)
        except HandlerError as exc:
            if exc.code == "UNKNOWN_OPERATION":
                not_here.append(name)
                continue
            if len(reads) == 1:
                raise
            not_known.append(name)
            issue = Issue.from_error(exc)
            errors.append(replace(issue, message=f"{name} not known: {issue.message}"))
        else:
            warnings += [one for one in mine.warnings if one not in warnings]
            if mine.left_out:
                not_whole.append(name)
    for key, names in (
        ("not_known", not_known), ("not_whole", not_whole), ("not_here", not_here),
    ):  # fmt: skip
        if names:
            report[key] = names
    status = Status.PARTIAL if not_known or not_whole else Status.SUCCESS
    return Outcome(report=report, status=status, errors=tuple(errors), warnings=tuple(warnings))


class Show(Handler):
    """Show the day: the tasks due or carried over, today's log, what runs and what failed.

    And what waits in the Inbox, the pipelines whose inputs are newer than what they last read, and
    how old the last backup is. A part that can't be read is named under `not_known`, and one of
    which something is missing under `not_whole`, with why."""

    name = "day.show"
    module = "day"
    params_cls = ShowParams
    safety_tier = "S0"
    reads_only = True
    recorded = False

    def on_handle(self, request: Request[ShowParams]) -> Outcome:
        p = request.params
        wanted = parts_wanted(p.parts, PARTS, "day")
        asked = Asked(context=self.context, at=clock.now(), wide=p.wide, own=p.own)
        report: Report = {"day": str(asked.day), "week": asked.day.isocalendar().week}
        if p.wide:
            report["at"] = stamp(asked.at)
        return gathered(asked, report, {name: PARTS[name] for name in wanted})


HANDLERS = (Show,)
