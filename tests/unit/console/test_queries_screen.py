"""Screen 21, Queries (ticket 100), as its page asks for it: the library is read without a run, a
save is one, and rows come from a cursor whose rows, bound values and SQL go nowhere else."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from toft import modules
from toft.console import cursors as cursors_module
from toft.console.screens import queries
from toft.core.errors import ErrorCategory
from toft.core.tenant import toft_home
from toft.runtimes import explain
from toft.runtimes.ensure import Foreseen
from toft.session import Session
from toft.testing import add_profile, inline_session, ok

from .conftest import Browser, failed, make_tenants, over_own_sessions
from .test_backups_screen import PASSPHRASE, back_up, call

ACME = "/api/levels/acme/"
CONSOLE_TESTS = Path(__file__).parents[3] / "console" / "tests"
WAIT_S = 30
ORDERS = "SELECT id, region, amount FROM orders WHERE region = :region ORDER BY id"
LINE = {"engine": "sqlite", "rev": 1, "description": None, "tags": [], "updated": "2026-12-18",
        "added": None, "removed": None, "changed": None}  # fmt: skip


def line(name: str, **fields: Any) -> dict[str, Any]:
    return {**LINE, "name": name, "id": f"id-{name}", **fields}


# -- what the page reads ---------------------------------------------------------------------------


def test_the_library_is_read_with_recording_off(start):
    answers = {
        "query.drafts": {"drafts": []},
        "query.list": {"queries": [line("a", tags=["x", "y"]), line("b", tags=["x"]),
                                   line("personal:c")]},
    }  # fmt: skip
    up = start(answers)
    said = up.browser.get(ACME + "queries").json()
    assert {how for how, *_ in up.calls} == {"read"}
    assert [q["name"] for q in said["queries"]] == ["a", "b", "personal:c"]
    assert (said["found"], said["own"], said["personal"]) == (3, 2, 1)
    assert said["tags"] == [{"tag": "x", "queries": 2}, {"tag": "y", "queries": 1}]


def ran(value: str, run_id: str, status: str = "success", came: int = 0) -> dict[str, Any]:
    return {"value": value, "run_id": run_id, "operation": "query.fetch_many", "status": status,
            "started_at": "2026-12-22T09:00:00+00:00", "opened_by": "console",
            "parent_operation": None, "came": came}  # fmt: skip


def test_the_last_run_of_a_query_is_the_newest_that_has_its_id_or_only_its_name(start):
    """A run that was cancelled as it opened, or that an older toft made, kept the name alone. One
    from before the query was made is another's, that had the name then."""
    listed = [line("a", id="Q2"), line("b", id="Q2"), line("c", id="Q2"), line("personal:d")]
    listed = [{**row, "id": f"{row['id']}-{row['name']}"} for row in listed]
    answers = {
        "query.list": {"queries": listed},
        "runs.latest": {
            "latest": [ran("Q2-a", "R3", came=1), ran("Q2-b", "R1", came=3)],
            "by_param": [  # an id has the time in front, and the clock may have been put back
                ran("a", "R2", "cancelled", came=2), ran("b", "R2", came=2),
                ran("c", "P9", came=4), ran("d", "R9", came=5),
            ],
            "since": "2026-12-01T00:00:00+00:00",
        },
    }  # fmt: skip
    up = start(answers)
    said = up.browser.get(ACME + "queries/last").json()
    assert {how for how, *_ in up.calls} == {"read"}
    found = {query: (run["run_id"], run["status"]) for query, run in said["last"].items()}
    assert found == {"Q2-a": ("R2", "cancelled"), "Q2-b": ("R1", "success")}
    assert said["since"] == "2026-12-01T00:00:00+00:00"


def test_a_search_and_a_tag_leave_those_that_have_both(start):
    answers = {
        "query.drafts": {"drafts": []},
        "query.list": {"queries": [line("a", tags=["x"]), line("b"), line("c", tags=["x"])]},
        "query.search": {"queries": [line("c", tags=["x"], snippet="**region**"),
                                     line("b", snippet=None)]},
    }  # fmt: skip
    up = start(answers)
    said = up.browser.get(ACME + "queries?text=region&tag=x").json()
    assert [(q["name"], q["snippet"]) for q in said["queries"]] == [("c", "**region**")]
    assert said["tags"] == [{"tag": "x", "queries": 2}]  # of all there are, whatever is searched


def test_the_library_gives_a_part_and_says_how_many_there_are(start):
    listed = {"queries": [line(f"q{i:04}") for i in range(300)]}
    answers = {"query.list": listed, "query.drafts": {"drafts": []}}
    up = start(answers)
    said = up.browser.get(ACME + "queries").json()
    assert (len(said["queries"]), said["found"]) == (50, 300)
    assert len(up.browser.get(ACME + "queries?limit=200").json()["queries"]) == 200


def test_an_edited_text_is_compared_and_read_for_its_binds_by_the_plugin_with_recording_off(start):
    compared = {"name": "a", "a": 1, "b": None, "added": 1, "removed": 0, "coarse": False,
                "diff": "+x"}  # fmt: skip
    up = start({"query.compare": compared, "query.binds": {"binds": ["x"]}})
    edit = {"sql": "SELECT :x"}
    assert up.browser.post(ACME + "query/a/compare", {**edit, "rev": 1}).json()["diff"] == "+x"
    said = up.browser.post(ACME + "queries/binds", {**edit, "engine": "sqlite"}).json()
    assert said["binds"] == ["x"]
    assert [call[:2] for call in up.calls] == [("read", "query.compare"), ("read", "query.binds")]


def test_a_query_is_offered_the_profiles_on_its_engine_alone(start):
    row = {"environment": None, "classification": "internal", "has_secret": False}
    answers = {
        "query.show": {"name": "a", "id": "id-a", "engine": "postgres"},
        "artifacts.related": {"links": []},
        "vault.list": {"profiles": [
            {**row, "name": "pg", "platform": "postgres"},
            {**row, "name": "ora", "platform": "oracle"},
            {**row, "name": "files", "platform": "sftp"},
            {**row, "name": "live", "platform": "postgres", "environment": "prod"},
        ]},
    }  # fmt: skip
    said = start(answers).browser.get(ACME + "query/a").json()
    assert [(p["name"], p["production"]) for p in said["profiles"]] == [
        ("pg", False), ("live", True)
    ]  # fmt: skip


def test_a_query_over_the_lakes_is_offered_no_profile_and_the_vault_is_not_asked(start):
    answers = {
        "query.show": {"name": "a", "id": "id-a", "engine": "lakes"},
        "artifacts.related": {"links": []},
    }
    up = start(answers)
    assert up.browser.get(ACME + "query/a").json()["profiles"] == []
    assert "vault.list" not in [operation for _, operation, _ in up.calls]


def test_global_gets_a_number_and_no_name(start):
    up = start({"query.list": {"queries": [line("a"), line("personal:b")]}})
    assert up.browser.get(ACME + "queries/count").json() == {"queries": 1, "warnings": []}


# -- over toft's own sessions ----------------------------------------------------------------------


@pytest.fixture
def orders(tmp_path) -> Path:
    path = tmp_path / "data" / "app.db"
    path.parent.mkdir()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE orders (id INTEGER, region TEXT, amount REAL)")
        rows = [(2**53 + 1 + i, "EU" if i % 2 else "US", i / 4) for i in range(600)]
        db.executemany("INSERT INTO orders VALUES (?, ?, ?)", rows)
    return path


@pytest.fixture
def page(orders) -> Iterator[Browser]:
    """A browser in a console over sessions whose runtime calls run in this process, on tenant
    acme with the profiles `local` and `shop-prod` (of the environment prod) on `orders`."""

    def session(level: str, environment: str | None = None) -> Any:
        return inline_session(level, environment=environment)

    with session("acme") as s:
        add_profile(s, "local", "sqlite", settings={"path": str(orders)})
        add_profile(s, "shop-prod", "sqlite", settings={"path": str(orders)}, environment="prod")
    with over_own_sessions(session, open_in=session) as browser:
        yield browser


def save(page: Browser, name: str = "orders", sql: str = ORDERS, after: int = 0, **more: Any):
    body = {"sql": sql, "engine": "sqlite", "after": after, **more}
    return page.post(f"{ACME}query/{name}/save", body)


def run(page: Browser, name: str = "orders", **given: Any) -> dict[str, Any]:
    body = {"profile": "local", "size": 200, "once": "1", **given}
    body["binds"] = [
        {"name": n, "kind": kind, "value": value} for n, kind, value in body.pop("values", [])
    ]
    reply = page.post(f"{ACME}query/{name}/rows", body)
    assert reply.status == 200, reply.text
    return reply.json()


def when(page: Browser, cursor: str, *states: str, have: int = 0) -> dict[str, Any]:
    by = time.monotonic() + WAIT_S
    while (now := page.get(f"{ACME}cursors/{cursor}?have={have}").json())["state"] not in states:
        assert time.monotonic() < by, now
        time.sleep(0.005)
    return now


def runs(page: Browser) -> list[dict[str, Any]]:
    with inline_session("acme") as s:
        return s.read("runs.list", all=True, limit=200).report["runs"]


EU = [("region", "text", "EU")]

# what is typed for a bind, and its JSON in the form of "Save all rows": the page's own test reads
# the same table (`console/tests/binds.test.ts`)
TYPED = json.loads((CONSOLE_TESTS / "binds.json").read_text(encoding="utf-8"))
SENT_AS = {"date": "text", "empty": "text"}  # `sent` in the page's binds.ts


@pytest.mark.parametrize(("kind", "typed", "as_json"), TYPED)
def test_a_value_is_the_same_for_a_run_and_for_saving_all_its_rows(kind, typed, as_json):
    sent = {"name": "a", "kind": SENT_AS.get(kind, kind), "value": typed}
    values, problems = queries.values_of([sent])
    again = json.loads(as_json)
    # by repr: 1.0 is no 1, and -0.0 no 0.0
    assert not problems and repr(values["a"]) == repr(again)


def test_save_all_rows_of_a_run_writes_them_with_its_values_and_keeps_none(page, orders):
    """The call that the page's form makes: `db.download` with the run's own SQL and values."""
    with inline_session("acme") as s:
        s.dispatch("storage.create", scope="out", kind="folder").raise_for_error()
        folder = Path(s.dispatch("storage.path", scope="out").report["path"])
    save(page)
    sql = ORDERS.replace(":region", ":region AND id < :below")
    params = {"profile": "local", "sql": sql, "to_scope": "out", "to_name": "orders.csv",
              "format": "csv", "binds": f'{{"region":"EU","below":{2**53 + 11}}}'}  # fmt: skip
    start = f"{ACME}commands/db.download/start"
    begun = page.post(start, {"params": params, "once": "s"}).json()
    assert (begun["problems"], begun["asks"]) == ([], [])
    until = time.monotonic() + WAIT_S
    while not (now := page.get(f"{ACME}started/{begun['started']}").json())["ended"]:
        assert time.monotonic() < until, now
        time.sleep(0.01)
    assert now["status"] == "success", now
    lines = (folder / "orders.csv").read_text(encoding="utf-8").splitlines()
    assert [line.split(",")[0] for line in lines[1:]] == [str(2**53 + n) for n in (2, 4, 6, 8, 10)]
    kept = json.dumps(runs(page))
    assert str(2**53 + 11) not in kept and "EU" not in kept
    asked = page.post(start, {"params": {**params, "profile": "shop-prod"}, "once": "p"}).json()
    assert asked["started"] is None and "production" in asked["asks"][0]


def test_a_query_is_saved_shown_compared_and_renamed(page):
    assert save(page).json()["rev"] == 1
    second = ORDERS.replace("region = :region", "region = :region AND amount > :least")
    saved = save(page, sql=second, after=1).json()
    assert (saved["rev"], saved["binds"]) == (2, ["region", "least"])
    before = len(runs(page))
    shown = page.get(ACME + "query/orders").json()
    assert shown["query"]["sql"] == second and shown["query"]["latest"] == 2
    assert [r["rev"] for r in shown["query"]["revisions"]] == [2, 1]
    assert shown["query"]["revisions"][0]["added"] == 1
    assert [p["name"] for p in shown["profiles"]] == ["local", "shop-prod"]
    assert [p["production"] for p in shown["profiles"]] == [False, True]
    assert page.get(ACME + "query/orders?rev=1").json()["query"]["sql"] == ORDERS
    diff = page.get(ACME + "query/orders/diff?a=1&b=2").json()
    assert (diff["added"], diff["removed"]) == (1, 1) and "AND amount" in diff["diff"]
    edited = page.post(ACME + "query/orders/compare", {"rev": 2, "sql": second + "\n-- x"}).json()
    assert (edited["a"], edited["b"], edited["added"]) == (2, None, 2)
    assert len(page.get(ACME + "queries").json()["queries"]) == 1
    assert len(runs(page)) == before  # none of these is a run
    assert page.post(ACME + "query/orders/rename", {"to": "orders-eu"}).json()["name"]
    assert page.get(ACME + "query/orders").error["code"] == "QUERY_NOT_FOUND"
    assert page.get(ACME + "query/orders-eu").status == 200


def of(page: Browser, name: str = "orders") -> dict[str, Any]:
    """The query as its page gets it."""
    reply = page.get(f"{ACME}query/{name}")
    assert reply.status == 200, reply.text
    return reply.json()


def test_what_was_typed_is_kept_without_a_run_and_goes_as_it_is_saved(page):
    save(page)
    id_, before = of(page)["query"]["id"], len(runs(page))
    assert of(page)["typed"]["sql"] is None
    typing = {"sql": "SELECT 'half", "after": 1, "rev": 1, "base": 0, "writer": "a", "number": 1}
    said = page.post(f"{ACME}queries/{id_}/draft", typing).json()
    assert (said["kept"], said["draft"], said["edit"]) == (True, True, 1)
    typed = of(page)["typed"]
    assert (typed["sql"], typed["after"], typed["rev"], typed["edit"]) == ("SELECT 'half", 1, 1, 1)
    assert of(page)["query"]["sql"] == ORDERS
    new = {"sql": "SELECT 2", "name": "next", "engine": "sqlite", "description": "It says"}
    page.post(f"{ACME}queries/new/draft", {**new, "writer": "b", "number": 1})
    listed = page.get(ACME + "queries").json()["drafts"]
    assert {(row["of"], row["name"]) for row in listed} == {(id_, "orders"), ("new", "next")}
    assert "SELECT" not in str(listed)
    assert page.get(f"{ACME}queries/new/typed").json()["typed"]["sql"] == "SELECT 2"
    assert len(runs(page)) == before
    save(page, sql="SELECT 1", after=1, writer="a", number=2)
    save(page, name="next", sql="SELECT 2", writer="b", number=2, draft="new")
    assert page.get(ACME + "queries").json()["drafts"] == []
    gone = page.post(f"{ACME}queries/{id_}/draft", {"discard": True, "writer": "a", "number": 3})
    assert gone.json()["draft"] is False


def test_a_new_query_s_text_that_its_page_sent_as_it_closed_is_no_draft_of_the_next(page):
    at = f"{ACME}queries/new"
    new = {"sql": ORDERS, "name": "orders", "engine": "sqlite", "description": "", "base": 0}
    page.post(f"{at}/draft", {**new, "writer": "a", "number": 1})
    save(page, draft="new", base=1, writer="a", number=2)
    # the page closed before it had the answer, and what it sent then comes last
    left = page.post(f"{at}/left", {**new, "writer": "a", "number": 3}).json()
    assert (left["kept"], left["draft"]) == (True, False)
    assert page.get(f"{at}/typed").json()["typed"]["sql"] is None
    assert page.get(ACME + "queries").json()["drafts"] == []


def test_a_draft_another_page_wrote_is_not_gone_over(page):
    save(page)
    at = f"{ACME}queries/{of(page)['query']['id']}/draft"
    page.post(at, {"sql": "of a", "base": 0, "writer": "a", "number": 1})
    error = page.post(at, {"sql": "of b", "base": 0, "writer": "b", "number": 1}).error
    assert error["code"] == "DRAFT_STALE"
    assert of(page)["typed"]["sql"] == "of a"


def test_what_a_run_was_given_is_had_again_and_its_values_never(page):
    save(page)
    id_, before = of(page)["query"]["id"], len(runs(page))
    given = {"profile": "local", "size": 50, "kinds": {"region": "text"}}
    assert page.post(f"{ACME}queries/{id_}/remember", given).json()["run"] == given
    assert of(page)["typed"]["run"] == given and len(runs(page)) == before
    refused = page.post(f"{ACME}queries/{id_}/remember", {**given, "values": {"region": "EU"}})
    assert refused.error["code"] == "INVALID_REQUEST"


def test_personal_s_draft_is_not_shown_in_a_tenant(page):
    with inline_session("personal") as mine:
        saved = {"name": "days", "sql": "SELECT 1", "engine": "sqlite"}
        id_ = mine.dispatch("query.save", **saved).raise_for_error().report["id"]
        mine.dispatch("query.draft", of=id_, sql="SELECT 2").raise_for_error()
    assert of(page, "personal:days")["typed"] is None
    assert page.get(ACME + "queries").json()["drafts"] == []


def test_a_text_as_large_as_a_query_takes_is_saved_compared_and_run(page):
    """JSON writes some letters in six bytes that are one or two of the text."""
    (query,) = (spec for spec in modules.MODULES if spec.name == "query")
    most = query.config_cls().max_text_bytes
    assert most == queries.SQL_MAX
    sql = "SELECT 1 AS a -- "
    sql += "\x7f" * (most - len(sql))
    assert save(page, sql=sql).status == 200
    shown = page.get(ACME + "query/orders").json()["query"]
    assert shown["sql"] == sql
    draft = f"{sql[:-1]}x"
    assert page.post(f"{ACME}queries/{shown['id']}/draft", {"sql": draft}).status == 200
    assert of(page)["typed"]["sql"] == draft
    assert page.post(ACME + "query/orders/compare", {"rev": 1, "sql": sql}).status == 200
    assert page.post(ACME + "queries/binds", {"sql": sql, "engine": "sqlite"}).status == 200
    begun = run(page, sql=sql)
    assert begun["started"], begun


def test_a_text_that_holds_a_link_into_the_console_is_not_shown_with_the_link_taken_out(page):
    """The page sends back what it shows: it would save the text without it."""
    with inline_session("acme") as s:
        sql = f"SELECT '{page.console.link}'"
        s.dispatch("query.save", name="q", sql=sql, engine="sqlite").raise_for_error()
        s.dispatch("query.draft", of="new", sql=sql).raise_for_error()
    assert page.get(ACME + "query/q").error["code"] == "HOLDS_LINK"
    assert page.get(ACME + "queries/new/typed").error["code"] == "HOLDS_LINK"


def test_a_save_over_another_editors_is_refused_and_says_so(page):
    save(page)
    save(page, sql="SELECT 1 AS theirs", after=1)
    error = save(page, sql="SELECT 2 AS mine", after=1).error
    assert error["code"] == "QUERY_CHANGED" and error["hint"]
    assert save(page, sql="SELECT 2", after=0).error["code"] == "QUERY_EXISTS"
    body = {"sql": "SELECT 2", "engine": "sqlite"}
    assert page.post(ACME + "query/orders/save", body).error["code"] == "INVALID_REQUEST"


def test_the_rows_of_a_query_come_batch_by_batch_to_the_last_digit(page):
    save(page)
    began = run(page, values=EU, size=200)
    assert (began["problems"], began["asks"]) == ([], [])
    cursor = began["started"]
    now = when(page, cursor, "open")
    batch = now["batch"]
    assert [c["name"] for c in batch["columns"]] == ["id", "region", "amount"]
    assert batch["rows"][0] == ["9007199254740994", "EU", "0.25"] and now["rows"] == 200
    assert page.post(f"{ACME}cursors/{cursor}/next", {"after": 1}).status == 200
    now = when(page, cursor, "ended", have=1)
    assert (now["rows"], now["how"], len(now["batch"]["rows"])) == (300, "done", 100)


def test_the_first_rows_say_which_day_a_date_word_is(page):
    save(page, sql=ORDERS.replace("WHERE", "WHERE :day IS NOT NULL AND"))
    cursor = run(page, values=[*EU, ["day", "text", "@yesterday"]], size=200)["started"]
    now = when(page, cursor, "open")
    assert [(one["name"], one["word"]) for one in now["dates"]] == [("day", "@yesterday")]
    assert page.post(f"{ACME}cursors/{cursor}/next", {"after": 1}).status == 200
    assert when(page, cursor, "ended", have=1)["dates"] == now["dates"]


def test_the_library_says_how_the_last_run_of_a_query_went(page):
    save(page)
    save(page, "never")
    when(page, run(page, values=EU, size=50)["started"], "open")
    ids = {q["name"]: q["id"] for q in page.get(ACME + "queries").json()["queries"]}
    said = page.get(ACME + "queries/last").json()
    assert list(said["last"]) == [ids["orders"]] and said["since"] is None
    last = said["last"][ids["orders"]]
    assert (last["operation"], last["status"]) == ("query.fetch_many", "success")
    assert last["opened_by"] and "value" not in last
    # one that failed before it found its query's id
    when(page, run(page, values=EU, profile="gone", once="2")["started"], "ended")
    assert page.get(ACME + "queries/last").json()["last"][ids["orders"]]["status"] == "failed"


def test_an_edited_text_runs_as_it_is_and_saves_nothing(page):
    save(page)
    sql = "SELECT count(*) AS n, :x AS x FROM orders"
    assert page.post(ACME + "queries/binds", {"sql": sql, "engine": "sqlite"}).json()["binds"] == [
        "x"
    ]
    now = when(page, run(page, sql=sql, values=[("x", "null", "")])["started"], "ended")
    assert now["how"] == "done" and now["batch"]["rows"] == [["600", None]]
    assert page.get(ACME + "query/orders").json()["query"]["latest"] == 1


@pytest.mark.parametrize("edited", [True, False])
def test_the_databases_own_screen_stands_before_every_run(page, edited):
    save(page, sql="WITH x AS (SELECT 1 AS a) SELECT a FROM x")
    write = "DELETE FROM orders"
    if edited:
        now = when(page, run(page, sql=write)["started"], "ended")
        assert (now["how"], now["error"]["code"]) == ("failed", "READ_ONLY_SQL")
        assert now["error"]["hint"] and "orders" not in now["error"]["message"]
        assert now["run_id"]  # for a person to open it
    else:  # one that a hand put in the file: it is not the text that was saved
        file = next((toft_home() / "tenants/acme/files/query").rglob("1.sql"))
        file.write_text(write, encoding="utf-8")
        now = when(page, run(page)["started"], "ended")
        assert (now["how"], now["error"]["code"]) == ("failed", "QUERY_CORRUPT")


def test_a_production_profile_asks_first_and_reads_in_its_own_environment(page):
    save(page)
    asks = run(page, profile="shop-prod", values=EU)["asks"]
    assert len(asks) == 1 and "production" in asks[0]
    assert run(page, profile="shop-prod", values=EU, confirmed=["yes"])["asks"] == asks
    cursor = run(page, profile="shop-prod", values=EU, confirmed=asks)["started"]
    assert when(page, cursor, "open")["rows"] == 200
    with inline_session("acme") as s:
        found = s.read("runs.list", all=True, wide=True, operation="query.fetch_many").report
    assert [r["environment"] for r in found["runs"]] == ["prod"]
    assert page.get(ACME + "query/orders").status == 200  # the console itself stays in none


@pytest.mark.parametrize(
    ("kind", "typed", "shown"),
    [
        ("text", "", ""),
        ("text", "007", "007"),
        ("number", " 42 ", "42"),
        ("number", "9007199254740993", "9007199254740993"),
        ("number", "-0.5", "-0.5"),
        ("yes_no", "true", "1"),
        ("null", "", None),
    ],
)
def test_a_bind_is_what_its_kind_says(page, kind, typed, shown):
    save(page, sql="SELECT :v AS v")
    now = when(page, run(page, values=[("v", kind, typed)])["started"], "ended")
    assert now["batch"]["rows"] == [[shown]]


@pytest.mark.parametrize(
    ("kind", "typed"),
    [("number", "4x2"), ("number", ""), ("number", "NaN"), ("number", "0.12345678901234567890"),
     ("number", "١٢"), ("yes_no", "maybe")],
)  # fmt: skip
def test_a_value_that_is_none_of_its_kind_is_refused_on_its_field(page, kind, typed):
    save(page, sql="SELECT :v AS v")
    said = run(page, values=[("v", kind, typed)])
    assert said["started"] is None
    (problem,) = said["problems"]
    assert problem["field"] == "v" and problem["hint"]
    assert not typed or typed not in problem["message"] + problem["hint"]


def test_binds_that_are_not_the_querys_are_refused_by_name(page):
    save(page)
    now = when(page, run(page, values=[("other", "text", "hidden-value")])["started"], "ended")
    assert now["error"]["code"] == "BIND_MISMATCH" and "region" in now["error"]["message"]
    assert "hidden-value" not in str(now)


def test_a_query_of_personals_shows_and_runs_not(page):
    with inline_session("personal") as s:
        s.dispatch("query.save", name="mine", sql="SELECT 1", engine="sqlite").raise_for_error()
    listed = page.get(ACME + "queries").json()
    assert [q["name"] for q in listed["queries"]] == ["personal:mine"] and listed["personal"] == 1
    shown = page.get(ACME + "query/personal:mine").json()
    assert shown["query"]["sql"] == "SELECT 1" and shown["profiles"] == []
    now = when(page, run(page, "personal:mine")["started"], "ended")
    assert now["error"]["code"] == "PERSONAL_NOT_COPIED"
    assert save(page, "personal:mine", sql="SELECT 2", after=1).status != 200


def test_leaving_closes_the_cursor_and_lets_go_of_its_rows(page):
    save(page)
    cursor = run(page, values=EU, size=50)["started"]
    when(page, cursor, "open")
    assert page.post(f"{ACME}cursors/{cursor}/end", {"why": "left"}).status == 200
    assert page.get(f"{ACME}cursors/{cursor}").error["code"] == "ROWS_NOT_FOUND"
    assert page.post(f"{ACME}cursors/{cursor}/end", {"why": "left"}).status == 404  # twice
    assert page.get(f"/api/levels/personal/cursors/{cursor}").status == 404
    by = time.monotonic() + WAIT_S  # and its run ends well
    while "running" in (found := {run["status"] for run in runs(page)}):
        assert time.monotonic() < by
        time.sleep(0.01)
    assert found == {"success"}


def test_a_reason_or_a_place_that_is_none_is_refused(page):
    save(page)
    cursor = run(page, values=EU, size=50)["started"]
    when(page, cursor, "open")
    at = f"{ACME}cursors/{cursor}"
    assert page.post(f"{at}/end", {"why": "done"}).error["code"] == "INVALID_REQUEST"
    assert page.post(f"{at}/next", {"after": "x"}).error["code"] == "INVALID_REQUEST"
    assert page.get(f"{at}?have=-1").error["code"] == "INVALID_REQUEST"
    for none in (None, {}, [[1, 0]], [[1, 0, "x"]], [[1, 0, 0, 0]], ["100"], [[1, 0, -1]]):
        assert page.post(f"{at}/cells", {"cells": none}).error["code"] == "INVALID_REQUEST"


def test_cut_cells_are_read_whole_all_at_once_or_none_of_them(page):
    sql = "SELECT 1 AS n, printf('%.*c', 5000, 'x') AS a, printf('%.*c', 4000, 'y') AS b"
    save(page, sql=sql)
    cursor = run(page)["started"]
    row = when(page, cursor, "ended")["batch"]["rows"][0]
    before = [run["run_id"] for run in runs(page)]
    assert row[1]["size"] == 5000 and len(row[1]["cut"]) < 1000
    at = f"{ACME}cursors/{cursor}/cells"
    whole = page.post(at, {"cells": [[1, 0, 2], [1, 0, 1]]}).json()["texts"]
    assert whole == ["y" * 4000, "x" * 5000]  # in the order they were asked for
    of_two = [[1, 0, 1], [1, 0, 0]]
    for cells, words in (([[1, 0, 0]], "of this cell"), (of_two, "of 1 of these 2")):
        refused = page.post(at, {"cells": cells}).error
        assert refused["code"] == "CELL_NOT_KEPT" and words in refused["message"]
    assert [run["run_id"] for run in runs(page)] == before  # to read them is no run


def test_a_busy_level_holds_back_no_cursor(page, monkeypatch):
    """The routes of a cursor are answered beside the level's session: here it answers nothing."""
    save(page)
    cursor = run(page, values=EU, size=50)["started"]
    when(page, cursor, "open")
    from toft.console.levels import Levels

    def busy(*_: Any, **__: Any) -> Any:
        raise AssertionError("a cursor's route waited for the level's session")

    monkeypatch.setattr(Levels, "ask", busy)
    monkeypatch.setattr(Levels, "look", busy)
    assert page.post(f"{ACME}cursors/{cursor}/next", {"after": 1}).status == 200
    assert when(page, cursor, "open", have=1)["rows"] == 100
    none_cut = page.post(f"{ACME}cursors/{cursor}/cells", {"cells": [[1, 0, 0]]})
    assert none_cut.error["code"] == "CELL_NOT_KEPT"
    assert page.post(f"{ACME}cursors/{cursor}/end", {"why": "closed"}).status == 200
    assert when(page, cursor, "ended")["how"] == "closed"


def test_a_cursor_that_waits_for_its_page_makes_room_for_a_restore(page):
    save(page)
    name = back_up(page)
    save(page, sql="SELECT 2", after=1)
    cursor = run(page, values=EU, size=200, sql=ORDERS)["started"]
    when(page, cursor, "open")
    done = call(page, "backup.restore", name=name, passphrase=PASSPHRASE)
    assert done["status"] == "success", done
    now = when(page, cursor, "ended")
    assert (now["how"], now["error"], len(now["batch"]["rows"])) == ("restore", None, 200)
    assert page.get(ACME + "query/orders").json()["query"]["rev"] == 1
    again = run(page, values=EU, size=500, once="2")["started"]
    assert when(page, again, "ended")["rows"] == 300


def test_a_batch_on_its_way_keeps_its_level_and_the_restore_is_refused(page, monkeypatch):
    began, go = threading.Event(), threading.Event()
    real = cursors_module.page_of

    def slow(table: Any) -> Any:
        began.set()
        assert go.wait(WAIT_S)
        return real(table)

    save(page)
    name = back_up(page)
    monkeypatch.setattr(cursors_module, "page_of", slow)
    cursor = run(page, values=EU, size=200)["started"]
    assert began.wait(WAIT_S)
    try:
        refused = call(page, "backup.restore", name=name, passphrase=PASSPHRASE)
    finally:
        go.set()
    (error,) = refused["errors"]
    assert error["code"] == "LEVEL_IN_USE" and "fetch_many (run" in error["message"]
    assert when(page, cursor, "open")["rows"] == 200  # it went on


def archive(page: Browser, back: bool = False) -> None:
    assert page.post(f"/api/tenants/acme/{'unarchive' if back else 'archive'}").status == 200


def left_open(page: Browser) -> list[str]:
    """The runs that go on, once every cursor has ended, and what a session left in temp but the
    lock of the one that the level itself has open."""
    temp = toft_home() / "tenants" / "acme" / "temp"

    def now() -> list[str]:
        files = sorted(p.relative_to(temp).as_posix() for p in temp.rglob("*") if p.is_file())
        locks = [name for name in files if name.startswith("sessions/")]
        going = [r["operation"] for r in runs(page) if r["status"] == "running"]
        return [*going, *locks[1:], *(name for name in files if name not in locks)]

    by = time.monotonic() + WAIT_S
    while now() and time.monotonic() < by:
        time.sleep(0.01)
    return now()


def test_a_cursor_that_is_open_as_its_tenant_is_archived_goes_on_to_its_end(page):
    """Its session began in an active tenant, so its run ends in the history as any other."""
    save(page)
    cursor = run(page, values=EU, size=200)["started"]
    when(page, cursor, "open")
    archive(page)
    assert page.get(ACME + "query/orders").json()["query"]["rev"] == 1  # in the level's new session
    assert save(page, sql="SELECT 2", after=1).error["code"] == "TENANT_ARCHIVED"
    assert page.post(f"{ACME}cursors/{cursor}/next", {"after": 1}).status == 200
    now = when(page, cursor, "ended", have=1)
    assert (now["how"], now["error"], now["rows"]) == ("done", None, 300)
    assert len(now["batch"]["rows"]) == 100
    assert left_open(page) == []
    assert runs(page)[0]["status"] == "success"


@pytest.mark.parametrize("why", ["done", "closed", "left"])
def test_an_archived_tenants_query_runs_to_its_end_and_leaves_nothing(page, why):
    save(page)
    archive(page)
    cursor = run(page, values=EU, size=500 if why == "done" else 50)["started"]
    if why != "done":
        when(page, cursor, "open")
        assert page.post(f"{ACME}cursors/{cursor}/end", {"why": why}).status == 200
    if why != "left":
        now = when(page, cursor, "ended")
        assert (now["how"], now["error"]) == (why, None)
    assert left_open(page) == []
    assert runs(page)[0]["status"] == "success"
    archive(page, back=True)
    assert save(page, sql="SELECT 2", after=1).status == 200


@pytest.mark.parametrize("profile", ["local", "shop-prod", "SHOP-PROD"])
def test_an_archived_tenant_with_no_runtime_for_a_profile_says_so_before_a_run(orders, profile):
    make_tenants("acme")
    with over_own_sessions() as browser:
        with Session("acme") as s:
            add_profile(s, "local", "sqlite", settings={"path": str(orders)})
            add_profile(s, "shop-prod", "sqlite", settings={"path": str(orders)},
                        environment="prod")  # fmt: skip
        ready = f"{ACME}queries/ready?profile={profile}"
        said = browser.get(ready).json()
        assert (said["refused"], said["warnings"]) == (None, [])  # a run makes one
        archive(browser)
        before = browser.get(ACME + "runs?all=1").json()["runs"]
        said = browser.get(ready).json()
        assert said["refused"]["code"] == "TENANT_ARCHIVED"
        assert "no runtime for it yet" in said["refused"]["message"]
        assert said["refused"]["hint"] == "toft tenant unarchive acme"
        assert said["warnings"] == []  # the button says it
        assert browser.get(ACME + "runs?all=1").json()["runs"] == before


def test_an_archived_tenants_query_runs_with_a_profile_of_an_environment(page, monkeypatch):
    """As the page does it: it asks whether the run can start, in the environment of the profile,
    then what the run of production asks, and the rows come."""
    save(page)
    archive(page)
    monkeypatch.setattr(explain, "foresee", lambda *_, **__: Foreseen(runtime="default"))
    assert page.get(f"{ACME}query/orders").status == 200  # in the level's new session
    before = {name: everything_of(name) for name in ("runs", "sessions")}
    said = page.get(f"{ACME}queries/ready?profile=shop-prod").json()
    assert said == {"refused": None, "warnings": []}
    assert {name: everything_of(name) for name in before} == before  # it was a look, and no run
    asks = run(page, values=EU, profile="shop-prod")["asks"]
    given = {"values": EU, "profile": "shop-prod", "size": 500, "confirmed": asks}
    now = when(page, run(page, **given)["started"], "ended")
    assert (now["how"], now["error"], now["rows"]) == ("done", None, 300)
    (ran, *_) = page.get(ACME + "runs?all=1").json()["runs"]
    assert (ran["status"], ran["environment"]) == ("success", "prod")


def test_a_profile_that_is_gone_is_said_so_and_not_as_one_of_another_environment(page):
    archive(page)
    said = page.get(f"{ACME}queries/ready?profile=nothing")
    assert (said.status, said.error["code"]) == (404, "PROFILE_NOT_FOUND")


def everything_of(module: str) -> list[tuple[Any, ...]]:
    """The rows of each table of a module's catalog in tenant acme, but for when a session was last
    called, to the second: each look moves that, and so when it expires."""
    path = toft_home() / "tenants" / "acme" / "catalogs" / f"{module}.sqlite"
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path)) as db:
        tables = db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        kept = {name: ", ".join(columns_of(db, name)) for (name,) in tables}
        return [
            (name, *row) for name in kept for row in db.execute(f"SELECT {kept[name]} FROM {name}")
        ]


def columns_of(db: sqlite3.Connection, table: str) -> list[str]:
    names = [str(name) for _, name, *_ in db.execute(f"PRAGMA table_info({table})")]
    moved = {"last_call_at", "expires_at"} if table == "sessions" else set()
    return [name for name in names if name not in moved]


# -- what is kept, and where -----------------------------------------------------------------------

LITERAL, BOUND, ROW = "typed-literal-71", "bound-value-72", "row-value-73"


def everything(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in folder.rglob("*")
        if p.is_file() and p.suffix != ".lock"
    }


def test_a_run_of_edited_sql_keeps_its_text_and_never_a_bound_value_or_a_row(page, orders):
    """The owner's rule (2026-12-22): run history keeps the SQL as typed, and binds never."""
    with closing(sqlite3.connect(orders)) as db, db:
        db.execute("INSERT INTO orders VALUES (1, ?, 1)", (ROW,))
    save(page)
    sql = f"SELECT region, '{LITERAL}' AS a, :b AS b FROM orders WHERE id = 1"
    now = when(page, run(page, sql=sql, values=[("b", "text", BOUND)])["started"], "ended")
    assert now["batch"]["rows"] == [[ROW, LITERAL, BOUND]]
    with inline_session("acme") as s:
        params = s.read("runs.show", run_id=now["run_id"]).report["params"]
    assert params["sql"] == sql
    held = everything(toft_home())
    assert [n for n, data in held.items() if BOUND.encode() in data or ROW.encode() in data] == []
    kept = {n.partition(".sqlite")[0] for n, data in held.items() if LITERAL.encode() in data}
    assert kept == {"tenants/acme/catalogs/runs"}


@pytest.mark.parametrize("way", ["draft", "left"])
def test_a_text_that_was_refused_for_its_password_is_nowhere(page, way, capfd, caplog):
    save(page)
    lines = "\n".join(f"  column_{n}," for n in range(400))
    secret = "tr0ub4dor-9f"
    sql = f"SELECT\n{lines}\n-- postgres://scott:{secret}@db7/sales\n{lines}\n1"
    said = f"the db: password={secret}"
    for of_, more in ((of(page)["query"]["id"], {}), ("new", {"name": said, "description": said})):
        typing = {"sql": sql, "writer": "a", "number": 1, **more}
        assert secret not in page.post(f"{ACME}queries/{of_}/{way}", typing).text
        assert secret not in page.get(f"{ACME}queries/{of_}/typed").text
    assert secret not in page.get(ACME + "queries").text
    assert save(page, "next", sql).error["code"] == "SECRET_IN_TEXT"
    assert [n for n, data in everything(toft_home()).items() if secret.encode() in data] == []
    out, err = capfd.readouterr()
    assert secret not in out + err + caplog.text


def test_an_error_of_the_database_quotes_neither_the_text_nor_a_value(page, capfd):
    save(page)
    sql = f"SELECT '{LITERAL}' AS a, :b AS b FROM no_such_table"
    now = when(page, run(page, sql=sql, values=[("b", "text", BOUND)])["started"], "ended")
    assert now["how"] == "failed"
    out, err = capfd.readouterr()
    for text in (str(now), out, err):
        assert LITERAL not in text and BOUND not in text


# -- two pages, many queries -----------------------------------------------------------------------


def test_a_name_that_is_another_query_s_by_now_runs_nothing_of_it(page):
    """The page looks at its query every ten seconds: it may be renamed, and its name given away."""
    mine = save(page).json()["id"]
    page.post(ACME + "query/orders/rename", {"to": "older"})
    save(page, sql="SELECT 'theirs' AS whose")
    body = {"profile": "local", "size": 50, "once": "1", "binds": [], "rev": 1, "of": mine}
    begun = page.post(ACME + "query/orders/rows", body).json()["started"]
    now = when(page, begun, "ended")
    assert (now["how"], now["error"]["code"]) == ("failed", "QUERY_REPLACED")


def test_a_run_of_the_latest_text_is_the_same_call_once_it_was_mended(page):
    """The page says which one it shows (`seen`): that runs, and is no part of what was asked."""
    id_ = save(page, sql="SELECT nothing FROM orders").json()["id"]
    body = {"profile": "local", "size": 50, "binds": [], "of": id_}
    bad = when(
        page,
        page.post(f"{ACME}query/orders/rows", {**body, "once": "1", "seen": 1}).json()["started"],
        "ended",
    )
    assert bad["how"] == "failed"
    save(page, sql="SELECT 1 AS id", after=1, of=id_)
    old = page.post(f"{ACME}query/orders/rows", {**body, "once": "2", "seen": 1}).json()["started"]
    assert when(page, old, "ended")["how"] == "failed"  # what it showed ran, and no other
    good = page.post(f"{ACME}query/orders/rows", {**body, "once": "3", "seen": 2}).json()["started"]
    assert when(page, good, "ended")["how"] == "done"
    with inline_session("acme") as s:
        said = ok(s.read("runs.failures", since="2020-01-01T00:00:00+00:00")).report["failures"]
        assert len(said) == 4 and all(one["ran_well"] for one in said)  # two of each press


def test_too_many_cursors_say_how_to_go_on(page, monkeypatch):
    monkeypatch.setattr(cursors_module, "AT_ONCE", 1)
    save(page)
    first = run(page, values=EU, size=50)["started"]
    when(page, first, "open")
    body = {"profile": "local", "size": 50, "once": "2",
            "binds": [{"name": "region", "kind": "text", "value": "EU"}]}  # fmt: skip
    error = page.post(ACME + "query/orders/rows", body).error
    assert error["code"] == "TOO_MANY_CURSORS" and error["hint"]


def test_five_thousand_queries_are_listed_in_a_fraction_of_a_second(start):
    queries = [line(f"q{i:05}", tags=["a", f"t{i % 9}"]) for i in range(5000)]
    latest = [{"value": f"id-q{i:05}", "run_id": "R", "operation": "query.fetch_many",
               "status": "success", "started_at": "2026-12-22", "opened_by": None,
               "parent_operation": None} for i in range(5000)]  # fmt: skip
    up = start({"query.list": {"queries": queries}, "runs.latest": {"latest": latest}})
    up.browser.get(ACME + "queries")
    began = time.perf_counter()
    reply = up.browser.get(ACME + "queries")
    assert time.perf_counter() - began < 0.5 and len(reply.body) < 100_000


def test_a_profile_that_is_gone_or_has_no_secret_is_an_error_that_says_so(start):
    refused: Callable[..., Any] = lambda _, **__: failed(  # noqa: E731
        "db.fetch_many", "SECRET_MISSING", ErrorCategory.NOT_FOUND
    )
    up = start({"vault.list": {"profiles": []}, "db.fetch_many": refused})
    body = {"profile": "erp", "sql": "SELECT 1", "size": 50, "once": "1", "binds": []}
    cursor = up.browser.post(ACME + "query/q/rows", body).json()["started"]
    by = time.monotonic() + WAIT_S
    while (now := up.browser.get(f"{ACME}cursors/{cursor}").json())["state"] != "ended":
        assert time.monotonic() < by
        time.sleep(0.005)
    assert (now["how"], now["error"]["code"]) == ("failed", "SECRET_MISSING")


# -- over the lakes --------------------------------------------------------------------------------

OF_A_REGION = "SELECT id FROM sales.orders WHERE region = $region ORDER BY id"


@pytest.fixture
def lake(page) -> Browser:
    """The same, with a lake `sales` and a query over it that is named `of_a_region`."""
    with inline_session("acme") as s:
        s.dispatch("storage.create", scope="sales", kind="lake").raise_for_error()
        rows = pa.table({"id": range(120), "region": ["EU", "US"] * 60})
        s.dispatch("dataset.write", rows, table="sales.orders").raise_for_error()
    assert save(page, "of_a_region", OF_A_REGION, engine="lakes").status == 200
    return page


def test_a_query_over_the_lakes_runs_with_no_profile_as_it_is_saved_and_as_it_is_edited(lake):
    shown = lake.get(f"{ACME}query/of_a_region").json()
    assert (shown["query"]["engine"], shown["query"]["binds"]) == ("lakes", ["region"])
    given = {"profile": None, "values": EU}
    began = run(lake, "of_a_region", seen=1, of=shown["query"]["id"], **given)
    now = when(lake, began["started"], "ended")
    assert now["batch"]["rows"][:2] == [["0"], ["2"]] and began["asks"] == []
    assert now["read"] == "sales.orders@0 (the newest then)"
    edited = OF_A_REGION.replace("SELECT id", "SELECT id * 1000 AS id")
    began = run(lake, "of_a_region", sql=edited, once="2", **given)
    assert when(lake, began["started"], "ended")["batch"]["rows"][1] == ["2000"]
    fetched = {run["operation"] for run in runs(lake) if run["operation"].endswith(".fetch_many")}
    assert fetched == {"query.fetch_many", "dataset.fetch_many"}


def test_a_page_that_names_no_profile_by_mistake_runs_nothing_of_a_database(lake):
    save(lake)
    saved = lake.get(f"{ACME}query/orders").json()["query"]
    began = run(lake, seen=1, of=saved["id"], profile=None, values=EU)
    assert when(lake, began["started"], "ended")["error"]["code"] == "PROFILE_REQUIRED"
    body = {"size": 50, "once": "1", "binds": [], "sql": "SELECT 1"}  # and says none at all
    assert lake.post(f"{ACME}query/orders/rows", body).error["code"] == "INVALID_REQUEST"


def test_every_row_of_a_query_over_the_lakes_is_saved_with_its_values_and_keeps_none(lake):
    """The call that the page's form makes: `dataset.download` with the run's own SQL and values."""
    with inline_session("acme") as s:
        s.dispatch("storage.create", scope="out", kind="folder").raise_for_error()
        folder = Path(s.dispatch("storage.path", scope="out").report["path"])
    params = {"sql": OF_A_REGION, "to_scope": "out", "to_name": "orders.csv", "format": "csv",
              "binds": '{"region":"US"}'}  # fmt: skip
    begun = lake.post(
        f"{ACME}commands/dataset.download/start", {"params": params, "once": "s"}
    ).json()
    assert (begun["problems"], begun["asks"]) == ([], [])
    until = time.monotonic() + WAIT_S
    while not (now := lake.get(f"{ACME}started/{begun['started']}").json())["ended"]:
        assert time.monotonic() < until, now
        time.sleep(0.01)
    assert now["status"] == "success", now
    assert (folder / "orders.csv").read_text("utf-8").split()[1:3] == ["1", "3"]
    with inline_session("acme") as s:
        shown = s.read("runs.show", run_id=now["run_id"]).report
    assert "US" not in str(shown["params"])
