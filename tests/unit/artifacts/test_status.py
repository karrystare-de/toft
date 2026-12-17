"""Status, stage and the inbox flag: set_status archives or supersedes, set_stage moves an
artifact through the stages in any order, sort clears `unsorted` (ticket 13, criterion 4)."""

from __future__ import annotations

import pytest

from .conftest import err, ok, reg

STAGES = (
    "captured", "researching", "designed", "building", "validated", "reusable", "in_use",
    "archived",
)  # fmt: skip


def get(s, aid: str) -> dict:
    return ok(s.dispatch("artifacts.get", id=aid))


def test_supersedes_and_status_stay_in_step(s):
    old, new, newer = reg(s, "v1"), reg(s, "v2"), reg(s, "v3")
    ok(s.dispatch("artifacts.link", source=new, type="supersedes", target=old))
    got = get(s, old)
    assert got["status"] == "superseded" and got["superseded_by"] == new
    ok(s.dispatch("artifacts.set_status", id=new, status="superseded", superseded_by=newer))
    links = ok(s.dispatch("artifacts.related", id=newer, direction="out"))["links"]
    assert [(r["type"], r["id"]) for r in links] == [("supersedes", new)]
    e = err(s.dispatch("artifacts.set_status", id=old, status="superseded"), "INVALID_PARAMS")
    assert "--superseded-by" in e.hint
    ok(s.dispatch("artifacts.set_status", id=old, status="active"))  # drops the link too
    assert ok(s.dispatch("artifacts.related", id=new, direction="out"))["links"] == []
    err(s.dispatch("artifacts.set_status", id=old, status="superseded", superseded_by=old),
        "SELF_LINK")  # fmt: skip


def test_a_supersede_cycle_is_refused(s):
    a, b, c = reg(s, "a"), reg(s, "b"), reg(s, "c")
    ok(s.dispatch("artifacts.link", source=b, type="supersedes", target=a))
    ok(s.dispatch("artifacts.set_status", id=b, status="superseded", superseded_by=c))
    e = err(s.dispatch("artifacts.link", source=a, type="supersedes", target=b),
            "SUPERSEDES_CYCLE")  # fmt: skip
    assert "set_status" in e.hint
    err(s.dispatch("artifacts.set_status", id=c, status="superseded", superseded_by=a),
        "SUPERSEDES_CYCLE")  # fmt: skip
    assert get(s, c)["status"] == "active"  # nothing changed


@pytest.mark.parametrize("order", [STAGES, STAGES[::-1], ("in_use", "captured", "validated")])
def test_set_stage_takes_every_stage_in_any_order(s, order):
    a = reg(s, "idea")
    for stage in order:
        ok(s.dispatch("artifacts.set_stage", id=a, stage=stage))
        assert get(s, a)["stage"] == stage


def test_archived_stage_archives_and_leaving_it_brings_the_artifact_back(s):
    a = reg(s, "design", stage="designed")
    ok(s.dispatch("artifacts.set_stage", id=a, stage="archived"))
    assert (get(s, a)["stage"], get(s, a)["status"]) == ("archived", "archived")
    ok(s.dispatch("artifacts.set_stage", id=a, stage="building"))  # revisited
    assert (get(s, a)["stage"], get(s, a)["status"]) == ("building", "active")
    e = err(s.dispatch("artifacts.set_stage", id=a, stage="done"), "INVALID_PARAMS")
    assert "captured" in e.hint


def test_sort_clears_unsorted(s):
    a = reg(s, "captured note", "note", unsorted=True)
    report = ok(s.dispatch("artifacts.sort", id=a))
    assert report["unsorted"] is False and get(s, a)["unsorted"] is False
    assert "already" in ok(s.dispatch("artifacts.sort", id=a))["note"]
