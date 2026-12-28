"""`@last` in a field marked `complete` names the last artifact of its type this tenant
touched, in the CLI and the facade; `personal:<name>` names a personal artifact in `find`,
`@last` and completion from a tenant session (ticket 13, criterion 9)."""

from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass, field

import pytest

import toft
from toft import modules
from toft.cli import main
from toft.core.params import Params
from toft.dispatch import Handler, NameSource, Outcome, Request
from toft.dispatch.fetch import LAKE_TABLE
from toft.session import Session

from .conftest import err, ok, reg, stand_in


@pytest.fixture
def personal_orders(home) -> str:
    """A note `orders` in personal, made in personal's own session; its id."""
    with Session("personal") as p:
        made = p.dispatch("maker.call", op="artifacts.register",
                          args={"type": "note", "name": "orders", "tags": ["sales"]})  # fmt: skip
        return str(ok(made)["id"])


def test_at_last_names_the_last_artifact_touched_in_the_facade(s):
    e = err(s.dispatch("artifacts.get", id="@last"), "NO_ARTIFACTS")
    assert "toft artifacts find" in e.hint
    a = reg(s, "first")
    b = reg(s, "second", "note")
    assert s.artifacts.get(id="@last").id == b
    ok(s.dispatch("artifacts.tag", id=a, tags=["x"]))  # touching a makes it the last
    assert s.artifacts.get(id="@last").id == a
    assert s.artifacts.related(id="@last").artifact.startswith(a)


def test_at_last_in_a_scope_field_names_the_last_scope(s, capsys):
    reg(s, "a report")
    ok(s.dispatch("storage.create", scope="work"))
    ok(s.dispatch("storage.create", scope="apps/billing", kind="project"))
    reg(s, "a newer report")  # not a scope: @last in a scope field passes it by
    assert ok(s.dispatch("storage.show", scope="@last"))["name"] == "apps/billing"
    assert main(["--tenant", "acme", "storage", "show", "@last", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["report"]["name"] == "apps/billing"


def test_at_last_in_the_cli(home, capsys):
    with Session("acme") as s:
        a = reg(s, "first")
    assert main(["--tenant", "acme", "artifacts", "get", "@last", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["report"]["id"] == a


def test_at_last_is_per_tenant(home):
    with Session("acme") as s:
        reg(s, "acme's")
    with Session("beta") as s:
        err(s.dispatch("artifacts.get", id="@last"), "NO_ARTIFACTS")
        b = reg(s, "beta's")
        assert ok(s.dispatch("artifacts.get", id="@last"))["id"] == b
    with Session("acme") as s:
        assert ok(s.dispatch("artifacts.get", id="@last"))["name"] == "acme's"


def test_resolving_at_last_is_no_run(s):
    a = reg(s, "a")
    before = ok(s.dispatch("runs.recent", limit=1))["runs"][0]["run_id"]
    ok(s.dispatch("artifacts.recent"))
    assert ok(s.dispatch("runs.recent", limit=1))["runs"][0]["run_id"] == before
    got = s.dispatch("artifacts.get", id="@last")
    assert got.ok and got.report["id"] == a


def test_personal_names_a_personal_artifact_in_find_from_a_tenant(personal_orders, s):
    mine = personal_orders
    reg(s, "orders", "note")  # the tenant's own: a plain name means it
    found = ok(s.dispatch("artifacts.find", name="personal:orders"))["artifacts"]
    assert [(r["id"], r["name"]) for r in found] == [(f"personal:{mine}", "personal:orders")]
    assert [r["name"] for r in ok(s.dispatch("artifacts.find", name="orders"))["artifacts"]] == [
        "orders"
    ]
    got = ok(s.dispatch("artifacts.get", id="personal:orders"))
    assert (got["id"], got["name"], got["level"]) == (f"personal:{mine}", "personal:orders",
                                                      "personal")  # fmt: skip
    assert ok(s.dispatch("artifacts.get", id=f"personal:{mine[:20]}"))["tags"] == ["sales"]
    e = err(s.dispatch("artifacts.tag", id="personal:orders", tags=["x"]), "PERSONAL_READ_ONLY")
    assert "promote" in e.hint


def test_personal_names_a_personal_artifact_in_at_last_from_a_tenant(personal_orders, s):
    """A call at personal through `s.personal` that touches a personal artifact is kept in
    the tenant's history: `@last` there names it as `personal:<name>`."""
    reg(s, "older")
    ok(s.personal.dispatch("maker.touch", ids=[personal_orders]))
    assert ok(s.dispatch("artifacts.recent", limit=1))["artifacts"][0]["name"] == "personal:orders"
    got = ok(s.dispatch("artifacts.get", id="@last"))
    assert got["id"] == f"personal:{personal_orders}"


def test_personal_names_in_completion_from_a_tenant(personal_orders, home, capsys):
    with Session("acme") as s:
        reg(s, "acme report")
    assert main(["_complete", "--tenant", "acme", "artifacts", "get", ""]) == 0
    words = capsys.readouterr().out.split("\n")
    assert {"acme report", "personal:orders", "@last"} <= set(words)
    assert main(["_complete", "--tenant", "personal", "artifacts", "get", ""]) == 0
    words = capsys.readouterr().out.split("\n")
    assert "orders" in words and "personal:orders" not in words  # personal's own: plain


def test_a_personal_session_reads_no_tenant(home):
    with Session("acme") as s:
        reg(s, "acme secret plan")
    with Session("personal") as p:
        assert ok(p.dispatch("artifacts.find"))["artifacts"] == []
        err(p.dispatch("artifacts.get", id="acme secret plan"), "ARTIFACT_NOT_FOUND")


def test_current_session_facade_resolves_at_last(home):
    with toft.init(tenant="acme") as s:
        a = reg(s, "a")
        assert toft.artifacts.get(id="@last").id == a


# -- from ticket 13's review -------------------------------------------------------------------


def test_at_last_names_the_last_artifact_touched_archived_too(s):
    """`storage trash @last` twice: the second names the scope the first trashed, which is
    gone, so it is refused; it never reaches past it to an older scope."""
    ok(s.dispatch("storage.create", scope="s1"))
    ok(s.dispatch("storage.create", scope="s2"))
    ok(s.dispatch("storage.trash", scope="@last"))
    err(s.dispatch("storage.trash", scope="@last"), "SCOPE_NOT_FOUND")
    assert ok(s.dispatch("storage.show", scope="s1"))["name"] == "s1"  # still there
    (last,) = ok(s.dispatch("artifacts.recent", limit=1))["artifacts"]
    assert (last["name"], last["status"]) == ("s2", "archived")
    a = reg(s, "a")
    ok(s.dispatch("artifacts.set_status", id=a, status="archived"))
    assert ok(s.dispatch("artifacts.get", id="@last"))["id"] == a


def test_recent_refuses_a_field_type_no_module_lists(s):
    err(s.dispatch("artifacts.recent", of="nothing"), "INVALID_PARAMS")


def test_recent_and_get_refuse_a_type_that_no_module_has_with_the_one_meant(s):
    for params in ({"type": "note,reprot"}, {"type": "reprot", "name": "x"}):
        operation = "artifacts.get" if "name" in params else "artifacts.recent"
        e = err(s.dispatch(operation, **params), "INVALID_PARAMS")
        assert "'reprot'" in e.message and "Did you mean `report`?" in e.hint


def test_at_last_in_a_project_field_names_the_last_project(s):
    ok(s.dispatch("storage.create", scope="first", kind="project"))
    ok(s.dispatch("storage.create", scope="second", kind="project"))
    ok(s.dispatch("storage.create", scope="work"))  # a folder: no project
    reg(s, "a report")  # nor is this
    assert ok(s.dispatch("storage.tasks", scope="@last"))["scope"] == "second"
    ok(s.dispatch("artifacts.tag", id="first", tags=["x"]))  # touching it makes it the last
    assert ok(s.dispatch("storage.tasks", scope="@last"))["scope"] == "first"
    assert ok(s.dispatch("storage.show", scope="@last"))["name"] == "first"  # a scope too


@dataclass(frozen=True, kw_only=True)
class ShowParams(Params):
    table: str = field(metadata={"help": "alias.table", "complete": LAKE_TABLE})


class Show(Handler):
    """Name the lake table it is given, as dataset.show takes one."""

    name = "lakes.show"
    module = "lakes"
    params_cls = ShowParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"table": request.params.table})


class Names(Handler):
    """The lake tables' names (none: @last reads the artifacts, not these)."""

    name = "lakes.names"
    module = "lakes"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"tables": []})


_LAKES = stand_in("lakes", (LAKE_TABLE,))
LAKES = dataclasses.replace(
    _LAKES,
    handlers=(*_LAKES.handlers, Show, Names),
    names={LAKE_TABLE: NameSource("lakes.names", key="tables")},
)


def test_at_last_in_a_lake_table_field_names_the_last_lake_table(home, monkeypatch):
    """The dataset plugin's `table=` and `to=` fields (`complete="lake_table"`)."""
    monkeypatch.setattr(modules, "MODULES", (*modules.MODULES, LAKES), raising=False)
    with toft.init(tenant="acme") as s:
        made = {"type": LAKE_TABLE, "name": "sales.orders"}
        ok(s.dispatch("lakes.call", op="artifacts.register", args=made))
        reg(s, "a report")  # touched later, but no lake table
        assert ok(s.dispatch("lakes.show", table="@last"))["table"] == "sales.orders"


def test_the_artifacts_a_run_touched_are_named_with_personals_read_only(personal_orders, s):
    """What a screen shows of a run, and opens: runs.show gives ids only. The one that is gone keeps
    its id, and a read that names them is no run."""
    mine = reg(s, "Sales Report", kind="monthly")
    ok(
        s.dispatch("artifacts.set_status", id=mine, status="archived")
    )  # nothing opens by its name any more
    gone = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"
    before = len(ok(s.read("runs.list"))["runs"])
    named = ok(s.dispatch("artifacts.named", ids=[mine, personal_orders, gone]))["artifacts"]
    assert named == [
        {"id": mine, "type": "report", "name": "Sales Report", "status": "archived",
         "kind": "monthly", "read_only": False},
        {"id": f"personal:{personal_orders}", "type": "note", "name": "personal:orders",
         "status": "active", "kind": None, "read_only": True},
        {"id": gone, "type": None, "name": None, "status": "missing", "kind": None,
         "read_only": None},
    ]  # fmt: skip
    assert len(ok(s.read("runs.list"))["runs"]) == before
    err(s.dispatch("artifacts.named", ids=[mine] * 1001), "INVALID_PARAMS")
