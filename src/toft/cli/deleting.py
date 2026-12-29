"""The question before a command that deletes for good: what a person types at a terminal is asked
about, and `--confirm` says yes beforehand. The operation says that it deletes
(`Handler.deletes_for_good`), so no name of one stands here.

Its dry run comes first. What that refuses is refused, with no question; what it would delete is
shown; and it runs once more after the yes, so that what goes is what the person was shown.

Who has a terminal is asked, and that is also a script that a person starts in one (`run.bat`), a
CI step or a tmux that has one of its own, and a task whose window Task Scheduler shows on the
desktop: those say `--confirm`. Such a window may be a person's shell, and without the question it
would just delete; a script waits there, and loses nothing. Nobody else is asked: a pipe, and a
command that runs where nobody sees its console (a task that runs hidden has one, where a question
would wait for ever). Nor is Python, a job or the console, which make their calls without the
command line."""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Any

from toft.cli.flags import CONFIRM
from toft.cli.render import ToLevel, as_cli, issues, plain
from toft.contracts import ExecutionResult
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import describe
from toft.core.terminal import ask, interactive
from toft.dispatch import OperationInfo, deleted_for_good, failed_result

SHOWN = 20  # of each list, as many rows as stand above a question on one screen
TICKS = "age"  # a record's `11s`, which is another at each look


def confirm_help(info: OperationInfo) -> str:
    """The help of `--confirm`: when a terminal asks before `info`."""
    when = "a terminal asks first"
    values = [str(value) for f in describe(info.params_cls) for value in f.deletes_for_good]
    if values:
        when += f" before {' and '.join(values)}"
    return f"Delete without asking: {when}."


def what_goes(info: OperationInfo, seen: ExecutionResult) -> dict[str, Any]:
    """Of a dry run's answer, what says which things would go: the lists that `info` names, or all
    of it for one that deletes the one thing it is given."""
    report = seen.own_report()
    keys = info.deletes_for_good or report.keys()
    return {key: _still(report.get(key)) for key in keys}


def _still(value: Any) -> Any:
    """`value` without what ticks."""
    if isinstance(value, Mapping):
        return {key: _still(one) for key, one in value.items() if key != TICKS}
    if isinstance(value, list | tuple):
        return [_still(one) for one in value]
    return value


def held_back(
    info: OperationInfo,
    given: Mapping[str, Any],
    call: Callable[..., ExecutionResult],
    on_level: ToLevel | None = None,
) -> ExecutionResult | None:
    """What stands in place of the call of `info` with the params `given` as they were typed: the
    refusal of a person who did not say yes, or what stopped its dry run (`call`, with the
    params). None: it may run, as it would delete nothing, or just what the person said yes to.

    All of it is on stderr: stdout is the result's."""
    lost = deleted_for_good(info, given)
    if not lost or not interactive():
        return None
    asked: dict[str, Any] | None = None  # what the person has said yes to
    while True:
        seen = call(**{**given, "dry_run": True})
        if not seen.ok:
            return seen
        goes = what_goes(info, seen)
        if goes == asked or not any(goes.values()):
            return None
        if asked is not None:
            print("What would go changed while the question stood here. Now:", file=sys.stderr)
        _show(as_cli(seen, describe(info.params_cls), on_level))
        print(*lost, sep="\n", file=sys.stderr)
        if ask("Delete for good? [y/N] ").strip().lower() not in ("y", "yes"):
            return failed_result(info.name, _not_confirmed(info.name))
        asked = goes


def _show(shown: ExecutionResult) -> None:
    """The dry run's answer as it is printed by itself, but for the rows of a list past `SHOWN`."""
    lists = {key: v for key, v in shown.report.items() if isinstance(v, list | tuple)}
    first = replace(shown, report={**shown.report, **{k: v[:SHOWN] for k, v in lists.items()}})
    print(plain(first.report, first.own_report()), file=sys.stderr)
    for key, rows in lists.items():
        if (left := len(rows) - SHOWN) > 0:
            print(f"and {left:,} more of {key}: --dry-run lists them all", file=sys.stderr)
    issues(shown)


def _not_confirmed(operation: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "NOT_CONFIRMED",
        f"{operation} was not confirmed",
        f"Nothing was deleted. Answer y to delete, or type the command with {CONFIRM}.",
    )
