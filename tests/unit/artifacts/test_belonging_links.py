"""`artifacts.linked` and `artifacts.relink`: what a module that groups artifacts (the work
plugin's initiatives) asks of links, many at once."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from typing import Any

import pytest

from toft.core.tenant import toft_home
from toft.session import Session
from toft.testing import clock_at

from .conftest import as_, err, ok, reg

RUN = "run:01ARZ3NDEKTSV4RRFFQ69G5FAV"


def rows(sql: str, level: str = "acme") -> list[tuple[Any, ...]]:
    path = toft_home() / "tenants" / level / "catalogs" / "artifacts.sqlite"
    with closing(sqlite3.connect(path)) as con, con:
        return con.execute(sql).fetchall()


def part(source: str, target: str) -> dict[str, str]:
    return {"source": source, "type": "part_of", "target": target}


def relink(s, **params):
    return as_(s, "maker", "artifacts.relink", **params)


def linked(s, *ids: str, **params) -> list[tuple[str, str, str, str]]:
    found = ok(s.read("artifacts.linked", ids=list(ids), **params))["links"]
    return [(one["of"], one["direction"], one["type"], one["id"]) for one in found]


def test_the_links_of_several_artifacts_come_in_one_read(s):
    a, b, c = reg(s, "a"), reg(s, "b"), reg(s, "c")
    ok(relink(s, add=[part(a, c), part(b, c), {"source": c, "type": "related_to", "target": RUN}]))
    assert sorted(linked(s, c, a)) == sorted([
        (c, "<-", "part_of", a), (c, "<-", "part_of", b), (c, "->", "related_to", RUN),
        (a, "->", "part_of", c),
    ])  # fmt: skip
    assert linked(s, c, type="part_of", direction="out") == []
    (one, *_) = ok(s.read("artifacts.linked", ids=[a]))["links"]
    assert (one["end_type"], one["name"], one["status"]) == ("report", "c", "active")
    assert one["link_id"] and one["created_at"] and one["written_by"] == "owner"
    run = ok(s.read("artifacts.linked", ids=[c], direction="out"))["links"][0]
    assert (run["end_type"], run["name"], run["status"]) == ("run", "", None)


def test_what_is_gone_or_in_the_trash_says_so(s):
    a, b, c = reg(s, "a"), reg(s, "b"), reg(s, "c")
    ok(relink(s, add=[part(a, c), {"source": c, "type": "related_to", "target": b}]))
    ok(as_(s, "maker", "artifacts.set_status", id=a, status="archived", because="gone"))
    ok(as_(s, "maker", "artifacts.remove", id=b))
    found = {one["id"]: one["status"] for one in ok(s.read("artifacts.linked", ids=[c]))["links"]}
    assert found == {a: "trashed", b: "missing"}


def test_personal_s_links_are_read_from_a_tenant_as_the_tenant_names_them(home):
    with Session("personal") as mine:
        whole, one = reg(mine, "whole"), reg(mine, "one")
        ok(relink(mine, add=[part(one, whole)]))
        assert linked(mine, f"personal:{whole}") == [(f"personal:{whole}", "<-", "part_of", one)]
    ref = f"personal:{whole}"
    with Session("acme") as s:
        a = reg(s, "a")
        ok(relink(s, add=[{"source": a, "type": "related_to", "target": ref}]))
        assert sorted(linked(s, ref)) == sorted([
            (ref, "<-", "part_of", f"personal:{one}"), (ref, "<-", "related_to", a),
        ])  # fmt: skip
        (found,) = ok(s.read("artifacts.linked", ids=[a]))["links"]
        assert (found["id"], found["name"]) == (ref, "personal:whole")
        err(relink(s, add=[part(ref, a)]), "PERSONAL_READ_ONLY")


def test_links_and_the_inbox_change_together_and_go_back(s):
    a, b, c = reg(s, "a", unsorted=True), reg(s, "b"), reg(s, "c")
    old = ok(s.dispatch("artifacts.link", source=a, type="part_of", target=b))["link_id"]
    done = ok(relink(s, add=[part(a, c), part(b, c)], drop=[old], sort=[a, b]))
    assert [one["id"] for one in done["dropped"]] == [old] and done["sorted"] == [a]
    assert sorted(linked(s, c)) == sorted([(c, "<-", "part_of", a), (c, "<-", "part_of", b)])
    assert ok(s.dispatch("artifacts.get", id=a))["unsorted"] is False
    ok(relink(s, drop=[one["id"] for one in done["added"]], restore=done["dropped"], unsort=[a]))
    assert linked(s, c) == [] and linked(s, a) == [(a, "->", "part_of", b)]
    (back,) = ok(s.read("artifacts.linked", ids=[a]))["links"]
    assert (back["link_id"], back["created_at"]) == (old, done["dropped"][0]["created_at"])
    assert ok(s.dispatch("artifacts.get", id=a))["unsorted"] is True


def test_a_look_refuses_what_the_change_would_be_and_changes_nothing(s):
    a, b, c = reg(s, "a", unsorted=True), reg(s, "b"), reg(s, "c")
    old = ok(s.dispatch("artifacts.link", source=a, type="part_of", target=b))["link_id"]
    before = rows("SELECT * FROM artifacts"), rows("SELECT * FROM links")
    asked = {"add": [part(a, c)], "drop": [old], "sort": [a], "look": True}
    said = ok(relink(s, **asked))
    assert [one["id"] for one in said["dropped"]] == [old] and said["sorted"] == [a]
    assert (rows("SELECT * FROM artifacts"), rows("SELECT * FROM links")) == before
    ok(s.dispatch("artifacts.unlink", link_id=old))
    err(relink(s, **asked), "LINK_GONE")


def test_a_change_that_is_taken_back_is_as_if_it_had_not_been(s):
    """But for one that was changed since, in the same moment too."""
    a, b = reg(s, "a"), reg(s, "b")

    def changed() -> dict[str, str]:
        marks = ok(s.dispatch("artifacts.marks", ids=[a, b]))["artifacts"]
        return {one["id"]: one["changed"] for one in marks}

    with clock_at(datetime(2031, 5, 6, 9, tzinfo=UTC)):
        before = changed()
        ok(relink(s, unsort=[a, b]))
        left = changed()
        assert left[a] != before[a] and left[b] != before[b]
        times = {id_: [before[id_], left[id_]] for id_ in (a, b)}
        ok(s.dispatch("artifacts.tag", id=b, tags=["later"]))  # b was changed since
        later = changed()[b]
        ok(relink(s, sort=[a], takes_back=times))
        assert changed() == before | {b: later} and later not in times[b]


def test_a_link_that_is_there_is_not_made_twice(s):
    a, c = reg(s, "a"), reg(s, "c")
    first = ok(relink(s, add=[part(a, c)]))["added"][0]
    again = ok(relink(s, add=[part(a, c)]))
    assert again["added"] == [] and len(linked(s, c)) == 1
    assert ok(s.dispatch("artifacts.unlink", link_id=first["id"]))["link_id"] == first["id"]


@pytest.mark.parametrize(
    ("wrong", "code"),
    [
        ({"add": [{"source": "{a}", "type": "part_of", "target": "GONE"}]}, "ARTIFACT_NOT_FOUND"),
        ({"add": [{"source": "{a}", "type": "supersedes", "target": "{c}"}]}, "INVALID_PARAMS"),
        ({"add": [{"source": "{a}", "type": "about", "target": "{c}"}]}, "INVALID_PARAMS"),
        ({"add": [{"source": "{a}", "target": "{c}"}]}, "INVALID_PARAMS"),
        ({"add": [{"source": "{a}", "type": "part_of", "target": "{a}"}]}, "SELF_LINK"),
        ({"drop": ["GONE"]}, "LINK_GONE"),
    ],
)
def test_what_can_t_be_done_changes_nothing(s, wrong, code):
    a, b, c = reg(s, "a", unsorted=True), reg(s, "b"), reg(s, "c")
    ids = {"a": a, "c": c}
    wrong = {
        key: [
            {k: v.format(**ids) for k, v in one.items()} if isinstance(one, dict) else one
            for one in each
        ]
        for key, each in wrong.items()
    }
    given = {"sort": [a], **wrong, "add": [part(b, c), *wrong.get("add", [])]}
    err(relink(s, **given), code)
    assert linked(s, c) == [] and ok(s.dispatch("artifacts.get", id=a))["unsorted"] is True


def test_only_a_module_relinks(s):
    err(s.dispatch("artifacts.relink", add=[]), "NOT_OWNER")


def test_a_module_s_link_becomes_the_owner_s_and_can_be_a_module_s_again(s):
    """The module would drop its own one day; what the owner asked for, nobody does."""
    a, c = reg(s, "a"), reg(s, "c")
    ok(as_(s, "maker", "artifacts.link", source=a, type="part_of", target=c))
    (theirs,) = rows("SELECT * FROM links")
    assert "maker" in theirs
    said = ok(relink(s, add=[part(a, c)]))
    assert (said["links_added"], said["links_dropped"]) == (1, 1)
    (own,) = rows("SELECT * FROM links")
    assert own == tuple("owner" if value == "maker" else value for value in theirs)
    drop = [link["id"] for link in said["added"]]
    ok(relink(s, drop=drop, restore=said["dropped"]))
    assert rows("SELECT * FROM links") == [theirs]


def test_links_of_personal_s_that_can_t_be_read_are_an_error_not_none(home):
    with Session("personal") as mine:
        one = reg(mine, "one")
    rows("PRAGMA user_version = 1", level="personal")
    with Session("acme") as s:
        err(s.read("artifacts.linked", ids=[f"personal:{one}"]), "CATALOG_OUTDATED")


def test_tags_are_changed_with_the_links_and_not_when_they_are_others_by_now(s):
    a, b = reg(s, "a"), reg(s, "b")
    ok(s.dispatch("artifacts.tag", id=a, tags=["oracle"]))

    def tags():
        return ok(s.dispatch("artifacts.get", id=a))["tags"]

    to_dwh = {a: {"was": ["oracle"], "now": ["dwh"]}}
    ok(relink(s, tags=to_dwh, look=True))
    assert tags() == ["oracle"]
    ok(relink(s, tags=to_dwh))
    assert tags() == ["dwh"]
    err(relink(s, tags=to_dwh, add=[part(a, b)]), "TAGS_CHANGED")
    assert linked(s, a) == []
    ok(relink(s, tags={a: {"was": ["dwh"], "now": []}}))
    assert tags() == []


# -- the runs that links lead to ------------------------------------------------------------------


def test_toft_s_own_link_to_a_run_does_not_hold_it_and_each_other_one_does(s):
    """What a run wrote is linked to it by the module, each time it runs: that link goes with the
    run. One of the same type that the owner made, and one that a module made for them, stay."""
    table = reg(s, "a")
    by_toft, by_owner, taken_over, for_owner = (
        str(s.dispatch("artifacts.find").run_id) for _ in range(4)
    )
    made = {"source": table, "type": "produced_by"}
    for run in (by_toft, taken_over):
        ok(as_(s, "maker", "artifacts.link", **made, target=f"run:{run}"))
    for run in (by_owner, taken_over):
        ok(s.dispatch("artifacts.link", **made, target=f"run:{run}"))
    belongs = {"source": table, "type": "part_of", "target": f"run:{for_owner}"}
    ok(as_(s, "maker", "artifacts.link", **belongs))
    needed = ok(s.read("artifacts.needs_runs"))["runs"]
    assert needed == sorted([by_owner, taken_over, for_owner])
    every = [by_toft, by_owner, taken_over, for_owner]
    dropped = ok(as_(s, "maker", "artifacts.forget_runs", runs=every))
    assert dropped == {"dropped": 1}
    left = {target for (target,) in rows("SELECT target FROM links")}
    assert left == {f"run:{run}" for run in needed}
    assert ok(s.dispatch("artifacts.doctor"))["findings"] == []


def test_runs_are_forgotten_by_toft_alone_and_make_no_catalog(home):
    with Session("beta") as s:
        err(s.dispatch("artifacts.forget_runs", runs=[]), "CHILD_ONLY")
        assert ok(as_(s, "maker", "artifacts.forget_runs", runs=["A"])) == {"dropped": 0}
    assert not (home / "tenants/beta/catalogs/artifacts.sqlite").exists()
