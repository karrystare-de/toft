"""Presets: a call kept under a name, to be made again (`toft.runs.again`) as it was saved or
with other params.

**Two places.** A preset's name, status, description and tags are its artifact's (type
`preset`, `toft.dispatch.named`), so a tag, an archive or `@last` is the artifacts module's
own; its operation and its params are a row of the runs catalog, under the artifact's id. A save
finds the artifact or registers it, then writes the row, and last says what it is for: a save
that stops after the first step leaves a name with no call, which a listing says and the next
save of that name completes (`toft.dispatch.named` says why it is not taken back).

**A preset keeps what run history keeps** (`toft.core.params.sanitize`), so it holds no secret
and no bound value: a param history would drop is asked for each time the preset runs. That
goes for a mark too (`<redacted>`), so the params `runs show` gives can be saved as they are.
Its name and its description are the owner's words, which the artifacts catalog keeps: one that
holds a value the call hides is refused.

**Levels.** From a tenant, `personal:NAME` is one of personal's: listed and shown, never
changed, and run only as the tenant's own copy."""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import cache
from typing import Any, Literal, cast

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.kept import (
    CONFIRM,
    TODAY,
    Kept,
    given_again,
    left_out,
    marks,
    of_no_day,
    other_types,
)
from toft.core.params import (
    Params,
    Problem,
    parse,
    parse_part,
    problems_in,
    sanitize,
    secret_values,
)
from toft.core.personal import (
    PERSONAL,
    LevelName,
    from_tenant,
    level_catalog,
    level_name,
    read_levels,
    refuse_change,
)
from toft.core.redact import Scrubber
from toft.core.tenant import TenantContext
from toft.dispatch import Handler, HandlerContext, OperationInfo, Outcome, Request
from toft.dispatch.asking import operation_named
from toft.dispatch.given_names import named_by
from toft.dispatch.named import NamedArtifact, NamedArtifacts
from toft.dispatch.profiles import NamesProfile, Naming, Unread
from toft.runs.again import (
    KEPT,
    PRESET_RUN,
    Again,
    AgainParams,
    Source,
    asks_for,
    call_params,
    dry,
    found_run,
    kept_params,
    not_kept,
    refuse_elsewhere,
    refuse_operation,
    refuse_run,
    source_of,
    told_as_text,
)
from toft.runs.catalog import (
    MAX_JSON_BYTES,
    PresetRow,
    RunCatalog,
    RunRow,
    process_runs,
    status_of,
)
from toft.runs.listing import about
from toft.runs.reading import Report, invalid

ARTIFACT_TYPE = "preset"  # also the `complete` type of a preset's name
NOT_FOUND = "PRESET_NOT_FOUND"
EXISTS = "PRESET_EXISTS"
CHANGED = "PRESET_CHANGED"
LIST = "toft runs presets"
# opens personal's catalog where it can be written, which brings it up to date
UPGRADE = f"toft --tenant {PERSONAL} runs presets"
OWN_NAME_HELP = (
    "The preset's name: lower-case letters, digits, `_`, `.` and `-` (`daily-load`), or @last."
)
NAME_HELP = f"{OWN_NAME_HELP} From a tenant, personal:NAME is one of personal's, to read."


@dataclass(frozen=True, kw_only=True)
class NameParams(Params):
    name: str = field(metadata={"help": NAME_HELP, "positional": True, "complete": ARTIFACT_TYPE})


@dataclass(frozen=True, kw_only=True)
class PresetSaveParams(NameParams):
    # its report keeps it, once nothing the call hides is in it
    name: str = field(
        metadata={
            "help": OWN_NAME_HELP,
            "positional": True,
            "complete": ARTIFACT_TYPE,
            "unrecorded": True,
        }
    )
    operation: str = field(
        metadata={
            "help": "The operation it calls, e.g. storage.search.",
            "positional": True,
            "complete": "operation",
        }
    )
    params: Mapping[str, Any] = field(
        default_factory=dict,
        metadata={
            "help": "The call's params, as the operation takes them: its own flags after "
            "OPERATION in the CLI.",
            "names_only": True,  # they may hold what history drops
            "params_of": "operation",
            "for_later": True,
        },
    )
    description: str | None = field(
        default=None,
        metadata={
            "help": "What it is for, replacing what it says (default: kept; '' clears it).",
            "unrecorded": True,
        },
    )
    if_exists: Literal["fail", "overwrite"] = field(
        default="fail",
        metadata={
            "help": "When the name is taken: fail, or overwrite the call the preset makes.",
            "asks_first": {
                "overwrite": "The call the preset of that name makes now is replaced, and toft "
                "keeps no copy of it."
            },
        },
    )
    dry_run: bool = field(
        default=False,
        metadata={"help": "Only say whether it would be saved, and what it asks."},
    )


@dataclass(frozen=True, kw_only=True)
class PresetRunParams(AgainParams, NameParams):
    name: str = field(
        metadata={"help": OWN_NAME_HELP, "positional": True, "complete": ARTIFACT_TYPE}
    )
    params: Mapping[str, Any] = call_params("name")
    saved_at: str | None = field(
        default=None,
        metadata={
            "help": "Run it only as it was saved then (`saved_at` of toft runs preset_show): "
            "refused when it was saved again since."
        },
    )


@dataclass(frozen=True, kw_only=True)
class PresetAt:
    """A preset as its level has it: its artifact, and the call it makes (None: its save has
    not finished)."""

    artifact: NamedArtifact
    row: PresetRow | None
    last: RunRow | None = None  # its newest run here, in a list

    @property
    def params(self) -> Report | None:
        return None if self.row is None else json.loads(self.row.params_json)

    @property
    def source(self) -> Source:
        name = self.artifact.name.shown
        assert self.row is not None
        return Source(
            operation=self.row.operation,
            record=self.params or {},
            what=f"the preset `{name}`",
            again=f"toft runs preset_run {name}",
            mend=f"{self.at_its_level} preset_save --if-exists overwrite "
            f"{self.artifact.name.name} {self.row.operation} ...",
        )

    @property
    def at_its_level(self) -> str:
        """What a command of the runs module on it begins with, where it may be changed."""
        return f"toft {f'--tenant {PERSONAL} ' if self.artifact.name.personal else ''}runs"


class Presets:
    """The presets a handler reaches from its call's level (see the module)."""

    def __init__(self, context: HandlerContext, *, quiet: bool = True) -> None:
        """`quiet`: the reads it makes leave no run, for an operation that leaves none."""
        self.context = context
        self.tenant = cast(TenantContext, context.tenant)  # every operation here needs one
        self.named = NamedArtifacts(context, ARTIFACT_TYPE, NOT_FOUND, LIST, quiet=quiet)

    def name(self, text: str) -> LevelName:
        return level_name(text, "the preset's name", from_tenant=self.named.from_tenant)

    def levels(self, warnings: list[Issue]) -> Iterator[PresetAt]:
        """Each level's presets by name: the call's own, then, from a tenant, personal's. One
        that can't be read is left out, with a warning."""
        for level in read_levels(RunCatalog, self.tenant, UPGRADE, "presets"):
            if why := level.left_out:
                warnings.append(Issue.from_error(why))
                continue
            artifacts, left_out = self.named.every(personal=level.personal)
            warnings.extend(left_out)
            rows = level.catalog.presets() if level.catalog is not None else {}
            # personal's runs are read at personal
            own = level.catalog if not level.personal else None
            last = own.last_of_presets() if own is not None else {}
            for one in sorted(artifacts, key=lambda a: a.name.name):
                yield PresetAt(artifact=one, row=rows.get(one.id), last=last.get(one.id))

    def at(self, name: LevelName) -> PresetAt:
        """The preset `name`; PRESET_NOT_FOUND, with the closest name, for one there is not and
        for one whose save has not finished."""
        found = self.named.found(name)
        catalog = level_catalog(RunCatalog, self.tenant, UPGRADE, personal=found.name.personal)
        row = None
        if catalog is not None:
            with catalog:
                row = catalog.preset(found.id)
        if row is None:
            issue = unfinished(found)
            raise self.named.not_found(issue.message, issue.hint or "")
        return PresetAt(artifact=found, row=row)

    def save(
        self, name: LevelName, call: Call, description: str | None, replace: bool
    ) -> tuple[str, tuple[Issue, ...]]:
        """Keep `call` as the preset `name`: its artifact's id, and why its description was not
        changed, if so. What refuses the save is found before the call is replaced; what can
        fail after it, the description, is a warning."""
        with (
            RunCatalog.for_tenant(self.tenant) as catalog,
            self.named.for_save(name, description) as held,
        ):
            row = PresetRow(
                id=held.id, operation=call.operation, params_json=call.params_json,
                saved_at=stamp(datetime.now(UTC)),
            )  # fmt: skip
            kept = catalog.save_preset(row, replace=replace)
        if not kept:  # after the block, whose hint is for a name no save has completed
            raise exists(name, call.operation)
        return held.id, self.named.describe(held, description)

    def look(
        self, name: LevelName, call: Call, description: str | None, replace: bool
    ) -> str | None:
        """The id of the preset `name` that `save` would keep the call as, None for a new one; or
        its refusal. Nothing is kept, and no name is registered."""
        found = self.named.look(name, description)
        if found is None:
            return None
        catalog = level_catalog(RunCatalog, self.tenant, UPGRADE, personal=False)
        if catalog is not None and not replace:
            with catalog:
                if catalog.preset(found.id) is not None:
                    raise exists(name, call.operation)
        return found.id


def exists(name: LevelName, operation: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        EXISTS,
        f"there is a preset `{name.shown}` here already",
        "Pick another name, or replace the call it makes (toft runs preset_save --if-exists "
        f"overwrite {name.shown} {operation} ...). See it: toft runs preset_show {name.shown}",
    )


def unfinished(found: NamedArtifact) -> Issue:
    """A preset with a name and no call: its save has not finished."""
    return Issue(
        NOT_FOUND,
        f"the preset `{found.name.shown}` has no call to make: its save has not finished",
        f"Save it again as {found.where}, which completes it, or archive it: "
        f"{found.artifacts} set_status {found.id} archived",
    )


# -- the call a preset keeps -----------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class Call:
    """A call as a preset keeps it: its operation, its params as history keeps them, those to
    be given each time, the text of every secret and bound value (`hidden`) and of every value
    left out (`left_out`), and what to say of it (`warnings`)."""

    operation: str
    params_json: str
    asks: tuple[str, ...]
    hidden: frozenset[str]
    left_out: frozenset[str]
    warnings: tuple[Issue, ...]

    @property
    def params(self) -> Report:
        return json.loads(self.params_json)


def call_to_keep(
    info: OperationInfo, given: Mapping[str, Any], what: str, *, once: bool = False
) -> Call:
    """The call of the operation with `given`, refused for what the operation would refuse, but
    for a param that has to be given each time: one with a mark in it, or a required one that
    history never keeps. It is of the day it is made on, but for one that is made `once`: that has
    the day it was given, if it was."""
    marked = marks(info.params_cls, given)
    raw = {name: value for name, value in given.items() if name not in marked}
    lacking = given_again(info.params_cls)
    part = parse_part(info.params_cls, raw, {*marked, *lacking})
    if not marked and all(name in raw for name in lacking):
        parse(info.params_cls, raw)  # what the params say of each other
    hidden = secret_values(part)
    record = {**lacking, **sanitize(part, Scrubber(hidden).scrub), **marked}
    record.pop(CONFIRM, None)
    of_day, record = record, of_no_day(info.params_cls, record, given=once)
    text = json.dumps(record, default=str)
    if len(text.encode("utf-8")) > MAX_JSON_BYTES:
        raise not_kept(what, info.name)
    source = Source(operation=info.name, record=json.loads(text), what=what, again="")
    return Call(
        operation=info.name,
        params_json=text,
        asks=(asks := tuple(kept_params(info, source).dropped)),
        hidden=frozenset(hidden),
        left_out=frozenset(left_out(info.params_cls, part)),
        warnings=(
            *_told(asks),
            *_told_day(n for n in record if record[n] != of_day[n] not in (None, TODAY)),
            *told_as_text(info, [n for n in other_types(record) if n not in asks], what),
        ),
    )


def refuse_left_out(text: str | None, field_name: str, call: Call) -> None:
    """SECRET_IN_TEXT for a name or a description that holds a value of the call that history
    does not keep, in any case, as a name has no capitals: both are kept in the clear, listed and
    shown. (What only looks like a secret is the artifacts module's to refuse.)"""
    if text and Scrubber(v.casefold() for v in call.left_out).holds(text.casefold()):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "SECRET_IN_TEXT",
            f"`{field_name}` holds a value of the call that a preset does not keep, as run "
            "history doesn't: a secret, a bound value, or one of a param that is asked for each "
            "time",
            f"Give a {field_name} without it.",
        )


# -- the operations --------------------------------------------------------------------------------

LINE = {
    "name": str,
    "operation": str,
    "about": str,
    "description": str,
    "tags": list,
    "asks_for": list,
    "wrong": dict,
    "last_status": str,
    "last_run_at": str,
    "last_run": str,
    "saved_at": str,
    "id": str,
}


class PresetSave(Handler):
    """Keep a call under a name, to run it again: an operation and its params.

    What run history drops is not saved and is asked for each time: a secret, bind values. The
    operation's own flags go after OPERATION: toft runs preset_save NAME storage.search --name x"""

    name = "runs.preset_save"
    module = "runs"
    safety_tier = "S1"
    params_cls = PresetSaveParams
    history_keys = ("name", "id", "operation", "asks_for")

    def on_handle(self, request: Request) -> Outcome:
        p: PresetSaveParams = request.params
        presets = Presets(self.context, quiet=False)
        name = presets.name(p.name)
        what = f"the preset `{name.shown}`"
        refuse_change(name.personal, self.name)
        info = refuse_operation(self.context, p.operation, what)
        call = call_to_keep(info, p.params, what)
        for value in call.hidden:
            self.context.mark_secret(value)
        refuse_left_out(p.name, "name", call)
        refuse_left_out(p.description, "description", call)
        replace = p.if_exists == "overwrite"
        if p.dry_run:
            id_, undescribed = presets.look(name, call, p.description, replace), ()
        else:
            id_, undescribed = presets.save(name, call, p.description, replace)
        report = {
            "name": name.name,
            "id": id_,
            "operation": call.operation,
            "asks_for": list(call.asks),
            **dry(call.params),
        }
        if p.dry_run:
            report["dry_run"] = True
        warnings = (*call.warnings, *undescribed)
        kept = () if p.dry_run or id_ is None else (id_,)
        return Outcome(report=report, warnings=warnings, artifacts=kept)


def _told_day(days: Iterable[str]) -> tuple[Issue, ...]:
    return tuple(
        Issue(
            "PRESET_DAY",
            f"`{name}` is not saved: a preset has the day it runs on, and works out each date word "
            "anew",
            f"Give a run of it another day: toft runs preset_run NAME --{name} 2026-12-24",
        )
        for name in days
    )


def _told(asks: Iterable[str]) -> tuple[Issue, ...]:
    asked = ", ".join(f"`{name}`" for name in asks)
    if not asked:
        return ()
    return (
        Issue(
            "PRESET_ASKS",
            f"{asked}: not saved, as run history would not keep it whole; it is asked for each "
            "time the preset runs",
            "Give it with the run, by its flag or by name; a terminal and the console ask.",
        ),
    )


class PresetRun(Again):
    """Run a preset: its call, with the params you give in place of the saved ones.

    A terminal asks for what the preset does not keep (a secret typed hidden) and before a call
    that deletes, stops or replaces something. The operation's own flags go after NAME."""

    name = PRESET_RUN
    params_cls = PresetRunParams

    def on_handle(self, request: Request) -> Outcome:
        p: PresetRunParams = request.params
        at = runnable(self.context, p.name, p.saved_at)
        name, id_ = at.artifact.name.shown, at.artifact.id
        return self.call(at.source, p, {"preset": name}, preset=id_)


def runnable(context: HandlerContext, text: str, saved_at: str | None = None) -> PresetAt:
    """The preset `text` names, one that may run here: PERSONAL_NOT_COPIED for one of
    personal's in a tenant session, through the prefix or through `s.personal`, as a tenant's
    runs use only its own (Copy to use). PRESET_CHANGED for one that was saved again after
    `saved_at`: who saw it then, and said yes to what it does, saw another call."""
    presets = Presets(context)
    name = presets.name(text)
    at = presets.at(name)
    tenant = presets.tenant
    if name.personal or (not from_tenant(tenant) and tenant.read_only):
        raise presets.named.not_copied(name)
    if saved_at is not None and at.row is not None and at.row.saved_at != saved_at:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            CHANGED,
            f"the preset `{name.shown}` was saved again since then, so it may make another call",
            f"See what it calls now, then run that: toft runs preset_show {name.shown} (in the "
            "console, reload the page).",
        )
    return at


class ListPresets(Handler):
    """List the presets by name: the tenant's, then, from a tenant, personal's (personal:NAME)."""

    name = "runs.presets"
    module = "runs"
    safety_tier = "S0"
    reads_only = True
    recorded = False
    tables = {"presets": LINE}

    def on_handle(self, request: Request) -> Outcome:
        warnings: list[Issue] = []
        rows = []
        processes = cache(process_runs)
        for at in Presets(self.context).levels(warnings):
            if at.row is None:
                warnings.append(unfinished(at.artifact))
            last = at.last
            ran = {
                "last_status": status_of(last, processes) if last is not None else None,
                "last_run_at": last.started_at if last is not None else None,
                "last_run": last.id if last is not None else None,
            }
            rows.append({**line(at), **self._takes(at), **ran})
        return Outcome(report={"presets": rows}, warnings=tuple(warnings))

    def _takes(self, at: PresetAt) -> Report:
        """What a run of it has to be given: the params it asks for each time (`asks_for`; None
        for one that can't run now, whatever it is given: `runs.preset_show` says why), and those
        whose value the operation takes no longer (`wrong`)."""
        if at.row is None:
            return {"asks_for": None, "wrong": {}}
        try:
            kept, wrong = call_of(self.context, at)
        except HandlerError:
            return {"asks_for": None, "wrong": {}}
        return {"asks_for": [each["field"] for each in asks_for(kept)], "wrong": _values(wrong)}


def call_of(context: HandlerContext, at: PresetAt) -> tuple[Kept, dict[str, tuple[Any, Problem]]]:
    """The call a preset makes, as its operation takes it now, and each value it takes no longer
    (`kind: attic`), with what is wrong with it; what refuses the call otherwise."""
    info = refuse_operation(context, at.source.operation, at.source.what)
    kept = kept_params(info, at.source)
    wrong = [p for p in problems_in(info.params_cls, kept.params) if p.field in kept.params]
    return kept, {p.field: (kept.params[p.field], p) for p in wrong}


def _short(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 80 else f"{text[:80]}..."


def _values(wrong: Mapping[str, tuple[Any, Problem]]) -> Report:
    return {name: value for name, (value, _) in wrong.items()}


def line(at: PresetAt) -> Report:
    one, row, params = at.artifact, at.row, at.params
    return {
        "name": one.name.shown,
        "operation": row.operation if row is not None else None,
        "about": about(params) if params is not None else None,
        "description": one.description,
        "tags": list(one.tags),
        "saved_at": row.saved_at if row is not None else None,
        "id": one.shown_id,
    }


class PresetShow(Handler):
    """Show a preset: the call it makes, and the params it asks for each time."""

    name = "runs.preset_show"
    module = "runs"
    safety_tier = "S0"
    reads_only = True
    recorded = False
    params_cls = NameParams

    def on_handle(self, request: Request) -> Outcome:
        p: NameParams = request.params
        presets = Presets(self.context)
        at = presets.at(presets.name(p.name))
        shown = {**line(at), "params": at.params, **dry(at.params or {})}
        shown.pop("about")
        try:
            kept, wrong = call_of(self.context, at)
        except HandlerError as exc:  # it can't run now; what it keeps is still worth showing
            return Outcome(report=shown, warnings=(Issue.from_error(exc),))
        shown |= {"asks_for": asks_for(kept), "wrong": _values(wrong)}
        name = at.artifact.name.shown
        warnings = tuple(
            Issue(
                "PRESET_VALUE_REFUSED",
                f"{at.source.what} has `{_short(value)}` for `{given}`, which "
                f"{at.source.operation} takes no longer",
                f"{problem.fix} Give another for one run: toft runs preset_run {name} "
                f"--{given.replace('_', '-')} ...; or save the preset again.",
            )
            for given, (value, problem) in wrong.items()
        )
        return Outcome(report=shown, warnings=warnings)


@dataclass(frozen=True, kw_only=True)
class KeptParams(Params):
    run_id: str | None = field(
        default=None, metadata={"help": "A run's id, or @last-run.", "complete": "run"}
    )
    name: str | None = field(default=None, metadata={"help": NAME_HELP, "complete": ARTIFACT_TYPE})
    saved_at: str | None = field(
        default=None, metadata={"help": "Refuse a preset that was saved again since then."}
    )
    operation: str | None = field(
        default=None,
        metadata={
            "help": "The operation of a call that was not made yet: what would be kept of it.",
            "complete": "operation",
        },
    )
    params: Mapping[str, Any] = field(
        default_factory=dict,
        metadata={
            "help": "That call's params, as the operation takes them.",
            "names_only": True,  # they may hold what history drops
            "params_of": "operation",
            "for_later": True,
        },
    )
    to: Literal["run", "save", "copy"] = field(
        default="run",
        metadata={
            "help": "What for: to run it here, to save it here as a preset, or to copy it as a "
            "command. What would be another call then is refused: any run may be copied, and one "
            "that still runs, or was a part of another, may be saved."
        },
    )


class WhatIsKept(Handler):
    """What is kept of the call a run or a preset made, or a form would make, for a form or a
    terminal that asks for the rest before `runs.rerun` or `runs.preset_run` makes it again:
    refused as they refuse it. A run's report says at which level and in which environment it
    ran."""

    name = KEPT
    module = "runs"
    safety_tier = "S0"
    reads_only = True
    recorded = False
    hidden = True
    params_cls = KeptParams

    def on_handle(self, request: Request) -> Outcome:
        p: KeptParams = request.params
        if sum(each is not None for each in (p.run_id, p.name, p.operation)) != 1:
            raise invalid(
                "what is kept is asked of one of a run, a preset and an operation",
                "Pass run_id, name or operation (with params), and no other of them.",
            )
        cursor = p.to == "copy" and p.name is None
        if p.operation is not None:
            of, source = {}, self._of_call(p.operation, p.params, cursor, once=p.to == "copy")
        elif p.name is not None:
            of, source = self._of_preset(p.name, p.saved_at)
        else:
            of, source = self._of_run(p.run_id or "", p.to)
        info = refuse_operation(self.context, source.operation, source.what, cursor=cursor)
        if p.to == "save":
            source = replace(source, record=of_no_day(info.params_cls, source.record))
        kept = kept_params(info, source)
        report = {
            **of,
            "operation": source.operation,
            "params": kept.params,
            "asks_for": asks_for(kept),
            "added": list(kept.added),
        }
        return Outcome(report=report)

    def _of_run(self, run_id: str, to: str) -> tuple[Report, Source]:
        row = found_run(self.context, run_id)
        if to == "run":
            refuse_run(self.context, row)
        elif to == "save":
            refuse_elsewhere(self.context, row, to_save=True)
        tenant = cast(TenantContext, self.context.tenant)
        at = PERSONAL if row.level == PERSONAL else tenant.name
        return {"run_id": row.id, "at": at, "environment": row.environment}, source_of(row)

    def _of_preset(self, name: str, saved_at: str | None) -> tuple[Report, Source]:
        at = runnable(self.context, name, saved_at)
        assert at.row is not None
        return {"name": at.artifact.name.shown, "saved_at": at.row.saved_at}, at.source

    def _of_call(
        self, operation: str, params: Mapping[str, Any], cursor: bool, *, once: bool
    ) -> Source:
        what = "the call"
        info = refuse_operation(self.context, operation, what, cursor=cursor)
        call = call_to_keep(info, params, what, once=once)
        for value in call.hidden:
            self.context.mark_secret(value)
        return Source(operation=operation, record=call.params, what=what, again="")


class NamesProfileOfPresets(NamesProfile):
    """Tell the presets whose call is given a vault profile: they fail without it."""

    name = "runs.names_profile"
    module = "runs"
    show = "toft runs preset_show NAME"

    def naming(self, profile: str) -> Iterator[Naming]:
        for at in Presets(self.context).levels([]):
            if at.artifact.name.personal:
                continue
            name = at.artifact.name.name
            if at.row is None:  # its save did not finish
                yield Unread(ARTIFACT_TYPE, name)
                continue
            try:
                operation = operation_named(self.context, at.row.operation)
            except HandlerError:  # its plugin is gone, which alone knew what is a profile
                if profile in at.row.params_json.lower():
                    yield Unread(ARTIFACT_TYPE, name)
                continue
            named = named_by(operation.params_cls, at.params or {})
            if any(one.type == "profile" and one.name.lower() == profile for one in named):
                yield Naming(ARTIFACT_TYPE, name)


HANDLERS = (PresetSave, PresetRun, ListPresets, PresetShow, WhatIsKept, NamesProfileOfPresets)
