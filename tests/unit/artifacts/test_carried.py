"""`artifacts.carried` and `artifacts.take_in`: an artifact's way into a parcel and out of it."""

from __future__ import annotations

from toft.core.ids import new_id

from .conftest import MARKER, as_, err, ok, reg

WHEN = {
    "created_at": "2026-11-02T08:00:00.000+00:00",
    "updated_at": "2026-12-01T09:30:00.123+00:00",
}


def carried(s, *ids):
    return ok(s.read("artifacts.carried", ids=list(ids)))["artifacts"]


def taken_in(s, who="maker", **args):
    given = {"type": "report", "name": "q3", "id": new_id(), **WHEN, **args}
    return as_(s, who, "artifacts.take_in", **given)


def test_what_is_said_of_one_comes_back_as_it_was_under_its_id(s):
    a = reg(s, "q3", tags=["finance/q3"], description="What a quarter cost.", stage="building")
    there = carried(s, a, new_id())
    assert list(there) == [a]  # one that is not there is left out
    about = there[a]
    assert about["type"] == "report" and about["stage"] == "building"
    ok(as_(s, "maker", "artifacts.remove", id=a))

    ok(taken_in(s, id=a, **about))

    assert carried(s, a)[a] == about
    got = ok(s.dispatch("artifacts.get", id=a))
    assert got["created_at"] == about["created_at"] and got["made_in"] == "main"


def test_one_that_was_put_away_comes_so_and_gives_no_name_up(s):
    here = reg(s, "q3")
    there = ok(taken_in(s, archived=True, stage="archived", prior_stage="building"))["id"]

    about = carried(s, there)[there]
    assert (about["archived"], about["prior_stage"]) == (True, "building")
    assert about["updated_at"] == WHEN["updated_at"]
    assert carried(s, here)[here]["archived"] is False


def test_one_that_another_took_the_place_of_comes_as_one_that_was_put_away(s):
    old, new = reg(s, "q3", stage="building"), reg(s, "q4")
    ok(s.dispatch("artifacts.set_status", id=old, status="superseded", superseded_by=new))

    about = carried(s, old)[old]
    assert (about["archived"], about["stage"], about["prior_stage"]) == (
        True, "archived", "building",
    )  # fmt: skip


def test_a_name_that_another_one_has_and_an_id_that_is_here_are_refused(s):
    a = reg(s, "q3")

    err(taken_in(s), "ARTIFACT_EXISTS")
    err(taken_in(s, dry_run=True), "ARTIFACT_EXISTS")
    err(taken_in(s, id=a, name="another"), "ARTIFACT_HERE")
    assert carried(s, a)[a]["name"] == "q3"


def test_a_module_takes_in_its_own_types_alone_and_no_person_does(s):
    err(taken_in(s, who="writer"), "INVALID_PARAMS")
    err(taken_in(s, id="../../x"), "INVALID_PARAMS")
    given = {"type": "report", "name": "q3", "id": new_id(), **WHEN}
    err(s.dispatch("artifacts.take_in", **given), "INVALID_PARAMS")  # no person gives an id
    err(as_(s, "maker", "artifacts.register", type="report", name="q3", id=new_id()), "NOT_OWNER")


def test_what_looks_like_a_secret_is_no_description_wherever_it_came_from(s):
    error = err(taken_in(s, description=f"password={MARKER}"), "SECRET_IN_TEXT")
    assert MARKER not in f"{error.message} {error.hint}"
