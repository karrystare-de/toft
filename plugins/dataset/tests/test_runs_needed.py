"""Which runs of history the lakes' pages need (`dataset.needs_runs`)."""

from __future__ import annotations

from typing import Any

from toft_dataset.runs_needed import NeedsRunsOfTables


class Needs(NeedsRunsOfTables):
    """One that history answers so."""

    def __init__(self, checks: list[dict[str, Any]]) -> None:
        self.checks = checks

    def last_texts(self, operation: str) -> list[str]:
        return []

    def last_runs(self, **asked: Any) -> list[str]:
        return []

    def latest(self, **asked: Any) -> dict[str, Any]:
        return {"latest": self.checks}


def test_the_check_that_was_made_last_is_needed_though_the_clock_was_put_back():
    """That of the newest version, and the last one: a table that was made again counts from 0."""

    def check(run_id: str, version: int, came: int) -> dict[str, Any]:
        return {"run_id": run_id, "came": came, "report": {"table": "s.t", "version": version}}

    needs = Needs([check("R9", 7, 1), check("R8", 0, 2), check("R1", 1, 3)])
    assert set(needs.needed()) == {"R9", "R1"}
