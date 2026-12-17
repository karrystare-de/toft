"""Links: one fixed list of types, targets that are artifacts, runs or (from a tenant)
personal artifacts, and unlink by id (ticket 13, criterion 5)."""

from __future__ import annotations

import pytest

from toft.session import Session

from .conftest import as_, err, ok, reg

LINK_TYPES = (
    "explains", "supports", "references", "derived_from", "produced_by", "depends_on",
    "part_of", "supersedes", "related_to", "implements", "used_by", "alternative_to",
    "solves", "validates", "mentions",
)  # fmt: skip


@pytest.mark.parametrize("link_type", LINK_TYPES)
def test_link_takes_each_type_of_the_list(s, link_type):
    a, b = reg(s, "a"), reg(s, "b")
    report = ok(s.dispatch("artifacts.link", source=a, type=link_type, target=b))
    (row,) = ok(s.dispatch("artifacts.related", id=a, direction="out"))["links"]
    assert (row["type"], row["id"], row["link_id"]) == (link_type, b, report["link_id"])


def test_another_type_is_invalid_params_with_the_close_name(s):
    a, b = reg(s, "a"), reg(s, "b")
    e = err(s.dispatch("artifacts.link", source=a, type="derivd_from", target=b), "INVALID_PARAMS")
    assert "Did you mean `derived_from`?" in e.hint
    err(s.dispatch("artifacts.link", source=a, type="blocks", target=b), "INVALID_PARAMS")


def test_linking_twice_changes_nothing(s):
    a, b = reg(s, "a"), reg(s, "b")
    link = ok(s.dispatch("artifacts.link", source=a, type="derived_from", target=b))["link_id"]
    again = ok(s.dispatch("artifacts.link", source=a, type="derived_from", target=b))
    assert again["link_id"] == link and "already" in again["note"]


def test_a_link_to_itself_is_self_link(s):
    a = reg(s, "a")
    e = err(s.dispatch("artifacts.link", source=a, type="related_to", target=a), "SELF_LINK")
    assert "toft artifacts find" in e.hint


def test_a_run_of_this_level_is_a_target(s):
    a = reg(s, "a")
    run_id = as_(s, "maker", "artifacts.register", type="note", name="d").run_id
    ok(s.dispatch("artifacts.link", source=a, type="produced_by", target=f"run:{run_id}"))
    (row,) = ok(s.dispatch("artifacts.related", id=a))["links"]
    assert (row["id"], row["end_type"], row["name"]) == (f"run:{run_id}", "run", "maker.call")
    err(s.dispatch("artifacts.link", source=a, type="produced_by", target="run:ZZZZ"),
        "RUN_NOT_FOUND")  # fmt: skip
    e = err(s.dispatch("artifacts.link", source=a, type="supersedes", target=f"run:{run_id}"),
            "INVALID_PARAMS")  # fmt: skip
    assert "artifact" in e.hint


def test_a_personal_artifact_is_a_target_from_a_tenant(s):
    with Session("personal") as p:  # personal's own session, apart from the current one
        mine = ok(p.dispatch("maker.call", op="artifacts.register",
                             args={"type": "note", "name": "orders"}))["id"]  # fmt: skip
    a = reg(s, "a")
    by_id = ok(
        s.dispatch("artifacts.link", source=a, type="derived_from", target=f"personal:{mine}")
    )
    assert by_id["target"] == f"personal:{mine}"
    ok(s.dispatch("artifacts.unlink", link_id=by_id["link_id"]))
    by_name = ok(
        s.dispatch("artifacts.link", source=a, type="derived_from", target="personal:orders")
    )
    assert by_name["target"] == f"personal:{mine}"  # kept by id: a rename breaks nothing
    (row,) = ok(s.dispatch("artifacts.related", id=a))["links"]
    assert (row["id"], row["name"], row["status"]) == (
        f"personal:{mine}",
        "personal:orders",
        "active",
    )
    err(s.dispatch("artifacts.link", source=a, type="derived_from", target="personal:nothing"),
        "ARTIFACT_NOT_FOUND")  # fmt: skip
    e = err(s.dispatch("artifacts.link", source="personal:orders", type="explains", target=a),
            "PERSONAL_READ_ONLY")  # fmt: skip
    assert "personal session" in e.hint
    err(s.dispatch("artifacts.link", source=a, type="supersedes", target="personal:orders"),
        "PERSONAL_READ_ONLY")  # fmt: skip


def test_unlink_takes_a_link_id(s):
    a, b = reg(s, "a"), reg(s, "b")
    link = ok(s.dispatch("artifacts.link", source=a, type="supports", target=b))["link_id"]
    ok(s.dispatch("artifacts.unlink", link_id=link[:20].lower()))  # its first part, any case
    assert ok(s.dispatch("artifacts.related", id=a))["links"] == []
    e = err(s.dispatch("artifacts.unlink", link_id=link), "LINK_NOT_FOUND")
    assert "toft artifacts related" in e.hint


def test_a_personal_link_is_named_personal_and_read_only_from_a_tenant(s):
    """`related` and `graph` name a link personal's catalog keeps `personal:<link_id>`; from a
    tenant it is read-only, as every personal artifact is. In personal's own session the
    prefix names its own."""
    with Session("personal") as p:  # personal's own session, apart from the current one
        x, y = reg(p, "plum notes", "note"), reg(p, "plum tips", "note")
        link = ok(p.dispatch("artifacts.link", source=x, type="related_to", target=y))["link_id"]
        mine = reg(s, "plum report")
        ours = ok(
            s.dispatch("artifacts.link", source=mine, type="references", target=f"personal:{x}")
        )
        lines = ok(s.dispatch("artifacts.related", id=f"personal:{x}"))["links"]
        assert {(r["link_id"], r["id"]) for r in lines} == {
            (f"personal:{link}", f"personal:{y}"),
            (ours["link_id"], mine),  # the tenant's own link to it
        }
        graphed = {x["id"] for x in ok(s.dispatch("artifacts.graph"))["links"]}
        assert graphed == {f"personal:{link}", ours["link_id"]}
        for given in (f"personal:{link}", f"personal:{link[:20]}"):
            e = err(s.dispatch("artifacts.unlink", link_id=given), "PERSONAL_READ_ONLY")
            assert "personal session" in e.hint
        ok(p.dispatch("artifacts.unlink", link_id=f"personal:{link}"))
        assert ok(p.dispatch("artifacts.related", id=x))["links"] == []


def test_unlinking_a_supersedes_link_makes_the_target_active_again(s):
    old, new = reg(s, "v1"), reg(s, "v2")
    link = ok(s.dispatch("artifacts.link", source=new, type="supersedes", target=old))["link_id"]
    ok(s.dispatch("artifacts.unlink", link_id=link))
    got = ok(s.dispatch("artifacts.get", id=old))
    assert (got["status"], got["superseded_by"]) == ("active", None)
