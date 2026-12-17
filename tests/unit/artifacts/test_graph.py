"""`artifacts.graph`: a level's nodes and links for a filter, or one artifact's neighbours to
a depth (ticket 14, criteria 5-7)."""

from __future__ import annotations

import sqlite3

import pyarrow as pa
import pytest

from toft.core.errors import HandlerError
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
    assert nodes.column_names == ["id", "type", "kind", "name", "level", "stage", "status"]
    assert nodes.num_rows == 2 and nodes.schema.field("kind").type == pa.string()  # all None
    assert links.column_names == ["id", "source", "type", "target", "written_by"]
    with pytest.raises(HandlerError) as caught:
        got.to_arrow()  # two tables are no one row: it names them
    assert caught.value.code == "RESULT_HAS_TABLES" and ".nodes" in (caught.value.hint or "")
    empty = s.artifacts.graph(type="note")  # typed columns with no row at all
    assert empty.nodes.to_arrow().schema == nodes.schema
    assert empty.links.to_arrow().schema == links.schema
