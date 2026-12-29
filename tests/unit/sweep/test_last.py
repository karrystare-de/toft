"""`@last` and `@last-run`, one call of each kind of name that they fill: the thing that a run
touched last, whichever it is, typed in a terminal."""

from __future__ import annotations

import pytest

from toft.modules import MODULES

# kind -> an operation that shows one, its param, and what in the answer is the thing's name
SHOWS = {
    "artifact": ("artifacts.get", "id", "id"),
    "document": ("docs.show", "doc", "id"),
    "initiative": ("work.initiative_show", "initiative", "id"),
    "lake_table": ("dataset.show", "table", "table"),
    "library_file": ("docs.library_show", "file", "id"),
    "pipeline": ("pipeline.show", "name", "name"),
    "preset": ("runs.preset_show", "name", "name"),
    "profile": ("vault.show", "name", "name"),
    "project": ("storage.project_status", "scope", "scope"),
    "query": ("query.show", "name", "name"),
    "runtime": ("runtimes.show", "name", "name"),
    "schedule_entry": ("schedule.show", "entry", "id"),
    "scope": ("storage.show", "scope", "name"),
    "work_task": ("work.show", "task", "id"),
}


def test_each_kind_that_a_module_fills_is_here():
    filled = {word: kinds.types for m in MODULES for word, kinds in m.shortcuts.items()}
    assert filled == {"@last": SHOWS.keys(), "@last-run": {"run", "failed_run"}}


@pytest.mark.parametrize("kind", SHOWS)
def test_it_is_the_one_of_its_kind_that_a_run_touched_last(place, capsys, kind):
    operation, param, key = SHOWS[kind]
    at = place(operation)
    touched = at.call("artifacts.recent", of=kind, limit=50).report["artifacts"]
    there = [one for one in touched if one["status"] == "active"]  # a dropped table is refused
    for one in (there[-1], there[0]):
        at.call("artifacts.describe", id=one["id"], text="It is touched.").raise_for_error()
        typed = at.typed("--json", *at.words(**{param: "@last"}), capsys=capsys)
        assert typed.code == 0, typed.err
        assert typed.result.report[key] in (one["id"], one["name"]), typed.result.report


def test_the_last_run_is_the_one_before_it(place, capsys):
    at = place("runs.show")
    for operation in ("storage.list", "work.doctor"):
        was = at.call(operation).raise_for_error().run_id
        typed = at.typed("--json", *at.words(run_id="@last-run"), capsys=capsys)
        assert typed.code == 0 and typed.result.report["run_id"] == was


def test_the_last_run_is_one_that_failed_when_it_did(place, capsys):
    at = place("day.seen")
    assert not at.call("docs.archive", doc="no such document").ok
    typed = at.typed("--json", *at.words(runs=["@last-run"]), capsys=capsys)
    assert typed.code == 0 and typed.result.report["seen"] == 1, typed.err
