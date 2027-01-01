"""The Scratch page (ticket 123), as its page asks for it: SQL without a name that only reads, a
production profile that is asked about once for a while, and the texts that ran last."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from toft.console.screens.scratch import ON_A_PROFILE
from toft.console.server import Limits
from toft.console.yeses import HOLDS_S, Yeses
from toft.testing import add_profile, clock_at, inline_session

from .conftest import START_S, Browser, over_own_sessions
from .test_queries_screen import save, when

SCRATCH = "/api/levels/acme/scratch"
COUNT = "SELECT count(*) AS n FROM orders"
ASKS = "This reads production: `erp-prod` is a profile of prod."


def session(level: str, environment: str | None = None) -> Any:
    return inline_session(level, environment=environment)


class Computer:
    """The clocks of the console's yeses."""

    def __init__(self) -> None:
        self.on = self.time = 1_000_000.0

    def later(self, seconds: float) -> None:
        self.on += seconds
        self.time += seconds


@pytest.fixture
def computer() -> Computer:
    return Computer()


@pytest.fixture
def shop(tmp_path) -> Path:
    path = tmp_path / "data" / "shop.db"
    path.parent.mkdir()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE orders (id INTEGER, region TEXT)")
        db.executemany("INSERT INTO orders VALUES (?, 'EU')", [(n,) for n in range(120)])
    return path


@pytest.fixture
def page(shop, computer) -> Iterator[Browser]:
    """A browser in a console on acme: its profiles `erp` and `erp-prod` (of prod) are one file."""
    with session("acme") as s:
        add_profile(s, "erp", "sqlite", settings={"path": str(shop)}, environment="dev")
        add_profile(s, "erp-prod", "sqlite", settings={"path": str(shop)}, environment="prod")
        add_profile(s, "files", "sftp", settings={"host": "h", "user": "u"})
    with over_own_sessions(session, open_in=session) as browser:
        browser.console.yeses = Yeses(lambda: computer.on, lambda: computer.time)
        yield browser


_ONCE = iter(range(10**6))


def ask(page: Browser, sql: str = COUNT, on: str | None = "erp-prod", **given: Any):
    body = {"profile": on, "sql": sql, "size": 50, "once": f"r{next(_ONCE)}", "binds": [], **given}
    return page.post(f"{SCRATCH}/rows", body)


def run(page: Browser, *given: Any, **more: Any) -> dict[str, Any]:
    reply = ask(page, *given, **more)
    assert reply.status == 200, reply.text
    return reply.json()


def said_yes(page: Browser, **more: Any) -> str:
    """The id of a yes that holds: the question is asked, and answered with its run."""
    asked = run(page, **more)
    assert (asked["asks"], asked["started"]) == ([ASKS], None)
    begun = run(page, yes=asked["yes"]["id"], said=True, **more)
    assert begun["started"] and begun["yes"]["left_s"] == HOLDS_S
    when(page, begun["started"], "open", "ended")
    return asked["yes"]["id"]


def look(page: Browser, yes: str, on: str = "erp-prod") -> Any:
    """What the page asks between its runs, with the yes that it has."""
    return page.post(SCRATCH, {"profile": on, "yes": yes}).json()


def runs(operation: str = "db.fetch_many") -> list[str | None]:
    """The environment of each run of the operation, the newest first."""
    with session("acme") as s:
        found = s.read("runs.list", operation=operation, exact=True, wide=True, all=True)
    return [run["environment"] for run in found.report["runs"]]


# -- it runs a statement ---------------------------------------------------------------------------


def test_a_statement_runs_on_a_profile_with_its_values_and_is_recorded_without_them(page):
    sql = "SELECT id FROM orders WHERE region = :region AND id < :below ORDER BY id"
    binds = [
        {"name": "region", "kind": "text", "value": "EU"},
        {"name": "below", "kind": "number", "value": "3141"},
    ]
    began = run(page, sql, "ERP", binds=binds)  # in any case, as the vault finds it
    assert (began["asks"], began["problems"], began["yes"]) == ([], [], None)
    now = when(page, began["started"], "open")
    assert now["rows"] == 50 and now["batch"]["rows"][0] == ["0"]
    assert runs() == ["dev"]
    with session("acme") as s:
        shown = s.read("runs.show", run_id=now["run_id"]).report
    assert shown["params"]["sql"] == sql and shown["params"]["profile"] == "erp"
    assert "3141" not in str(shown) and "EU" not in str(shown["params"]["binds"])


def test_the_binds_of_a_statement_are_told_once_it_is_known_to_read(page):
    at = f"{SCRATCH}/binds"
    sql = "SELECT id FROM orders WHERE region = :region"
    assert page.post(at, {"profile": "erp", "sql": sql}).json()["binds"] == ["region"]
    lakes = {"profile": None, "sql": "SELECT id FROM sales.orders WHERE region = $region"}
    assert page.post(at, lakes).json()["binds"] == ["region"]
    refused = page.post(at, {"profile": "erp-prod", "sql": "DELETE FROM orders WHERE id = :id"})
    assert (refused.status, refused.error["code"]) == (400, "READ_ONLY_SQL")
    assert page.post(at, {"profile": "gone", "sql": sql}).error["code"] == "PROFILE_NOT_FOUND"
    assert runs() == []


def test_a_value_that_is_none_of_its_kind_is_told_on_its_field_before_any_question(page):
    said = run(page, "SELECT :n", binds=[{"name": "n", "kind": "number", "value": "x"}])
    assert [one["field"] for one in said["problems"]] == ["n"]
    assert (said["asks"], said["started"], said["yes"]) == ([], None, None)


def test_the_answer_says_what_the_profile_is_as_it_runs(page):
    """What the page showed may be some seconds old: the answer is what it goes by."""
    dev = {"name": "erp", "engine": "sqlite", "environment": "dev", "production": False}
    assert run(page, on="ERP")["profile"].items() >= dev.items()
    prod = {**dev, "name": "erp-prod", "environment": "prod", "production": True}
    asked = run(page)
    assert asked["asks"] and asked["profile"].items() >= prod.items()
    wrong = [{"name": "n", "kind": "number", "value": "x"}]
    assert run(page, "SELECT :n", binds=wrong)["profile"].items() >= prod.items()
    began = run(page, yes=asked["yes"]["id"], said=True)
    assert began["started"] and began["profile"].items() >= prod.items()
    assert began["profile"] == page.get(SCRATCH).json()["profiles"][1]
    assert run(page, "SELECT 1", None)["profile"] is None


def test_the_lakes_of_the_level_are_read_with_no_profile_and_no_question(page):
    with session("acme") as s:
        s.dispatch("storage.create", scope="sales", kind="lake").raise_for_error()
        rows = pa.table({"id": [1, 2]})
        s.dispatch("dataset.write", rows, table="sales.orders").raise_for_error()
    began = run(page, "SELECT sum(id) AS n FROM sales.orders", None)
    now = when(page, began["started"], "ended")
    assert now["batch"]["rows"] == [["3"]] and began["yes"] is None
    assert runs("dataset.fetch_many") == [None]


def test_a_value_for_the_lakes_is_bound_and_no_run_keeps_it(page):
    with session("acme") as s:
        s.dispatch("storage.create", scope="sales", kind="lake").raise_for_error()
        rows = pa.table({"id": [1, 2], "region": ["EU", "US"]})
        s.dispatch("dataset.write", rows, table="sales.orders").raise_for_error()
    sql = "SELECT id FROM sales.orders WHERE region = $region"
    marker = "' OR 1 = 1 --"  # put into the text, it would find both
    for value, found in ((marker, []), ("US", [["2"]])):
        binds = [{"name": "region", "kind": "text", "value": value}]
        now = when(page, run(page, sql, None, binds=binds)["started"], "ended")
        assert now["batch"]["rows"] == found
        with session("acme") as s:
            shown = s.read("runs.show", run_id=now["run_id"]).report
        assert shown["params"]["sql"] == sql and "1 = 1" not in str(shown)
    wrong = [{"name": "region", "kind": "number", "value": "x"}]
    told = run(page, sql, None, binds=wrong)
    assert ([one["field"] for one in told["problems"]], told["started"]) == (["region"], None)


def test_the_rows_say_which_version_of_each_lake_table_they_are_of(page):
    """From the first batch on, and a table's rows and a database's say none."""
    with session("acme") as s:
        s.dispatch("storage.create", scope="sales", kind="lake").raise_for_error()
        for n in range(2):
            rows = pa.table({"id": range(100 * n, 100 * n + 80)})
            s.dispatch("dataset.write", rows, table="sales.orders").raise_for_error()
    began = run(page, 'SELECT id FROM sales.orders EXCEPT SELECT id FROM sales."orders@0"', None)
    now = when(page, began["started"], "open")
    assert now["read"] == "sales.orders@1 (the newest then), sales.orders@0"
    assert when(page, run(page, "SELECT 1", "erp")["started"], "ended")["read"] is None


def test_the_page_is_offered_the_profiles_of_databases_with_their_environment(page):
    said = page.get(SCRATCH).json()
    offered = [
        (p["name"], p["engine"], p["environment"], p["production"]) for p in said["profiles"]
    ]
    assert offered == [("erp", "sqlite", "dev", False), ("erp-prod", "sqlite", "prod", True)]
    assert said["left_s"] is None


@pytest.mark.parametrize("name", ["gone", "files", "@last", "personal:erp"])
def test_what_names_no_profile_of_a_database_here_runs_nothing(page, name):
    refused = ask(page, on=name)
    assert (refused.status, refused.error["code"]) == (404, "PROFILE_NOT_FOUND")
    assert runs() == []


@pytest.mark.parametrize(
    "given",
    [
        {"size": 7}, {"once": ""}, {"once": 3}, {"sql": ""}, {"sql": 7}, {"profile": 7},
        {"yes": 7}, {"yes": "x" * 101}, {"binds": {"a": 1}}, {"confirmed": [ASKS]},
        {"profile": None, "binds": {"a": 1}},
    ],
)  # fmt: skip
def test_a_request_no_page_sends_is_refused(page, given):
    assert ask(page, **given).error["code"] == "INVALID_REQUEST"
    assert runs() == []


# -- it only reads ---------------------------------------------------------------------------------

CHANGES = [
    "DELETE FROM orders",
    "INSERT INTO orders VALUES (7, 'EU')",
    "UPDATE orders SET id = 1",
    "DROP TABLE orders",
    "PRAGMA user_version = 7",
    "ATTACH 'x.db' AS x",
    "-- a look\nREPLACE INTO orders VALUES (1, 'x')",
    "WITH a AS (SELECT 1) DELETE FROM orders",
    "WITH a AS (DELETE FROM orders RETURNING 1) SELECT * FROM a",
    "SELECT 1; DELETE FROM orders",
    "SELECT * INTO copied FROM orders",
]


@pytest.mark.parametrize("sql", CHANGES)
def test_what_changes_data_is_refused_before_production_is_asked_about(page, shop, sql):
    held = shop.read_bytes()
    for on in ("erp", "erp-prod"):
        refused = ask(page, sql, on)
        assert (refused.status, refused.error["code"]) == (400, "READ_ONLY_SQL")
        assert "database's own tools" in refused.error["hint"]
    assert runs() == [] and shop.read_bytes() == held


@pytest.mark.parametrize("sql", CHANGES)
def test_a_yes_that_holds_opens_nothing_for_what_changes_data(page, shop, sql):
    yes, held = said_yes(page), shop.read_bytes()
    before = runs()
    for more in ({}, {"said": True}):
        assert ask(page, sql, yes=yes, **more).error["code"] == "READ_ONLY_SQL"
    assert runs() == before and shop.read_bytes() == held


def test_what_the_text_does_not_show_the_database_itself_refuses(page, shop, monkeypatch):
    """The text is the first wall. Were it to let something through, the connection stands."""
    monkeypatch.setattr("toft_db.handlers.refuse_changes", lambda sql, platform: None)
    held = shop.read_bytes()
    for sql in (
        "SELECT 1; DELETE FROM orders",
        "WITH a AS (SELECT 1) DELETE FROM orders",
        "WITH a AS (SELECT 1) INSERT INTO orders VALUES (1, 'x')",
    ):
        now = when(page, run(page, sql, "erp")["started"], "ended")
        assert (now["how"], now["error"]["code"]) == ("failed", "READ_ONLY_SQL"), sql
    assert shop.read_bytes() == held


def test_what_changes_a_lake_is_refused_with_the_way_to_the_write(page):
    now = when(page, run(page, "DELETE FROM sales.orders", None)["started"], "ended")
    assert (now["how"], now["error"]["code"]) == ("failed", "READ_ONLY_SQL")
    assert "dataset.write" in now["error"]["hint"]


# -- production asks once for a while --------------------------------------------------------------


def test_production_runs_only_after_a_yes_and_then_asks_no_more_for_30_minutes(page, computer):
    asked = run(page)
    assert (asked["asks"], asked["started"]) == ([ASKS], None)
    assert asked["yes"] == {"id": asked["yes"]["id"], "left_s": None, "holds_s": 1800}
    assert runs() == []
    yes = said_yes(page)
    computer.later(29 * 60)
    began = run(page, "SELECT 2", yes=yes)
    assert began["started"] and began["yes"] == {"id": yes, "left_s": 60, "holds_s": 1800}
    when(page, began["started"], "ended")
    assert runs() == ["prod", "prod"]
    computer.later(60)
    again = run(page, yes=yes)
    assert (again["asks"], again["started"]) == ([ASKS], None) and again["yes"]["id"] != yes
    assert runs() == ["prod", "prod"]


@pytest.mark.parametrize(
    "claim",
    [
        {},
        {"said": True},
        {"yes": "made-up", "said": True},
        {"yes": "", "said": True},
        {"yes": "ASKED"},  # it was asked, and nobody said yes
        {"yes": "ASKED", "said": "true"},
        {"yes": "ASKED", "said": 1},
    ],
)
def test_a_page_that_says_it_was_told_yes_is_not_believed(page, claim):
    asked = run(page)["yes"]["id"]
    claim = {key: asked if value == "ASKED" else value for key, value in claim.items()}
    said = run(page, **claim)
    assert (said["asks"], said["started"]) == ([ASKS], None)
    assert runs() == []


def test_to_look_says_no_yes(page):
    """The page asks every 15 seconds how it goes, also while its question waits."""
    asked = run(page)["yes"]["id"]
    assert look(page, asked)["left_s"] is None
    said = run(page, yes=asked)
    assert (said["asks"], said["started"]) == ([ASKS], None)
    assert runs() == []


def test_the_id_of_a_yes_is_taken_from_no_address(page):
    yes = said_yes(page)
    refused = page.get(f"{SCRATCH}?profile=erp-prod&yes={yes}")
    assert (refused.status, refused.error["code"]) == (400, "INVALID_REQUEST")
    assert look(page, yes)["left_s"] == HOLDS_S


def test_the_yes_is_the_profile_s_that_was_asked_about(page, shop):
    with session("acme") as s:
        add_profile(s, "crm-prod", "sqlite", settings={"path": str(shop)}, environment="prod")
    yes = said_yes(page)
    said = run(page, on="crm-prod", yes=yes)
    assert said["started"] is None and "`crm-prod`" in said["asks"][0]
    asked = run(page)["yes"]["id"]
    said = run(page, on="crm-prod", yes=asked, said=True)  # the yes to another question
    assert said["started"] is None and said["asks"]


def test_a_profile_that_is_no_production_is_not_asked_about(page):
    assert run(page, on="erp")["started"]


CHANGE = {
    "of another file": [("vault.edit", {"settings": {"path": "another.db"}})],
    "given a secret": [("vault.edit", {"secret": "tiger"})],
    "classified": [("vault.edit", {"classification": "restricted"})],
    "archived and made again": [("vault.archive", {})],
}


@pytest.mark.parametrize("how", CHANGE)
def test_a_profile_that_was_changed_since_the_yes_is_asked_about_again(page, shop, how):
    yes = said_yes(page)
    waits = run(page, yes="none")["yes"]["id"]  # a question that shows as the profile is changed
    with session("acme") as s:
        for operation, given in CHANGE[how]:
            s.dispatch(operation, name="erp-prod", **given).raise_for_error()
        if how == "archived and made again":
            add_profile(s, "erp-prod", "sqlite", settings={"path": str(shop)}, environment="prod")
    before = runs()
    assert run(page, yes=yes)["asks"] == [ASKS]
    assert run(page, yes=waits, said=True)["asks"] == [ASKS]
    assert runs() == before


def test_a_profile_that_turned_production_is_asked_about(page):
    assert run(page, on="erp")["started"]
    with session("acme") as s:
        s.dispatch("vault.edit", name="erp", tag="prod").raise_for_error()
    said = run(page, on="erp")
    assert said["started"] is None and "`erp` is a profile of prod" in said["asks"][0]


def test_a_test_of_the_profile_changes_nothing_of_it_and_the_yes_holds(page):
    yes = said_yes(page)
    with session("acme", "prod") as s:
        s.dispatch("vault.test", name="erp-prod").raise_for_error()
    assert run(page, yes=yes)["started"]


def test_two_pages_are_asked_each_for_itself(page):
    one = said_yes(page)
    assert run(page)["asks"] == [ASKS]  # the other tab has no id of a yes
    other = said_yes(page)
    page.post(f"{SCRATCH}/ask_again", {"yes": one})
    assert run(page, yes=one)["asks"] == [ASKS]
    assert run(page, yes=other)["started"]


def test_asked_again_from_now_on_and_a_page_that_is_left_end_it(page):
    yes = said_yes(page)
    assert page.post(f"{SCRATCH}/ask_again", {"yes": yes}).json() == {"warnings": []}
    assert run(page, yes=yes)["asks"] == [ASKS]
    assert run(page, yes=yes, said=True)["asks"] == [ASKS]
    assert page.post(f"{SCRATCH}/ask_again", {"yes": "gone"}).status == 200


def test_it_is_ended_at_once_whatever_the_level_does(start):
    """A call may have the level to itself for minutes: the yes does not hold as long as that."""
    began, go = threading.Event(), threading.Event()

    def answer(session: Any, **params: Any) -> dict[str, Any]:
        began.set()
        assert go.wait(START_S)
        return {"profiles": []}

    up = start({"vault.list": answer}, limits=Limits(busy_s=0.2))
    with ThreadPoolExecutor(1) as pool:
        busy = pool.submit(up.browser.get, SCRATCH)
        try:
            assert began.wait(START_S)
            assert up.browser.post(f"{SCRATCH}/ask_again", {"yes": "Y"}).status == 200
        finally:
            go.set()
        assert busy.result(START_S).status == 200


def test_a_yes_that_comes_after_its_page_was_left_opens_nothing(page):
    asked = run(page)["yes"]["id"]
    page.post(f"{SCRATCH}/ask_again", {"yes": asked})
    assert run(page, yes=asked, said=True)["started"] is None
    assert runs() == []


def test_the_yes_of_one_level_is_none_in_another(page, shop):
    with session("beta") as s:
        add_profile(s, "erp-prod", "sqlite", settings={"path": str(shop)}, environment="prod")
    yes = said_yes(page)
    body = {"profile": "erp-prod", "sql": COUNT, "size": 50, "once": "b", "binds": [], "yes": yes}
    said = page.post("/api/levels/beta/scratch/rows", {**body, "said": True}).json()
    assert (said["asks"], said["started"]) == ([ASKS], None)


def test_a_console_that_starts_again_holds_no_yes(page):
    yes = said_yes(page)
    with over_own_sessions(session, open_in=session) as again:
        assert run(again, yes=yes)["asks"] == [ASKS]


def test_the_page_hears_how_long_its_yes_holds_and_when_it_does_not(page, computer):
    yes = said_yes(page)
    computer.later(600)
    assert look(page, yes)["left_s"] == 1200
    assert look(page, yes)["profiles"] == page.get(SCRATCH).json()["profiles"]
    assert page.get(SCRATCH).json()["left_s"] is None
    assert look(page, "made-up")["left_s"] is None
    computer.later(1200)
    assert look(page, yes)["left_s"] is None


def test_a_look_at_the_page_ends_no_yes_of_another_one(page):
    yes = said_yes(page)
    look(page, "made-up")
    assert run(page, yes=yes)["started"]


def test_a_run_that_began_reads_on_after_the_yes_has_ended(page, computer):
    sql = "SELECT id FROM orders ORDER BY id"
    asked = run(page, sql)["yes"]["id"]
    cursor = run(page, sql, yes=asked, said=True)["started"]
    when(page, cursor, "open")
    computer.later(HOLDS_S + 1)
    page.post(f"/api/levels/acme/cursors/{cursor}/next", {"after": 1})
    now = when(page, cursor, "open", have=1)
    assert now["batch"]["rows"][0] == ["50"]
    assert run(page, sql, yes=asked)["asks"] == [ASKS]


def test_everywhere_else_each_call_asks_as_before(page):
    """The page's own "Save all rows", and a saved query's run."""
    yes = said_yes(page)
    params = {"profile": "erp-prod", "sql": COUNT, "to_scope": "out", "to_name": "a.parquet"}
    start = "/api/levels/acme/commands/db.download/start"
    assert page.post(start, {"params": params, "once": "s"}).json()["asks"]
    assert page.post(start, {"params": params, "once": "s", "yes": yes}).status == 400
    save(page, sql=COUNT)
    body = {"profile": "erp-prod", "size": 50, "once": "q", "binds": []}
    assert page.post("/api/levels/acme/query/orders/rows", body).json()["asks"]


# -- a profile that becomes another one as its run begins ------------------------------------------


@pytest.fixture
def other(shop) -> Path:
    """Another database than the profiles' own."""
    path = shop.with_name("other.db")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE orders (id INTEGER, region TEXT)")
    return path


@pytest.fixture(params=["as the session opens", "as the call is made"])
def meanwhile(request, page) -> Callable[..., None]:
    """`meanwhile(NAME, **CHANGES)`: the profile is edited once the console let a run of it begin,
    and before the run reads the profile."""
    waiting: list[tuple[str, dict[str, Any]]] = []

    def edit() -> None:
        while waiting:
            name, changes = waiting.pop()
            with session("acme") as s:
                s.dispatch("vault.edit", name=name, **changes).raise_for_error()

    def open_in(level: str, environment: str | None = None) -> Any:
        own = session(level, environment)
        if request.param == "as the session opens":
            edit()
            return own
        dispatch = own.dispatch

        def late(*args: Any, **params: Any) -> Any:
            edit()
            return dispatch(*args, **params)

        own.dispatch = late
        return own

    page.console.cursors._open_session = open_in
    return lambda name, **changes: waiting.append((name, changes))


def test_a_run_shows_no_row_of_a_profile_that_was_changed_as_it_began(page, other, meanwhile):
    yes = said_yes(page)
    meanwhile("erp-prod", settings={"path": str(other)})
    now = when(page, run(page, yes=yes)["started"], "ended")
    assert (now["how"], now["error"]["code"]) == ("failed", "PROFILE_CHANGED")
    assert "`erp-prod`" in now["error"]["message"] and "Run it again" in now["error"]["hint"]
    assert (now["rows"], now["batch"]) == (0, None)
    assert run(page, yes=yes)["asks"] == [ASKS]


def test_nor_of_one_that_was_changed_and_changed_back_in_one_moment(page, shop, other, meanwhile):
    """A row that was read in between may be of the other database."""
    with clock_at(datetime(2026, 12, 1, 9, tzinfo=UTC)):
        with session("acme") as s:  # so that its last change is of this moment too
            s.dispatch("vault.edit", name="erp-prod", tag="prod").raise_for_error()
        yes = said_yes(page)
        meanwhile("erp-prod", settings={"path": str(shop)})  # the last one to be made
        meanwhile("erp-prod", settings={"path": str(other)})
        now = when(page, run(page, yes=yes)["started"], "ended")
        assert (now["how"], now["error"]["code"]) == ("failed", "PROFILE_CHANGED")
        assert run(page, yes=yes)["asks"] == [ASKS]  # the yes was to the one before


def test_nor_of_one_that_became_production_s_as_it_began(page, shop, meanwhile):
    with session("acme") as s:
        add_profile(s, "any", "sqlite", settings={"path": str(shop)})
    page.console.environment = "prod"  # so a session of the console's own may use it all the same
    meanwhile("any", tag="prod")
    now = when(page, run(page, on="any")["started"], "ended")
    assert (now["how"], now["error"]["code"], now["batch"]) == ("failed", "PROFILE_CHANGED", None)


def test_a_saved_query_s_run_does_the_same(page, other, meanwhile):
    save(page, "orders", COUNT)
    at = "/api/levels/acme/query/orders/rows"
    body = {"profile": "erp-prod", "rev": 1, "size": 50, "binds": []}
    asks = page.post(at, {**body, "once": "a"}).json()["asks"]
    assert asks == [ASKS]
    meanwhile("erp-prod", settings={"path": str(other)})
    begun = page.post(at, {**body, "once": "b", "confirmed": asks}).json()
    now = when(page, begun["started"], "ended")
    assert (now["how"], now["error"]["code"], now["batch"]) == ("failed", "PROFILE_CHANGED", None)


# -- its text, and the texts that ran last ---------------------------------------------------------


def test_the_box_is_kept_as_a_draft_with_no_run(page):
    at = "/api/levels/acme/queries/scratch"
    typing = {"sql": "SELECT 1;\n\nSELECT 'half", "engine": "sqlite"}
    said = page.post(f"{at}/draft", {**typing, "base": 0, "writer": "a", "number": 1}).json()
    assert (said["kept"], said["draft"]) == (True, True)
    page.post(f"{at}/remember", {"profile": "erp", "size": 50, "kinds": {}})
    typed = page.get(f"{at}/typed").json()["typed"]
    assert (typed["sql"], typed["run"]["profile"]) == (typing["sql"], "erp")
    with session("beta") as s:
        s.dispatch("vault.list").raise_for_error()
    assert page.get("/api/levels/beta/queries/scratch/typed").json()["typed"]["sql"] is None
    assert runs("query.draft") == []


def ran(page: Browser) -> list[dict[str, Any]]:
    return page.get(f"{SCRATCH}/ran").json()["texts"]


def test_the_texts_that_ran_last_are_told_once_each_the_newest_first(page):
    assert ran(page) == []
    for sql, on in ((COUNT, "erp"), ("SELECT 2", "erp"), ("SELECT 1 AS x", None)):
        when(page, run(page, sql, on)["started"], "ended")
    when(page, run(page, "SELECT nothing FROM orders", "erp")["started"], "ended")
    said_yes(page)  # COUNT again, on another profile
    first, failed, lakes, last = ran(page)
    assert (first["sql"], first["profile"], first["environment"]) == (COUNT, "erp-prod", "prod")
    assert (first["whole"], first["status"]) == (True, "success") and first["run_id"]
    assert (failed["status"], failed["profile"]) == ("failed", "erp")
    assert (lakes["sql"], lakes["profile"], lakes["environment"]) == ("SELECT 1 AS x", None, None)
    assert (last["sql"], last["environment"]) == ("SELECT 2", "dev")
    for n in range(10, 16):
        when(page, run(page, f"SELECT {n}", "erp")["started"], "ended")
    assert [one["sql"] for one in ran(page)] == [f"SELECT {n}" for n in range(15, 9, -1)]


@pytest.mark.parametrize(
    ("comment", "left"),
    [
        ("postgresql://scott:tiger7f3a@db7/shop", "<connection string>"),
        ("password=tiger7f3a", "<redacted>"),
        ("ALTER USER scott IDENTIFIED BY tiger7f3a", "IDENTIFIED BY <redacted>"),
        ("ALTER ROLE bob PASSWORD 'tiger7f3a'", "PASSWORD '<redacted>'"),
    ],
)
def test_a_text_that_history_took_a_password_out_of_is_not_whole(page, comment, left):
    when(page, run(page, f"SELECT 1 AS a -- {comment}", "erp")["started"], "ended")
    (one,) = ran(page)
    assert left in one["sql"] and "tiger7f3a" not in str(one)
    assert one["whole"] is False


def test_a_text_with_the_console_s_own_link_is_told_not_at_all(page):
    """Its page would put it back in the box, where what was taken out of it is missing."""
    with session("acme", "dev") as s:  # in a notebook: the console takes no such text itself
        sql = f"SELECT 1 AS a -- {page.console.guard._link_token}"
        s.dispatch(ON_A_PROFILE, profile="erp", sql=sql).raise_for_error()
    assert page.get(f"{SCRATCH}/ran").error["code"] == "HOLDS_LINK"


def test_a_text_that_ran_last_as_a_saved_query_s_is_not_among_them(page):
    when(page, run(page, "SELECT 1 AS a", "erp")["started"], "ended")
    assert len(ran(page)) == 1
    save(page, sql="SELECT 1 AS a")
    body = {"profile": "erp", "size": 50, "once": "q", "binds": []}
    began = page.post("/api/levels/acme/query/orders/rows", body).json()
    when(page, began["started"], "ended")
    assert ran(page) == []


def test_the_page_is_read_with_no_run(page):
    for path in ("", "/ran"):
        assert page.get(SCRATCH + path).status == 200
    assert look(page, "made-up")["profiles"]
    with session("acme") as s:
        listed = s.read("runs.list", all=True, wide=True).report["runs"]
    assert {run["operation"] for run in listed if run["parent"] is None} == {"vault.add"}
