"""`artifacts.graph`: a level's nodes and links for a filter, or one artifact's neighbours to
a depth (ticket 14, criteria 5-7)."""

from __future__ import annotations

import itertools
import random
import sqlite3

import pyarrow as pa
import pytest

from toft.artifacts.catalog import ArtifactCatalog, LinkRow, now
from toft.core.errors import HandlerError
from toft.core.ids import new_id
from toft.core.tenant import TenantContext
from toft.session import Session, operations

from .conftest import as_, err, ok, reg

NODE = ("id", "type", "name", "level", "stage", "status")
LINK = ("id", "source", "type", "target", "written_by")


def graph(s, **kw) -> dict:
    return ok(s.dispatch("artifacts.graph", **kw))


def node_ids(found: dict) -> set[str]:
    return {n["id"] for n in found["nodes"]}


def link_ends(found: dict) -> set[tuple[str, str, str]]:
    return {(x["source"], x["type"], x["target"]) for x in found["links"]}


def link(s, source: str, type_: str, target: str) -> str:
    return str(
        ok(s.dispatch("artifacts.link", source=source, type=type_, target=target))["link_id"]
    )


def test_a_filter_gives_the_level_s_nodes_and_links(s):
    a = reg(s, "design", stage="designed")
    b = reg(s, "notes", "note")
    c = reg(s, "spare")
    ab = link(s, a, "explains", b)
    run_id = as_(s, "maker", "artifacts.register", type="note", name="by a run").run_id
    by_run = reg(s, "made")
    link(s, by_run, "produced_by", f"run:{run_id}")
    found = graph(s)
    assert node_ids(found) >= {a, b, c, by_run}
    (first,) = [n for n in found["nodes"] if n["id"] == a]
    assert {k: first[k] for k in NODE} == {
        "id": a,
        "type": "report",
        "name": "design",
        "level": "tenant",
        "stage": "designed",
        "status": "active",
    }
    (ab_row,) = [x for x in found["links"] if x["id"] == ab]
    assert {k: ab_row[k] for k in LINK} == {
        "id": ab,
        "source": a,
        "type": "explains",
        "target": b,
        "written_by": "owner",
    }
    assert (by_run, "produced_by", f"run:{run_id}") in link_ends(found)  # the run stays a target
    assert not any(n["id"].startswith("run:") or n["type"] == "run" for n in found["nodes"])


def test_a_filter_narrows_the_nodes_and_keeps_links_between_them(s):
    a = reg(s, "design", tags=["oracle/performance"], kind="design")
    b = reg(s, "notes", "note", tags=["oracle"])
    c = reg(s, "spare", tags=["pg"])
    link(s, a, "explains", b)
    link(s, a, "related_to", c)
    found = graph(s, tags=["oracle"])
    assert node_ids(found) == {a, b}
    assert link_ends(found) == {(a, "explains", b)}  # the link to c, left out, is not drawn
    assert node_ids(graph(s, type="note")) == {b}
    assert node_ids(graph(s, kind="design")) == {a}
    assert node_ids(graph(s, type="report", tags=["pg"])) == {c}
    e = err(s.dispatch("artifacts.graph", type="reprot"), "INVALID_PARAMS")
    assert "Did you mean `report`?" in e.hint


def test_every_status_is_drawn_and_a_broken_link_is_not(s):
    old, new = reg(s, "v1"), reg(s, "v2")
    link(s, new, "supersedes", old)
    gone = reg(s, "gone")
    link(s, new, "references", gone)
    ok(as_(s, "maker", "artifacts.remove", id=gone))
    found = graph(s)
    assert {(n["id"], n["status"]) for n in found["nodes"]} == {
        (old, "superseded"),
        (new, "active"),
    }
    assert link_ends(found) == {(new, "supersedes", old)}


def test_an_artifact_and_a_depth_give_its_neighbours_both_ways(s):
    a, b, c, d, far = (reg(s, n) for n in ("a", "b", "c", "d", "far"))
    reg(s, "apart")
    link(s, a, "derived_from", b)  # a -> b
    link(s, c, "explains", a)  # c -> a
    link(s, b, "part_of", d)  # b -> d, two steps from a
    link(s, d, "depends_on", far)  # three steps from a
    one = graph(s, id=a)
    assert node_ids(one) == {a, b, c}
    assert one["nodes"][0]["id"] == a  # the artifact asked for comes first
    assert link_ends(one) == {(a, "derived_from", b), (c, "explains", a)}
    two = graph(s, id="a", depth=2)  # by name, as any artifact field takes it
    assert node_ids(two) == {a, b, c, d}
    assert (b, "part_of", d) in link_ends(two)
    assert node_ids(graph(s, id=a, depth=3)) == {a, b, c, d, far}
    assert node_ids(graph(s, id=a, depth=3, type="note")) == {a}  # the filter narrows them
    for depth in (0, 6):
        e = err(s.dispatch("artifacts.graph", id=a, depth=depth), "INVALID_PARAMS")
        assert "--depth" in e.hint
    err(s.dispatch("artifacts.graph", id="nothing"), "ARTIFACT_NOT_FOUND")
    e = err(s.dispatch("artifacts.graph", depth=2), "INVALID_PARAMS")
    assert "artifact" in e.message


def test_a_neighbourhood_draws_the_links_between_its_outermost_artifacts(s):
    a, b, c, d = (reg(s, n) for n in ("a", "b", "c", "d"))
    link(s, a, "derived_from", b)
    link(s, c, "explains", a)
    link(s, b, "supports", c)  # both one step from a
    link(s, c, "references", d)  # d is two steps away
    found = graph(s, id=a)
    assert node_ids(found) == {a, b, c}
    assert link_ends(found) == {
        (a, "derived_from", b),
        (c, "explains", a),
        (b, "supports", c),
    }


def test_a_neighbourhood_leaves_a_broken_link_out_and_cuts_at_the_limit(s):
    a, gone = reg(s, "a"), reg(s, "gone")
    link(s, a, "references", gone)
    ok(as_(s, "maker", "artifacts.remove", id=gone))
    for n in range(3):
        link(s, reg(s, f"n{n}"), "supports", a)
    assert link_ends(graph(s, id=a)) == {(x, "supports", a) for x in node_ids(graph(s, id=a)) - {a}}
    result = s.dispatch("artifacts.graph", id=a, limit=2)
    nodes = ok(result)["nodes"]
    assert len(nodes) == 2 and nodes[0]["id"] == a
    assert [w.code for w in result.warnings] == ["GRAPH_CUT"]


def test_a_neighbourhood_keeps_a_run_as_a_link_s_target_and_never_a_node(s):
    a = reg(s, "a")
    run_id = as_(s, "maker", "artifacts.register", type="note", name="by a run").run_id
    link(s, a, "produced_by", f"run:{run_id}")
    found = graph(s, id=a, depth=3)
    assert node_ids(found) == {a}
    assert link_ends(found) == {(a, "produced_by", f"run:{run_id}")}


def test_limit_cuts_the_nodes_with_a_warning(s):
    for n in range(4):
        reg(s, f"r{n}")
    result = s.dispatch("artifacts.graph", limit=2)
    assert len(ok(result)["nodes"]) == 2
    (warning,) = result.warnings
    assert warning.code == "GRAPH_CUT" and "--limit" in (warning.hint or "")
    err(s.dispatch("artifacts.graph", limit=0), "INVALID_PARAMS")


def run_links(s, source: str, count: int) -> list[str]:
    """Links from `source` to runs of the level: their ids, the oldest first."""
    ids = []
    for n in range(count):
        run_id = as_(s, "maker", "artifacts.register", type="note", name=f"by run {n}").run_id
        ids.append(link(s, source, "produced_by", f"run:{run_id}"))
    return ids


def test_links_are_cut_to_the_newest_and_those_to_runs_take_no_room(s):
    a, b, c = (reg(s, n) for n in ("a", "b", "c"))
    first = link(s, a, "explains", b)
    runs = run_links(s, a, 3)
    second = link(s, b, "explains", c)
    third = link(s, a, "references", c)
    result = s.dispatch("artifacts.graph", link_limit=2, counted=True)
    joins = [x["id"] for x in ok(result)["links"] if not x["target"].startswith("run:")]
    assert joins == [third, second] and first not in joins  # the newest first
    # those to runs have a limit of their own, as they are in no picture
    assert [x["id"] for x in ok(result)["links"] if x["id"] not in joins] == runs[:0:-1]
    said = [(w.code, w.message) for w in result.warnings]
    assert said == [
        ("GRAPH_LINKS_CUT", "showing 2 of 3 links between these artifacts, the newest"),
        ("GRAPH_RUNS_CUT", "showing 2 of 3 links to runs, the newest"),
    ]
    assert "--link-limit" in (result.warnings[0].hint or "")
    # the counts are of what the filters keep, before a limit cuts, and each says its own
    for name in ("links", "runs"):
        assert counts_of(ok(result), name) == {None: 3}
    near = s.dispatch("artifacts.graph", id=b, link_limit=1)
    assert [x["id"] for x in ok(near)["links"]] == [third, runs[-1]]
    assert [w.code for w in s.dispatch("artifacts.graph", link_limit=3).warnings] == []
    e = err(s.dispatch("artifacts.graph", link_limit=0), "INVALID_PARAMS")
    assert "--link-limit" in e.hint


def test_the_link_made_just_now_is_there_whichever_level_keeps_it(personal_pair, home):
    orders, source, _ = personal_pair

    def drawn(s) -> list[str]:
        return [x["id"] for x in ok(s.dispatch("artifacts.graph", link_limit=1))["links"]]

    with Session("acme") as s:
        link(s, reg(s, "a"), "explains", reg(s, "b"))
        mine = link(s, "a", "references", "personal:orders")
        assert drawn(s) == [mine]
    with Session("personal") as p:
        theirs = link(p, source, "explains", orders)
        assert drawn(p) == [theirs]
    with Session("acme") as s:
        assert drawn(s) == [f"personal:{theirs}"]


# -- personal ----------------------------------------------------------------------------------


@pytest.fixture
def personal_pair(home) -> tuple[str, str, str]:
    """In personal: `orders` derived_from `source`; their ids and the link's."""
    with Session("personal") as p:

        def made(name: str) -> str:
            args = {"type": "note", "name": name}
            return str(ok(p.dispatch("maker.call", op="artifacts.register", args=args))["id"])

        orders, source = made("orders"), made("source")
        found = p.dispatch("artifacts.link", source=orders, type="derived_from", target=source)
        return orders, source, str(ok(found)["link_id"])


def test_from_a_tenant_the_graph_includes_personal_read_only(personal_pair, s):
    orders, source, theirs = personal_pair
    mine = reg(s, "plan")
    link(s, mine, "references", "personal:orders")
    found = graph(s)
    assert {(n["id"], n["name"], n["level"]) for n in found["nodes"]} == {
        (mine, "plan", "tenant"),
        (f"personal:{orders}", "personal:orders", "personal"),
        (f"personal:{source}", "personal:source", "personal"),
    }
    assert link_ends(found) == {
        (mine, "references", f"personal:{orders}"),
        (f"personal:{orders}", "derived_from", f"personal:{source}"),
    }
    assert f"personal:{theirs}" in {x["id"] for x in found["links"]}
    near = graph(s, id="personal:orders")
    assert node_ids(near) == {f"personal:{orders}", f"personal:{source}", mine}
    assert {x["id"] for x in near["links"]} >= {f"personal:{theirs}"}
    assert node_ids(graph(s, level="tenant")) == {mine}
    err(s.dispatch("artifacts.tag", id=f"personal:{orders}", tags=["x"]), "PERSONAL_READ_ONLY")


def test_from_personal_the_graph_opens_no_tenant_at_all(personal_pair, home, monkeypatch):
    orders, source, _ = personal_pair
    with Session("acme") as s:
        mine = reg(s, "plan")
        link(s, mine, "references", "personal:orders")
    seen: list[str] = []
    real = sqlite3.connect

    def spy(database, *args, **kwargs):
        seen.append(str(database))
        return real(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", spy)
    with Session("personal") as p:
        found = ok(p.dispatch("artifacts.graph"))
        assert {(n["id"], n["level"]) for n in found["nodes"]} == {
            (orders, "personal"),
            (source, "personal"),
        }
        assert node_ids(ok(p.dispatch("artifacts.graph", id=orders, depth=5))) == {orders, source}
        for op, args in (("artifacts.graph", {}), ("artifacts.search", {"text": "orders"})):
            e = err(p.dispatch(op, level="tenant", **args), "INVALID_PARAMS")
            assert "no tenant level" in e.message and "--level personal" in e.hint
    assert any("personal" in path for path in seen)
    assert [path for path in seen if "acme" in path or "beta" in path] == []


def test_a_personal_link_to_a_run_is_personal_s_run_from_a_tenant(home):
    """A tenant shows its own runs: one of personal's is `personal:run:<id>`, never a node,
    and `related` says it can't read it."""
    with Session("personal") as p:
        args = {"type": "note", "name": "orders"}
        x = str(ok(p.dispatch("maker.call", op="artifacts.register", args=args))["id"])
        run_id = p.dispatch("artifacts.find").run_id
        ok(p.dispatch("artifacts.link", source=x, type="produced_by", target=f"run:{run_id}"))
        assert link_ends(ok(p.dispatch("artifacts.graph"))) == {(x, "produced_by", f"run:{run_id}")}
    with Session("acme") as s:
        theirs = f"personal:run:{run_id}"
        for args in ({}, {"id": "personal:orders"}):
            found = graph(s, **args)
            assert link_ends(found) == {(f"personal:{x}", "produced_by", theirs)}
            assert node_ids(found) == {f"personal:{x}"}
        (line,) = ok(s.dispatch("artifacts.related", id="personal:orders"))["links"]
        assert (line["id"], line["end_type"], line["status"]) == (theirs, "run", "unread")


# -- criterion 7 -------------------------------------------------------------------------------


def test_graph_is_s0_and_the_facade_gives_html_and_arrow(s):
    a, b = reg(s, "a <i>x</i>"), reg(s, "b")
    link(s, a, "supports", b)
    (op,) = [o for o in operations() if o.name == "artifacts.graph"]
    assert op.safety_tier == "S0"
    got = s.artifacts.graph()
    assert {n["id"] for n in got.nodes} == {a, b} and len(got.links) == 1
    html = got._repr_html_()
    assert "<i>x" not in html and "&lt;i&gt;" in html
    assert html.count("<table>") == 2 and "<p>nodes</p>" in html  # each list a table
    nodes, links = got.nodes.to_arrow(), got.links.to_arrow()
    assert nodes.column_names == ["id", "type", "kind", "name", "level", "stage", "status", "tags"]
    assert nodes.num_rows == 2 and nodes.schema.field("kind").type == pa.string()  # all None
    assert links.column_names == ["id", "source", "type", "target", "written_by"]
    with pytest.raises(HandlerError) as caught:
        got.to_arrow()  # two tables are no one row: it names them
    assert caught.value.code == "RESULT_HAS_TABLES" and ".nodes" in (caught.value.hint or "")
    empty = s.artifacts.graph(type="note")  # typed columns with no row at all
    assert empty.nodes.to_arrow().schema == nodes.schema
    assert empty.links.to_arrow().schema == links.schema


# -- what the console's graph narrows by, and counts (ticket 54) -------------------------------


def counts_of(found: dict, name: str) -> dict[str | None, int]:
    return {c["value"]: c["count"] for c in found["counts"] if c["filter"] == name}


def test_several_kinds_are_a_document_s_kind_or_another_artifact_s_type(s):
    plan = reg(s, "plan", "document", who="writer", kind="design")
    idea = reg(s, "spark", "document", who="writer", kind="idea")
    note = reg(s, "jot", "note")
    reg(s, "sums")  # a report
    assert node_ids(graph(s, kinds=["Design", "NOTE"])) == {plan, note}  # in any case
    assert node_ids(graph(s, kinds=["idea,note"])) == {idea, note}  # split by commas, as tags
    # one that is called by its kind is not found by its type: the filter is what it is called
    assert node_ids(graph(s, kinds=["document"])) == set()
    assert node_ids(graph(s, kinds=["design"], type="note")) == set()


def test_link_types_narrow_the_links_and_the_neighbours_followed(s):
    a, b, c, d = (reg(s, n) for n in ("a", "b", "c", "d"))
    link(s, a, "explains", b)
    link(s, a, "related_to", c)
    link(s, b, "explains", d)
    assert link_ends(graph(s, link_types=["explains"])) == {
        (a, "explains", b),
        (b, "explains", d),
    }
    assert node_ids(graph(s, link_types=["explains"])) == {a, b, c, d}
    assert node_ids(graph(s, id=a, depth=2, link_types=["explains"])) == {a, b, d}
    assert node_ids(graph(s, id=a, depth=2, link_types=["related_to,solves"])) == {a, c}
    e = err(s.dispatch("artifacts.graph", link_types=["explain"]), "INVALID_PARAMS")
    assert "Did you mean `explains`?" in e.hint and "--link-types" in e.hint


@pytest.mark.parametrize("given", ["", "design,", ",", " "])
@pytest.mark.parametrize("field", ["kinds", "link_types"])
def test_an_empty_kind_or_type_of_link_is_refused_by_its_own_flag(s, field, given):
    flag = f"--{field.replace('_', '-')}"
    given = given.replace("design", "explains") if field == "link_types" else given
    e = err(s.dispatch("artifacts.graph", **{field: [given]}), "INVALID_PARAMS")
    assert flag in e.message and flag in e.hint
    assert "--kind " not in e.hint and "`kind`" not in e.message
    long = err(s.dispatch("artifacts.graph", kinds=["x" * 60]), "INVALID_PARAMS")
    assert "`kinds`" in long.message


def test_linked_leaves_out_what_no_link_shown_joins(s):
    a, b, alone, made = (reg(s, n) for n in ("a", "b", "alone", "made"))
    link(s, a, "explains", b)
    run_id = as_(s, "maker", "artifacts.register", type="note", name="by a run").run_id
    link(s, made, "produced_by", f"run:{run_id}")  # a run is no artifact of the graph
    assert node_ids(graph(s, linked=True)) == {a, b}
    assert node_ids(graph(s, linked=True, link_types=["solves"])) == set()
    assert node_ids(graph(s, linked=True, type="note")) == set()
    # the one asked for is always there, and its limit leaves no one without a link
    assert node_ids(graph(s, id=alone, linked=True)) == {alone}
    found = s.dispatch("artifacts.graph", linked=True, limit=1)
    assert ok(found)["nodes"] == [] and [w.code for w in found.warnings] == ["GRAPH_CUT"]


def test_linked_is_asked_before_the_limit_cuts(s):
    a, b = reg(s, "a"), reg(s, "b")
    link(s, a, "explains", b)
    for n in range(5):  # newer, with no link
        reg(s, f"n{n}")
    assert node_ids(graph(s, linked=True, limit=2)) == {a, b}


def test_linked_and_cut_everyone_shown_has_a_link_that_is_shown(s):
    hub = reg(s, "hub")
    leaves = [reg(s, f"leaf {n}") for n in range(6)]  # each changed after it
    for leaf in leaves:
        link(s, leaf, "part_of", hub)
    result = s.dispatch("artifacts.graph", linked=True, limit=4)
    # the newest, with the one that joins them
    assert [n["id"] for n in ok(result)["nodes"]] == [*leaves[:2:-1], hub]
    assert "showing 4 of 7 artifacts" in result.warnings[0].message
    # two pairs: the older one has no room as a whole, and the last place stays free
    for name in ("p", "q"):
        link(s, reg(s, f"{name}1"), "explains", reg(s, f"{name}2"))
    drawn = [n["name"] for n in graph(s, linked=True, limit=3)["nodes"]]
    assert drawn == ["q2", "q1"]
    drawn = [n["name"] for n in graph(s, linked=True, limit=5)["nodes"]]
    assert drawn == ["q2", "q1", "p2", "p1"]
    # one after them that is linked to one shown takes the place
    link(s, "leaf 0", "explains", "q1")
    assert [n["name"] for n in graph(s, linked=True, limit=3)["nodes"]] == ["q2", "q1", "leaf 0"]


@pytest.mark.parametrize("seed", range(4))
def test_a_linked_graph_is_as_full_as_it_can_be_at_any_limit(s, seed):
    rng = random.Random(seed)
    ids = [reg(s, f"n{n}") for n in range(12)]
    for source, target in sorted({tuple(rng.sample(ids, 2)) for _ in range(9)}):
        link(s, source, rng.choice(["explains", "solves"]), target)
    for more in ({}, {"id": ids[0], "depth": 3}, {"link_types": ["solves"]}):
        every = node_ids(graph(s, linked=True, **more))
        for limit in range(1, len(every) + 1):
            found = graph(s, linked=True, limit=limit, **more)
            ends = {end for x in found["links"] for end in (x["source"], x["target"])}
            assert node_ids(found) - {more.get("id")} <= ends
            assert limit - 1 <= len(node_ids(found)) <= limit


def test_linked_the_newest_links_leave_room_for_one_of_each_artifact(s):
    a, b, c, d = (reg(s, n) for n in ("a", "b", "c", "d"))
    old = link(s, a, "explains", b)
    first, second, third = (link(s, c, t, d) for t in ("explains", "solves", "supports"))
    found = s.dispatch("artifacts.graph", linked=True, link_limit=3)
    assert [x["id"] for x in ok(found)["links"]] == [third, second, old]
    assert "the newest, and one of each artifact" in found.warnings[0].message
    assert [x["id"] for x in graph(s, link_limit=3)["links"]] == [third, second, first]


def test_one_whose_only_link_is_to_itself_is_joined_to_no_other(s, home):
    a, b = reg(s, "a"), reg(s, "b")
    link(s, a, "explains", b)
    alone = reg(s, "alone")
    with ArtifactCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        cat.add_link(LinkRow(new_id(), alone, "mentions", alone, now(), "docs"))
    assert (alone, "mentions", alone) in link_ends(graph(s))
    assert node_ids(graph(s, linked=True)) == {a, b}


def test_what_is_in_the_trash_is_in_no_graph(s):
    ok(s.dispatch("storage.create", scope="old"))
    scope = next(n["id"] for n in graph(s)["nodes"] if n["name"] == "old")
    a, b = reg(s, "a"), reg(s, "b")
    link(s, a, "references", scope)
    link(s, b, "references", scope)
    assert node_ids(graph(s, id=a, depth=2)) == {a, b, scope}
    ok(s.dispatch("storage.trash", scope="old"))
    assert node_ids(graph(s)) == {a, b} and link_ends(graph(s)) == set()
    assert node_ids(graph(s, id=a, depth=2)) == {a}  # and no way to b through it
    # its own page still shows what it is linked to
    mine = graph(s, id=scope)
    assert node_ids(mine) == {scope, a, b} and mine["nodes"][0]["status"] == "archived"
    # one put away by a person is drawn, and says so
    ok(s.dispatch("artifacts.set_status", id=b, status="archived"))
    assert {(n["id"], n["status"]) for n in graph(s)["nodes"]} == {(a, "active"), (b, "archived")}


def test_counts_leave_the_trash_out_as_a_graph_does(s):
    for scope in ("kept", "old"):
        ok(s.dispatch("storage.create", scope=scope))
    ok(s.dispatch("artifacts.set_status", id=reg(s, "a"), status="archived"))
    ok(s.dispatch("storage.trash", scope="old"))

    def total(**more) -> int:
        said = ok(s.dispatch("artifacts.counts", status="all", **more))["counts"]
        return next(c["artifacts"] for c in said if c["filter"] == "total")

    assert (total(), total(trash=False)) == (3, 2)
    assert len(graph(s)["nodes"]) == 2


def test_a_node_says_its_tags(s):
    a = reg(s, "a", tags=["oracle/performance", "q3"])
    assert graph(s)["nodes"][0]["tags"] == ["oracle/performance", "q3"]
    assert graph(s, id=a)["nodes"][0]["tags"] == ["oracle/performance", "q3"]


def test_counts_say_what_each_filter_s_other_values_would_show(personal_pair, s):
    plan = reg(s, "plan", "document", who="writer", kind="design", tags=["oracle/sql"])
    note = reg(s, "jot", "note", tags=["oracle", "q3"])
    reg(s, "sums")
    link(s, plan, "explains", note)
    link(s, plan, "references", "personal:orders")
    assert "counts" not in graph(s)  # only when they are asked for
    found = graph(s, counted=True)
    assert counts_of(found, "total") == {None: 5} and counts_of(found, "links") == {None: 3}
    assert counts_of(found, "level") == {"tenant": 3, "personal": 2}
    assert counts_of(found, "kind") == {"design": 1}
    assert counts_of(found, "type") == {"note": 3, "report": 1}  # those with no kind
    assert counts_of(found, "tag") == {"oracle": 2, "oracle/sql": 1, "q3": 1}
    assert counts_of(found, "link_type") == {"explains": 1, "references": 1, "derived_from": 1}
    # each filter's counts take every other one
    found = graph(s, counted=True, kinds=["note"], level="tenant")
    assert node_ids(found) == {note} and counts_of(found, "total") == {None: 1}
    assert counts_of(found, "level") == {"tenant": 1, "personal": 2}
    assert counts_of(found, "kind") == {"design": 1}
    assert counts_of(found, "type") == {"note": 1, "report": 1}
    assert counts_of(found, "tag") == {"oracle": 1, "q3": 1} and counts_of(found, "link_type") == {}
    # a link type's count is of the links between what is kept, whichever types are picked
    found = graph(s, counted=True, link_types=["explains"])
    assert counts_of(found, "links") == {None: 1}
    assert counts_of(found, "link_type") == {"explains": 1, "references": 1, "derived_from": 1}
    # `linked` narrows the total, and no other count
    found = graph(s, counted=True, linked=True, level="tenant")
    assert counts_of(found, "total") == {None: 2} and counts_of(found, "links") == {None: 1}
    assert counts_of(found, "kind") == {"design": 1}
    assert counts_of(found, "type") == {"note": 1, "report": 1}
    # the total is of all that the filters keep, with those a limit cuts
    result = s.dispatch("artifacts.graph", counted=True, limit=2)
    assert counts_of(ok(result), "total") == {None: 5} and len(result.report["nodes"]) == 2
    assert counts_of(ok(result), "links") == {None: 3}


def test_linked_the_counts_are_of_the_links_of_those_shown(s, home):
    a, b, alone = (reg(s, n) for n in ("a", "b", "alone"))
    link(s, a, "explains", b)
    (ours, _) = (*run_links(s, a, 1), *run_links(s, alone, 1))
    with ArtifactCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        for one in (b, alone):  # to itself: drawn, and it joins it to no other
            cat.add_link(LinkRow(new_id(), one, "mentions", one, now(), "docs"))

    def said(**more) -> list[int]:
        found = graph(s, counted=True, **more)
        return [counts_of(found, name)[None] for name in ("total", "links", "runs")]

    assert said(type="report") == [3, 3, 2]
    found = graph(s, counted=True, linked=True)
    assert node_ids(found) == {a, b}
    assert said(linked=True) == [2, 2, 1]
    assert [x["id"] for x in found["links"] if x["target"].startswith("run:")] == [ours]
    # what each type of link says takes every filter but this one
    assert counts_of(found, "link_type") == {"explains": 1, "mentions": 2}
    # near one, that one stays, and its links with it
    assert said(id=alone, linked=True) == [1, 1, 1]
    assert said(id=a, linked=True, link_types=["mentions"]) == [1, 0, 0]


@pytest.mark.parametrize("seed", range(4))
def test_uncut_the_counts_are_of_the_links_given(s, home, seed):
    rng = random.Random(seed)
    ids = [reg(s, f"n{n}", rng.choice(["report", "note"])) for n in range(10)]
    run_id = as_(s, "maker", "artifacts.register", type="table", name="by a run").run_id
    types = ("explains", "solves", "mentions")
    with ArtifactCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        for _ in range(12):  # some to itself, some to a run
            source, target = rng.choice(ids), rng.choice([*ids, f"run:{run_id}", f"run:{run_id}"])
            cat.add_link(LinkRow(new_id(), source, rng.choice(types), target, now(), "docs"))
    for linked, near, kinds, picked in itertools.product(
        (False, True), ({}, {"id": ids[0], "depth": 2}), ([], ["note"]), ([], ["solves"])
    ):
        asked = {"linked": linked, "kinds": kinds, "link_types": picked, **near}
        found = graph(s, counted=True, **asked)
        runs = sum(x["target"].startswith("run:") for x in found["links"])
        given = [len(found["nodes"]), len(found["links"]) - runs, runs]
        said = [counts_of(found, name)[None] for name in ("total", "links", "runs")]
        assert said == given, asked


def test_counts_of_a_neighbourhood_are_of_what_was_reached(s):
    a, b, c, _ = (reg(s, n) for n in ("a", "b", "c", "apart"))
    link(s, a, "explains", b)
    link(s, b, "part_of", c)
    found = graph(s, id=a, depth=2, counted=True)
    assert counts_of(found, "total") == {None: 3} and counts_of(found, "type") == {"report": 3}
    assert counts_of(found, "link_type") == {"explains": 1, "part_of": 0}  # alone it leads nowhere


def test_counts_near_one_that_the_filters_leave_out_are_of_what_is_drawn(s):
    a, b, c = reg(s, "a", kind="design"), reg(s, "b", "note"), reg(s, "c", "note")
    link(s, a, "explains", b)
    link(s, a, "supports", c)
    run_id = as_(s, "maker", "artifacts.register", type="note", name="by a run").run_id
    link(s, a, "produced_by", f"run:{run_id}")
    found = graph(s, id=a, kinds=["note"], counted=True)
    assert node_ids(found) == {a, b, c}  # the one asked for is always there
    assert [counts_of(found, name)[None] for name in ("total", "links", "runs")] == [3, 2, 1]
    assert counts_of(found, "link_type") == {"explains": 1, "supports": 1}


def test_near_one_each_type_of_link_stays_with_what_picking_it_would_leave(s):
    hub, a, b = (reg(s, n) for n in ("hub", "a", "b"))
    link(s, hub, "explains", a)
    link(s, hub, "references", b)
    link(s, a, "solves", b)

    def types(depth: int = 1, *ticked: str) -> dict[str | None, int]:
        found = graph(s, id=hub, depth=depth, counted=True, link_types=list(ticked))
        return counts_of(found, "link_type")

    # `solves` is between two neighbours: alone it leads to neither
    assert types() == {"explains": 1, "references": 1, "solves": 0}
    assert node_ids(graph(s, id=hub, link_types=["solves"])) == {hub}
    # one that is ticked takes no other out, and each says what it would add to it
    assert types(1, "explains") == {"explains": 1, "references": 1, "solves": 0}
    assert types(2, "explains") == {"explains": 1, "references": 1, "solves": 1}
    assert types(1, "explains", "references") == {"explains": 1, "references": 1, "solves": 1}
    assert types(1, "solves") == {"explains": 1, "references": 1, "solves": 0}


@pytest.mark.parametrize("seed", range(4))
def test_what_a_type_of_link_says_near_one_is_what_picking_it_gives(s, seed):
    rng = random.Random(seed)
    names = [f"n{n}" for n in range(9)]
    ids = [reg(s, name, rng.choice(["report", "note"])) for name in names]
    made = {(*rng.sample(ids, 2), rng.choice(["explains", "solves", "part_of"])) for _ in range(12)}
    for source, target, type_ in sorted(made):
        link(s, source, type_, target)
    for depth, ticked, more in itertools.product(
        (1, 2, 3), ([], ["solves"]), ({}, {"type": "note"})
    ):
        asked = {"id": ids[0], "depth": depth, **more}
        said = counts_of(graph(s, **asked, counted=True, link_types=ticked), "link_type")
        every = graph(s, id=ids[0], depth=depth)["links"]
        assert set(said) == {x["type"] for x in every}
        for type_, count in said.items():
            found = graph(s, **asked, link_types=[*ticked, type_])["links"]
            assert sum(x["type"] == type_ for x in found) == count, (depth, ticked, more, type_)


def test_a_cut_neighbourhood_has_those_nearest_and_of_them_those_linked_last(s):
    hub, *others = (reg(s, n) for n in ("hub", "a", "b", "c", "d"))
    a, b, c, d = others
    for one, to in ((hub, c), (a, hub), (b, a), (hub, d)):  # the last leads to d
        link(s, one, "explains", to)
    link(s, hub, "references", c)  # and now to c
    assert [n["id"] for n in graph(s, id=hub, depth=2)["nodes"]] == [hub, c, d, a, b]
    assert [n["id"] for n in graph(s, id=hub, depth=2, limit=3)["nodes"]] == [hub, c, d]


def test_near_one_the_filters_are_asked_of_personal_s_too(personal_pair, home):
    orders, source, _ = personal_pair
    with Session("personal") as p:
        ok(p.dispatch("artifacts.tag", id=source, tags=["finance"]))
    with Session("acme") as s:
        plan = reg(s, "plan", tags=["finance"])
        for target in ("orders", "source"):
            link(s, plan, "references", f"personal:{target}")
        link(s, reg(s, "spare"), "explains", plan)
        assert node_ids(graph(s, id=plan, tags=["finance"])) == {plan, f"personal:{source}"}
        assert node_ids(graph(s, id=plan, level="personal")) == {
            plan,
            f"personal:{orders}",
            f"personal:{source}",
        }
        found = graph(s, id=plan, tags=["finance"], counted=True)
        assert counts_of(found, "level") == {"tenant": 1, "personal": 1}


def test_counted_is_a_table_of_its_own_in_a_notebook(s):
    reg(s, "a")
    got = s.artifacts.graph(counted=True)
    assert got.counts.to_arrow().column_names == ["filter", "value", "count"]
    assert got.nodes.to_arrow().schema.field("tags").type == pa.list_(pa.string())


def test_a_cut_keeps_what_changed_last_of_both_levels(personal_pair, home):
    orders, source, _ = personal_pair  # made before the tenant's
    with Session("acme") as s:
        a, b = reg(s, "a"), reg(s, "b")
        result = s.dispatch("artifacts.graph", limit=3)
        assert [n["id"] for n in ok(result)["nodes"]] == [b, a, f"personal:{source}"]
        assert "3 of 4 artifacts, those changed last" in result.warnings[0].message
    with Session("personal") as p:
        ok(p.dispatch("artifacts.tag", id=orders, tags=["now"]))
    with Session("acme") as s:
        found = [n["id"] for n in graph(s)["nodes"]]
        assert found == [f"personal:{orders}", b, a, f"personal:{source}"]


# -- what it costs: ticket 54 ------------------------------------------------------------------


def state_of(s, given: str = "", **question) -> tuple[str, bool]:
    """The state of what `question` reads, and whether that is the one `given`."""
    found = graph(s, unless_state=given, counted=True, **question)
    if found["unchanged"]:
        assert (found["nodes"], found["links"], "counts" in found) == ([], [], False)
    else:
        assert found["nodes"]
    return found["state"], found["unchanged"]


def test_an_answer_that_would_be_the_same_is_not_given_again(s):
    a, b = reg(s, "a"), reg(s, "b")
    link(s, a, "explains", b)
    state, same = state_of(s)
    assert not same
    assert state_of(s, state) == (state, True)
    assert state_of(s, state, id=a)[1] is False  # another question
    assert not {"state", "unchanged"} & set(graph(s))  # nobody asked


def test_each_change_gives_another_answer(s):
    a, b = reg(s, "a"), reg(s, "b")
    ok(s.dispatch("storage.create", scope="here"))
    x = link(s, a, "explains", b)
    dropped: list[str] = []
    trashed: list[dict] = []
    changes = {
        "a new link": lambda: link(s, b, "supports", a),
        "a link less": lambda: dropped.append(s.dispatch("artifacts.unlink", link_id=x).run_id),
        "the link again": lambda: ok(s.dispatch("artifacts.undo", run_id=dropped[0])),
        "a tag": lambda: ok(s.dispatch("artifacts.tag", id=a, tags=["q3"])),
        "a status": lambda: ok(s.dispatch("artifacts.set_status", id=b, status="archived")),
        "a stage": lambda: ok(s.dispatch("artifacts.set_stage", id=a, stage="designed")),
        "another name": lambda: ok(s.dispatch("storage.rename", scope="here", new="there")),
        "a new one": lambda: reg(s, "c"),
        "one in the trash": lambda: trashed.append(ok(s.dispatch("storage.trash", scope="there"))),
        "one back": lambda: ok(s.dispatch("storage.restore", trash_id=trashed[0]["trash_id"])),
    }
    state, _ = state_of(s)
    for what, change in changes.items():
        change()
        state, same = state_of(s, state)
        assert not same, what
        assert state_of(s, state) == (state, True), what


def test_what_changes_in_personal_is_seen_from_a_tenant(personal_pair):
    with Session("acme") as s:
        reg(s, "mine")
        state, _ = state_of(s)
        near, _ = state_of(s, id="personal:orders")
    with Session("personal") as p:
        ok(p.dispatch("artifacts.tag", id="orders", tags=["new"]))
    with Session("acme") as s:
        assert state_of(s, state)[1] is False
        assert state_of(s, near, id="personal:orders")[1] is False


def test_a_change_at_the_same_moment_as_the_last_one_is_seen(s, monkeypatch):
    """Times are to the millisecond: the newest of them does not say that a second artifact
    changed in it, nor that one changed twice."""
    a, b = reg(s, "a"), reg(s, "b")
    monkeypatch.setattr("toft.artifacts.catalog.now", lambda: "2030-01-01T00:00:00.000+00:00")
    ok(s.dispatch("artifacts.tag", id=a, tags=["q3"]))
    state, _ = state_of(s)
    for id_, tag in ((b, "q3"), (b, "q4"), (a, "q4")):
        ok(s.dispatch("artifacts.tag", id=id_, tags=[tag]))
        state, same = state_of(s, state)
        assert not same


def test_artifacts_that_an_older_toft_changed_are_told_apart_by_their_times(s, home):
    """As after the restore of an older backup: as many as there were, and others."""
    reg(s, "a")
    states = set()
    for at in ("2026-12-01", "2026-12-02"):
        with ArtifactCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
            cat.execute("UPDATE artifacts SET last_change = '', updated_at = ?", (at,))
        states.add(state_of(s)[0])
    assert len(states) == 2


def test_as_many_questions_to_the_catalog_for_a_hub_as_for_one_link(s, monkeypatch):
    hubs = {}
    for size in (1, 30):
        hubs[size] = reg(s, f"hub {size}")
        for n in range(size):
            link(s, hubs[size], "explains", reg(s, f"{size} {n}"))
    asked: list[str] = []
    real = ArtifactCatalog.query

    def spy(self, sql, args=(), **kw):
        asked.append(sql)
        return real(self, sql, args, **kw)

    def cost(**question) -> int:
        asked.clear()
        graph(s, counted=True, **question)
        return len(asked)

    monkeypatch.setattr(ArtifactCatalog, "query", spy)
    monkeypatch.setattr(ArtifactCatalog, "execute", spy)
    for depth in (1, 2):
        assert cost(id=hubs[1], depth=depth) == cost(id=hubs[30], depth=depth) < 25
    state, _ = state_of(s)
    asked.clear()
    assert state_of(s, state)[1] is True
    assert len(asked) < 6
