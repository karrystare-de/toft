"""What has a stage, as its module says (`ModuleSpec.stages`), and what `artifacts.set_stage` warns
of when one is moved ahead with something still open. A move is never refused for that."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

import toft
from toft import modules
from toft.contracts import Status
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome, Request, Staged

from .conftest import as_, err, ok, reg

OPEN = "Who owns the marker-entry in the vault?"  # the owner's own words


@dataclass(frozen=True, kw_only=True)
class IdParams(Params):
    id: str = field(metadata={"help": "Which."})


asked: list[str] = []
says: list[object] = []


class Call(Handler):
    """Any operation, called by `plans`, whose artifacts have stages."""

    name, module, params_cls, safety_tier = "plans.make", "plans", IdParams, "S1"

    def on_handle(self, request: Request) -> Outcome:
        report = self.context.dispatch("artifacts.register", type="plan", name=request.params.id)
        return Outcome(report=report.report)


class Unfinished(Handler):
    """What is still open of a plan."""

    name, module, params_cls = "plans.unfinished", "plans", IdParams
    safety_tier, hidden, reads_only = "S0", True, True

    def on_handle(self, request: Request) -> Outcome:
        asked.append(request.params.id)
        if isinstance(says[0], Exception):
            raise says[0]
        return Outcome(report={"unfinished": says[0]})


PLANS = ModuleSpec(
    "plans", ModuleConfig, (Call, Unfinished), artifact_types=("plan",),
    stages={"plan": Staged(unfinished="plans.unfinished")},
)  # fmt: skip
ONE = {
    "code": "QUESTIONS_OPEN",
    "message": f"1 question is open: {OPEN}",
    "hint": "Answer it in its text.",
    "names": [OPEN],
}


@pytest.fixture
def plan(home, monkeypatch):
    """A session in acme with a plan, whose module says of it what `says` holds."""
    asked.clear()
    says[:] = [[ONE]]
    monkeypatch.setattr(modules, "MODULES", (*modules.MODULES, PLANS), raising=False)
    with toft.init(tenant="acme") as s:
        yield s, ok(s.dispatch("plans.make", id="Orders"))["id"]


def stage(s, aid: str, to: str):
    return s.dispatch("artifacts.set_stage", id=aid, stage=to)


def stage_of(s, aid: str) -> tuple[str | None, str]:
    got = ok(s.dispatch("artifacts.get", id=aid))
    return got["stage"], got["status"]


# -- what has one ----------------------------------------------------------------------------


@pytest.mark.parametrize("to", ["researching", "archived"])
def test_what_has_no_stage_is_refused_and_says_what_has_one_and_how_to_archive_it(s, to):
    note = reg(s, "groceries", "note")
    e = err(stage(s, note, to), "NO_STAGE")
    assert "note" in e.message and "groceries" not in e.message
    assert "toft artifacts set-status" in e.hint and f"{note} archived" in e.hint
    assert "report" in e.hint and "design" in e.hint  # these have one
    assert stage_of(s, note) == (None, "active")


def test_a_type_may_have_stages_for_some_of_its_kinds_alone(s):
    design = reg(s, "Orders", "document", who="writer", kind="design")
    runbook = reg(s, "Restart it", "document", who="writer", kind="runbook")
    ok(stage(s, design, "building"))
    e = err(stage(s, runbook, "building"), "NO_STAGE")
    assert "runbook" in e.message
    # once it is of another kind, the stage it had is moved no more
    ok(as_(s, "writer", "artifacts.update", id=design, kind="runbook"))
    err(stage(s, design, "designed"), "NO_STAGE")


def test_one_whose_module_is_not_here_is_moved_when_it_has_a_stage(s, home, monkeypatch):
    with_one, without = reg(s, "a", stage="captured"), reg(s, "b")
    monkeypatch.setattr(modules, "MODULES", modules.MANAGING, raising=False)
    with toft.init(tenant="acme") as alone:
        ok(stage(alone, with_one, "building"))
        err(stage(alone, without, "building"), "NO_STAGE")


# -- what is still open ----------------------------------------------------------------------


@pytest.mark.parametrize("to", ["researching", "building", "in_use"])
def test_a_move_ahead_is_made_and_warns_of_what_is_still_open(plan, to):
    s, aid = plan
    result = stage(s, aid, to)
    assert result.status is Status.SUCCESS and stage_of(s, aid) == (to, "active")
    (warning,) = result.warnings
    assert (warning.code, warning.message) == ("QUESTIONS_OPEN", ONE["message"])
    assert warning.hint == ONE["hint"]
    assert result.report["unfinished"] == [{"code": "QUESTIONS_OPEN", "name": OPEN}]


def test_only_a_move_ahead_asks(plan):
    s, aid = plan
    ok(stage(s, aid, "captured"))  # from none to the first
    assert asked == []
    stage(s, aid, "building")
    asked.clear()
    for to in ("building", "designed", "archived"):  # as it is, back, and put away
        result = stage(s, aid, to)
        assert result.status is Status.SUCCESS and not result.warnings
    assert asked == []
    # back from archived: ahead of the stage it had, or not
    assert not stage(s, aid, "designed").warnings
    ok(stage(s, aid, "archived"))
    assert stage(s, aid, "building").warnings


def test_with_nothing_open_there_is_no_warning(plan):
    s, aid = plan
    says[:] = [[]]
    result = stage(s, aid, "building")
    assert asked == [aid] and result.status is Status.SUCCESS and not result.warnings


def test_a_module_that_cannot_say_what_is_open_stops_no_move(plan):
    s, aid = plan
    says[:] = [HandlerError(ErrorCategory.INTERNAL, "TEXT_LOST", "its text is lost", "Restore it.")]
    result = stage(s, aid, "building")
    assert result.status is Status.SUCCESS and stage_of(s, aid) == ("building", "active")
    (warning,) = result.warnings
    assert warning.code == "TEXT_LOST" and "still open" in warning.message and warning.hint


def test_what_is_open_is_in_no_run_history(plan, home):
    s, aid = plan
    run = stage(s, aid, "building")
    assert OPEN in run.warnings[0].message
    kept = s.dispatch("runs.show", run_id=run.run_id).report
    assert "QUESTIONS_OPEN" in str(kept) and OPEN not in str(kept)
    folder = home / "tenants" / "acme" / "catalogs"
    held = b"".join(p.read_bytes() for p in folder.glob("runs.sqlite*"))
    assert b"QUESTIONS_OPEN" in held and OPEN.encode() not in held


def test_what_is_open_can_be_asked_without_moving_it(plan):
    s, aid = plan
    said = ok(s.dispatch("artifacts.unfinished", id=aid))
    assert said["id"] == aid and said["unfinished"] == [
        {"code": ONE["code"], "message": ONE["message"], "hint": ONE["hint"]}
    ]
    assert stage_of(s, aid) == (None, "active")
    assert (
        ok(s.dispatch("artifacts.unfinished", id=reg(s, "groceries", "note")))["unfinished"] == []
    )
