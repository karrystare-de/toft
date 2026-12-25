"""`docs.start_project`: a project made from a design, with what goes with it (`toft_docs.starts`
has the steps). What it would refuse it refuses before it makes anything: each part is asked first,
with a dry run, what it says of it."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, get_args

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.descriptions import looks_secret
from toft.core.errors import ErrorCategory, HandlerError, add_hint
from toft.core.ids import new_id
from toft.core.names import kebab
from toft.core.personal import PREFIX, not_copied, personal_part, picked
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
    at_work,
    is_stopped,
    new_row,
    personal_of,
    running,
    stages,
    take_over,
)  # fmt: skip
from toft_docs.starts_catalog import Plan

# storage's kinds of a project (`tests/test_start_project.py` holds the two together)
DESIGN_PERSONAL = "design_personal"  # what the shell completes: `docs.design_show` lists them
PICK = {"id": str, "type": str, "title": str, "name": str}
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
    bring: list[str] = field(
        default_factory=list,
        metadata={
            "help": "A document or a task of personal's that is linked to the design, by its "
            "title, to copy into the project's folder too, for coding agents to read (default: "
            "none, and those there are are said).",
            "complete": DESIGN_PERSONAL,
            "unrecorded": True,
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
    and the project gets a context package for coding agents. All of it is made, or nothing.

    What is personal's and linked to the design is copied into that package only when you --bring
    it."""

    name = "docs.start_project"
    params_cls = StartProjectParams
    history_keys = (
        "id", "project", "project_id", "kind", "stage_was", "stage", "left_out", "dry_run", "undo",
    )  # fmt: skip
    tables = {
        "tasks": {"line": int, "title": str, "id": str},
        "personal": PICK, "personal_left_out": PICK,
    }  # fmt: skip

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
        with at_work(request.run_id):
            return self.started(p, found, request)

    def started(
        self, p: StartProjectParams, found: Document, request: Request[StartProjectParams]
    ) -> Outcome:
        starting, warnings = self.earlier(p, found, request.run_id)
        try:
            plan = self.planned(p, found) if starting is None else starting.plan
        except HandlerError as exc:  # and what was ended before it
            add_hint(exc, " ".join(f"{one.message}." for one in warnings))
            raise
        report = self.report(p, found, plan)
        if p.dry_run:
            if left := report["personal_left_out"]:
                said = not_copied(left, plan.name, f"toft docs start-project {found.id}")
                warnings += (Issue.from_error(said),)
            return Outcome(report=report, warnings=warnings)
        if starting is None:
            starting = self.begun(found, plan, request.run_id)
        else:
            starting = take_over(starting)
        warnings += starting.finish()
        report["tasks"] = [
            one | {"id": id_}
            for one, id_ in zip(report["tasks"], starting.made.task_ids or (), strict=True)
        ]
        report["project_id"] = plan.project_id
        report["context"] = starting.made.package
        report["stage"] = self.documents.named(found.id).about["stage"]  # as it is by now
        if request.caller is None:
            report["undo"] = starting.row.run_id
        return Outcome(report=report, warnings=warnings, artifacts=(plan.project_id,))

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
            project_id=new_id(),
            tasks=tasks,
            initiatives=tuple(one["id"] for one in self.initiatives(found)),
            bring=tuple(picked(p.bring, personal_of(self.documents, found.id), "the design")),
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
        personal = personal_of(self.documents, found.id)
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
            "personal": [one for one in personal if one["id"] in plan.bring],
            "personal_left_out": [one for one in personal if one["id"] not in plan.bring],
            "dry_run": p.dry_run,
        }

    # -- the record of it ----------------------------------------------------------------------

    def earlier(
        self, p: StartProjectParams, found: Document, run_id: str
    ) -> tuple[Starting | None, tuple[Issue, ...]]:
        """The start from this design that a kill stopped, for this call to go on with. One that is
        to be taken back is: it stopped at that, or the owner took its project away."""
        with self.documents.to_write() as catalog:
            row = catalog.open_start(found.id)
        if row is None:
            return None, ()
        if not is_stopped(row):
            raise running()
        starting, name = Starting(self.documents, row, run_id, resumed=True), row.plan.name
        back = row.is_back or starting.is_gone(starting.there())
        if back and not p.dry_run:
            return None, (taken_back(name), *take_over(starting).ended_back())
        if back or p.name not in (None, name):
            ways = (
                "The same call without --dry-run takes back what is left of it first. Or do that "
                if back
                else f"Go on with it: --name {name}. Or take it back "
            )
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "START_UNFINISHED",
                f"starting the project {name} from this design stopped halfway",
                f"{ways}yourself: toft docs undo {row.run_id}",
            )
        return starting, (resumed(starting),)

    def begun(self, found: Document, plan: Plan, run_id: str) -> Starting:
        """Say what is to be made, before any of it is."""
        now, row = clock.now(), new_row(run_id, found.id, plan)
        with self.documents.to_write() as catalog:
            with catalog.transaction():
                erased = catalog.forget_starts_made(stamp(now - clock.UNDO_FOR))
                if catalog.open_start(found.id) is not None:  # begun just now
                    raise running()
                catalog.begin_start(row)
            if erased:
                catalog.empty_log()
        return Starting(self.documents, row, run_id)


def taken_back(name: str) -> Issue:
    return Issue(
        "START_TAKEN_BACK",
        f"starting the project {name} from this design stopped halfway before: what was left of "
        "it is taken back first",
        category=ErrorCategory.CONFLICT,
    )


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
