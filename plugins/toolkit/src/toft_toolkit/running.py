"""The operation each kit has, `toolkit.<kit>`: one handler class a kit, made from what its
`pyproject.toml` says when the plugin loads, its script loaded only when the operation is
described, planned or run.

A kit whose packages main has runs in main, in the session's process; any other runs as a job
in a runtime that has the feature `toolkit[<kit>]`. Both follow the same steps: the files it
reads are found (`inputs`), its settings read (`profile`), where its files go tested
(`placing`), then `process(config, params)` runs, and what it wrote is moved into place.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePath
from typing import TYPE_CHECKING, Any, ClassVar

from toft.contracts import Issue, Status
from toft.core.classification import DEFAULT_LEVEL, Classification, strictest
from toft.core.errors import HandlerError
from toft.dispatch import Handler, LateParams, Outcome, Request
from toft.dispatch.calls import own_temp
from toft.dispatch.profiles import level_from
from toft_toolkit import inputs, placing, profile, reporting
from toft_toolkit.kits import MODULE, Kit, Kits
from toft_toolkit.params import PROFILE, Shape, shape_of
from toft_toolkit.placing import Outputs, Target
from toft_toolkit.profile import KitProfile
from toft_toolkit.script import broken, line_of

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

    def level_from(self) -> str:
        """What set the files' level, for a refusal's hint."""
        for file in self.files:
            if file.level == self.level:
                return f"{file.label}, which the kit reads"
        return level_from(self.profile.name) if self.profile is not None else "their default"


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
            outputs = asked.outputs(asked.given(), PurePath(placing.OUT))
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
            outputs = asked.outputs(asked.given(), PurePath(placing.OUT))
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

    def _run(self, asked: Asked, request: Request, temp: ScopedPath, *, job: bool) -> Outcome:
        """Run the kit in the call's temp scope, and move what it wrote into place. An error it
        raised with findings is a partial result: they are shown, and what it wrote before is
        kept. One without is a failure, and nothing it wrote is."""
        shape, script = asked.shape, asked.shape.script
        config, secrets = profile.config_of(script, asked.profile, self.context)
        words = reporting.Words(shape, secrets)
        for file in asked.files:
            words.path(file.path, file.label)
        work = placing.Work(temp, request.run_id)
        out = work.out.os_path_to_write()
        found: Any = {}
        failed: HandlerError | None = None
        said = ""
        try:
            given = asked.given()
            outputs = asked.outputs(given, out)
            found = script.process(config, script.params_cls(**{**given, **outputs.values}))
        except script.error_cls as exc:
            failed = reporting.failure(shape, exc, profile=asked.profile is not None)
            said, found = str(getattr(exc, "message", "")), getattr(exc, "result", None)
        except HandlerError as exc:  # it wrote through a path it was given to read
            if exc.code != "PATH_READ_ONLY":
                raise
            raise placing.refused(self.kit.name, "it wrote next to a file it reads") from None
        except (Exception, SystemExit) as exc:
            raise reporting.stopped(self.kit, exc, line_of(exc, self.kit)) from None
        if failed is not None and found is None:
            report = {"said": words.message(said), "classification": asked.level}
            return Outcome(Status.FAILED, report=report, errors=(Issue.from_error(failed),))
        if not isinstance(found, Mapping):
            raise broken(self.kit, "has a `process` that returns no result (a dict)")
        written = work.written(self.kit.name)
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
        if failed is not None:
            report["said"] = words.message(said)
        if asked.target is not None:
            report |= {"file_count": len(moved.names), "files": moved.rows}
        report["classification"] = asked.level
        errors = (*((Issue.from_error(failed),) if failed else ()), *moved.errors)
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
