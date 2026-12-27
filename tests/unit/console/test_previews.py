"""The preview of a `[[link]]` (`screens/previews.py`): what each kind of thing says of itself in a
few lines, that looking leaves no trace, and that nothing of another tenant shows."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from typing import Any

import pyarrow as pa
import pytest

from toft.core.tenant import toft_home
from toft.session import Session

from .test_documents_screen import history, new, ok


def seen(real, target: str, level: str = "acme") -> dict[str, Any]:
    here = new(real, "Here", level)["id"]
    said = ok(real.post(f"/api/levels/{level}/documents/{here}/preview", {"target": target}))
    ok(real.post(f"/api/levels/{level}/documents/{here}/delete", {}))
    return said


@pytest.fixture
def things(acme_and_beta: None) -> None:
    with Session("personal") as mine:
        mine.dispatch("docs.new", title="Mine", text="My own.\n").raise_for_error()
        mine.dispatch("query.save", name="days", sql="SELECT 2", engine="sqlite").raise_for_error()
        mine.dispatch("work.create", title="Pay it", due="2099-01-03").raise_for_error()
        mine.dispatch("storage.create", scope="own", kind="lake").raise_for_error()
        mine.dispatch("dataset.write", pa.table({"a": [1]}), table="own.few").raise_for_error()
    with Session("beta") as other:
        other.dispatch("docs.new", title="Theirs", text="Not yours.\n").raise_for_error()
    with Session("acme") as s:

        def do(operation: str, *value: Any, **params: Any) -> Any:
            result = s.dispatch(operation, *value, **params)
            result.raise_for_error()
            return result.report

        do("docs.new", title="Plan", text="# Plan\n\nFirst.\n\n## Then\n\nSecond.\n", kind="design")
        do(
            "query.save",
            name="late",
            sql="SELECT 1\n" * 9,
            engine="sqlite",
            description="Late ones",
        )
        do("work.create", title="Call them", due="2099-01-02", priority="high")
        do("storage.create", scope="sales", kind="lake")
        do("dataset.write", pa.table({"id": [1], "who": ["a"]}), table="sales.orders")
        do("storage.create", scope="incoming", kind="folder", purpose="What they send")


def test_each_kind_of_thing_says_its_own_in_a_few_lines(things, real):
    plan = seen(real, "Plan")
    assert (plan["names"]["name"], plan["names"]["kind"]) == ("Plan", "design")
    assert (plan["text"], plan["more"], plan["section"]) == (
        "First.\n\n## Then\n\nSecond.",
        False,
        None,
    )
    assert [seen(real, f"Plan#{one}")["section"] for one in ("then", "gone")] == [True, False]
    assert seen(real, "plan#Then|as shown")["text"] == "Second."
    late = seen(real, "query:late")
    assert (late["text"], late["more"]) == ("\n".join(["SELECT 1"] * 8), True)
    assert late["facts"] == {"engine": "sqlite"}
    task = seen(real, "Call them")
    assert task["facts"] == {"status": "open", "due": "2099-01-02", "priority": "high"}
    orders = seen(real, "sales.orders")
    assert (orders["names"]["type"], len(orders["text"].splitlines())) == ("lake_table", 2)
    assert orders["text"].startswith("id ") and not orders["more"]
    assert seen(real, "incoming")["text"] == "What they send"
    mine = seen(real, "personal:Mine")
    assert (mine["names"]["name"], mine["text"]) == ("personal:Mine", "My own.")
    assert seen(real, "personal:days")["text"] == "SELECT 2"
    assert seen(real, "personal:Pay it")["facts"]["due"] == "2099-01-03"
    assert seen(real, "personal:own.few")["text"].startswith("a ")


@pytest.mark.parametrize(
    "target", ["Nobody", "Theirs", "document:Theirs", "", "preset:short", "x" * 9999]
)
def test_a_link_that_names_nothing_of_the_level_says_so_and_no_more(things, real, target):
    assert seen(real, target) == {
        "names": None, "text": "", "more": False, "section": None, "facts": {}, "warnings": []
    }  # fmt: skip


def test_looking_is_no_run_and_one_in_the_trash_says_so(things, real):
    plan = seen(real, "Plan")["names"]["id"]
    here = new(real, "Reader")["id"]
    before = len(history("acme"))
    said = ok(real.post(f"/api/levels/acme/documents/{here}/preview", {"target": "Plan"}))
    assert said["names"]["status"] == "active" and len(history("acme")) == before
    ok(real.post(f"/api/levels/acme/documents/{plan}/delete", {}))
    away = ok(real.post(f"/api/levels/acme/documents/{here}/preview", {"target": "Plan"}))
    assert away["names"] is None or away["names"]["status"] == "trashed"


def test_what_cannot_be_read_says_why_beside_what_it_is(things, real):
    plan = seen(real, "Plan")["names"]["id"]
    with closing(sqlite3.connect(toft_home() / "tenants/acme/catalogs/docs.sqlite")) as db, db:
        db.execute("DELETE FROM documents WHERE id = ?", (plan,))
    said = seen(real, "Plan")
    assert said["names"]["id"] == plan and said["text"] == ""
    assert said["problem"]["code"] and said["problem"]["hint"]
