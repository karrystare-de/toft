"""The question before a command that deletes for good: what a person types at a terminal is asked
about, and `--confirm` says yes beforehand. The operation says that it deletes
(`Handler.deletes_for_good`), so no name of one stands here.

Nobody else is asked: a pipe, a script whose input is one, CI, and a command that runs where
nobody sees its console (Task Scheduler gives it one, where a question would wait for ever). Nor is
Python, a job or the console, which make their calls without the command line."""

from __future__ import annotations

import dataclasses
import sys
from collections.abc import Callable, Mapping
from typing import Any

from toft.cli.flags import CONFIRM
from toft.cli.render import as_cli, issues, plain
from toft.contracts import ExecutionResult
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import describe, parse
from toft.core.redact import redact
from toft.core.terminal import ask, interactive
from toft.dispatch import OperationInfo, deleted_for_good, deleting_params, failed_result


def confirm_help(info: OperationInfo) -> str:
    """The help of `--confirm`: when a terminal asks before `info`."""
    fields = describe(info.params_cls)
    when = "a terminal asks first"
    if values := [str(value) for f in fields for value in f.deletes_for_good]:
        when += f" before {' and '.join(values)}"
    elif given := deleting_params(info):
        when += f" when {' or '.join(name.upper() for name in given)} is given"
    return f"Delete without asking: {when}."


def hidden(f: dataclasses.Field[Any]) -> bool:
    """Whether run history keeps no value of the param, so that the question shows none either."""
    return bool(f.metadata.get("secret") or f.metadata.get("unrecorded"))


def held_back(
    info: OperationInfo, given: Mapping[str, Any], call: Callable[..., ExecutionResult]
) -> ExecutionResult | None:
    """What stands in place of the call of `info` with the params `given` as they were typed: the
    refusal of a person who did not say yes, or what stopped its dry run. None: it may run.

    With a dry run, that runs first (`call`, with the params) and is shown, and nobody is asked
    when it would delete nothing. All of it is on stderr: stdout is the result's."""
    lost = deleted_for_good(info, given)
    if not lost or not interactive():
        return None
    fields = describe(info.params_cls)
    if any(f.name == "dry_run" for f in fields):
        seen = call(**{**given, "dry_run": True})
        if not seen.ok:
            return seen
        if info.deletes_for_good and not any(seen.report.get(k) for k in info.deletes_for_good):
            return None
        shown = as_cli(seen, fields)
        print(plain(shown.report, shown.own_report()), file=sys.stderr)
        issues(shown)
    else:
        try:
            parse(info.params_cls, given, from_cli=True)
        except HandlerError:
            return None  # the call says what is wrong with it
        kept = {f.name for f in dataclasses.fields(info.params_cls) if not hidden(f)}
        named = [f.name for f in fields if (f.positional or f.complete) and f.name in kept]
        words = [str(given[name]) for name in named if name in given]
        print(redact(" ".join([f"{info.name}:", *words])), file=sys.stderr)
    print(*lost, sep="\n", file=sys.stderr)
    if ask("Delete for good? [y/N] ").strip().lower() in ("y", "yes"):
        return None
    refused = HandlerError(
        ErrorCategory.PERMISSION,
        "NOT_CONFIRMED",
        f"{info.name} was not confirmed",
        f"Nothing was deleted. Answer y to delete, or type the command with {CONFIRM}.",
    )
    return failed_result(info.name, refused)
