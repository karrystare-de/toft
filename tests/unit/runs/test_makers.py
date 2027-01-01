"""`runs.makers`: what made each of some runs. The Lakes screen asks it of a table's versions."""

from __future__ import annotations

from toft.session import Session

from .conftest import ok


def makers(s, *runs: str) -> dict[str, dict]:
    report = ok(s.read("runs.makers", runs=list(runs)))["runs"]
    return {row["run_id"]: row for row in report}


def test_a_part_says_what_it_is_a_part_of_and_what_that_was_about(s):
    s.dispatch("probe.parent", text="nightly")
    runs = ok(s.read("runs.list", all=True))["runs"]
    by_operation = {run["operation"]: run["run_id"] for run in runs}
    found = makers(s, *by_operation.values())
    child = found[by_operation["probe.nest"]]
    assert (child["operation"], child["parent_operation"], child["parent_about"]) == (
        "probe.nest", "probe.parent", "nightly",
    )  # fmt: skip
    assert found[by_operation["probe.parent"]]["parent_operation"] is None


def test_one_that_is_no_part_says_where_it_was_started_and_a_run_that_is_not_there_nothing(s):
    first = s.dispatch("probe.ok")
    (listed,) = ok(s.read("runs.list", wide=True))["runs"]
    assert makers(s, first.run_id, first.run_id, "gone") == {
        first.run_id: {
            "run_id": first.run_id,
            "operation": "probe.ok",
            "opened_by": listed["opened_by"],
            "notebook": None,
            "parent_operation": None,
            "parent_about": None,
        }
    }


def test_a_history_that_is_not_there_has_none(home, specs):
    with Session("personal", opened_by="script", specs=specs) as s:
        assert makers(s, "R") == {}
