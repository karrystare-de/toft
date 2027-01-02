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
from toft.core.ages import parse_moment, stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Handler, Outcome, Request
from toft_day import clock
from toft_day.asked import Asked, Report
from toft_day.due_review import review
from toft_day.failures import failures
from toft_day.log import log
from toft_day.rest import backup, inbox, pipelines
from toft_day.running import running
from toft_day.schedule import schedule
from toft_day.start import start
from toft_day.tasks import tasks
from toft_day.update import of_day

# the parts of the day, in the order that a terminal prints them
PARTS: dict[str, Callable[[Asked], Report]] = {
    "schedule": schedule,
    "tasks": tasks,
    "log": log,
    "running": running,
    "failures": failures,
    "inbox": inbox,
    "review": review,
    "pipelines": pipelines,
    "backup": backup,
}
NAMES = ", ".join(PARTS)
# what it has only when it is asked for by name
NAMED: dict[str, Callable[[Asked], Report]] = {"update": of_day, "start": start}


@dataclass(frozen=True, kw_only=True)
class ShowParams(Params):
    parts: list[str] = field(
        default_factory=list,
        metadata={
            "help": f"Only these parts (default: every one): {NAMES}. By their name alone also "
            "`start`, what a new tenant still lacks, and `update`, what to tell others.",
            "positional": True,
        },
    )
    wide: bool = field(
        default=False, metadata={"help": "All there is of each line, as the console's page has it."}
    )
    own: bool = field(
        default=False,
        metadata={"help": "This level's own tasks and entries alone, without Personal's."},
    )
    back_to: str | None = field(
        default=None,
        metadata={
            "help": "Failures also from this moment on, a UTC timestamp: `back_to` of an earlier "
            "answer. A page that stays open keeps so what it showed after a time away."
        },
    )
    standup: bool = field(
        default=False,
        metadata={
            "help": "Only what to tell others, as plain lines: done since the last working day, in "
            "progress, waiting, and next. Of this level's own tasks."
        },
    )


def parts_wanted(
    asked: Sequence[str], parts: Mapping[str, Any], named: Mapping[str, Any], of: str
) -> list[str]:
    """The parts that were asked for, each once: every one of `parts` when none was named."""
    if not set(asked) <= parts.keys() | named.keys():
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"`parts` names a part the {of} has not",
            f"The parts are {', '.join([*parts, *named])}.",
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
    """Show the day: the schedule, tasks that are due, today's log, what runs and what failed.

    And what waits in the Inbox, the pipelines whose inputs are newer than what they last read, and
    how old the last backup is. Of what failed and ran well since there is only the number, under
    `mended`, and with `wide` each run too. A part that can't be read is named under `not_known`,
    and one of which something is missing under `not_whole`, with why."""

    name = "day.show"
    module = "day"
    params_cls = ShowParams
    safety_tier = "S0"
    reads_only = True
    recorded = False

    def on_handle(self, request: Request[ShowParams]) -> Outcome:
        p = request.params
        if p.standup:
            return self._standup(p)
        wanted = parts_wanted(p.parts, PARTS, NAMED, "day")
        if p.back_to is not None:
            parse_moment(p.back_to, "back_to")  # refused here, and not as a part that can't be read
        asked = Asked(
            context=self.context, at=clock.now(), wide=p.wide, own=p.own, back_to=p.back_to
        )
        report: Report = {"day": str(asked.day), "week": asked.day.isocalendar().week}
        if p.wide:
            report["at"] = stamp(asked.at)
        return gathered(asked, report, {name: (PARTS | NAMED)[name] for name in wanted})

    def _standup(self, p: ShowParams) -> Outcome:
        """The update as a text alone, to be pasted or piped as it is printed."""
        if p.parts or p.wide or p.back_to is not None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "`standup` is all that it gives, so it goes without `parts`, `wide` and `back_to`",
                "Leave them out: toft today --standup. Its lines by head: toft today update",
            )
        said = gathered(
            Asked(context=self.context, at=clock.now(), wide=False), {}, {"update": of_day}
        )
        report = dict(said.report)
        update = report.pop("update", {})
        only = {key: update[key] for key in ("text", "hint") if update.get(key)}
        return replace(said, report=only | report)


HANDLERS = (Show,)
