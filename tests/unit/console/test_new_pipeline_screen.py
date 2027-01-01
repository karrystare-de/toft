"""New pipeline on screen 22, as its form asks for it (ticket 141): a look at what is typed is no
run and says all that is wrong, making it writes one notebook and drops the draft, and Undo puts
that notebook into the trash while it is as it was made."""

from __future__ import annotations

import json
import shlex
from pathlib import Path
from typing import Any

import pytest

from toft.core.paths import same_name_key
from toft.core.tenant import toft_home
from toft.session import TenantCommands
from toft.testing import add_profile, inline_session, ok

from .conftest import Browser, until

ACME = "/api/levels/acme/"
NEW = f"{ACME}pipelines/new"
TYPED = {"name": "orders_month", "query": "orders_by_day", "profile": "erp",
         "table": "sales.orders_month"}  # fmt: skip


@pytest.fixture
def made(real) -> Browser:
    """A console whose tenant acme has a saved query, a profile, a lake and a scope with a file."""
    with inline_session("acme") as s:
        ok(s.dispatch("query.save", name="orders_by_day", sql="SELECT 1", engine="sqlite",
                      description="The orders of each day."))  # fmt: skip
        add_profile(s, "erp", "sqlite", settings={"path": "D:/none.db"}, environment="prod",
                    classification="internal")  # fmt: skip
        ok(s.dispatch("storage.create", scope="sales", kind="lake"))
        ok(s.dispatch("storage.create", scope="raw"))
    path = toft_home() / "tenants/acme/files/raw/it's 1.csv"
    path.write_bytes(b"id\n1\n")
    return real


def look(page: Browser, **typed: str) -> dict[str, Any]:
    from urllib.parse import urlencode

    reply = page.get(f"{NEW}?{urlencode(typed)}")
    assert reply.status == 200, reply.json()
    return reply.json()


def notebooks() -> Path:
    return toft_home() / "tenants/acme/files/notebooks"


def runs(page: Browser) -> list[str]:
    with inline_session("acme") as s:
        listed = ok(s.read("runs.list", limit=200)).report["runs"]
    return [run["operation"] for run in listed]


def test_a_look_says_what_is_known_and_the_command_and_is_no_run(made):
    before = runs(made)
    said = look(made, **TYPED)
    assert said["problems"] == [] and said["there"] is False and said["production"] is True
    assert said["about"] == "The orders of each day."
    assert said["command"] == (
        "toft --tenant acme pipeline new --query orders_by_day --profile erp "
        "--table sales.orders_month orders_month"
    )
    assert look(made)["command"] == (
        "toft --tenant acme pipeline new --query <query> --profile <profile> --table <table> <name>"
    )
    assert runs(made) == before and not notebooks().exists()


def test_the_command_of_a_query_over_the_lakes_asks_for_no_profile(made):
    """It runs with none: the command with one in it would be refused."""
    with inline_session("acme") as s:
        sql = "SELECT * FROM sales.orders WHERE region = $region"
        ok(s.dispatch("query.save", name="eu", sql=sql, engine="lakes"))
    said = look(made, name="orders_eu", query="eu", whole="yes")
    assert (said["problems"], said["platform"], said["binds"]) == ([], "lakes", ["region"])
    assert said["command"] == (
        "toft --tenant acme pipeline new --query eu --table sales.orders_eu orders_eu"
    )
    wrong = look(made, name="orders_eu", query="eu", profile="erp")
    assert [(p["param"], p["code"]) for p in wrong["problems"]] == [("profile", "ENGINE_MISMATCH")]
    assert "--query eu --profile erp " in wrong["command"]  # as it was typed


def test_the_command_of_a_file_is_quoted_for_a_terminal(made):
    said = look(made, name="rates", reads="file", scope="raw", file="it's 1.csv")
    assert said["bytes"] == 5 and said["follows"] == "sales.rates"
    words = shlex.split(said["command"])
    assert words[words.index("--file") + 1] == "it's 1.csv"
    assert words[words.index("--table") + 1] == "sales.rates"  # the one that follows


def test_what_is_wrong_is_said_at_its_field_and_what_is_missing_once_it_is_sent(made):
    said = look(made, name="Orders 1", table="nope.x")["problems"]
    assert [(p["param"], p["code"], p["use"]) for p in said] == [
        ("name", "INVALID_NAME", ["orders_1"]), ("table", "LAKE_NOT_FOUND", ["sales.x"]),
    ]  # fmt: skip
    said = look(made, query="orders_by_day", whole="yes")["problems"]
    assert [p["param"] for p in said] == ["name", "profile", "table"]
    said = look(made, name="rates", reads="file", whole="yes")
    assert [p["param"] for p in said["problems"]] == ["scope"]  # the first field of that source
    assert "--scope <scope> --file <file>" in said["command"]


def typed_as(page: Browser, name: str, number: int = 1) -> dict[str, Any]:
    """The draft of the form, as its page has it saved."""
    writing = {"writer": "w1", "base": None, "number": number}
    texts = {"texts": {"name": name}, "was": {}}
    path = f"{ACME}drafts/pipeline.new/draft"
    assert page.post(path, {**writing, **texts}).status == 200
    return {"of": "", **writing, **texts}


def draft(page: Browser) -> Any:
    return page.get(f"{ACME}drafts/pipeline.new/typed").json()["typed"]["texts"]


def make(page: Browser, once: str = "a", **more: Any) -> dict[str, Any]:
    """Send the form, follow what that starts, and give how it ended."""
    reply = page.post(NEW, {**TYPED, "once": once, **more})
    assert reply.status == 200, reply.json()
    at = f"{ACME}started/{reply.json()['started']}"
    return until(lambda: said if (said := page.get(at).json())["ended"] else None)


def test_it_makes_one_notebook_and_drops_the_draft(made):
    kept = typed_as(made, "orders_month")
    assert draft(made) == {"name": "orders_month"}
    said = make(made, draft=kept)
    assert (said["status"], said["errors"]) == ("success", [])
    assert said["report"].items() >= {
        "name": "orders_month", "notebook": "orders_month.ipynb", "table": "sales.orders_month",
    }.items()  # fmt: skip
    assert [w["code"] for w in said["warnings"]] == ["PRODUCTION"]
    assert [p.name for p in notebooks().iterdir()] == ["orders_month.ipynb"]
    assert draft(made) is None
    assert made.get(f"{ACME}pipelines").json()["pipelines"] == []
    again = make(made, "b", draft=typed_as(made, "orders_month", 5))
    assert [e["code"] for e in again["errors"]] == ["FILE_EXISTS"]
    assert draft(made) == {"name": "orders_month"}  # what was typed for one that was not made stays


def test_the_same_request_again_finds_what_it_made(made):
    """A connection that drops loses the answer, and not the notebook: the name is not taken by
    somebody else then."""
    kept = typed_as(made, "orders_month")
    first, again = make(made, draft=kept), make(made, draft=kept)
    assert again == first and again["runs_made"]
    assert runs(made).count("pipeline.new") == 1
    reply = made.post(NEW, TYPED)
    assert (reply.status, reply.json()["error"]["code"]) == (400, "INVALID_REQUEST")  # no `once`


def undo(page: Browser, said: dict[str, Any]) -> Any:
    (run,) = said["runs_made"]
    assert run["undoable"] is True
    return page.post(f"{ACME}changes/{run['run_id']}/undo", {})


def test_undo_puts_it_into_the_trash(made):
    back = undo(made, make(made))
    assert back.status == 200, back.json()
    assert not (notebooks() / "orders_month.ipynb").exists()
    assert make(made, "b")["status"] == "success"  # its name is free again


def test_undo_leaves_one_that_was_changed_since(made):
    reply = make(made)
    path = notebooks() / "orders_month.ipynb"
    book = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(book | {"more": 1}), encoding="utf-8")
    back = undo(made, reply)
    assert (back.status, back.json()["error"]["code"]) == (409, "CHANGED_SINCE")
    assert path.exists()


def test_undo_leaves_one_that_is_open_with_cells_that_are_not_saved(made, notebook_machine):
    """The page that asks says what it knows of its own JupyterLab, and JupyterLab how many pages
    have it open: another page is asked by nobody, so that takes a second press."""
    ((run,), path) = make(made)["runs_made"], notebooks() / "orders_month.ipynb"
    with inline_session("acme") as s:
        ok(s.dispatch("notebook.start"))
    pages = notebook_machine.jupyter.pages
    book = "orders_month.ipynb"

    def press(**said: Any) -> tuple[int, str | None]:
        reply = made.post(f"{ACME}changes/{run['run_id']}/undo", said)
        error = reply.json().get("error") or {}
        assert not error.get("over")  # it goes once it is saved or closed there
        return reply.status, error.get("code")

    pages[book] = 1
    assert press() == (409, "NOTEBOOK_OPEN")
    unsaved = {"open": [book, "a.ipynb"], "unsaved": [book]}
    assert press(lab=unsaved) == (409, "NOTEBOOK_UNSAVED")
    assert press(lab=unsaved, sure=True) == (409, "NOTEBOOK_UNSAVED")  # its reader can see it there
    pages[book] = 2
    other = "Orders_Month.ipynb"  # the same file, where the system says so
    if same_name_key(other) == same_name_key(book):
        assert press(lab={"open": [other], "unsaved": [other]}) == (409, "NOTEBOOK_UNSAVED")
    saved = {"open": [book], "unsaved": ["a.ipynb"]}
    assert press(lab=saved) == (409, "NOTEBOOK_OPEN")
    assert path.exists()
    pages[book] = 1
    assert press(lab=saved) == (200, None)
    assert not path.exists()


def test_undo_takes_one_that_is_open_elsewhere_with_a_second_press(made, notebook_machine):
    (run,) = make(made)["runs_made"]
    with inline_session("acme") as s:
        ok(s.dispatch("notebook.start"))
    notebook_machine.jupyter.pages["orders_month.ipynb"] = 1
    back = made.post(f"{ACME}changes/{run['run_id']}/undo", {"sure": "no"})
    assert (back.status, back.json()["error"]["code"]) == (409, "NOTEBOOK_OPEN")
    # its name again too when it is asked twice: a page that lost the first answer closes it there
    for sure, before in (({"sure": True}, None), ({}, True)):
        back = made.post(f"{ACME}changes/{run['run_id']}/undo", sure)
        assert (back.status, back.json()["notebook"]) == (200, "orders_month.ipynb")
        assert back.json().get("undone_before") is before
        assert not (notebooks() / "orders_month.ipynb").exists()


@pytest.mark.parametrize("lab", [7, [], {"open": "a.ipynb"}, {"open": [1], "unsaved": []}])
def test_undo_takes_only_names_of_what_is_open(made, lab):
    (run,) = make(made)["runs_made"]
    back = made.post(f"{ACME}changes/{run['run_id']}/undo", {"lab": lab})
    assert (back.status, back.json()["error"]["code"]) == (400, "INVALID_REQUEST")
    assert (notebooks() / "orders_month.ipynb").exists()


def test_personal_has_its_own_and_an_archived_tenant_none(made):
    personal = "/api/levels/personal/pipelines/new?name=mine"
    (lakeless,) = made.get(personal).json()["problems"]
    assert (lakeless["param"], lakeless["code"]) == ("table", "LAKE_NOT_FOUND")
    with inline_session("personal") as s:
        ok(s.dispatch("storage.create", scope="own", kind="lake"))
    said = made.get(personal).json()
    assert (said["problems"], said["follows"]) == ([], "own.mine")
    assert " personal pipeline new " in said["command"]
    with TenantCommands() as tenants:
        tenants.dispatch("tenant.archive", name="acme").raise_for_error()
    assert [e["code"] for e in make(made)["errors"]] == ["TENANT_ARCHIVED"]
    assert not notebooks().exists()
