"""The operation each kit has, `toolkit.<kit>`: one handler class a kit, made from what its
`pyproject.toml` says when the plugin loads, its script loaded only when the operation is
described, planned or run.

A kit whose packages main has runs in main, in the session's process; any other runs as a job
in a runtime that has the feature `toolkit[<kit>]`. Both follow the same steps: the files it
reads are found (`inputs`), its settings read (`profile`), where its files go tested
(`placing`), then `process(config, params)` runs, and what it wrote is moved into place.
"""

from __future__ import annotations

import contextlib
import dataclasses
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePath
from typing import TYPE_CHECKING, Any, ClassVar

from toft.contracts import Issue, Status
from toft.core.classification import DEFAULT_LEVEL, Classification, strictest
from toft.core.errors import HandlerError
from toft.dispatch import Handler, LateParams, Outcome, Request, scrubbed
from toft.dispatch.calls import own_temp
from toft.dispatch.profiles import level_from
from toft_toolkit import inputs, placing, profile, reporting
from toft_toolkit.kits import MODULE, Kit, Kits
from toft_toolkit.params import PROFILE, Shape, shape_of
from toft_toolkit.placing import Outputs, Target
from toft_toolkit.profile import KitProfile
from toft_toolkit.script import Script, broken, line_of

if TYPE_CHECKING:
    from toft.core.scoped_paths import ScopedPath
    from toft.dispatch import Planner


@dataclass(frozen=True)
class Asked:
    """What a call asks of its kit, once each part was found: the files it reads, its profile,
    the level of what it writes, and where that goes."""

    shape: Shape
    params: Any
    files: Sequence[inputs.File]
    profile: KitProfile | None
    level: Classification
    target: Target | None

    @classmethod
    def of(
        cls,
        shape: Shape,
        params: Any,
        files: Sequence[inputs.File],
        found: KitProfile | None,
        when: Mapping[str, Any],
    ) -> Asked:
        levels = [f.level for f in files] + ([found.level] if found is not None else [])
        level = strictest(*levels) if levels else DEFAULT_LEVEL
        return cls(shape, params, files, found, level, Target.of(params, level, when))

    def given(self) -> dict[str, Any]:
        """The kit's fields but its outputs: the files, and what the call gave."""
        values = inputs.values(self.shape, self.files)
        by_hand = {}
        for f in dataclasses.fields(self.shape.script.params_cls):
            by_hand[f.name] = f.metadata.get("by_hand")
        late = []
        for item in self.shape.plain:
            value = getattr(self.params, item.own)
            if value is None and by_hand[item.field] is not None:
                late.append(item.field)
            else:
                values[item.field] = value
        if self.shape.switch is not None:
            values[self.shape.switch] = self.target is not None
        for name in late:
            values[name] = by_hand[name](values)
        return values

    def outputs(self, given: Mapping[str, Any], out: PurePath) -> Outputs:
        """The kit's outputs in folder `out`, named after the first file it reads."""
        source = self.files[0].name if self.files else self.shape.kit.name
        return placing.outputs_of(self.shape, self.params, given, out, self.target, source)

    def planned_outputs(self) -> Outputs:
        """The kit's outputs before it runs, by the names that are known then."""
        with kits_own(self.shape.kit, self.shape.script):
            return self.outputs(self.given(), PurePath(placing.OUT))

    def failure(self, exc: Exception) -> HandlerError:
        """The kit's own error, as toft's."""
        return reporting.failure(self.shape, exc, profile=self.profile is not None)

    def level_from(self) -> str:
        """What set the files' level, for a refusal's hint."""
        for file in self.files:
            if file.level == self.level:
                return f"{file.label}, which the kit reads"
        return level_from(self.profile.name) if self.profile is not None else "their default"


@contextlib.contextmanager
def kits_own(kit: Kit, script: Script, secrets: Sequence[str] = ()) -> Iterator[None]:
    """The kit's own code runs in here: `process`, its `Config`, what works a field out. What it
    prints is the run's log, scrubbed of `secrets`; its own error (`UtilError`) and toft's go
    on as they are, and anything else it raises is KIT_FAILED."""
    try:
        with scrubbed(lambda: secrets):
            yield
    except (script.error_cls, HandlerError):
        raise
    except (Exception, SystemExit) as exc:
        raise reporting.stopped(kit, exc, line_of(exc, kit)) from None


class KitOperation(Handler):
    """The base of every kit's operation (`operation_of` makes each)."""

    module = MODULE
    kit: ClassVar[Kit]
    history_keys = ("classification", "file_count", "dry_run")

    @classmethod
    def plan(cls, params: Any, planner: Planner) -> None:
        shape = shape_of(cls.kit)
        shape.check(params)
        planner.feature(cls.kit.feature)
        files = inputs.find(inputs.given_of(shape, params), inputs.planned_by(planner))
        name = getattr(params, PROFILE, None)
        found = None if name is None else profile.planned(name, shape.script, planner)
        when = {"run_id": planner.run_id, "now": planner.planned_at}
        asked = Asked.of(shape, params, files, found, when)
        if asked.target is not None:
            try:
                outputs = asked.planned_outputs()
            except shape.script.error_cls as exc:
                raise reporting.failure(shape, exc, profile=found is not None, said=False) from None
            names = placing.known_names(asked.target, outputs)
            placing.plan_target(asked.target, names, planner, asked.level_from())
        inputs.stage(files, planner)

    def on_handle(self, request: Request) -> Outcome:
        params, shape = request.params, shape_of(self.kit)
        job = request.planned is not None
        shape.check(params)
        files = inputs.find(inputs.given_of(shape, params), inputs.asked_by(self.context), request)
        name = getattr(params, PROFILE, None)
        found = None if name is None else profile.in_call(name, shape.script, self.context)
        asked = Asked.of(shape, params, files, found, placing.when_of(request))
        dry_run = getattr(params, "dry_run", False)
        if asked.target is not None and (dry_run or not job):
            try:
                outputs = asked.planned_outputs()
            except shape.script.error_cls as exc:
                return self._failed(asked, reporting.Words.of(shape, files), exc)
            if not job:  # a job's plan did
                names = placing.known_names(asked.target, outputs)
                placing.test_target(asked.target, names, self.context)
            if dry_run:
                rows = placing.would_write(asked.target, outputs)
                return self._not_run(asked, {"would_write": rows})
        if dry_run:
            return self._not_run(asked, {"would_write": []})
        with own_temp(self.context, request, purpose="kit") as temp:
            outcome = self._run(asked, request, temp.folder, job=job)
        return dataclasses.replace(outcome, warnings=(*outcome.warnings, *temp.left))

    def _not_run(self, asked: Asked, report: dict[str, Any]) -> Outcome:
        """A dry run: what can be known without the kit, which did not run."""
        note = f"kit {self.kit.name} did not run: what it finds in the files is not known"
        report = {"dry_run": True, **report, "note": note, "classification": asked.level}
        return Outcome(report=report, classification=asked.level)

    def _failed(self, asked: Asked, words: reporting.Words, exc: Exception) -> Outcome:
        """The kit's own error, with nothing found."""
        report = {"said": words.said(exc), "classification": asked.level}
        return Outcome(Status.FAILED, report=report, errors=(Issue.from_error(asked.failure(exc)),))

    def _run(self, asked: Asked, request: Request, temp: ScopedPath, *, job: bool) -> Outcome:
        """Run the kit in the call's temp scope, and move what it wrote into place. An error it
        raised with findings is a partial result: they are shown, and what it wrote before is
        kept. One without is a failure, and nothing it wrote is."""
        shape, script = asked.shape, asked.shape.script
        settings, secrets = profile.config_values(script, asked.profile, self.context)
        words = reporting.Words.of(shape, asked.files, secrets)
        work = placing.Work(temp, request.run_id)
        out = work.out.os_path_to_write()
        found: Any = {}
        failed: Exception | None = None
        try:
            with kits_own(self.kit, script, secrets):
                config, given = script.config_cls(**settings), asked.given()
                outputs = asked.outputs(given, out)
                found = script.process(config, script.params_cls(**{**given, **outputs.values}))
        except script.error_cls as exc:
            failed, found = exc, getattr(exc, "result", None)
        except HandlerError as exc:  # it wrote through a path it was given to read
            if exc.code != "PATH_READ_ONLY":
                raise
            raise placing.Refused(self.kit.name, "it wrote next to a file it reads") from None
        if failed is not None and found is None:
            return self._failed(asked, words, failed)
        if not isinstance(found, Mapping):
            raise broken(self.kit, "has a `process` that returns no result (a dict)")
        try:
            written = work.written(self.kit.name, secrets)
        except placing.Refused as exc:
            report = {"classification": asked.level}
            if exc.file is not None:
                report["file"] = words.text(exc.file)
            return Outcome(Status.FAILED, report=report, errors=(Issue.from_error(exc),))
        moved, warnings = placing.Moved(), reporting.warned(self.kit, found)
        if asked.target is not None:
            words.path(out, asked.target.label())
            moved = placing.move(
                asked.target, outputs, work, written, self.context,
                inputs.asked_by(self.context), job=job,
            )  # fmt: skip
            for own, name in moved.names.items():
                words.path(out / own, asked.target.label(name))
        elif written:
            warnings = (*warnings, _not_kept(self.kit, len(written)))
        report = words.report(found)
        errors = moved.errors
        if failed is not None:
            report["said"] = words.said(failed)
            errors = (Issue.from_error(asked.failure(failed)), *errors)
        if asked.target is not None:
            report |= {"file_count": len(moved.names), "files": moved.rows}
        report["classification"] = asked.level
        return Outcome(
            Status.PARTIAL if errors else Status.SUCCESS,
            report=report,
            warnings=warnings,
            errors=errors,
            classification=asked.level,
        )


def _not_kept(kit: Kit, count: int) -> Issue:
    return Issue(
        "FILES_NOT_KEPT",
        f"kit {kit.name} wrote {count} file(s), and the call names no scope for them",
        "Say where they go: to_scope=SCOPE (--to-scope SCOPE).",
    )


# -- the operation of each kit ----------------------------------------------------------------


def operations_of(kits: Kits) -> tuple[type[Handler], ...]:
    """An operation for each kit, a broken one's too: it says what to fix."""
    return tuple(operation_of(kit) for kit in kits)


def operation_of(kit: Kit) -> type[Handler]:
    """Kit `kit`'s handler class. What a list of the operations needs is here; its params are
    read when it is described, planned or run (`LateParams`)."""
    writes = kit.marks is not None and kit.marks.writes is not False
    return type(
        f"{kit.name.capitalize()}Kit",
        (KitOperation,),
        {
            "__doc__": _about(kit),
            "__module__": __name__,
            "name": kit.operation,
            "kit": kit,
            "safety_tier": "S1" if writes else "S0",
            "runs_in": kit.runs_in,
            "params_cls": LateParams(lambda: shape_of(kit).params_cls),
        },
    )


def _about(kit: Kit) -> str:
    """The operation's help: the kit's summary, then what running it here means."""
    if kit.problem is not None:
        return f"{kit.title}: not usable, its pyproject.toml is broken (toft doctor says why)."
    first = f"{(kit.summary or kit.title).rstrip('.')}."
    if kit.marks is None:
        return f"{first}\n\nNot ready for toft yet. Run it standalone: {kit.standalone} --help"
    where = (
        "It runs in main."
        if kit.runs_in == "main"
        else f"It runs as a job, in a runtime with the feature {kit.feature} (toft runtimes "
        f"install NAME --kit {kit.name})."
    )
    return f"{first}\n\n{where} Without toft: {kit.standalone} --help"


__all__ = ["Asked", "KitOperation", "operation_of", "operations_of"]
