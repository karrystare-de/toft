"""`docs.start_project`: a project made from a design, with what goes with it (`toft_docs.starts`
has the steps). What it would refuse it refuses before it makes anything: each part is asked first,
with a dry run, what it says of it."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, get_args

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.descriptions import looks_secret
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import kebab
from toft.core.personal import PREFIX, personal_part
from toft.core.titles import TITLE_MAX
from toft.dispatch import Outcome, Request
from toft_docs import clock
from toft_docs.base import DocsChange
from toft_docs.design_templates import QUESTIONS
from toft_docs.designs import design_of, refuse_other
from toft_docs.documents import Document
from toft_docs.params import DocParams
from toft_docs.questions import Question, questions_in
from toft_docs.starts import (
    BUILDING,
    BUILT_AS,
    IMPLEMENTS,
    Starting,
    is_stopped,
    running,
    stages,
    take_over,
)  # fmt: skip
from toft_docs.starts_catalog import Plan

# storage's kinds of a project (`tests/test_start_project.py` holds the two together)
Kind = Literal["library", "component", "prototype", "experiment", "benchmark", "script"]
NAME = "The project's name (default: the design's title in kebab case, like orders-extract)."


@dataclass(frozen=True, kw_only=True)
class StartProjectParams(DocParams):
    name: str | None = field(default=None, metadata={"help": NAME})
    kind: Kind | None = field(
        default=None,
        metadata={
            "help": f"What it is: {', '.join(get_args(Kind))} (default: by the design's "
            "template: library for a data model, component for a system, a pipeline or an api)."
        },
    )
    leave_out: list[int] = field(
        default_factory=list,
        metadata={
            "help": "Open questions to make no task of: the line of each, as toft docs design-show "
            "gives it (default: each becomes a task)."
        },
    )
    base: int | None = field(
        default=None,
        metadata={"help": "The edit of the text those lines are of: refused when it has another."},
    )
    keep_stage: bool = field(
        default=False, metadata={"help": f"Leave the design's stage; else it is {BUILDING}."}
    )
    dry_run: bool = field(
        default=False, metadata={"help": "List what it would make, and make nothing."}
    )


class StartProject(DocsChange):
    """Start a project from a design: the project, its link to the design, and its first tasks.

    Each open question of the design becomes a task of the project, the design moves to building,
    and the project gets a context package for coding agents. All of it is made, or nothing."""

    name = "docs.start_project"
    params_cls = StartProjectParams
    history_keys = (
        "id", "project", "project_id", "kind", "stage_was", "stage", "left_out", "dry_run",
    )  # fmt: skip
    tables = {"tasks": {"line": int, "title": str, "id": str}}

    def change(self, request: Request[StartProjectParams]) -> Outcome:
        p, found = request.params, self.documents.to_change(request.params.doc, self.name)
        refuse_other(found, "starts a project")
        if found.about["status"] != "active":
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "DESIGN_ARCHIVED",
                f"that design is {found.about['status']}",
                f"Make it active again first: toft docs unarchive {found.id}",
            )
        starting = self.stopped(p, found, request.run_id)
        plan = self.planned(p, found) if starting is None else starting.plan
        report = self.report(p, found, plan)
        warnings = () if starting is None else (resumed(starting),)
        if p.dry_run:
            return Outcome(report=report, warnings=warnings)
        if starting is None:
            starting = self.begun(found, plan, request.run_id)
        else:
            starting = take_over(starting)
        warnings += starting.finish()
        report["tasks"] = [
            one | {"id": id_} for one, id_ in zip(report["tasks"], starting.task_ids, strict=True)
        ]
        report["project_id"] = starting.plan.project_id
        if request.caller is None:
            report["undo"] = starting.row.run_id
        return Outcome(report=report, warnings=warnings, artifacts=(str(starting.plan.project_id),))

    # -- what it would make --------------------------------------------------------------------

    def planned(self, p: StartProjectParams, found: Document) -> Plan:
        with self.documents.to_write() as catalog:
            now = catalog.current(found.id)
            kind = p.kind or BUILT_AS.get(design_of(catalog, found.id).template.name)
        assert now is not None  # it has a text: `refuse_other`
        if p.base is not None and p.base != now.row.edit:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "TEXT_CHANGED",
                "the design's text was changed since its open questions were read",
                f"See the lines they are on now: toft docs design-show {found.id}",
            )
        asked = wanted(questions_in(now.text), p.leave_out, found.id)
        name = p.name if p.name is not None else kebab(found.title)
        if not name:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "NAME_NEEDED",
                "the design's title has no letter or digit that a project's name can have",
                "Give the project one, in lower-case letters, digits and hyphens: "
                "--name orders-extract",
            )
        if kind is None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "KIND_NEEDED",
                "a decision record does not say what kind of project it is built as",
                f"Say which: --kind {' or '.join(get_args(Kind))}",
            )
        tasks = tuple(as_task(one, found.title) for one in asked)
        self.documents.unsaid(*(one["title"] for one in tasks))
        was, order = found.about["stage"], stages(found)
        plan = Plan(
            name=name,
            kind=kind,
            tasks=tasks,
            initiatives=tuple(one["id"] for one in self.initiatives(found)),
            stage_was=was,
            moves=not p.keep_stage and order.index(was or order[0]) < order.index(BUILDING),
        )
        dispatch = self.context.dispatch
        config = {"kind": plan.kind}
        dispatch("storage.create", scope=name, kind="project", project=config, dry_run=True)
        given = [{k: one[k] for k in ("title", "description")} for one in tasks]
        dispatch(
            "work.create_for", thing=found.id, change="-", tasks=given,
            initiatives=list(plan.initiatives), dry_run=True,
        )  # fmt: skip
        return plan

    def initiatives(self, found: Document) -> list[dict[str, Any]]:
        """Those the design belongs to, which the project and its tasks belong to as well."""
        (thing,) = self.context.dispatch("work.initiatives_of", things=[found.id]).report["things"]
        its = [one for one in thing["initiatives"] if personal_part(one["id"]) is None]
        self.documents.unsaid(*(one["name"] for one in its))
        return its

    def report(self, p: StartProjectParams, found: Document, plan: Plan) -> dict[str, Any]:
        with self.documents.to_write() as catalog:
            now = catalog.current(found.id)
        there = 0 if now is None else len(questions_in(now.text))
        names = {one["id"]: one["name"] for one in self.initiatives(found)}
        return {
            "id": found.id,
            "title": found.title,
            "project": plan.name,
            "kind": plan.kind,
            "link": IMPLEMENTS,
            "stage_was": plan.stage_was,
            "stage": BUILDING if plan.moves else plan.stage_was,
            "tasks": [{"line": one["line"], "title": one["title"]} for one in plan.tasks],
            "left_out": max(there - len(plan.tasks), 0),
            "initiatives": [names[id_] for id_ in plan.initiatives if id_ in names],
            "context": True,
            "dry_run": p.dry_run,
        }

    # -- the record of it ----------------------------------------------------------------------

    def stopped(self, p: StartProjectParams, found: Document, run_id: str) -> Starting | None:
        """The start from this design that a kill stopped, for this call to go on with."""
        with self.documents.to_write() as catalog:
            row = catalog.open_start(found.id)
        if row is None:
            return None
        if not is_stopped(row):
            raise running()
        name = row.plan.name
        if row.state != "making" or p.name not in (None, name):
            how = "" if row.state != "making" else f"Go on with it: --name {name}. Or "
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "START_UNFINISHED",
                f"starting the project {name} from this design stopped halfway",
                f"{how}{'l' if how else 'L'}et toft put it right: {self.documents.repair}",
            )
        return Starting(self.documents, row, run_id, resumed=True)

    def begun(self, found: Document, plan: Plan, run_id: str) -> Starting:
        """Say what is to be made, before any of it is."""
        now = clock.now()
        with self.documents.to_write() as catalog:
            with catalog.transaction():
                erased = catalog.forget_starts_made(stamp(now - clock.UNDO_FOR))
                if catalog.open_start(found.id) is not None:  # begun just now
                    raise running()
                catalog.begin_start(run_id, found.id, stamp(now), plan)
                row = catalog.start(run_id)
            if erased:
                catalog.empty_log()
        assert row is not None  # it was written just now
        return Starting(self.documents, row, run_id)


def resumed(starting: Starting) -> Issue:
    many = len(starting.plan.tasks)
    return Issue(
        "START_RESUMED",
        f"starting the project {starting.plan.name} stopped halfway before: this goes on with it, "
        f"as a {starting.plan.kind} with {many} task{'' if many == 1 else 's'}, as it was asked "
        "for then",
        "What is not as you want it you can change once it is made; toft docs undo takes it back.",
        ErrorCategory.CONFLICT,
    )


# -- the open questions ----------------------------------------------------------------------------


def wanted(questions: list[Question], leave_out: list[int], id_: str) -> list[Question]:
    """The questions that become tasks; QUESTION_NOT_FOUND for a line to leave out that is none."""
    if set(leave_out) - {one.line for one in questions}:
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "QUESTION_NOT_FOUND",
            f"no open question of the design is on one of those lines: {leave_out}",
            f"One is an unticked line under “{QUESTIONS}”. See them: toft docs design-show {id_}",
        )
    return [one for one in questions if one.line not in leave_out]


def as_task(question: Question, title: str) -> dict[str, Any]:
    """A question as a task: what it asks is the title, cut when it is too long for one, and what
    stands under it is in the description. SECRET_IN_TEXT when it looks like it holds one."""
    if looks_secret(question.text) or looks_secret(question.more):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "SECRET_IN_TEXT",
            f"the open question on line {question.line} looks like it holds a secret, and a task "
            "keeps what it is given",
            f"Take it out of the design, or make no task of it: --leave-out {question.line}",
        )
    text = "".join(c for c in " ".join(question.text.split()) if c.isprintable())
    if text.startswith((PREFIX, "@")):  # which mean something else where a task is named
        text = f"Question: {text}"
    cut = text if len(text) <= TITLE_MAX else text[: TITLE_MAX - 1].rstrip() + "…"
    said = [f"An open question of the design “{title}”."]
    said += [question.text] if cut != text else []
    said += [question.more] if question.more.strip() else []
    return {"line": question.line, "title": cut, "description": "\n\n".join(said)}


HANDLERS = (StartProject,)
