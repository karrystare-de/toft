"""A call made again: `runs.rerun`, from what history kept of a run, and (`toft.runs.presets`)
`runs.preset_run`, from what a preset keeps.

**The call is the operation's own.** It is made through the Dispatcher, so its tier, its level
and its refusals hold as for one typed by hand (S1 in an archived tenant is TENANT_ARCHIVED), and
its result is what the caller gets. It is the call of whoever asked for it
(`dispatch_as_called`): the owner's when the owner did, so `artifacts tag` can be undone and a
folder of the owner's goes to the trash; a module's when a module's operation did. In history it
is no child: `runs.rerun` leaves no run itself, so the new run stands where the first one does,
and `@last-run` names it.

**It is the call it was, or it is refused.** `refuse_operation` and `Again.call` refuse what
would be another one: an operation or a param that is gone, a param history did not keep whole
(MISSING_PARAMS, to be given again), rows only code can give. Nothing is guessed.

**It asks what the operation asks first** (`toft.dispatch.asked_first`). Whoever makes a call
again types a run's id or a preset's name, not `storage delete`: a terminal shows what is lost
and asks, and anywhere else it is CONFIRM_REQUIRED until `confirm` says yes. A confirmation the
first call had (its own `confirm`) was for that call, and is not carried over."""

from __future__ import annotations

import dataclasses
import json
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, NoReturn

from toft.contracts import ExecutionResult, Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.kept import (
    CONFIRM,
    Dropped,
    Kept,
    Why,
    as_text,
    marks,
    read_back,
    with_words,
)
from toft.core.params import Params, day_fields, describe, parse, secret_values
from toft.core.personal import PERSONAL
from toft.core.redact import Scrubber
from toft.core.terminal import ask, interactive
from toft.dispatch import (
    SHORTCUT_WORDS,
    Handler,
    HandlerContext,
    ModuleSpec,
    OperationInfo,
    Outcome,
    Request,
    Returns,
    asked_first,
    operation_named,
)
from toft.runs.catalog import MAKING, RUNNING, MadeAgain, RunCatalog, RunRow, status_of
from toft.runs.reading import Report, RunParams, find

REFUSED = "RERUN_REFUSED"
RERUN = "runs.rerun"
PRESET_RUN = "runs.preset_run"
KEPT = "runs.kept"
MAKES_AGAIN = (RERUN, PRESET_RUN)  # a call of either is another call: neither is made again


@dataclass(frozen=True, kw_only=True)
class Source:
    """What a call is made again from. `record`: its params as history keeps them, and `other`,
    those of them that held a value JSON has no type for. `what` names it in a message
    (`run 01M...`), `again` is the command that makes it, and `mend`, of a preset, the one that
    saves it as it should be now."""

    operation: str
    record: Mapping[str, Any]
    what: str
    again: str
    mend: str | None = None
    other: tuple[str, ...] = ()


def refused(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.UNSUPPORTED, REFUSED, message, hint)


def refuse_operation(
    context: HandlerContext, operation: str, what: str, *, cursor: bool = False
) -> OperationInfo:
    """What `operation` declares, which `what` would call, once nothing refuses to make its
    call again: it is there, a person can call it in a tenant, it takes no rows and leaves no
    cursor open (`cursor`: that one may)."""
    try:
        info = operation_named(context, operation)
    except HandlerError as exc:
        raise HandlerError(exc.category, exc.code, f"{what}: {exc.message}", exc.hint) from None
    group, _, verb = operation.partition(".")
    if info.hidden or info.child_only:
        raise refused(
            f"{what} calls {operation}, which only toft calls",
            f"See what can be called: toft {group} --help",
        )
    if not info.needs_tenant:
        raise refused(
            f"{what} calls {operation}, which runs in no tenant, and a call is made again in one",
            f"Make the call itself: toft {group} {verb}",
        )
    if operation in MAKES_AGAIN:
        raise refused(
            f"{what} calls {operation}, which makes another call again",
            "Take the call itself: the operation that one runs, with its params.",
        )
    if info.returns is Returns.CURSOR and not cursor:
        raise refused(
            f"{what} calls {operation}, whose cursor only its own caller reads and closes",
            f"Open one yourself: s.{group}.{verb}(...), or toft {group} {verb} in a terminal; "
            f"or read every row with {group}.fetch_all.",
        )
    if info.value_required is not None:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "VALUE_REQUIRED",
            f"{what} calls {operation}, which needs a value, and toft keeps none",
            info.value_required,
        )
    return info


def kept_params(info: OperationInfo, source: Source) -> Kept:
    """What the record gives of the operation's params now; a refusal for a record that is no
    whole call: one that was too long to keep, one with a param the operation lost, one that
    only another operation could make."""
    kept = read_back(info.params_cls, source.record)
    if kept is None:
        raise not_kept(source.what, source.operation)
    if kept.inner:
        raise refused(
            f"{source.what} was given {_named(kept.inner)}, which only another operation gives",
            "Run that operation again.",
        )
    if kept.gone:
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "PARAMS_CHANGED",
            f"{source.what} was given {_named(kept.gone)}, which {source.operation} no longer "
            "takes",
            f"See what it takes now: {command_of(source.operation)} --help, and "
            + (f"save the preset again: {source.mend}" if source.mend else "make the call itself."),
        )
    return kept


def not_kept(what: str, operation: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "PARAMS_NOT_KEPT",
        f"the params of {what} are too long for run history to keep",
        f"Make the call itself: {command_of(operation)}",
    )


def asks_for(kept: Kept) -> list[Report]:
    """The params to give again, each with why and what is left of it."""
    return [{"field": n, "why": str(d.why), "kept": d.kept} for n, d in kept.dropped.items()]


def command_of(operation: str) -> str:
    return f"toft {operation.replace('.', ' ', 1)}"


def _named(names: Iterable[str]) -> str:
    return ", ".join(f"`{name}`" for name in names)


def call_params(of: str) -> Any:
    """The field of the call's own params, to give again or to change; `of`: the field that
    says which call."""
    return field(
        default_factory=dict,
        metadata={
            "help": "Params of the call to give again or to change: KEY=VALUE (repeat the "
            "flag) or one JSON object (in Python: by name).",
            "names_only": True,  # they hold what history drops
            "params_of": of,
            "kept_by": KEPT,
        },
    )


@dataclass(frozen=True, kw_only=True)
class AgainParams(Params):
    """What both take beside what they make again and its params (`call_params`)."""

    params: Mapping[str, Any]
    confirm: bool = field(
        default=False,
        metadata={
            "help": "Yes to what the call deletes, stops or replaces: a terminal asks "
            "otherwise, and anywhere else it is refused."
        },
    )


class Again(Handler):
    """Base of what makes a call again."""

    module = "runs"
    # the call it makes carries its operation's own tier: child dispatch checks it
    safety_tier = "S0"
    recorded = False  # the call itself is the run
    returns = Returns.PREVIEW  # the call's report, and its rows when it returns any

    def call(
        self,
        source: Source,
        p: AgainParams,
        says: Report,
        *,
        rerun_of: str | None = None,
        preset: str | None = None,
    ) -> Outcome:
        """Make the call of `source` with what `p` gives, and give its result as the result,
        its report after what `says` whose call it is. Its run is kept as one that repeats the
        run `rerun_of`, or as one of the `preset` with that artifact."""
        info = refuse_operation(self.context, source.operation, source.what)
        kept = kept_params(info, source)
        given = with_words(info.params_cls, kept.held, self._meant(info, p.params))
        marked: dict[str, Dropped | None] = dict.fromkeys(marks(info.params_cls, given))
        missing = {n: d for n, d in kept.dropped.items() if n not in given or n in marked}
        if missing or marked:
            raise _missing(source, {**marked, **missing})
        raw = {**kept.params, **given}
        if p.confirm and any(
            f.name == CONFIRM and f.type is bool for f in describe(info.params_cls)
        ):
            raw.setdefault(CONFIRM, True)
        params = parse(info.params_cls, raw)
        for secret in secret_values(params):
            self.context.mark_secret(secret)
        if not (p.confirm or given.get(CONFIRM) is True):
            self._confirmed(source, asked_first(info, params))
        days = set(day_fields(info.params_cls).values())
        making = MadeAgain(source.operation, rerun_of, preset)
        token = MAKING.set(making)
        try:
            done = self.context.dispatch_as_called(
                source.operation, check=False, kept_days=days - given.keys(), **raw
            )
        finally:
            MAKING.reset(token)
        return _outcome(
            info,
            done,
            params,
            {**says, "ran": info.name, "new_run": making.run_id, **dry(raw)},
            [
                *([_added(source, kept.added)] if kept.added else []),
                *told_as_text(info, [n for n in source.other if n not in given], source.what),
            ],
        )

    def _meant(self, info: OperationInfo, given: Mapping[str, Any]) -> dict[str, Any]:
        """`given` with each shortcut word (`@last`, `@last-run`) as the name it stands for, as
        in the operation's own call: the session fills in only the params it knows."""
        out = dict(given)
        specs: list[ModuleSpec] = self.context.dispatcher.modules()

        def meant(word: Any, complete: str) -> Any:
            if not isinstance(word, str) or word not in SHORTCUT_WORDS:
                return word
            filled = next((s.shortcuts[word] for s in specs if word in s.shortcuts), None)
            if filled is None or complete not in filled.types:
                return word
            return filled.find(self.context.dispatch, complete)

        for f in describe(info.params_cls):
            if not f.complete or f.name not in given:
                continue
            value = given[f.name]
            many = isinstance(value, list | tuple)
            out[f.name] = (
                [meant(v, f.complete) for v in value] if many else meant(value, f.complete)
            )
        return out

    def _confirmed(self, source: Source, lost: list[str]) -> None:
        """Ask for what the call loses: at a terminal, or refused with how to say yes."""
        if not lost:
            return
        if not interactive():
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "CONFIRM_REQUIRED",
                f"{source.what} calls {source.operation}. {' '.join(lost)}",
                f"If you want that: {source.again} --confirm (confirm=True in Python). A "
                "terminal asks.",
            )
        print(f"{source.what} calls {source.operation}.", *lost, sep="\n  ", file=sys.stderr)
        if ask("Run it? [y/N] ").strip().lower() not in ("y", "yes"):
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "NOT_CONFIRMED",
                f"{source.operation} was not confirmed",
                "Nothing ran. Answer y to run it.",
            )


def _missing(source: Source, dropped: Mapping[str, Dropped | None]) -> HandlerError:
    """MISSING_PARAMS, naming each param to give again and why; never what one held."""
    why = "; ".join(
        f"`{name}`" + (f" ({d.why})" if d is not None else " (it holds a mark of what was hidden)")
        for name, d in dropped.items()
    )
    example = ", ".join(f"{name}=..." for name in dropped)
    days = [name for name, d in dropped.items() if d is not None and d.why is Why.DAY]
    day = "".join(f" The day it was of: --{name.replace('_', '-')} 2026-12-24." for name in days)
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "MISSING_PARAMS",
        f"{source.what} has to be given again: {why}",
        f"Give each: `{source.again}` asks for them in a terminal, and takes "
        f"{command_of(source.operation)}'s own flags; in Python, by name or as params "
        f"({example}).{day}",
    )


def dry(params: Mapping[str, Any]) -> Report:
    """What a report says of a call that is a dry run: a call made again does no more than the
    first one did, and nobody would know it from "success"."""
    return {"dry_run": True} if params.get("dry_run") is True else {}


def told_as_text(info: OperationInfo, names: Iterable[str], what: str) -> list[Issue]:
    """A warning when params of `names` held a value JSON has no type for: its text is given."""
    if not (changed := as_text(info.params_cls, names)):
        return []
    message = (
        f"{_named(changed)} of {what} held a value that JSON has no type for (a date, say): it is "
        "kept as its text, and that text is what the call is given again"
    )
    hint = "When the operation needs the value itself, give the param again in Python."
    return [Issue("PARAM_AS_TEXT", message, hint)]


def _added(source: Source, names: Iterable[str]) -> Issue:
    return Issue(
        "PARAMS_ADDED",
        f"{source.operation} has gained {_named(names)} since {source.what}: the default is used",
        "Give another value as any param of the call.",
    )


def _outcome(
    info: OperationInfo,
    done: ExecutionResult,
    params: Params,
    says: Report,
    warnings: list[Issue],
) -> Outcome:
    """The call's result as its caller's, with the hints it would have had made by hand (the new
    run is no child, and the report names it). A secret given again that one of its issues
    quotes is hidden, as it is in the run's record."""
    scrub = Scrubber(secret_values(params)).scrub

    def hidden(issue: Issue) -> Issue:
        hint = scrub(issue.hint) if issue.hint else issue.hint
        return dataclasses.replace(issue, message=scrub(issue.message), hint=hint)

    return Outcome(
        status=done.status,
        report={**done.own_report(), **says},
        # what only another module may use (a scope's path) goes with no report
        value=done.value if info.returns is not Returns.REPORT else None,
        warnings=(*warnings, *map(hidden, done.warnings)),
        errors=tuple(map(hidden, done.errors)),
        metrics=done.metrics,
        classification=done.classification,
        artifacts=done.artifacts,
    )


# -- a re-run --------------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class RerunParams(AgainParams, RunParams):  # RUN_ID first: the last base leads
    params: Mapping[str, Any] = call_params("run_id")


class Rerun(Again):
    """Make a run's call again, as a new run: the params history kept, and yours for the rest.

    A terminal asks for what history dropped (a secret typed hidden) and before a call that
    deletes, stops or replaces something. The operation's own flags go after RUN_ID, to give
    a param again or to change one: toft runs rerun @last-run --name x"""

    name = RERUN
    params_cls = RerunParams

    def on_handle(self, request: Request) -> Outcome:
        p: RerunParams = request.params
        row = found_run(self.context, p.run_id)
        source = source_of(row)
        refuse_run(self.context, row)
        return self.call(source, p, {"rerun_of": row.id}, rerun_of=row.id)


def found_run(context: HandlerContext, run_id: str) -> RunRow:
    tenant = context.tenant
    cat = RunCatalog.existing(tenant)
    elsewhere = tenant is not None and tenant.read_only
    if cat is None:
        _nothing(run_id, elsewhere)
    with cat:
        return find(cat, run_id, elsewhere=elsewhere)


def _nothing(run_id: str, elsewhere: bool) -> NoReturn:
    find(None, run_id, elsewhere=elsewhere)
    raise AssertionError("find raises without a catalog")


def source_of(row: RunRow) -> Source:
    return Source(
        operation=row.operation,
        record=json.loads(row.params_json),
        what=f"run {row.id}",
        again=f"toft runs rerun {row.id}",
        other=tuple(json.loads(row.other_types_json or "[]")),
    )


def refuse_run(context: HandlerContext, row: RunRow) -> None:
    """Refuse a run whose call can't be made again here: one that still runs, a part of another
    run, one made at another level or in another environment."""
    if status_of(row) == RUNNING:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "RUN_STILL_RUNNING",
            f"run {row.id} ({row.operation}) is still running",
            f"Wait for it to end (toft runs log {row.id} shows how it goes), or stop it: "
            f"toft runs cancel {row.id}",
        )
    if row.parent_run_id is not None:
        raise refused(
            f"run {row.id} ({row.operation}) was a part of run {row.parent_run_id}, which gave "
            "it what it needed",
            f"Run the whole again: toft runs rerun {row.parent_run_id}",
        )
    refuse_elsewhere(context, row)


def refuse_elsewhere(context: HandlerContext, row: RunRow, *, to_save: bool = False) -> None:
    """Refuse a run made at another level or in another environment: here it would be another
    call. `to_save`: for a preset of it, which keeps neither, so it runs where it is run."""
    tenant = context.tenant
    assert tenant is not None  # run history belongs to a tenant
    if row.level == PERSONAL != tenant.name:
        group, _, verb = row.operation.partition(".")
        here = "a preset of it here" if to_save else "this call"
        raise refused(
            f"run {row.id} ran {row.operation} at personal, and {here} would run it in "
            f"{tenant.name}",
            f"Save it there: toft --tenant {PERSONAL} runs preset_save NAME {row.operation} ..."
            if to_save
            else f"Call it there: s.personal.{group}.{verb}(...)",
        )
    if row.environment == tenant.environment:
        return
    was, now = (
        f"the environment `{e}`" if e else "no environment"
        for e in (row.environment, tenant.environment)
    )
    there = f"--environment {row.environment} " if row.environment else ""
    without = "" if there else " in a terminal without TOFT_ENVIRONMENT"
    if to_save:
        raise refused(
            f"run {row.id} ran in {was}, and this session is in {now}: a preset keeps no "
            "environment, and runs in that of the session that runs it",
            f"Save it there, and run it there: toft --tenant {tenant.name} {there}runs "
            f"preset_save NAME {row.operation} ...{without}",
        )
    raise refused(
        f"run {row.id} ran in {was}, and this session is in {now}",
        f"Run it again there: toft {there}runs rerun {row.id}{without}",
    )
