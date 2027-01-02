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


def links_of(s, *ids):
    """What a parcel has of the links of `ids`, as the parcel plugin writes them."""
    said = ok(s.read("artifacts.linked", ids=list(ids), direction="out"))["links"]
    own = ("type", "revision", "written_by", "created_at")
    return [{"source": one["of"], "target": one["id"]} | {k: one[k] for k in own} for one in said]


def taken_links(s, *links, **args):
    done = ok(as_(s, "maker", "artifacts.take_links", links=list(links), **args))
    return done["made"], done["left_out"]


def test_links_come_back_as_they_were_once_both_ends_are_there(s):
    a, b = reg(s, "q3"), reg(s, "q4")
    ok(s.dispatch("artifacts.link", source=a, type="explains", target=b))
    ok(s.dispatch("artifacts.set_status", id=a, status="superseded", superseded_by=b))
    about, links = carried(s, a, b), links_of(s, a, b)
    assert len(links) == 2 and about[a]["archived"]
    ok(as_(s, "maker", "artifacts.remove_all", ids=[a, b]))
    ok(taken_in(s, id=a, **about[a]))

    assert taken_links(s, *links) == (0, 2)
    ok(taken_in(s, id=b, **about[b]))
    assert taken_links(s, *links) == (2, 0)
    assert taken_links(s, *links) == (0, 0)  # they are there

    assert links_of(s, a, b) == links
    got = ok(s.dispatch("artifacts.get", id=a))
    assert (got["status"], got["superseded_by"]) == ("superseded", b)
    assert got["updated_at"] == about[a]["updated_at"]


def test_a_link_that_its_module_made_meanwhile_gets_the_time_it_had(s):
    a, b = reg(s, "q3"), reg(s, "q4")
    ok(as_(s, "maker", "artifacts.link", source=a, type="mentions", target=b))
    ok(s.dispatch("artifacts.link", source=b, type="explains", target=a))
    now = links_of(s, a, b)
    was = [link | {"created_at": WHEN["created_at"]} for link in now]
    was[1]["written_by"] = "maker"

    assert taken_links(s, *was) == (0, 0)

    assert links_of(s, a, b) == [was[0], now[1]]  # the second is the owner's own here


def test_no_link_is_made_again_between_two_that_were_here(s):
    a, b, c = reg(s, "q3"), reg(s, "q4"), reg(s, "q5")
    link = {"type": "explains", "written_by": "owner", "created_at": WHEN["created_at"]}
    links = [link | {"source": x, "target": y} for x, y in ((a, b), (b, c), (c, a))]

    assert taken_links(s, *links, came=[]) == (0, 3)
    assert taken_links(s, *links, came=[c]) == (2, 1)

    assert {(one["source"], one["target"]) for one in links_of(s, a, b, c)} == {(b, c), (c, a)}


def test_a_link_that_toft_does_not_know_is_left_out_and_no_link_is_refused(s):
    a, b = reg(s, "q3"), reg(s, "q4")
    link = {"source": a, "target": b, "type": "explains", "revision": None,
            "written_by": "owner", "created_at": WHEN["created_at"]}  # fmt: skip

    assert taken_links(s, link | {"type": "sings_of"}, link | {"target": a}) == (0, 2)
    for odd in ({"created_at": "now"}, {"written_by": "a b"}, {"target": 1}):
        result = as_(s, "maker", "artifacts.take_links", links=[link, link | odd])
        err(result, "PARCEL_THING_INVALID")
    assert links_of(s, a) == []


def supersedes(source, target):
    return {"type": "supersedes", "source": source, "target": target, "written_by": "owner",
            "created_at": WHEN["created_at"]}  # fmt: skip


def of(s, id_):
    got = ok(s.dispatch("artifacts.get", id=id_))
    return got["status"], got["superseded_by"]


def test_nothing_that_was_here_before_loses_its_place_to_one_that_came(s):
    away, active, came = reg(s, "q1"), reg(s, "q2"), ok(taken_in(s))["id"]
    ok(s.dispatch("artifacts.set_status", id=away, status="archived"))

    links = [supersedes(came, away), supersedes(came, active)]
    assert taken_links(s, *links, came=[came]) == (0, 2)

    assert of(s, away) == ("archived", None) and of(s, active) == ("active", None)
    assert links_of(s, came, away, active) == []


def test_one_that_came_loses_its_place_to_one_that_was_here_when_it_was_put_away(s):
    mine, active = reg(s, "q1"), ok(taken_in(s, name="q2"))["id"]
    away = ok(taken_in(s, archived=True))["id"]

    links = [supersedes(mine, away), supersedes(mine, active)]
    assert taken_links(s, *links, came=[away, active]) == (1, 1)

    assert of(s, away) == ("superseded", mine) and of(s, active) == ("active", None)
    assert [one["target"] for one in links_of(s, mine)] == [away]


def test_two_that_took_each_other_s_place_are_refused(s):
    a, b = reg(s, "q3"), reg(s, "q4")
    for one in (a, b):
        ok(s.dispatch("artifacts.set_status", id=one, status="archived"))

    links = [supersedes(a, b), supersedes(b, a)]
    result = as_(s, "maker", "artifacts.take_links", links=links)

    err(result, "SUPERSEDES_CYCLE")
    assert ok(s.dispatch("artifacts.get", id=b))["status"] == "archived"
