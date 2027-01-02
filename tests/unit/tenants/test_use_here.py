"""Use here (`tenant.use_here`, `toft use`): a tenant's own copy of a query, a pipeline, a preset
or a document of personal's, linked `derived_from` the original. Two real sessions, a home each
test makes."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

import toft_query.handlers
from toft.artifacts import changes
from toft.contracts import ExecutionResult
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.tenant import toft_home
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.dispatch.handler import without_child_run
from toft.session import Session
from toft.testing import act_before, add_profile, failed, inline_session, ok, tenant_command

from .test_history import holding

TENANT = "kestrelco"


@pytest.fixture
def s() -> Iterator[Session]:
    tenant_command("tenant.create", name=TENANT)
    with inline_session(TENANT) as session:
        yield session


@pytest.fixture
def personal(s) -> Iterator[Session]:
    with inline_session("personal") as session:
        yield session


def note(s: Session, title: str = "Order rules", text: str = "# Rules\n", **more: Any) -> str:
    return ok(s.dispatch("docs.new", title=title, text=text, **more)).report["id"]


def query(s: Session, name: str = "orders", sql: str = "SELECT 1", **more: Any) -> str:
    more = {"engine": "sqlite", **more}
    return ok(s.dispatch("query.save", name=name, sql=sql, **more)).report["id"]


def pipeline(s: Session, name: str = "daily", *more: dict[str, Any], source: Any = None) -> str:
    first = source or {"op": "lake", "args": {"table": "raw.orders"}}
    document = {"schema_version": 1, "name": name, "steps": [first, *more]}
    return ok(s.dispatch("pipeline.save", document=document)).report["id"]


def preset(
    s: Session, name: str = "sizes", operation: str = "storage.show", /, **params: Any
) -> str:
    params = params or {"scope": "raw", "size": True}
    kept = s.dispatch("runs.preset_save", name=name, operation=operation, params=params)
    return ok(kept).report["id"]


def use(s: Session, name: str, **params: Any) -> ExecutionResult:
    return s.dispatch("tenant.use_here", name=name, **params)


def used(s: Session, name: str, **params: Any) -> dict[str, Any]:
    return dict(ok(use(s, name, **params)).report)


def link(s: Session, id_: str) -> tuple[str, str, str | None]:
    """The one link of a copy: its type, what it is to, and the revision it says."""
    (row,) = ok(s.dispatch("artifacts.related", id=id_, direction="out")).report["links"]
    return row["type"], row["id"], row["revision"]


# -- the copy ----------------------------------------------------------------------------------


def test_a_query_of_personal_s_becomes_the_tenant_s_own(s, personal):
    theirs = query(personal, "orders", "SELECT 0")
    query(personal, "orders", "SELECT :day", description="What came in")
    ok(personal.dispatch("artifacts.tag", id=theirs, tags=["sales/daily"]))
    made = used(s, "personal:orders")
    assert (made["type"], made["name"], made["original"]) == ("query", "orders", "personal:orders")
    assert made["id"] != theirs
    shown = ok(s.dispatch("query.show", name="orders")).report
    assert (shown["id"], shown["sql"], shown["engine"]) == (made["id"], "SELECT :day", "sqlite")
    assert (shown["description"], shown["count"]) == ("What came in", 1)
    assert ok(s.dispatch("artifacts.get", id=made["id"])).report["tags"] == ["sales/daily"]
    assert link(s, made["id"]) == ("derived_from", f"personal:{theirs}", "2")


def test_a_query_of_personal_s_says_which_lake_tables_the_tenant_lacks(s, personal):
    sql = "SELECT o.id, $pin FROM raw.orders o"
    query(personal, "eu", sql, engine="lakes", secret=["pin"])
    done = use(s, "personal:eu")
    assert lacks(done) == [("lake_table", "raw.orders", False, None)]
    assert ok(s.dispatch("query.show", name="eu")).report["secret_binds"] == ["pin"]


def test_a_pipeline_a_preset_and_a_document_too(s, personal):
    theirs = pipeline(personal, "daily", {"op": "filter", "inputs": ["s1"], "args": {"expr": "a"}})
    ok(personal.dispatch("artifacts.describe", id=theirs, text="Each day"))
    ok(personal.dispatch("artifacts.tag", id=theirs, tags=["load"]))
    made = used(s, "personal:daily")
    loaded = ok(s.dispatch("pipeline.load", name="daily")).report
    original = ok(personal.dispatch("pipeline.load", name="daily")).report
    assert (loaded["id"], loaded["document"]) == (made["id"], original["document"])
    about = ok(s.dispatch("artifacts.get", id=made["id"])).report
    assert (about["description"], about["tags"]) == ("Each day", ["load"])
    assert link(s, made["id"]) == ("derived_from", f"personal:{theirs}", "1")

    theirs = preset(personal, "sizes", scope="raw", size=True)
    made = used(s, "personal:sizes")
    shown = ok(s.dispatch("runs.preset_show", name="sizes")).report
    original = ok(personal.dispatch("runs.preset_show", name="sizes")).report
    assert (shown["operation"], shown["params"]) == ("storage.show", original["params"])
    assert link(s, made["id"]) == ("derived_from", f"personal:{theirs}", original["saved_at"])

    ticked = "## Scope\n- [x] It is small\n- [ ] It is mine\n"
    theirs = note(personal, "Order rules", "# Rules\n", kind="design", template="data model",
                  checklist=ticked, description="How", tags=["sales"])  # fmt: skip
    ok(personal.dispatch("docs.set_fields", doc=theirs, fields={"stage": "building"}))
    made = used(s, "personal:order rules")
    shown = ok(s.dispatch("docs.show", doc="Order rules")).report
    assert (shown["id"], shown["title"], shown["kind"]) == (made["id"], "Order rules", "design")
    assert (shown["text"], shown["tags"], shown["description"]) == ("# Rules\n", ["sales"], "How")
    assert shown["fields"] == {"stage": "building"}
    ours, original = (
        ok(each.dispatch("docs.design_show", doc="Order rules")).report for each in (s, personal)
    )
    assert ours["template"] == original["template"] == "data model"
    ticks = [
        [(one["topic"], one["text"], bool(one["ticked_at"])) for one in each["checklist"]]
        for each in (ours, original)
    ]
    assert ticks[0] == ticks[1] and ("Scope", "It is small", True) in ticks[0]
    assert link(s, made["id"]) == ("derived_from", f"personal:{theirs}", "1")


def test_the_copy_and_its_original_are_apart_from_then_on(s, personal):
    theirs = query(personal, "orders", "SELECT 1")
    made = used(s, "personal:orders")
    query(personal, "orders", "SELECT 2")
    assert ok(s.dispatch("query.show", name="orders")).report["sql"] == "SELECT 1"
    query(s, "orders", "SELECT 3")
    assert ok(personal.dispatch("query.show", name="orders")).report["sql"] == "SELECT 2"
    for change, more in (
        ("query.rename", {"name": "orders", "to": "sales"}),
        ("artifacts.set_status", {"id": theirs, "status": "archived"}),
    ):
        ok(personal.dispatch(change, **more))
        assert ok(s.dispatch("query.show", name="orders")).report["sql"] == "SELECT 3"
        assert link(s, made["id"]) == ("derived_from", f"personal:{theirs}", "1")


def test_how_the_console_was_left_in_personal_is_not_copied(s, personal):
    query(personal)
    keep = {"screen": "queries", "changed": {"tag": "mine"}}
    ok(personal.dispatch("artifacts.keep_screen", **keep))
    used(s, "personal:orders")
    assert ok(s.dispatch("artifacts.screen", screen="queries")).report["kept"] == {}


def test_a_deleted_original_leaves_the_copy_and_the_link(s, personal):
    theirs = note(personal, "Order rules")
    made = used(s, "personal:Order rules")
    ok(personal.dispatch("docs.delete", doc=theirs))
    assert ok(s.dispatch("docs.show", doc="Order rules")).report["text"] == "# Rules\n"
    assert link(s, made["id"]) == ("derived_from", f"personal:{theirs}", "1")


# -- what the copy names -----------------------------------------------------------------------


def test_a_link_in_a_document_goes_to_personal_s_still(s, personal):
    note(personal, "Order rules", "See [[Kinds#Two|the kinds]] and ![[personal:map]].\n")
    note(personal, "Kinds")
    note(s, "Kinds", "Another one\n")
    made = used(s, "personal:Order rules")
    text = ok(s.dispatch("docs.show", doc="Order rules")).report["text"]
    assert text == "See [[personal:Kinds#Two|the kinds]] and ![[personal:map]].\n"
    assert {"note": "2 links in it go to personal's own things, as in the original."} in made[
        "notes"
    ]


def test_what_a_pipeline_names_is_the_tenant_s_own(s, personal):
    """`personal:` goes: a tenant's run never names a personal path."""
    query(personal, "orders", "SELECT 0")
    query(personal, "orders", "SELECT 1")
    source = {"op": "source", "args": {"profile": "personal:shop", "saved_query": "personal:orders",
              "rev": 1}}  # fmt: skip
    api = {"op": "api", "args": {"profile": "crm", "path": "v1/{{ lookup:personal:rate }}"}}
    pipeline(personal, "daily", api, {"op": "lake", "args": {"table": "personal:raw.orders"}},
             source=source)  # fmt: skip
    query(s, "orders", "SELECT 'ours'")
    use(s, "personal:daily")
    steps = ok(s.dispatch("pipeline.load", name="daily")).report["document"]["steps"]
    assert "personal:" not in str(steps)
    ours = ok(s.dispatch("query.show", name="orders")).report
    assert steps[0]["args"] == {
        "profile": "shop", "saved_query": "orders", "rev": 1, "sha256": ours["sha256"],
    }  # fmt: skip
    assert steps[1]["args"]["path"] == "v1/{{ lookup:rate }}"
    assert steps[2]["args"]["table"] == "raw.orders"


def test_a_name_is_found_wherever_it_stands_in_a_pipeline(s, personal):
    """In an expression, in a slice, as the runtime: the copy names the tenant's own there too, and
    what the tenant lacks is said."""
    for each in ("rate", "cap"):
        ok(personal.dispatch("lookups.set", name=each, data=1))
    ok(s.dispatch("lookups.set", name="cap", data=1))
    made_table(s, "raw.orders")
    cut = {"op": "slice", "inputs": ["s1"], "args": {"name": "big", "where": "qty > lookup('cap')"}}
    more = (
        {"op": "slice", "inputs": [], "args": {"name": "ids", "from_": "personal:raw.customers"}},
        {"op": "filter", "inputs": ["s1"], "args": {"expr": "qty > lookup('personal:rate')"}},
        {"op": "add", "inputs": ["s3"], "args": {"columns": {"x": "qty * lookup('rate')"}}},
        cut,
        {
            "op": "group_by",
            "inputs": ["s4"],
            "args": {"keys": ["qty"], "agg": {"n": "sum(case(x > lookup('personal:day'), 1, 0))"}},
        },
    )
    source = {"op": "lake", "args": {"table": "raw.orders"}}
    document = {"schema_version": 1, "name": "daily", "runtime": "etl", "steps": [source, *more]}
    ok(personal.dispatch("pipeline.save", document=document))
    for dry_run in (True, False):
        done = ok(use(s, "personal:daily", dry_run=dry_run))
        assert {
            (one["type"], one["name"]): (one["here"], one["get"]) for one in names_of(done)
        } == {
            ("runtime", "etl"): (False, "toft runtimes create etl"),
            ("lake_table", "raw.orders"): (True, None),
            ("lake_table", "raw.customers"): (False, None),
            ("lookup", "rate"): (False, "toft lookups copy personal:rate"),
            ("lookup", "cap"): (True, None),
            ("lookup", "day"): (False, None),
        }
        said = done.warnings[0].message
        assert "the runtime etl, the lake table raw.customers, the lookup rate, the lookup" in said
    kept = ok(s.dispatch("pipeline.load", name="daily")).report["document"]
    assert "personal:" not in json.dumps(kept)
    assert [step["args"] for step in kept["steps"][1:4]] == [
        {"name": "ids", "from_": "raw.customers"},
        {"expr": "qty > lookup('rate')"},
        {"columns": {"x": "qty * lookup('rate')"}},
    ]
    assert kept["runtime"] == "etl"
    assert kept["steps"][5]["args"]["agg"] == {"n": "sum(case(x > lookup('day'), 1, 0))"}


def names_of(done: ExecutionResult) -> list[dict[str, Any]]:
    return list(done.report["names"])


@pytest.mark.parametrize(
    ("operation", "params", "kept", "said"),
    [
        (
            "httpapi.fetch_all",
            {"profile": "personal:crm", "path": "v1/{{ lookup:personal:rate }}/{{lookup:day}}"},
            {"profile": "crm", "path": "v1/{{ lookup:rate }}/{{lookup:day}}"},
            {("profile", "crm"), ("lookup", "rate"), ("lookup", "day")},
        ),
        (
            "toolkit.bundle",
            {"names": ["personal:fixedwidth", "excel"], "to_scope": "personal:out"},
            {"names": ["fixedwidth", "excel"], "to_scope": "out"},
            {("kit", "fixedwidth"), ("kit", "excel"), ("scope", "out")},
        ),
        (
            "dataset.check",
            {"table": "personal:raw.orders@4", "rules_scope": "personal:rules"},
            {"table": "raw.orders", "rules_scope": "rules"},
            {("lake_table", "raw.orders"), ("scope", "rules")},
        ),
        (
            "docs.show",  # history keeps no title, and so no preset: a run is given one
            {"doc": "personal:Order rules", "from_version": 2},
            {"doc": "<20 not recorded>", "from_version": None},
            set(),
        ),
    ],
)  # fmt: skip
def test_every_name_in_a_preset_is_the_tenant_s_own(s, personal, operation, params, kept, said):
    """One in a list of names, and one that a text of an API's reads."""
    preset(personal, "call", operation, **params)
    done = ok(use(s, "personal:call"))
    assert {(one["type"], one["name"]) for one in names_of(done)} == said
    shown = ok(s.dispatch("runs.preset_show", name="call")).report["params"]
    assert {name: shown[name] for name in kept} == kept


def test_what_a_preset_names_is_the_tenant_s_own(s, personal):
    preset(personal, "sizes", scope="personal:raw")
    use(s, "personal:sizes")
    assert ok(s.dispatch("runs.preset_show", name="sizes")).report["params"]["scope"] == "raw"


def test_what_the_tenant_does_not_have_is_said_before_and_after(s, personal):
    ok(personal.dispatch("lookups.set", name="rate", data=1))
    ok(s.dispatch("lookups.set", name="kinds", data=1))
    add_profile(s, "crm", "http", settings={"base_url": "https://crm.test"})
    made_table(s, "raw.orders")
    path = "v1/{{lookup:rate}}/{{lookup:kinds}}"
    api = {"op": "api", "args": {"profile": "crm", "path": path}}
    pipeline(personal, "daily", {"op": "lake", "args": {"table": "raw.old"}}, api)
    wanted = [
        ("lake_table", "raw.orders", True, None),
        ("lake_table", "raw.old", False, None),
        ("profile", "crm", True, None),
        ("lookup", "rate", False, "toft lookups copy personal:rate"),
        ("lookup", "kinds", True, None),
    ]
    for dry_run in (True, False):
        done = ok(use(s, "personal:daily", dry_run=dry_run))
        said = [(one["type"], one["name"], one["here"], one["get"]) for one in done.report["names"]]
        assert sorted(said) == sorted(wanted)
        (warning,) = done.warnings
        assert warning.code == "COPY_NAMES_MISSING"
        assert "the lake table raw.old, the lookup rate" in warning.message
        assert "crm" not in warning.message and "toft lookups copy personal:rate" in warning.hint


def test_a_table_that_the_pipeline_makes_is_not_missing_but_its_lake_may_be(s, personal):
    """The first run makes it, so nobody makes it first; a run makes no lake."""
    made_table(s, "raw.orders")
    write = {"op": "write", "inputs": ["s1"], "args": {"table": "out.daily"}}
    twice = {"op": "write", "inputs": ["s1"], "args": {"table": "out.daily_too"}}
    pipeline(personal, "daily", write, twice)
    raw = ("lake_table", "raw.orders", True, None)
    create = "toft storage create out --kind lake"
    done = ok(use(s, "personal:daily", dry_run=True))
    assert lacks(done) == [raw, ("lake", "out", False, create)]
    said = warned(done, "COPY_NAMES_MISSING")
    assert "the lake out" in said and create in said and "out.daily" not in said

    ok(s.dispatch("storage.create", scope="out", kind="lake"))
    done = ok(use(s, "personal:daily"))
    assert lacks(done) == [raw, ("lake", "out", True, None)] and done.warnings == ()
    ok(s.dispatch("pipeline.run", name="daily"))
    done = ok(use(s, "personal:daily", to="again"))
    assert ("lake_table", "out.daily", True, None) in lacks(done)


@pytest.mark.parametrize("mode", [{}, {"mode": "merge", "keys": ["id"]}])
def test_a_table_that_the_pipeline_reads_too_is_missing(s, personal, mode):
    """A run is planned before any step writes, so it fails for want of the table."""
    ok(s.dispatch("storage.create", scope="raw", kind="lake"))
    write = {"op": "write", "inputs": ["s1"], "args": {"table": "raw.orders", **mode}}
    pipeline(personal, "daily", write)
    done = ok(use(s, "personal:daily"))
    assert lacks(done) == [("lake_table", "raw.orders", False, None)]
    assert "the lake table raw.orders" in warned(done, "COPY_NAMES_MISSING")
    failed(s.dispatch("pipeline.run", name="daily"), "TABLE_NOT_FOUND")


@pytest.mark.parametrize("mode", [{}, {"mode": "merge", "keys": ["id"]}])
def test_a_table_that_a_preset_s_rows_go_to_is_made_by_its_run(s, personal, mode):
    """`toft dataset fetch-all TABLE --to TABLE` makes the second, and needs the first."""
    made_table(s, "raw.orders")
    given = {"table": "personal:raw.orders", "to": "out.daily", **mode}
    preset(personal, "daily", "dataset.fetch_all", **given)
    create = "toft storage create out --kind lake"
    done = ok(use(s, "personal:daily", dry_run=True))
    raw = ("lake_table", "raw.orders", True, None)
    assert lacks(done) == [raw, ("lake", "out", False, create)]
    assert "out.daily" not in warned(done, "COPY_NAMES_MISSING")

    ok(s.dispatch("storage.create", scope="out", kind="lake"))
    done = ok(use(s, "personal:daily"))
    assert lacks(done) == [raw, ("lake", "out", True, None)] and done.warnings == ()
    ok(s.dispatch("runs.preset_run", name="daily"))
    assert ok(s.dispatch("dataset.show", table="out.daily")).report["version"] == 0


def test_a_table_that_a_preset_reads_and_writes_is_missing(s, personal):
    preset(personal, "daily", "dataset.fetch_all", table="raw.orders", to="raw.orders")
    ok(s.dispatch("storage.create", scope="raw", kind="lake"))
    done = ok(use(s, "personal:daily"))
    assert ("lake_table", "raw.orders", False, None) in lacks(done)
    assert "the lake table raw.orders" in warned(done, "COPY_NAMES_MISSING")


def lacks(done: ExecutionResult) -> list[tuple[str, str, bool | None, str | None]]:
    return [(one["type"], one["name"], one["here"], one["get"]) for one in done.report["names"]]


# -- a revision that the original keeps to -----------------------------------------------------


def pins(done: ExecutionResult) -> list[tuple[str, str, str]]:
    return [(one["type"], one["name"], one["revision"]) for one in done.report["pins"]]


def warned(done: ExecutionResult, code: str) -> str:
    """The one warning of this code, all of it."""
    (one,) = (w for w in done.warnings if w.code == code)
    return f"{one.message}. {one.hint}"


def rates(personal: Session) -> None:
    """A query of personal's at revision 3, and a pipeline at 2."""
    for n in (1, 2, 3):
        query(personal, "rates", f"SELECT {n}")
    for n in (1, 2):
        pipeline(personal, "daily", {"op": "limit", "inputs": ["s1"], "args": {"n": n}})


@pytest.mark.parametrize(
    ("operation", "params", "gone", "pin", "says"),
    [
        ("query.fetch_all", {"name": "rates", "rev": 1, "profile": "shop"}, {"rev"},
         [("query", "rates", "1")],
         ("rev 1 of the query rates", "toft query show rates")),
        ("query.fetch_all", {"name": "personal:rates", "rev": 2, "profile": "shop"}, {"rev"},
         [("query", "rates", "2")],
         ("rev 2 of the query rates", "toft query show rates")),
        ("query.diff", {"name": "rates", "a": 2, "b": 3}, {"a", "b"},
         [("query", "rates", "2")],
         ("rev 2 of the query rates", "toft query show rates")),
        ("pipeline.run", {"name": "daily", "rev": 1}, {"rev"},
         [("pipeline", "daily", "1")],
         ("rev 1 of the pipeline daily", "toft pipeline show daily")),
        ("docs.show", {"doc": "Order rules", "from_version": 1}, {"from_version"},
         [("document", "", "1")],
         ("version 1 of a document that it does not name", "one of kestrelco's own")),
        ("dataset.fetch_all", {"table": "raw.orders@2"}, set(),
         [("lake_table", "raw.orders", "2")],
         ("version 2 of the lake table raw.orders", "raw.orders@N",
          "toft dataset history raw.orders")),
    ],
)  # fmt: skip
def test_a_revision_a_preset_keeps_to_stays_behind_and_is_said(
    s, personal, operation, params, gone, pin, says
):
    """A number of personal's revisions means another text here, so the copy has none, and who
    copies it hears which one it had, and how to keep to one of the tenant's own."""
    rates(personal)
    note(personal, "Order rules")
    preset(personal, "call", operation, **params)
    for dry_run in (True, False):
        done = ok(use(s, "personal:call", dry_run=dry_run))
        assert pins(done) == pin
        said = warned(done, "COPY_NOT_PINNED")
        assert f"the newest of {TENANT}" in said and all(one in said for one in says)
    shown = ok(s.dispatch("runs.preset_show", name="call")).report
    kept, asked = shown["params"], {one["field"] for one in shown["asks_for"]}
    assert {one for one in gone if kept[one] is not None and one not in asked} == set()
    assert "@" not in str(kept) and "personal:" not in str(kept)
    assert ("a" in asked, "b" in asked) == (operation == "query.diff",) * 2  # it takes no newest


def test_a_preset_that_kept_to_a_revision_runs_the_tenant_s_newest(s, personal, tmp_path):
    """The whole way: personal's gives 1, and the copy the tenant's own text."""
    file = tmp_path / "shop.db"
    sqlite3.connect(file).close()
    for each in (s, personal):
        add_profile(each, "shop", "sqlite", settings={"path": str(file)})
    rates(personal)
    preset(personal, "call", "query.fetch_all", name="rates", rev=1, profile="shop")
    used(s, "personal:rates")
    used(s, "personal:call")
    query(s, "rates", "SELECT 4")
    first, second = (
        ok(each.dispatch("runs.preset_run", name="call")).value.to_pylist()
        for each in (personal, s)
    )
    assert ([*first[0].values()], [*second[0].values()]) == ([1], [4])


def test_the_newest_revision_or_the_very_one_the_tenant_has_is_no_word(s, personal):
    """What the copy runs is then the same text as the original's."""
    rates(personal)
    preset(personal, "newest", "query.fetch_all", name="rates", rev=3, profile="shop")
    preset(personal, "older", "query.fetch_all", name="rates", rev=2, profile="shop")
    done = ok(use(s, "personal:newest"))
    assert pins(done) == [] and "COPY_NOT_PINNED" not in {w.code for w in done.warnings}

    early = ok(personal.dispatch("query.save", name="fx", sql="SELECT 1", engine="sqlite"))
    preset(personal, "fixed", "query.fetch_all", name="fx", rev=1, profile="shop")
    used(s, "personal:fx")  # rev 1, and personal's goes on
    query(personal, "fx", "SELECT 2")
    assert early.report["rev"] == 1
    done = ok(use(s, "personal:fixed"))
    assert pins(done) == [] and "COPY_NOT_PINNED" not in {w.code for w in done.warnings}

    used(s, "personal:rates")  # made of rev 3: not the one that is kept to
    assert pins(ok(use(s, "personal:older"))) == [("query", "rates", "2")]


def test_a_query_of_the_same_name_that_is_no_copy_of_it_is_another_text(s, personal):
    rates(personal)
    query(s, "rates", "SELECT 9")
    preset(personal, "call", "query.fetch_all", name="rates", rev=1, profile="shop")
    assert pins(ok(use(s, "personal:call"))) == [("query", "rates", "1")]


def test_a_pipeline_kept_to_a_query_s_older_text_says_so(s, personal):
    """Saving a pipeline pins its queries as they are: personal's still runs the first text."""
    query(personal, "rates", "SELECT 1")
    source = {"op": "source", "args": {"profile": "shop", "saved_query": "rates"}}
    pipeline(personal, "daily", source=source)
    assert pins(ok(use(s, "personal:daily", dry_run=True))) == []
    query(personal, "rates", "SELECT 2")
    used(s, "personal:rates")
    for dry_run in (True, False):
        done = ok(use(s, "personal:daily", dry_run=dry_run))
        assert pins(done) == [("query", "rates", "1")]
        said = warned(done, "COPY_NOT_PINNED")
        assert "rev 1 of the query rates" in said and "then the pipeline again" in said
        assert "toft query show personal:rates --rev 1" in said
    step = ok(s.dispatch("pipeline.load", name="daily")).report["document"]["steps"][0]["args"]
    assert step["saved_query"] == "rates" and step["rev"] == 1  # the tenant's own first
    assert ok(s.dispatch("query.show", name="rates", rev=1)).report["sql"] == "SELECT 2"


def test_a_table_s_version_in_a_pipeline_stays_behind_too(s, personal):
    """The tenant has the table: a version of it is a number of its own."""
    made_table(s, "raw.orders")
    pipeline(personal, "daily", source={"op": "lake", "args": {"table": "raw.orders@2"}})
    done = ok(use(s, "personal:daily"))
    assert [(one["name"], one["here"]) for one in names_of(done)] == [("raw.orders", True)]
    assert pins(done) == [("lake_table", "raw.orders", "2")]
    assert "COPY_NAMES_MISSING" not in {w.code for w in done.warnings}
    step = ok(s.dispatch("pipeline.load", name="daily")).report["document"]["steps"][0]["args"]
    assert step["table"] == "raw.orders"


def test_a_pipeline_s_own_id_in_a_preset_stays_behind(s, personal):
    """The id is of personal's, and a run that has it is refused for another pipeline."""
    theirs = pipeline(personal, "daily")
    preset(personal, "call", "pipeline.run", name="daily", id=theirs)
    done = ok(use(s, "personal:call"))
    assert pins(done) == []
    kept = ok(s.dispatch("runs.preset_show", name="call")).report["params"]
    assert (kept["name"], kept["id"], kept["rev"]) == ("daily", None, None)


def test_a_query_s_own_id_in_a_preset_stays_behind(s, personal):
    """A run by it is refused for another query, and the tenant's is another one."""
    theirs = query(personal, "rates", "SELECT 1")
    preset(personal, "call", "query.fetch_all", name="rates", id=theirs, profile="shop")
    done = ok(use(s, "personal:call"))
    assert pins(done) == []
    kept = ok(s.dispatch("runs.preset_show", name="call")).report["params"]
    assert (kept["name"], kept["id"], kept["rev"]) == ("rates", None, None)


def test_more_than_ten_missing_names_are_counted(s, personal):
    """And what personal has not either has no command that gets it."""
    ok(personal.dispatch("lookups.set", name="n01", data=1))
    hole = "/".join(f"{{{{lookup:n{at:02}}}}}" for at in range(1, 13))
    add_profile(s, "crm", "http", settings={"base_url": "https://crm.test"})
    preset(personal, "call", "httpapi.fetch_all", profile="crm", path=hole)
    done = ok(use(s, "personal:call"))
    gets = {one["name"]: one["get"] for one in names_of(done) if one["type"] == "lookup"}
    assert len(gets) == 12 and gets["n01"] == "toft lookups copy personal:n01"
    assert {get for name, get in gets.items() if name != "n01"} == {None}
    (warning,) = done.warnings
    assert "the lookup n10 and 2 more" in warning.message and "n11" not in warning.message
    assert warning.hint.endswith("Get it here: toft lookups copy personal:n01")


def test_a_query_that_a_pipeline_runs_is_taken_first(s, personal):
    add_profile(s, "shop", "sqlite", settings={"path": "D:/shop.db"})
    query(personal, "orders", "SELECT 1")
    source = {"op": "source", "args": {"profile": "shop", "saved_query": "orders"}}
    pipeline(personal, "daily", source=source)
    looked = ok(use(s, "personal:daily", dry_run=True))
    report = looked.report
    assert [one["get"] for one in report["names"] if not one["here"]] == [
        "toft use personal:orders"
    ]
    assert "there is no query `orders` here" in report["problem"]
    (refused,) = (one for one in looked.warnings if one.code == "COPY_REFUSED")
    assert refused.message == f"{TENANT} would not take it: {report['problem']}"
    error = failed(use(s, "personal:daily"), "QUERY_NOT_FOUND")
    assert "Take what it names first: toft use personal:orders." in error.hint
    assert names(s) == []
    used(s, "personal:orders")
    used(s, "personal:daily")
    assert names(s) == [("pipeline", "daily"), ("query", "orders")]


# -- its name ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("make", "name", "free"),
    [(query, "orders", "orders-3"), (preset, "sizes", "sizes-3"), (pipeline, "daily", "daily-3"),
     (note, "Order rules", "Order rules 3")],
)  # fmt: skip
def test_a_name_that_is_taken_is_asked_for_with_a_free_one(s, personal, make, name, free):
    make(personal, name)
    make(s, name)
    make(s, free[:-1] + "2")
    before = names(s)
    refused = use(s, f"personal:{name}")
    error = failed(refused, "USE_NAME_TAKEN")
    children = ok(s.dispatch("runs.show", run_id=refused.run_id)).report["children"]
    assert not [one for one in children if one["status"] == "failed"]  # it was not even tried
    assert f"{TENANT} has a {before[0][0]} of that name already" in error.message
    ref, to = (f'"personal:{name}"', f'"{free}"') if " " in name else (f"personal:{name}", free)
    assert f"toft use {ref} --to {to}" in error.hint
    looked = ok(use(s, f"personal:{name}", dry_run=True))
    assert (looked.report["taken"], looked.report["free"]) == (True, free)
    assert (looked.report["id"], looked.report["problem"]) == (None, None)
    assert looked.warnings[0].code == "USE_NAME_TAKEN"
    assert names(s) == before
    made = used(s, f"personal:{name}", to=free)
    assert (made["name"], made["original"]) == (free, f"personal:{name}")
    assert len(names(s)) == len(before) + 1


def test_a_copy_that_was_cut_short_is_told_of_where_its_name_is_taken(s, personal, monkeypatch):
    """toft stopped after the copy was made and before its link: nothing says what it is."""
    query(personal, "orders")
    left = query(s, "orders")  # as the killed call left it
    hint = failed(use(s, "personal:orders"), "USE_NAME_TAKEN").hint
    assert f"toft artifacts set_status {left} archived" in hint and "cut short" in hint
    ok(s.dispatch("artifacts.set_status", id=left, status="archived"))
    made = used(s, "personal:orders")["id"]
    hint = failed(use(s, "personal:orders"), "USE_NAME_TAKEN").hint
    assert made not in hint and "cut short" not in hint  # its link says what it is


def test_a_name_of_another_type_or_of_what_is_archived_is_free(s, personal):
    query(personal, "orders")
    preset(s, "orders")
    old = query(s, "orders")
    ok(s.dispatch("artifacts.set_status", id=old, status="archived"))
    assert used(s, "personal:orders", dry_run=True)["taken"] is False
    assert used(s, "personal:orders")["id"] != old


def test_a_long_name_s_free_one_is_no_longer_than_a_name_may_be(s, personal):
    for make, name in ((query, "q" * 100), (note, "T" * 200)):
        make(personal, name)
        make(s, name)
        free = used(s, f"personal:{name}", dry_run=True)["free"]
        assert len(free) == len(name) and free.endswith("2")
        assert used(s, f"personal:{name}", to=free)["name"] == free


def test_a_name_the_type_does_not_take_is_refused_by_it(s, personal):
    query(personal, "orders")
    for to in ("Not A Name", "personal:mine", ""):
        assert used(s, "personal:orders", to=to, dry_run=True)["problem"]
        assert not use(s, "personal:orders", to=to).ok
    assert names(s) == []


def test_two_calls_at_once_make_one_copy(s, personal, monkeypatch):
    """The name is free when each looks, and taken when the second makes its copy."""
    query(personal, "orders")
    act_before(monkeypatch, toft_query.handlers.Save, "on_handle", lambda: query(s, "orders", "x"))
    error = failed(use(s, "personal:orders"), "USE_NAME_TAKEN")
    assert "--to orders-2" in error.hint
    assert ok(s.dispatch("query.show", name="orders")).report["sql"] == "x"


# -- used before ---------------------------------------------------------------------------------


def test_a_thing_used_twice_says_which_copies_there_are(s, personal):
    query(personal, "orders", "SELECT 1")
    first = used(s, "personal:orders")
    assert first["earlier"] == []
    error = failed(use(s, "personal:orders"), "USE_NAME_TAKEN")
    assert "the copy of this one that was made before" in error.message
    ok(s.dispatch("query.rename", name="orders", to="sales"))
    query(personal, "orders", "SELECT 2")
    done = ok(use(s, "personal:orders"))
    assert done.report["earlier"] == [
        {"id": first["id"], "name": "sales", "status": "active", "revision": "1"}
    ]
    assert [w.code for w in done.warnings] == ["USED_BEFORE"]
    assert first["id"] in done.warnings[0].message
    assert ok(s.dispatch("query.show", name="sales")).report["sql"] == "SELECT 1"
    ok(s.dispatch("artifacts.set_status", id=first["id"], status="archived"))
    earlier = used(s, "personal:orders", dry_run=True)["earlier"]
    assert [(one["name"], one["status"]) for one in earlier] == [
        ("orders", "active"), ("sales", "archived"),
    ]  # fmt: skip


def test_a_link_the_owner_made_is_no_copy(s, personal):
    theirs = query(personal, "orders")
    mine = query(s, "mine")
    ok(s.dispatch("artifacts.link", source=mine, type="derived_from", target=f"personal:{theirs}"))
    assert used(s, "personal:orders")["earlier"] == []


# -- what is copied, and where -------------------------------------------------------------------


def test_what_names_nothing_that_is_copied_is_refused_with_what_to_do(s, personal):
    query(personal, "orders")
    ok(personal.dispatch("storage.create", scope="mine"))
    ok(personal.dispatch("lookups.set", name="rate", data=1))
    add_profile(personal, "home", "sqlite", settings={"path": "D:/x.db"})
    for name, code, says in (
        ("orders", "USE_NOT_PERSONAL", "toft use personal:NAME"),
        ("personal:", "USE_NOT_PERSONAL", "toft use personal:NAME"),
        ("personal:ordres", "USE_NOT_FOUND", "Did you mean `personal:orders`?"),
        ("personal:mine", "USE_NOT_COPIED", "reads it where it is, as personal:NAME"),
        ("personal:home", "USE_NOT_COPIED", "toft vault add NAME"),
        ("personal:rate", "USE_NOT_COPIED", "toft lookups copy personal:NAME"),
    ):
        error = failed(use(s, name), code)
        assert says in error.hint, name
    made_table(personal, "raw.orders")
    for name, table in (("personal:raw.orders", "raw.orders"), ("personal:raw", "raw.TABLE")):
        hint = failed(use(s, name), "USE_NOT_COPIED").hint
        take = f"value=s.personal.dataset.fetch_all(table='{table}'))"
        assert "s.dataset.write('LAKE.TABLE', " + take in hint
    secret = "Vq9" + "-tern-" + "Lx27"
    error = failed(use(s, f"personal:{secret}"), "USE_NOT_FOUND")
    assert secret not in f"{error.message} {error.hint}"


def test_a_name_of_several_types_asks_which(s, personal):
    query(personal, "orders")
    preset(personal, "orders")
    error = failed(use(s, "personal:orders"), "USE_AMBIGUOUS")
    assert error.message == "personal has 2 things of that name: a preset and a query"
    assert "--type preset or --type query" in error.hint
    query(s, "orders")
    error = failed(use(s, "personal:orders", type="query"), "USE_NAME_TAKEN")
    assert "toft use personal:orders --type query --to orders-2" in error.hint
    assert used(s, "personal:orders", type="preset")["type"] == "preset"
    error = failed(use(s, "personal:orders", type="pipeline"), "USE_NOT_FOUND")
    assert error.message == "personal has no pipeline of that name, but a preset and a query"


@pytest.mark.parametrize(
    ("operation", "type_"),
    [("query.fetch_all", "query"), ("pipeline.run", "pipeline"), ("runs.preset_run", "preset")],
)
def test_the_refusal_to_run_personal_s_gives_a_command_that_takes_that_one(
    s, personal, operation, type_
):
    """Its hint has the type when the name alone is several things' in personal, and not else."""
    make = {"query": query, "pipeline": pipeline, "preset": preset}
    more = {"profile": "shop"} if type_ == "query" else {}
    make[type_](personal, "daily")
    typed = "toft use personal:daily"
    calls = [(s, "personal:daily"), (s.personal, "daily")]
    if type_ == "pipeline":
        del calls[1]  # a run writes, so personal's own session refuses it first

    def told(level: Any, name: str) -> str:
        """The command that the hint gives."""
        hint = failed(level.dispatch(operation, name=name, **more), "PERSONAL_NOT_COPIED").hint
        return without_child_run(hint).partition("and the copy runs: ")[2]

    assert {told(*one) for one in calls} == {typed}
    others = [one for one in make if one != type_]
    gone = make[others[0]](personal, "daily")
    assert {told(*one) for one in calls} == {f"{typed} --type {type_}"}
    assert used(s, "personal:daily", type=type_)["type"] == type_
    ok(personal.dispatch("artifacts.set_status", id=gone, status="archived"))
    assert told(*calls[0]) == typed


def test_a_thing_named_by_its_id_keeps_its_tags(s, personal):
    theirs = query(personal, "orders", description="What came in")
    ok(personal.dispatch("artifacts.tag", id=theirs, tags=["load", "sales/daily"]))
    about = ok(s.dispatch("artifacts.get", id=used(s, f"personal:{theirs}")["id"])).report
    assert (about["tags"], about["description"]) == (["load", "sales/daily"], "What came in")


def test_what_the_original_is_linked_with_stays_and_is_said(s, personal):
    """The tenant's own copies are linked with it too, and are none of what stays behind."""
    theirs, other = query(personal, "orders"), query(personal, "rates")
    used(s, "personal:orders")
    assert used(s, "personal:orders", dry_run=True)["notes"] == []
    ok(personal.dispatch("artifacts.link", source=theirs, type="related_to", target=other))
    (one,) = used(s, "personal:orders", to="again")["notes"]
    assert one["note"].startswith("It is linked with 1 query. No link is copied")


def test_a_thing_that_can_not_be_read_whole_is_not_copied(s, personal):
    """The file with a query's text was changed by hand, so nobody knows what was saved; and a
    preset whose save stopped halfway has a name and no call."""
    theirs = query(personal, "orders", "SELECT 1")
    (file,) = (toft_home() / "tenants" / "personal").rglob("*.sql")
    file.chmod(0o600)
    file.write_text("SELECT 2", encoding="utf-8")
    for dry_run in (True, False):
        error = failed(use(s, "personal:orders", dry_run=dry_run), "USE_UNREADABLE")
        assert error.message.startswith("personal's query can't be copied as it is: ")
        assert f"toft --tenant personal artifacts get {theirs}" in error.hint

    preset(personal, "half")
    with closing(sqlite3.connect(catalog("personal", "runs"))) as con, con:
        con.execute("DELETE FROM presets")
    error = failed(use(s, "personal:half"), "PRESET_NOT_FOUND")
    assert "its save has not finished" in error.message
    assert names(s) == []


def test_a_preset_of_an_operation_that_is_gone_says_so_and_is_not_copied(s, personal):
    """Its plugin was removed: nobody can say what its params name."""
    preset(personal, "old", "query.fetch_all", name="personal:rates", rev=1, profile="shop")
    with closing(sqlite3.connect(catalog("personal", "runs"))) as con, con:
        con.execute("UPDATE presets SET operation = 'gone.fetch_all'")
    looked = ok(use(s, "personal:old", dry_run=True))
    assert "gone.fetch_all" in looked.report["problem"] and looked.report["names"] == []
    assert "gone.fetch_all" in failed(use(s, "personal:old"), "UNKNOWN_OPERATION").message
    assert names(s) == []


def test_a_design_s_ticks_of_its_template_come_along(s, personal):
    note(personal, "Loads", "# Loads\n", kind="design", template="data model")
    ok(personal.dispatch("docs.design_tick", doc="Loads", line=2))
    used(s, "personal:Loads")

    def lines(level: Session) -> list[tuple[str, str, bool]]:
        shown = ok(level.dispatch("docs.design_show", doc="Loads")).report["checklist"]
        return [(one["topic"], one["text"], bool(one["ticked_at"])) for one in shown]

    assert lines(s) == lines(personal)
    assert [ticked for *_, ticked in lines(s)].count(True) == 1


def test_a_look_says_whether_the_name_alone_is_enough(s, personal):
    theirs = query(personal, "daily")
    assert used(s, "personal:daily", dry_run=True)["ambiguous"] is False
    preset(personal, "daily")
    assert used(s, f"personal:{theirs}", dry_run=True)["ambiguous"] is True


def test_its_id_names_it_too(s, personal):
    theirs = query(personal, "orders")
    preset(personal, "orders")
    assert used(s, f"personal:{theirs.lower()}")["type"] == "query"


def test_what_is_archived_in_personal_is_not_copied(s, personal):
    theirs = query(personal, "orders")
    ok(personal.dispatch("artifacts.set_status", id=theirs, status="archived"))
    error = failed(use(s, "personal:orders"), "USE_NOT_ACTIVE")
    assert f"toft --tenant personal artifacts set_status {theirs} active" in error.hint


def test_a_draft_stays_and_the_last_version_is_copied(s, personal):
    theirs = note(personal, "Order rules", "one\n")
    ok(personal.dispatch("docs.draft", id=theirs, base=1, text="two\n"))
    made = used(s, "personal:Order rules")
    assert ok(s.dispatch("docs.show", doc="Order rules")).report["text"] == "one\n"
    note_ = "What was typed since version 1 is not saved, and stays."
    assert note_ in [one["note"] for one in made["notes"]]


def test_a_pipeline_that_does_not_run_any_more_is_copied_as_it_is(s, personal):
    """What it says is the owner's to mend, here as there."""
    pipeline(personal, "daily", {"op": "filter", "inputs": ["s1"], "args": {"expr": "a"}})
    assert used(s, "personal:daily", dry_run=True)["problem"] is None


def test_personal_takes_no_copy(s, personal):
    query(personal, "orders")
    error = failed(use(personal, "personal:orders"), "USE_IN_TENANT")
    assert "toft --tenant NAME use personal:NAME" in error.hint
    failed(use(s.personal, "orders"), "PERSONAL_READ_ONLY")


class Taker(Handler):
    """Take a copy of what personal has, on nobody's word."""

    name, module, safety_tier = "taker.go", "taker", "S1"
    params_cls = Params

    def on_handle(self, request: Request) -> Outcome:
        done = self.context.dispatch("tenant.use_here", check=False, name="personal:orders")
        return Outcome(report={"code": done.errors[0].code})


def test_no_other_module_takes_a_copy(s, personal):
    query(personal, "orders")
    with inline_session(TENANT, modules=(ModuleSpec("taker", ModuleConfig, (Taker,)),)) as other:
        assert ok(other.dispatch("taker.go")).report == {"code": "USE_IS_YOURS"}
    assert names(s) == []


def test_an_archived_tenant_takes_no_copy(s, personal):
    query(personal, "orders")
    s.close()
    tenant_command("tenant.archive", name=TENANT)
    with inline_session(TENANT) as archived:
        for dry_run in (False, True):
            failed(use(archived, "personal:orders", dry_run=dry_run), "TENANT_ARCHIVED")


# -- what is kept ----------------------------------------------------------------------------------


def test_a_dry_run_keeps_nothing_but_its_run(s, personal):
    query(personal, "orders")
    looked = used(s, "personal:orders", dry_run=True)
    assert (looked["dry_run"], looked["id"], looked["name"]) == (True, None, "orders")
    assert looked["revision"] == "1" and looked["problem"] is None
    assert names(s) == []


def test_run_history_has_the_ids_and_no_title(s, personal):
    title = "Ann Lee's pay"
    theirs = note(personal, title)
    note(s, title)
    failed(use(s, f"personal:{title}"), "USE_NAME_TAKEN")
    made = used(s, f"personal:{title}", to="Another title")
    runs = ok(s.dispatch("runs.list", limit=100, all=True)).report["runs"]
    kept = [ok(s.dispatch("runs.show", run_id=run["run_id"])).report for run in runs]
    said = json.dumps([one for one in kept if one["operation"] != "docs.new"], default=dict)
    assert title not in said and "Another title" not in said
    (mine, *_) = [one for one in kept if one["operation"] == "tenant.use_here"]
    kept_of_it = mine["result"]["report"]
    assert (kept_of_it["id"], kept_of_it["from"]) == (made["id"], f"personal:{theirs}")
    assert kept_of_it["revision"] == "1"


def test_the_closest_title_is_told_and_not_kept(s, personal):
    """The answer names one of personal's documents, whose title may say anything. No file of the
    tenant's holds it after that, its history and its logs included."""
    title, typed = "Ann Lee's payslip", "Ann Lee's payslpi"
    note(personal, title)
    error = failed(use(s, f"personal:{typed}"), "USE_NOT_FOUND")
    assert f"Did you mean `personal:{title}`?" in error.hint
    s.close()
    folder = toft_home() / "tenants" / TENANT
    assert [path for path in folder.rglob("*") if path.is_file()]  # its history is one of them
    # the word alone, long enough that no random token of a file holds it
    assert holding(folder, title) == [] and holding(folder, "payslpi") == []


def test_a_tag_that_can_not_be_kept_leaves_the_copy_and_says_so(s, personal, monkeypatch):
    theirs = query(personal, "orders")
    ok(personal.dispatch("artifacts.tag", id=theirs, tags=["sales"]))
    fails = HandlerError(ErrorCategory.EXTERNAL, "DISK_FULL", "the disk is full", "Free some.")
    act_before(monkeypatch, changes.Tag, "run", lambda: raise_(fails))
    done = ok(use(s, "personal:orders"))
    (warning,) = done.warnings
    assert warning.code == "COPY_NOT_WHOLE" and "DISK_FULL" in warning.message
    assert f"toft --tenant {TENANT} artifacts get {done.report['id']}" in warning.hint
    assert link(s, done.report["id"])[0] == "derived_from"


def test_a_link_that_can_not_be_kept_is_said_with_the_command(s, personal, monkeypatch):
    theirs = query(personal, "orders")
    fails = HandlerError(ErrorCategory.EXTERNAL, "DISK_FULL", "the disk is full", "Free some.")
    act_before(monkeypatch, changes.Link, "run", lambda: raise_(fails))
    done = ok(use(s, "personal:orders"))
    (warning,) = done.warnings
    id_ = done.report["id"]
    assert f"toft --tenant {TENANT} artifacts link {id_} derived_from personal:{theirs}" in (
        warning.hint
    )


def raise_(error: Exception) -> None:
    raise error


def made_table(s: Session, table: str) -> None:
    lake = table.partition(".")[0]
    ok(s.dispatch("storage.create", scope=lake, kind="lake", alias=lake))
    ok(s.dispatch("dataset.write", pa.table({"id": [1]}), table=table))


def names(s: Session) -> list[tuple[str, str]]:
    """What the tenant has of its own that Use here could have made."""
    found = ok(s.dispatch("artifacts.find", level="tenant", limit=1000)).report["artifacts"]
    kinds = ("document", "query", "pipeline", "preset")
    return sorted((one["type"], one["name"]) for one in found if one["type"] in kinds)


# -- what a copy was made of ---------------------------------------------------------------------


def origin(s: Session, id_: str) -> dict[str, Any] | None:
    return s.read("tenant.made_from", id=id_).raise_for_error().report["original"]


@pytest.mark.parametrize(
    ("make", "again", "name"),
    [(query, {"sql": "SELECT 2"}, "orders"), (preset, {"scope": "other"}, "sizes"),
     (pipeline, None, "daily"), (note, None, "Order rules")],
)  # fmt: skip
def test_a_copy_says_what_it_was_made_of_and_when_that_changed(s, personal, make, again, name):
    theirs = make(personal, name)
    made = used(s, f"personal:{name}")
    before = origin(s, made["id"])
    assert before is not None
    assert before == {
        "id": f"personal:{theirs}", "type": made["type"], "name": f"personal:{name}",
        "kind": "note" if make is note else None, "status": "active",
        "revision": made["revision"], "newest": made["revision"],
        "changed": False, "why": None,
    }  # fmt: skip
    if make is query:
        query(personal, name, **again)
    elif make is preset:
        ok(personal.dispatch("runs.preset_save", name=name, operation="storage.show",
                             params=again, if_exists="overwrite"))  # fmt: skip
    elif make is pipeline:
        pipeline(personal, name, {"op": "filter", "inputs": ["s1"], "args": {"expr": "a"}})
    else:
        ok(personal.dispatch("docs.save", doc=theirs, text="# Other rules\n", base=1))
    now = origin(s, made["id"])
    assert now is not None and now["changed"] is True
    assert now["revision"] == made["revision"] != now["newest"]


def test_an_original_renamed_archived_or_gone_is_said_as_it_is(s, personal):
    theirs = query(personal, "orders")
    made = used(s, "personal:orders")
    ok(personal.dispatch("query.rename", name="orders", to="sales"))
    said = origin(s, made["id"])
    assert (said["name"], said["changed"]) == ("personal:sales", False)
    ok(personal.dispatch("artifacts.set_status", id=theirs, status="archived"))
    said = origin(s, made["id"])
    assert (said["name"], said["status"]) == ("personal:sales", "archived")
    assert (said["newest"], said["changed"]) == (None, False)


def test_a_deleted_original_is_gone(s, personal):
    note(personal, "Order rules")
    made = used(s, "personal:Order rules")
    ok(personal.dispatch("docs.delete", doc="Order rules"))
    assert origin(s, made["id"])["status"] == "archived"  # and in the trash
    with closing(sqlite3.connect(catalog("personal", "artifacts"))) as con, con:
        con.execute("DELETE FROM artifacts")
    said = origin(s, made["id"])
    assert (said["name"], said["status"], said["changed"]) == (None, "missing", False)


def test_an_original_that_can_not_be_read_is_not_said_to_be_gone(s, personal):
    """Personal's artifacts catalog is an older toft's: a tenant only reads, and it can't."""
    theirs = query(personal, "orders")
    made = used(s, "personal:orders")
    older(catalog("personal", "artifacts"))
    said = origin(s, made["id"])
    assert (said["id"], said["name"], said["status"]) == (f"personal:{theirs}", None, "unread")
    assert (said["newest"], said["changed"]) == (None, False)
    assert "personal's artifacts catalog is older than this toft" in said["why"]
    assert "toft --tenant personal " in said["why"]


def test_an_original_whose_newest_can_not_be_read_says_why(s, personal):
    """The page of the copy opens all the same, and does not say that nothing changed."""
    query(personal, "orders")
    made = used(s, "personal:orders")
    older(catalog("personal", "query"))
    said = origin(s, made["id"])
    assert (said["name"], said["status"]) == ("personal:orders", "active")
    assert (said["newest"], said["changed"]) == (None, False)
    assert said["why"].startswith("Personal's query catalog is older than this toft")
    assert "child run" not in said["why"]


@pytest.mark.parametrize("module", ["artifacts", "query"])
def test_nothing_is_copied_from_a_personal_that_can_not_be_read(s, personal, module):
    """And it is no "nothing of that name"."""
    query(personal, "orders")
    older(catalog("personal", module))
    error = failed(use(s, "personal:orders"), "CATALOG_OUTDATED")
    assert "toft --tenant personal " in error.hint
    assert ok(s.dispatch("artifacts.find", type="query", level="tenant")).report["artifacts"] == []


def older(path: Path) -> None:
    """Make a catalog one that an older toft wrote."""
    with closing(sqlite3.connect(path)) as con, con:
        version = con.execute("PRAGMA user_version").fetchone()[0]
        con.execute(f"PRAGMA user_version = {version - 1}")


def test_what_is_no_copy_was_made_of_nothing(s, personal):
    theirs = query(personal, "orders")
    mine = query(s, "mine")
    assert origin(s, mine) is None
    ok(s.dispatch("artifacts.link", source=mine, type="derived_from", target=f"personal:{theirs}"))
    assert origin(s, mine) is None  # the owner's own link says no revision
    assert origin(s, f"personal:{theirs}") is None
    assert origin(personal, theirs) is None


def catalog(level: str, module: str) -> Path:
    return toft_home() / "tenants" / level / "catalogs" / f"{module}.sqlite"


# -- a document's template ---------------------------------------------------------------------


def template(s: Session, text: str = "## Why\n", name: str = "decision", **more: Any) -> str:
    return ok(s.dispatch("docs.template_save", template=name, text=text, **more)).report["id"]


def in_use(s: Session, name: str = "decision") -> dict[str, Any]:
    shown = dict(ok(s.dispatch("docs.template_show", template=name)).report)
    return {key: shown[key] for key in ("text", "fields", "own", "version")}


def test_a_template_of_personal_s_becomes_the_tenant_s_own(s, personal):
    theirs = template(personal, fields={"outcome": "kept|dropped"}, starts={"outcome": "dropped"},
                      field_help={"outcome": "How it ended"})  # fmt: skip
    template(personal, "## Why, and what else\n")
    ok(personal.dispatch("artifacts.tag", id=theirs, tags=["house style"]))
    before = in_use(personal)
    look = used(s, "personal:decision template", dry_run=True)
    assert (look["type"], look["taken"], look["problem"]) == ("template", False, None)
    assert in_use(s)["own"] is False

    made = used(s, "personal:decision template")
    assert (made["type"], made["revision"]) == ("template", "2")
    assert in_use(s) == before | {"version": 1}
    assert ok(s.dispatch("artifacts.get", id=made["id"])).report["tags"] == ["house style"]
    assert link(s, made["id"]) == ("derived_from", f"personal:{theirs}", "2")

    template(personal, "## Another\n")
    assert in_use(s)["text"] == before["text"]
    original = ok(s.dispatch("tenant.made_from", id=made["id"])).report["original"]
    assert (original["newest"], original["changed"], original["status"]) == ("3", True, "active")
    ok(personal.dispatch("docs.template_reset", template="decision"))
    original = ok(s.dispatch("tenant.made_from", id=made["id"])).report["original"]
    assert (original["newest"], original["status"], original["why"]) == (None, "archived", None)


def test_a_tenant_with_a_template_of_its_own_keeps_it(s, personal):
    template(personal)
    mine = template(s, "## Mine\n")
    e = failed(use(s, "personal:decision template"), "USE_NAME_TAKEN")
    assert "toft docs template-reset decision" in e.hint and "is kept" in e.hint
    assert in_use(s)["text"] == "## Mine\n"
    look = used(s, "personal:decision template", dry_run=True)
    assert (look["taken"], look["free"]) == (True, None)  # there is one of each
    ok(s.dispatch("docs.template_reset", template="decision"))
    made = used(s, "personal:decision template")
    assert made["id"] != mine and in_use(s)["text"] == "## Why\n"
    assert ok(s.dispatch("docs.template_show", template="decision", from_version=1)).report[
        "text"
    ] == ("## Mine\n")


def test_a_template_s_copy_has_no_other_name(s, personal):
    template(
        personal, name="daily log", text="# {{date}}\n\n## Plan\n\n## Log\n\n## Open questions\n"
    )
    failed(use(s, "personal:daily log template", to="another"), "INVALID_PARAMS")
    assert used(s, "personal:daily log template", to="Daily log template")["id"]


def test_a_template_of_personal_s_that_says_what_the_built_in_one_does_is_copied(s, personal):
    built_in = in_use(personal)["text"]
    template(personal)
    template(personal, built_in)
    made = used(s, "personal:decision template")
    assert made["id"] and in_use(s) == in_use(personal) | {"version": 1}


def test_a_template_that_is_built_in_is_nothing_to_copy(s, personal):
    failed(use(s, "personal:decision template"), "USE_NOT_FOUND")
    template(personal)
    ok(personal.dispatch("docs.template_reset", template="decision"))
    failed(use(s, "personal:decision template"), "USE_NOT_ACTIVE")


def test_a_document_s_own_fields_stay_and_are_said(s, personal):
    template(personal, "x\n", "note", fields={"outcome": "kept|dropped"})
    note(personal, "Order rules")
    made = used(s, "personal:Order rules")
    assert any("own template" in one["note"] for one in made["notes"])
    assert ok(s.dispatch("docs.show", doc="Order rules")).report["own_fields"] == {}


# -- which of the tenant's things came that way ------------------------------------------------


def copies(s: Session, **params: Any) -> dict[str, Any]:
    return dict(ok(s.dispatch("artifacts.copies", **params)).report)


def test_a_level_says_which_of_its_things_are_copies_of_personal_s(s, personal):
    assert copies(s) == {"copies": [], "total": 0}  # and it made no catalog for that
    assert not (toft_home() / "tenants" / TENANT / "catalogs" / "artifacts.sqlite").exists()
    orders, daily = query(personal, "orders"), pipeline(personal, "daily")
    first, last = used(s, "personal:orders"), used(s, "personal:daily")
    query(s, "of_its_own")
    said = copies(s)
    assert said["total"] == 2
    assert said["copies"] == [
        {"id": last["id"], "type": "pipeline", "name": "daily", "of": f"personal:{daily}"},
        {"id": first["id"], "type": "query", "name": "orders", "of": f"personal:{orders}"},
    ]
    assert [one["name"] for one in copies(s, limit=1)["copies"]] == ["daily"]
    assert copies(s, limit=1)["total"] == 2
    assert copies(personal) == {"copies": [], "total": 0}


def test_what_is_linked_to_personal_s_and_is_no_copy_is_none(s, personal):
    theirs = note(personal, "Order rules")
    note(s, "Mine", derived_from=f"personal:{theirs}")  # starts from it, with its own text
    own = query(s, "orders")
    ok(s.dispatch("artifacts.link", source=own, type="references", target=f"personal:{theirs}"))
    assert copies(s)["copies"] == []


def test_a_copy_that_was_put_away_is_none_that_is_there(s, personal):
    query(personal, "orders")
    note(personal, "Order rules")
    away = used(s, "personal:orders")["id"]
    ok(s.dispatch("artifacts.set_status", id=away, status="archived"))
    ok(s.dispatch("docs.delete", doc=used(s, "personal:Order rules")["id"]))
    assert copies(s) == {"copies": [], "total": 0}


def test_copies_are_listed_when_personal_can_t_be_read(s, personal):
    query(personal, "orders")
    used(s, "personal:orders")
    (toft_home() / "tenants" / "personal" / "catalogs" / "artifacts.sqlite").unlink()
    assert [one["name"] for one in copies(s)["copies"]] == ["orders"]


@pytest.mark.parametrize("limit", [0, -1])
def test_a_limit_that_would_list_none_is_refused(s, limit):
    refused = s.dispatch("artifacts.copies", limit=limit)
    assert [one.code for one in refused.errors] == ["INVALID_PARAMS"] and refused.errors[0].hint
