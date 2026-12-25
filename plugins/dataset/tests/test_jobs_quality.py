"""dataset.stats, check and reconcile inside a job: a runtime operation plans them as children,
so their refusals come while planning (a bad rule starts no runtime), a rules file is read in
main and its rules travel in the ticket, and the job runs them in its own runtime."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa
import pytest

import toft_dataset
from toft.contracts import Status
from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome, Planner, Request
from toft.testing import inline_session, plan_of

from .conftest import error, ok, write


@dataclass(frozen=True, kw_only=True)
class AuditParams(Params):
    run: str = field(metadata={"help": "The dataset operation the job runs."})
    params: dict[str, Any] = field(default_factory=dict, metadata={"help": "Its params."})


class Audit(Handler):
    """Run one dataset operation inside a job, as its planned child (a fixture)."""

    name = "auditor.audit"
    module = "auditor"
    params_cls = AuditParams
    safety_tier = "S0"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params: AuditParams, planner: Planner) -> None:
        planner.child(params.run, **params.params)

    def on_handle(self, request: Request) -> Outcome:
        p: AuditParams = request.params
        res = self.context.dispatch(p.run, check=False, **p.params)
        return Outcome(
            status=res.status, report=dict(res.report), errors=res.errors, warnings=res.warnings
        )


AUDITOR = ModuleSpec("auditor", ModuleConfig, (Audit,))
RULES = '[[rules]]\ntype = "not_null"\ncolumn = "note"\n'


@pytest.fixture
def j():
    with inline_session(modules=(toft_dataset.MODULE, AUDITOR)) as session:
        ok(session.dispatch("storage.create", scope="work/sales", kind="lake"))
        ok(session.dispatch("storage.create", scope="work/rules"))
        ok(write(session, "sales.people", pa.table({"id": [1, 2, 2], "note": ["a", None, "c"]})))
        yield session


def children(j, operation: str, **params: Any) -> list[str]:
    """The operations the job may run in its runtime, as main planned them for `operation`."""
    got = plan_of(j, "auditor.audit", run=operation, params=params)
    return [c.operation for c in got.children]


def audit(j, operation: str, **params: Any):
    return j.dispatch("auditor.audit", run=operation, params=params)


def test_a_job_checks_a_table_in_its_runtime(j):
    rules = [{"type": "unique", "columns": ["id"]}]
    assert children(j, "dataset.check", table="sales.people", rules=rules) == ["dataset.check"]
    res = audit(
        j, "dataset.check", table="sales.people", rules=[{"type": "unique", "columns": ["id"]}]
    )
    assert res.status is Status.FAILED and error(res).code == "RULE_FAILED"
    assert res.report["verdicts"][0]["violations"] == 1


def test_a_bad_inline_rule_is_refused_while_planning(j):
    """Refused by main's plan, so no ticket is made and no runtime starts."""
    rules = [{"type": "not_null"}]
    with pytest.raises(HandlerError) as e:
        plan_of(
            j,
            "auditor.audit",
            run="dataset.check",
            params={"table": "sales.people", "rules": rules},
        )
    assert e.value.code == "INVALID_RULES" and "column" in e.value.message
    assert (
        error(audit(j, "dataset.check", table="sales.people", rules=rules)).code == "INVALID_RULES"
    )
    bad = [{"type": "expect", "expr": "evil(id) > 1"}]
    assert error(audit(j, "dataset.check", table="sales.people", rules=bad)).code == (
        "EXPRESSION_INVALID"
    )
    params = {"table": "sales.people", "rules": [{"type": "expect", "expr": "'note' != 'x'"}]}
    with pytest.raises(HandlerError) as e:
        plan_of(j, "auditor.audit", run="dataset.check", params=params)
    assert e.value.code == "INVALID_RULES" and "write note without quotes" in e.value.hint
    with pytest.raises(HandlerError) as e:
        plan_of(j, "auditor.audit", run="dataset.check", params={"table": "sales.people"})
    assert e.value.code == "RULES_REQUIRED"


def test_a_rules_file_is_read_in_main_and_answered_from_the_ticket(j):
    ok(j.dispatch("storage.write_file", RULES.encode("utf-8"), scope="work/rules", path="p.toml"))
    params = {"table": "sales.people", "rules_scope": "work/rules", "rules_file": "p.toml"}
    got = plan_of(j, "auditor.audit", run="dataset.check", params=params)
    (read,) = [a for a in got.answers if a.call.operation == "dataset.read_rules"]
    assert dict(read.call.params) == {"scope": "work/rules", "path": "p.toml"}
    # main read the file while planning: the ticket carries its rules, so the runtime reads
    # no file, and asks read_rules again only to be answered from the ticket
    assert [dict(r) for r in read.report["rules"]] == [
        {"type": "not_null", "column": "note", "level": "error"}
    ]
    assert "dataset" in got.features  # the runtime installs the plugin, duckdb with it
    assert [c.operation for c in got.children] == ["dataset.check"]
    res = audit(j, "dataset.check", **params)
    assert error(res).code == "RULE_FAILED" and res.report["verdicts"][0]["violations"] == 1
    gone = audit(j, "dataset.check", table="sales.people", rules_scope="work/rules", rules_file="x")
    assert error(gone).code == "RULES_UNREADABLE"


def test_a_job_summarizes_and_compares_tables_in_its_runtime(j):
    assert children(j, "dataset.stats", table="sales.people") == ["dataset.stats"]
    got = ok(audit(j, "dataset.stats", table="sales.people"))
    assert [c["column_name"] for c in got.report["columns"]] == ["id", "note"]
    same = ok(
        audit(
            j, "dataset.reconcile", left="sales.people", right="sales.people", keys=["id", "note"]
        )
    )
    assert same.report["matched"] is True


@pytest.mark.parametrize(
    "refused",
    [
        {"float_tolerance": -1.0},
        {"float_tolerance": float("nan")},
        {"float_tolerance": float("inf")},
        {"keys": []},
        {"group_by": ["note"]},
    ],
)
def test_reconcile_s_bad_params_are_refused_while_planning(j, refused):
    params = {"left": "sales.people", "right": "sales.people", "keys": ["id"], **refused}
    with pytest.raises(HandlerError) as e:
        plan_of(j, "auditor.audit", run="dataset.reconcile", params=params)
    assert e.value.code == "INVALID_PARAMS"
    assert error(audit(j, "dataset.reconcile", **params)).code == "INVALID_PARAMS"


def test_a_sample_holding_nan_or_infinity_comes_back_from_the_job_as_text(j):
    """The report crosses the wire twice (the check's runtime result, then the job's): strict
    JSON, which has no NaN."""
    rows = pa.table({"x": [float("nan"), float("inf"), float("-inf"), 1.0]})
    ok(write(j, "sales.odd", rows))
    rules = [{"type": "sql", "sql": "SELECT * FROM data WHERE x != 1.0"}]
    res = audit(j, "dataset.check", table="sales.odd", rules=rules)
    assert error(res).code == "RULE_FAILED"
    assert sorted(r["x"] for r in res.report["verdicts"][0]["sample"]) == [
        "-Infinity",
        "Infinity",
        "NaN",
    ]
