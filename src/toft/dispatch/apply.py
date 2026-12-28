"""What main does with a runtime's result envelope.

`apply_result` trusts nothing in the envelope that the ticket does not allow. It refuses an
envelope for another ticket, or whose outcome is another run's (TICKET_MISMATCH). It takes
the result for the call in progress once (`Dispatcher.record_imported`: RESULT_APPLIED for a
second time, TICKET_MISMATCH in another call) and records the runtime's child runs under the
call's run first, with the runtime's times kept within the call's. Then it applies each
effect in order as a child dispatch from the effect's module, through the normal gates,
only if the ticket deferred it and the grant is still free; allocated params take the
grant's ids, whatever the envelope says. A param that is what main planned, but scrubbed, is
taken as it was planned (`Grants.as_planned`): a name may hold a secret's letters.

Files that follow each other are written in parts of up to PART, each part in one
`storage.write_staged`, as a run of its own for each file takes eight times as long. Each of them
needs its own free grant all the same, and what the call says of it is what its
`storage.write_file` would say. One file alone is a `storage.write_file`. Ctrl-C waits for the end
of a part, so that history is right about each of its files, and the call says how many are there.

The first effect that does not fully succeed (FAILED, or PARTIAL: applied in part) stops the
effects after it, since they may depend on it: an EFFECTS_SKIPPED warning says how many. The
call is then PARTIAL (it stays FAILED when the call failed) and gets every error and warning
of the effect that stopped it. Each effect's status is read, not its errors: a PARTIAL with
no error stops the rest too. The reports of the effects applied, a PARTIAL one included, go
in order in the report's `effects` (replacing any the handler set), and the artifacts they
touched join the call's. The files the `storage.write_file` effects wrote are the report's
`files` too, one row each (`toft.dispatch.files.download_report`), after the rows of the files
the job kept as they were (`toft.dispatch.downloads.Delivery.kept`).
"""

from __future__ import annotations

import contextlib
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from toft.contracts import Call, Effect, ExecutionResult, Issue, RuntimeResult, Status, Ticket
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import say_committed, unbroken
from toft.core.params import texts_of
from toft.core.redact import REDACTED
from toft.dispatch.dispatcher import failed_result
from toft.dispatch.files import download_report
from toft.dispatch.grants import Grants
from toft.dispatch.handler import HandlerContext, Outcome
from toft.dispatch.planner import FOLDER_WRITE
from toft.dispatch.scrubbing import holds_mark, lost_keys
from toft.dispatch.wire import fields_from_json

MOST_NAMED = 10  # how many of the files not written an error names
WRITE_STAGED = "storage.write_staged"
# How many files are written in one step. Each part costs two runs of toft's own, some 40 ms, which
# is nothing for a hundred files; what is done of a part is only told once all of it is.
PART = 100
# And how many bytes, each read once for its digest (0.1 s for so many): Ctrl-C waits for a part
PART_BYTES = 128 * 1024 * 1024
_EACH_FILE = ("path", "staged", "source_name")  # what a write says of its file alone
_EVERY_FILE = ("scope", "if_exists", "allow_classification", "classification")


@dataclass(frozen=True)
class Progress:
    """How far sessions that are gone got with a result, for one that goes on with it: what
    each effect they applied gave (`applied`, by its place), which is taken as it is, never
    applied again; and `keep(results)`, which keeps what more of them gave, by place. With
    `give_up` no more are applied (EFFECTS_GIVEN_UP). With `one_by_one` files are not written in
    parts: a session died in the middle of one, and what ends each session is a single file."""

    applied: Mapping[int, ExecutionResult]
    keep: Callable[[Mapping[int, ExecutionResult]], None]
    give_up: bool = False
    one_by_one: bool = False


def apply_result(
    context: HandlerContext,
    ticket: Ticket,
    result: RuntimeResult,
    progress: Progress | None = None,
) -> Outcome:
    """The call's outcome in main. `context` is the executor module's context: effects are
    applied with `dispatch_for`, as the module that asked for them. `progress`: a job's that
    a session finishes, main gone."""
    ran = result.outcome
    if result.ticket_id != ticket.ticket_id or (ran.run_id, ran.operation) != (
        ticket.run_id,
        ticket.operation,
    ):
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "TICKET_MISMATCH",
            f"a runtime result for another call arrived for ticket {ticket.ticket_id} "
            f"({ticket.operation})",
            "Main accepts one result per ticket, for that ticket's own call, and applies "
            "nothing from another. Run the call again; if it repeats, the runtime is not "
            "running toft's worker as it should.",
        )
    notes = context.dispatcher.record_imported(context, ticket.run_id, result.child_runs)
    warnings, errors = [*ran.warnings, *notes], list(ran.errors)
    reports: list[dict[str, Any]] = []
    written: list[tuple[Mapping[str, Any], Mapping[str, Any]]] = []  # each file's write
    artifacts = list(ran.artifacts)
    grants = Grants.from_ticket(ticket)
    effects = [_planned(context, grants, effect) for effect in result.effects]
    context.mark_names(*_file_names(effects))
    status = ran.status
    results: list[ExecutionResult] = []
    given = _each(context, grants, effects, progress, results)  # applied as they are asked for
    with _telling_what_is_there(results, ticket.run_id):
        for place, (effect, res) in enumerate(zip(effects, given, strict=False)):
            warnings += res.warnings
            errors += res.errors
            if res.status is not Status.FAILED:  # applied, at least in part
                reports.append(dict(res.report))
                if effect.call.operation == FOLDER_WRITE:
                    written.append((effect.call.params, res.report))
                artifacts += [a for a in res.artifacts if a not in artifacts]
            if res.status is Status.SUCCESS:
                continue
            status = Status.FAILED if ran.status is Status.FAILED else Status.PARTIAL
            skipped = len(effects) - place - 1
            if skipped:
                warnings.append(
                    Issue(
                        "EFFECTS_SKIPPED",
                        f"{skipped} later effect(s) of this call were not applied",
                        "Effects apply in order and stop at the first that does not fully "
                        "succeed, since the next may depend on it: fix its errors, then run the "
                        "call again.",
                    )
                )
            break
    report = dict(ran.report)
    if effects:
        report["effects"] = reports
    if written:
        report["files"] = [*report.get("files", ()), *download_report(written)]
    return Outcome(
        status=status,
        report=report,
        warnings=tuple(warnings),
        errors=tuple(errors),
        metrics=ran.metrics,
        classification=ran.classification,
        artifacts=tuple(artifacts),
    )


def _planned(context: HandlerContext, grants: Grants, effect: Effect) -> Effect:
    """`effect` with each param the runtime scrubbed as main planned it. Such a one holds a secret,
    which main may not know of: run history then keeps none of that text here, either."""
    call = grants.as_planned(effect)
    for name, value in call.params.items():
        sent = effect.call.params.get(name, value)
        if value != sent:
            for text in texts_of(value) | lost_keys(sent, value):
                context.mark_secret(text)
    return replace(effect, call=call)


def _file_names(effects: Sequence[Effect]) -> list[str]:
    """Where each file is written and where it is staged, in which the runtime left main's own
    words (`Grants.own_words`), whatever value stands in them."""
    writes = [e.call.params for e in effects if e.call.operation == FOLDER_WRITE]
    texts = [params.get(name) for params in writes for name in ("path", "staged")]
    return [text for text in texts if isinstance(text, str)]


def _refuse_scrubbed_file(context: HandlerContext, call: Call) -> None:
    """VALUE_IN_FILE_NAME for a file whose name only the job knew and a secret of the call stood
    in: the runtime took it out, and by what is left main can't tell the file from another. What
    is left is said to the person alone: beside `to_name`, history would say which value it was."""
    if call.operation != FOLDER_WRITE:
        return
    path, staged = str(call.params.get("path")), str(call.params.get("staged"))
    if holds_mark(path):
        context.mark_secret(path)
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "VALUE_IN_FILE_NAME",
            f"the file `{path}` is made and is not kept: a value the call was given, or a secret "
            f"it used, stands in its name, which only the job knew ({REDACTED} is in its place "
            "here)",
            "Name the file yourself, in a call that brings it alone: --to-name orders.csv "
            "(to_name='orders.csv'), with no {name} or {stem} in it. If the call did so, report "
            "it: the plugin's plan knew the name and did not say so.",
        )
    if holds_mark(staged):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "VALUE_IN_FILE_NAME",
            f"the file `{path}` is made and is not kept: a value the call was given, or a secret "
            "it used, stands in the name it had before it was moved into its scope",
            "Run the call again. If it repeats, the plugin names that file after what it reads: "
            "report it, as `Delivery.staging()` gives it a name that holds nothing of that.",
        )


def _given_up(effects: Sequence[Effect]) -> HandlerError:
    """EFFECTS_GIVEN_UP for the effects no session applied, naming the files they move."""
    named = [f"{e.call.params.get('scope')}:{name}" for e in effects for name in _moves(e)]
    shown = ", ".join(named[:MOST_NAMED])
    more = f" and {len(named) - MOST_NAMED} more" if len(named) > MOST_NAMED else ""
    return HandlerError(
        ErrorCategory.EXTERNAL,
        "EFFECTS_GIVEN_UP",
        f"{len(effects)} write(s) of this job were given up, as each session that began the next "
        f"one ended before it was done" + (f". Not finished: {shown}{more}" if named else ""),
        "What was written is in the call's `files`. Run the call again for the rest: with "
        "if_exists='overwrite' if it had that, else with 'skip', which keeps what is there. If a "
        "session ends again as it finishes the job, report it as a toft bug.",
    )


def _moves(effect: Effect) -> list[str]:
    """The files `effect` moves into its scope, each by its path there."""
    params = effect.call.params
    if effect.call.operation == FOLDER_WRITE:
        return [str(params.get("path"))]
    folder = f"{params['dir']}/" if params.get("dir") else ""
    return [f"{folder}{n}" for n in params.get("names", ())] if "staged" in params else []


@contextlib.contextmanager
def _telling_what_is_there(results: Sequence[ExecutionResult], run_id: str) -> Iterator[None]:
    """When Ctrl-C ends the block, say how many files are there by then, by the `results`: a call
    that was stopped has no result to say so."""
    try:
        yield
    except Exception:
        raise
    except BaseException as stop:
        there = sum(
            res.operation == FOLDER_WRITE
            and res.status is Status.SUCCESS
            and res.report["action"] != "skipped"
            for res in results
        )
        if there:
            say_committed(stop, files=there)
            by = "Ctrl-C was answered" if isinstance(stop, KeyboardInterrupt) else "it was stopped"
            were = "1 file was" if there == 1 else f"{there:,} files were"
            said = f"{were} written before {by}. Which: toft runs show {run_id}"
            print(said, file=sys.stderr, flush=True)
        raise


def _each(
    context: HandlerContext,
    grants: Grants,
    effects: Sequence[Effect],
    progress: Progress | None,
    done: list[ExecutionResult],
) -> Iterator[ExecutionResult]:
    """What each effect gives, in order, and all of it in `done`; nothing after one that does not
    fully succeed is applied, if no more is asked for then. What was just applied is kept before it
    is told. A Ctrl-C waits for the end of a part, which is under a second: the part is one run, and
    half of one could not say which of its files are there."""

    def apply(place: int, part: Sequence[Effect], before: ExecutionResult | None) -> None:
        if len(part) > 1:
            results = _write_part(context, grants, part)
        else:
            results = [_apply(context, grants, part[0], before)]
        done.extend(results)
        if progress and before is None:
            progress.keep(dict(enumerate(results, place)))

    place = 0
    while place < len(effects):
        before = progress.applied.get(place) if progress else None
        if progress and progress.give_up and before is None:
            yield failed_result(effects[place].call.operation, _given_up(effects[place:]))
            return
        part = [effects[place]]
        if before is None and not (progress and progress.one_by_one):
            part = _part(grants, effects[place : place + PART])
        (unbroken(apply) if len(part) > 1 else apply)(place, part, before)
        yield from done[place:]
        place = len(done)


def _part(grants: Grants, effects: Sequence[Effect]) -> list[Effect]:
    """The first of `effects` and the ones right after it that one `storage.write_staged` can
    write: staged files into one scope, by the same rules, for the same module, `PART_BYTES` at
    most."""
    part: list[Effect] = []
    size = 0
    for effect in effects:
        params = effect.call.params
        size += grants.staged_size(effect.call)
        if (
            effect.call.operation != FOLDER_WRITE
            or effect.value_file is not None
            or not isinstance(params.get("staged"), str)
            or params.get("dry_run")
            or (part and (size > PART_BYTES or _alike(effect) != _alike(part[0])))
        ):
            break
        part.append(effect)
    return part or list(effects[:1])


def _alike(effect: Effect) -> tuple[str, dict[str, Any]]:
    """What the files of one part have in common."""
    params = effect.call.params
    return effect.call.module, {k: v for k, v in params.items() if k not in _EACH_FILE}


def _write_part(
    context: HandlerContext, grants: Grants, part: Sequence[Effect]
) -> list[ExecutionResult]:
    """What each file's write of `part` gives, up to the first that fails. One that may not be
    written ends the part before it, and is refused as the first of the next."""
    calls: list[Call] = []
    for effect in part:
        try:
            _refuse_scrubbed_file(context, effect.call)
            grants.use(effect.call)
        except HandlerError as exc:  # refused before it ran: nothing recorded
            if not calls:
                return [failed_result(FOLDER_WRITE, exc)]
            break
        calls.append(effect.call)
    first = calls[0].params
    given = {name: first[name] for name in _EVERY_FILE if name in first}
    try:
        cls = context.dispatcher.handler_for(WRITE_STAGED)
        params = fields_from_json(
            cls.params_cls,
            {
                **given,
                "paths": [call.params["path"] for call in calls],
                "staged": [call.params["staged"] for call in calls],
                "source_names": [call.params.get("source_name") for call in calls],
            },
        )
    except HandlerError as exc:
        return [failed_result(FOLDER_WRITE, exc)]
    res = context.dispatch_for(calls[0].module, WRITE_STAGED, check=False, **params)
    reports = () if res.status is Status.FAILED else res.report["files"]
    written = [
        replace(res, operation=FOLDER_WRITE, status=Status.SUCCESS, report=report, errors=(),
                warnings=() if n else res.warnings)
        for n, report in enumerate(reports)
    ]  # fmt: skip
    if res.status is Status.SUCCESS:
        return written
    said = () if written else res.warnings
    failed = replace(res, operation=FOLDER_WRITE, status=Status.FAILED, report={}, warnings=said)
    return [*written, failed]


def _apply(
    context: HandlerContext, grants: Grants, effect: Effect, before: ExecutionResult | None = None
) -> ExecutionResult:
    """One effect's result, applied only if the ticket deferred it and the grant is not used
    yet; a refusal is a failed result naming the effect's operation. `before`: what it gave
    when a session that is gone applied it."""
    call = effect.call
    try:
        _refuse_scrubbed_file(context, call)
        grant = grants.use(call)
        if before is not None:
            return before
        if effect.value_file is not None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "VALUE_NOT_DEFERRABLE",
                f"the {call.operation} effect carries a value file, which main does not apply",
                "Write the data into the call's temp folder and pass its path as `staged` "
                "(or `from_file`).",
            )
        cls = context.dispatcher.handler_for(call.operation)
        params = fields_from_json(cls.params_cls, {**call.params, **grant.ids})
    except HandlerError as exc:  # refused before it ran: nothing recorded
        return failed_result(call.operation, exc)
    return context.dispatch_for(call.module, call.operation, check=False, **params)
