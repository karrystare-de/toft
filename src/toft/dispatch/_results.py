"""What a call gives as its result: what its handler gave, or why it failed, in words that are safe
to keep."""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping
from typing import Any

from toft.contracts import ExecutionResult, Issue, Status
from toft.contracts.result import failed_without_error
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.packages import damaged
from toft.dispatch import files
from toft.dispatch.debug import print_where
from toft.dispatch.handler import Outcome
from toft.dispatch.loaded import updated


def _failed(run_id: str, operation: str, exc: HandlerError) -> ExecutionResult:
    return ExecutionResult.failed(run_id, operation, Issue.from_error(exc))


def _result(run_id: str, operation: str, o: Outcome) -> ExecutionResult:
    bad = _not_a_metric(o.metrics)
    if bad is not None:
        return ExecutionResult.failed(run_id, operation, _invalid_metric(run_id, operation, bad))
    errors = o.errors
    if o.status is Status.FAILED and not errors:
        errors = (failed_without_error(operation, run_id),)
    placed = {} if o.placement is None else o.placement.report()
    added = {k: v for k, v in placed.items() if k not in o.report}
    return ExecutionResult(
        run_id=run_id,
        operation=operation,
        status=o.status,
        report={**o.report, **added},
        warnings=o.warnings,
        errors=errors,
        metrics=o.metrics,
        classification=o.classification,
        artifacts=o.artifacts,
        value=o.value,
        executor_keys=tuple(added),
    )


def _not_a_metric(metrics: Mapping[Any, Any]) -> str | None:
    """How the first metric that is not a finite number names itself (its key and type,
    never its value: a value that is no number may be anything), or None."""
    for key, value in metrics.items():
        if not isinstance(key, str):
            return f"a key of type {type(key).__name__}"
        number = isinstance(value, int | float) and not isinstance(value, bool)
        if not number or not math.isfinite(value):
            return f"{key!r} ({type(value).__name__})"
    return None


def _invalid_metric(run_id: str, operation: str, what: str) -> Issue:
    return Issue(
        "INVALID_RESULT",
        f"{operation} returned a metric that is not a number: {what}",
        "This is a bug in toft or its plugin: a metric is an int or a float, finite, never "
        f"yes/no or text; report it with run id {run_id}.",
        ErrorCategory.INTERNAL,
    )


def unexpected_error(run_id: str, operation: str, exc: BaseException) -> Issue:
    """A bug's error, safe to keep: the exception's type only (a driver's message can hold a
    connection string or a bound value). Where it happened goes to stderr when debugging.
    The worker gives one too, for what escapes a call or the worker itself. What the computer
    refuses is no bug, wherever the call met it: a path too long, a full disk, a held file; nor is
    an installed package that lost a file, or toft's own code that an update changed under it."""
    print_where(exc, f"{operation} (run {run_id})")
    if told := files.refused(exc, operation) or damaged(exc) or updated(exc, operation):
        return Issue.from_error(told)
    return Issue(
        "UNEXPECTED_ERROR",
        f"{type(exc).__name__} in {operation}",
        f"This is a bug in toft or its plugin; report it with run id {run_id}.",
        ErrorCategory.INTERNAL,
    )


def failed_result(
    operation: str, error: HandlerError, *, run_id: str | None = None
) -> ExecutionResult:
    """The result of a call refused before it ran: failed with `error`, under a new run id
    (nothing was recorded under it), or the `run_id` of a run that was stopped."""
    return _failed(run_id or new_id(), operation, error)


def _noted(result: ExecutionResult, *notes: Issue | None) -> ExecutionResult:
    """`result` with `notes` (each a problem recording its run) added to its warnings."""
    found = [note for note in notes if note is not None]
    return dataclasses.replace(result, warnings=(*result.warnings, *found)) if found else result
