"""Finding a saved query and reading it: show, list, search, diff, rename and text, and what
each says of one whose file or first save is broken."""

from __future__ import annotations

import shutil
import time
import tracemalloc
from dataclasses import dataclass

import pytest

from toft import modules
from toft.contracts import Status
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.testing import inline_session
from toft_query import listing
from toft_query.usage import COLUMNS

from .conftest import MODULES, ORDERS, folder, names, ok, refused, save

CUSTOMERS = "SELECT name, region FROM customers -- VIPs only\nWHERE vip = 1"


@dataclass(frozen=True, kw_only=True)
class AskParams(Params):
    name: str
    rev: int | None = None
    operation: str = "query.text"


class Ask(Handler):
    """What a pipeline's plan does: ask for a query's text, or its latest revision."""

    name = "asker.ask"
    module = "asker"
    safety_tier = "S0"
    params_cls = AskParams

    def on_handle(self, request: Request[AskParams]) -> Outcome:
        p = request.params
        got = self.context.dispatch(p.operation, name=p.name, rev=p.rev)
        return Outcome(report=dict(got.report))


ASKER = ModuleSpec("asker", ModuleConfig, (Ask,))


@pytest.fixture
def asking(monkeypatch):
    """A session with a module that asks for a query's text, as a pipeline's plan does."""
    with inline_session(modules=(*MODULES, ASKER)) as session:
        yield session


def damaged(rev: int = 1, data: bytes | None = b"SELECT 'other'") -> None:
    """Change revision `rev`'s file of the one query there is, or remove it."""
    (path,) = folder().rglob(f"{rev}.sql")
    path.unlink() if data is None else path.write_bytes(data)


# -- show ------------------------------------------------------------------------------------


def test_show_gives_the_latest_sql_its_binds_and_every_revision(s):
    first = save(s, description="Orders of a region")
    second = save(s, sql=ORDERS + " LIMIT 5")
    ok(s.dispatch("artifacts.tag", id=first["id"], tags=["sales", "weekly"]))
    got = ok(s.dispatch("query.show", name="orders"))
    assert got["sql"] == ORDERS + " LIMIT 5" and got["binds"] == ["region"]
    assert (got["rev"], got["latest"], got["count"]) == (2, 2, 2)
    assert (got["engine"], got["description"]) == ("sqlite", "Orders of a region")
    assert got["tags"] == ["sales", "weekly"]
    assert [r["rev"] for r in got["revisions"]] == [2, 1]
    assert [r["sha256"] for r in got["revisions"]] == [second["sha256"], first["sha256"]]
    old = ok(s.dispatch("query.show", name="orders", rev=1, limit=1))
    assert (old["sql"], old["rev"], old["latest"]) == (ORDERS, 1, 2)
    assert ([r["rev"] for r in old["revisions"]], old["count"]) == ([2], 2)
    refused(s.dispatch("query.show", name="orders", limit=0), "INVALID_PARAMS")


def test_a_name_or_a_revision_that_is_none_is_refused_with_what_there_is(s):
    save(s)
    save(s, sql="SELECT 2")
    e = refused(s.dispatch("query.show", name="oders"), "QUERY_NOT_FOUND")
    assert "Did you mean `orders`?" in e.hint and "toft query list" in e.hint
    for rev in (3, 0, -1, 2**70):
        e = refused(s.dispatch("query.show", name="orders", rev=rev), "QUERY_NOT_FOUND")
        assert "Its revisions: 1-2" in e.hint
    refused(s.dispatch("query.show", name="Orders"), "BAD_QUERY_NAME")


def test_an_archived_query_is_not_found_and_says_how_to_bring_it_back(s):
    made = save(s)
    ok(s.dispatch("artifacts.set_status", id=made["id"], status="archived"))
    assert names(s.dispatch("query.list")) == []
    e = refused(s.dispatch("query.show", name="orders"), "QUERY_NOT_FOUND")
    assert "is archived" in e.message
    assert f"toft artifacts set_status {made['id']} active" in e.hint
    ok(s.dispatch("artifacts.set_status", id=made["id"], status="active"))
    assert ok(s.dispatch("query.show", name="orders"))["sql"] == ORDERS


@pytest.mark.parametrize("data", [b"SELECT 'other'", None, ORDERS.encode() + b"\n", b""])
def test_a_file_changed_or_removed_by_hand_is_never_given_as_the_query(s, data):
    save(s)
    save(s, sql="SELECT 2")
    damaged(2, data)
    shown = s.dispatch("query.show", name="orders")
    assert shown.status is Status.SUCCESS and shown.report["sql"] is None
    assert shown.report["count"] == 2  # the rest of it is still there to see
    (warning,) = shown.warnings
    assert warning.code == "QUERY_CORRUPT" and "revision 2" in warning.message
    assert "Read another revision by its number (1)" in warning.hint
    assert "toft query save orders" in warning.hint and "--engine sqlite" in warning.hint
    refused(s.dispatch("query.diff", name="orders", a=1, b=2), "QUERY_CORRUPT")
    assert ok(s.dispatch("query.show", name="orders", rev=1))["sql"] == ORDERS
    save(s, sql="SELECT 2")  # what the hint says: the text again puts it back
    assert ok(s.dispatch("query.show", name="orders"))["sql"] == "SELECT 2"


def test_a_huge_file_put_in_a_revision_s_place_is_not_read_whole(s):
    save(s)
    damaged(1, b"x" * 50_000_000)
    tracemalloc.start()
    try:
        assert s.dispatch("query.show", name="orders").warnings[0].code == "QUERY_CORRUPT"
        assert tracemalloc.get_traced_memory()[1] < 10_000_000
    finally:
        tracemalloc.stop()


def test_the_whole_folder_gone_is_a_corrupt_query_not_a_crash(s):
    save(s)
    shutil.rmtree(folder())
    assert s.dispatch("query.show", name="orders").warnings[0].code == "QUERY_CORRUPT"
    assert names(s.dispatch("query.list")) == ["orders"]
    save(s)
    assert ok(s.dispatch("query.show", name="orders"))["sql"] == ORDERS


# -- list and search ---------------------------------------------------------------------------


def test_list_gives_each_query_by_name(s):
    assert ok(s.dispatch("query.list")) == {"queries": []}
    save(s, description="Orders of a region")
    made = save(s, name="customers", sql=CUSTOMERS, engine="oracle")
    rows = ok(s.dispatch("query.list"))["queries"]
    assert [r["name"] for r in rows] == ["customers", "orders"]
    itself = {
        "name": "customers",
        "engine": "oracle",
        "rev": 1,
        "description": None,
        "tags": [],
        "updated": made["saved_at"],
        "id": made["id"],
    }
    never_ran = dict.fromkeys(COLUMNS) | {"pinned": False, "runs_30d": 0}
    assert rows[0] == {**itself, **never_ran}
    assert ok(s.dispatch("query.list", brief=True))["queries"][0] == itself
    assert s.query.list().to_arrow().num_rows == 2


def test_search_finds_a_query_by_its_name_description_tags_and_sql(s):
    save(s, description="Đơn hàng of a REGION")
    made = save(s, name="customers", sql=CUSTOMERS)
    ok(s.dispatch("artifacts.tag", id=made["id"], tags=["crm/People"]))

    def found(text: str) -> list[str]:
        return names(s.dispatch("query.search", text=text))

    assert found("orders") == ["orders"]
    assert found("custom") == ["customers"]  # part of a name
    assert found("đơn") == ["orders"] and found("people") == ["customers"]
    assert found("vips") == ["customers"]  # a comment of the SQL too
    assert found("region") == ["orders", "customers"]  # what the owner says of it comes first
    assert found("region amount") == ["orders"] and found("region nothing") == []
    save(s, sql="SELECT 2")
    assert found("amount") == []  # only the latest revision is searched
    save(s)
    assert found("amount") == ["orders"]


def test_each_hit_says_where_the_words_were_found(s):
    save(s, "late", "SELECT id FROM orders", description="What the warehouse asks")
    id_ = save(s, "orders", "SELECT 1", description="Each of the orders, by đối soát")["id"]
    ok(s.dispatch("artifacts.tag", id=id_, tags=["daily", "warehouse"]))

    def where(text: str, **given) -> dict[str, list[str]]:
        hits = ok(s.dispatch("query.search", text=text, **given))["queries"]
        return {one["name"]: one["found_in"] for one in hits}

    assert where("orders") == {"orders": ["name", "description"], "late": ["sql"]}
    assert where("warehouse") == {"orders": ["tags"], "late": ["description"]}
    assert where("daily orders") == {"orders": ["name", "tags", "description"]}
    assert where("late orders warehouse") == {"late": ["name", "description", "sql"]}
    assert where("doi") == {"orders": ["description"]}
    assert where("ord", part=True) == {"orders": ["name", "description"], "late": ["sql"]}
    assert where("id orders", sql=True) == {"late": ["sql"]}


def test_a_search_marks_the_words_in_the_sql(s):
    save(s, name="customers", sql=CUSTOMERS)
    (row,) = ok(s.dispatch("query.search", text="vip"))["queries"]
    assert "**vip**" in row["snippet"] and len(row["snippet"]) < 400
    save(s, name="vip-less", sql="SELECT 1")
    rows = ok(s.dispatch("query.search", text="vip"))["queries"]
    assert [(r["name"], r["snippet"] is None) for r in rows] == [
        ("vip-less", True),
        ("customers", False),
    ]


@pytest.mark.parametrize(
    "text", ['"', "*", "-", "'", '" OR 1=1', "orders*", "NEAR(a b)", "sql:orders", "(", "AND", "^x"]
)
def test_a_search_text_is_only_text(s, text):
    save(s, sql="SELECT 1 FROM t")
    assert names(s.dispatch("query.search", text=text)) == []


def test_a_search_for_nothing_is_refused_and_a_limit_holds(s):
    for n in range(4):
        save(s, name=f"q{n}", sql=f"SELECT {n} FROM orders")
    refused(s.dispatch("query.search", text=" \x00 "), "INVALID_PARAMS")
    refused(s.dispatch("query.search", text="orders", limit=0), "INVALID_PARAMS")
    assert len(names(s.dispatch("query.search", text="orders", limit=3))) == 3


def test_a_search_of_many_words_and_a_long_one_still_answers(s):
    words = " ".join(f"w{n}" for n in range(3000))
    save(s, sql=f"SELECT 1 -- {words}")
    assert names(s.dispatch("query.search", text=words)) == ["orders"]
    assert names(s.dispatch("query.search", text="x" * 1_000_000)) == []


def test_among_equals_the_sql_that_says_it_most_comes_first(s):
    """bm25: the word more often, in less text; then the name decides."""
    save(s, name="a-long", sql="SELECT amount, " + ", ".join(f"c{n}" for n in range(200)))
    save(s, name="b-short", sql="SELECT amount")
    save(s, name="c-often", sql="SELECT amount, amount, amount, amount")
    save(s, name="d-none", sql="SELECT 1", description="amount")
    assert names(s.dispatch("query.search", text="amount")) == [
        "d-none", "c-often", "b-short", "a-long",
    ]  # fmt: skip


@pytest.mark.parametrize("text", ["Đà Nẵng", "đa nang", "ĐÀ", "nẵng", "Nang", "na\u0306\u0303ng"])
def test_a_search_folds_accents_in_what_the_owner_says_as_in_the_sql(s, text):
    """`remove_diacritics` is the search index's: a word in a description is found the same."""
    save(s, name="said", sql="SELECT 1", description="Đơn hàng ở Đà Nẵng")
    tagged = save(s, name="tagged", sql="SELECT 2")
    save(s, name="written", sql="SELECT 'Đà Nẵng' AS city")
    save(s, name="other", sql="SELECT 'Hà Nội' AS city", description="Hà Nội")
    ok(s.dispatch("artifacts.tag", id=tagged["id"], tags=["đà-nẵng"]))
    assert set(names(s.dispatch("query.search", text=text))) == {"said", "tagged", "written"}


@pytest.mark.parametrize("typed", ["doi soat don hang", "HANG don soat doi", "đối soát đơn hàng"])
def test_words_are_found_without_their_marks_in_any_order(s, typed):
    save(s, name="said", sql="SELECT 1", description="Đối soát đơn hàng")
    save(s, name="written", sql="SELECT 1 -- Đối soát, Đơn hàng")
    save(s, name="both", sql="SELECT 1 -- đơn hàng", description="Đối soát")
    save(s, name="other", sql="SELECT 'Đối soát'")
    said = {q["name"]: q["snippet"] for q in ok(s.dispatch("query.search", text=typed))["queries"]}
    assert said == {
        "said": None,
        "written": "SELECT 1 -- **Đối** **soát**, **Đơn** **hàng**",
        "both": "SELECT 1 -- **đơn** **hàng**",
    }


def test_the_start_of_a_word_is_enough_while_somebody_types(s):
    save(s, name="ledger", sql="SELECT customer_id\nFROM invoices")
    for text in ("cust", "customer_i", "inv CUSTOMER"):
        assert names(s.dispatch("query.search", text=text)) == []
        assert names(s.dispatch("query.search", text=text, part=True)) == ["ledger"], text
    assert names(s.dispatch("query.search", text="ustomer", part=True)) == []  # not inside one


def test_a_hit_says_the_line_of_the_sql_that_holds_the_most_words(s):
    sql = "SELECT region,\r\n  sum(amount)\r\nFROM orders\r\nWHERE region = 'EU'  AND amount > 1\n"
    save(s, sql=sql)

    def said(text: str, **more) -> tuple:
        (row,) = ok(s.dispatch("query.search", text=text, wide=True, **more))["queries"]
        return row["line"], row["in_line"]

    assert said("region") == (1, "SELECT **region**,")
    assert said("amount region") == (4, "WHERE **region** = 'EU' AND **amount** > 1")
    assert said("reg am", part=True) == (4, "WHERE **region** = 'EU' AND **amount** > 1")
    assert said("orders") == (3, "FROM **orders**")
    save(s, sql="SELECT 1")
    assert said("orders") == (None, None)  # it is only called so
    save(s, sql="SELECT customer\n_id FROM t")
    assert said("customer_id") == (None, None)  # one word on two lines: the snippet has both


FAR = "x" * 55  # what stands before it takes the value over the place where the text is cut


@pytest.mark.parametrize(
    ("line", "word", "shown"),
    [
        ("UPDATE accounts SET password = 'Hunter2zz'", "accounts", "**accounts** SET password = "),
        ("SELECT f('api_key=Hunter2zz') FROM accounts", "accounts", "FROM **accounts**"),
        ("SELECT * FROM read_csv('https://a.example/accounts?sig=Hunter2zzHunter2zz%3D')",
         "accounts", "**accounts**?sig="),
        (f"SELECT accounts, '{FAR}' WHERE password = 'Hunter2zz'", "accounts", "**accounts**"),
        (f"SELECT 1 WHERE password = 'Hunter2zzHunter2zz' /* {FAR} */ AND accounts = 1", "accounts",
         "**accounts** = 1"),
        ("SELECT accounts WHERE password = 'Hunter2zz'", "hunter2zz", "SELECT accounts WHERE"),
        ("SELECT accounts WHERE password = 'Hunter2zz'", "hunt", "SELECT accounts WHERE"),
        (f"SELECT '{FAR * 9}' WHERE password = 'Hunter2zz'", "hunter2zz", "SELECT 'xxx"),
    ],
)  # fmt: skip
def test_a_line_of_the_sql_is_shown_without_the_secret_in_it(s, line, word, shown):
    """Also when the secret is what was looked for: it finds the query, and marks nothing."""
    save(s, sql=f"-- one\r\n-- two\n{line}\nLIMIT 5")
    result = s.dispatch("query.search", text=word, wide=True, part=True)
    (row,) = ok(result)["queries"]
    assert row["line"] == 3 and shown in row["in_line"], row
    assert shown in row["snippet"], row
    for text in (row["in_line"], row["snippet"]):
        assert len(text) < 400 and "hunt" not in text.lower() and "zz" not in text, row
        assert ("**" in text) == (word == "accounts"), row
    assert "Hunter2" not in repr(result)


def test_a_secret_of_several_lines_leaves_the_number_of_each_line_as_it_is(s):
    key = "-----BEGIN PRIVATE KEY-----\nMIIBhunter2zz\nMIIBhunter3zz\n-----END PRIVATE KEY-----"
    text = listing.shown_lines(f"SELECT 1 -- {key} tail\nFROM orders")
    assert text == ["SELECT 1 -- <redacted>", "", "", " tail", "FROM orders"]
    assert listing.shown_lines("a\r\nb\rc\n") == ["a", "b", "c", ""]


def test_a_search_of_the_sql_alone_goes_by_the_sql_alone(s, personal):
    save(s, name="amounts", sql="SELECT 1", description="amount of a region")
    save(s, name="amount-too", sql="SELECT 1, 2, 3, 4, amount, 5, 6, 7 FROM t")
    save(s, name="often", sql="SELECT amount, amount, amount")
    save(s, name="split-region", sql="SELECT amount, 1, 2, 3, 4, 5, 6, 7, 8, 9")
    save(personal, name="mine", sql="SELECT amount FROM region")
    assert names(s.dispatch("query.search", text="amount"))[0] == "amounts"
    found = names(s.dispatch("query.search", text="amount", sql=True))
    assert found[0] == "often" and set(found) == {
        "often", "amount-too", "split-region", "personal:mine",
    }  # fmt: skip
    assert names(s.dispatch("query.search", text="amount region", sql=True)) == ["personal:mine"]


def test_a_search_of_one_level_leaves_the_other_out(s, personal):
    save(s, name="ours", sql="SELECT amount FROM t")
    save(personal, name="mine", sql="SELECT amount FROM t")
    assert names(s.dispatch("query.search", text="amount", level="tenant")) == ["ours"]
    assert names(s.dispatch("query.search", text="amount", level="personal")) == ["personal:mine"]
    assert names(personal.dispatch("query.search", text="amount", level="personal")) == ["mine"]
    issue = refused(personal.dispatch("query.search", text="x", level="tenant"), "INVALID_PARAMS")
    assert "no tenant level" in issue.message and "own session" in issue.hint


def test_some_of_them_alone_are_looked_among(s, personal):
    mine = save(personal, "mine", CUSTOMERS)["id"]
    ids = {name: save(s, name, CUSTOMERS)["id"] for name in ("a", "b", "c")}

    def among(*some: str, **more):
        return names(s.dispatch("query.search", text="customers", ids=[*some], **more))

    for how in ({}, {"sql": True}):
        assert among(ids["c"], limit=1, **how) == ["c"]
        assert among(ids["b"], f"personal:{mine}", **how) == ["b", "personal:mine"]
        assert among(mine, **how) == [] and among(**how) == []


def test_what_has_the_marks_as_they_were_typed_comes_first(s, personal):
    save(s, name="doi-doi", sql="SELECT 1", description="doi doi")
    save(s, name="hill", sql="SELECT 'đồi, doi'")
    save(s, name="written", sql="SELECT 1 -- đối")
    save(personal, name="mine", sql="SELECT 1", description="đối tác")
    first = ["written", "personal:mine"]
    assert names(s.dispatch("query.search", text="đối")) == [*first, "doi-doi", "hill"]
    assert names(s.dispatch("query.search", text="đối", limit=2)) == first
    assert names(s.dispatch("query.search", text="doi"))[0] == "doi-doi"  # no mark typed


# -- diff ------------------------------------------------------------------------------------


def test_diff_says_what_changed(s):
    save(s, sql="SELECT id\nFROM orders\nWHERE region = :region\n")
    save(s, sql="SELECT id, amount\nFROM orders\nWHERE region = :region\nORDER BY id")
    got = ok(s.dispatch("query.diff", name="orders", a=1, b=2))
    assert (got["added"], got["removed"], got["a"], got["b"]) == (2, 1, 1, 2)
    assert got["diff"].splitlines() == [
        "--- orders revision 1",
        "+++ orders revision 2",
        "@@ -1,3 +1,4 @@",
        "-SELECT id",
        "+SELECT id, amount",
        " FROM orders",
        " WHERE region = :region",
        "+ORDER BY id",
        "\\ No newline at end of file",
    ]
    assert ok(s.dispatch("query.diff", name="orders", a=2, b=2))["diff"] == ""
    refused(s.dispatch("query.diff", name="orders", a=1, b=3), "QUERY_NOT_FOUND")


def test_an_edited_text_is_compared_with_a_revision_before_it_is_saved(s):
    save(s, sql="SELECT id\nFROM orders\n")
    save(s, sql="SELECT id, amount\nFROM orders\n")
    edited = "SELECT id, amount\nFROM orders\r\nWHERE 1 = 1\n"
    res = s.read("query.compare", name="orders", sql=edited).raise_for_error()
    got = res.report
    assert (got["a"], got["b"], got["added"], got["removed"]) == (2, None, 2, 1)
    head = ["--- orders revision 2", "+++ orders edited"]
    assert got["diff"].splitlines()[:2] == head and "+WHERE 1 = 1" in got["diff"]
    (w,) = res.warnings
    assert w.message == (
        "line 2 of the edited text differs from revision 2's only in how a line ends: "
        "`\\r\\n` or `\\n`"
    )
    one = s.read("query.compare", name="orders", sql=edited, rev=1).raise_for_error()
    assert one.report["a"] == 1
    refused(s.read("query.compare", name="orders", sql=edited, rev=9), "QUERY_NOT_FOUND")
    assert ok(s.read("query.show", name="orders"))["count"] == 2  # it saved nothing


def test_the_binds_a_text_names_are_told_before_it_is_saved(s):
    sql = "SELECT :day, ':no' FROM orders WHERE region = :region OR :day = 1"
    assert ok(s.read("query.binds", sql=sql, engine="sqlite")) == {"binds": ["day", "region"]}
    refused(s.read("query.binds", sql="SELECT 'x", engine="sqlite"), "SQL_UNREADABLE")
    refused(s.read("query.binds", sql=sql, engine="mysql"), "INVALID_PARAMS")


def test_a_run_of_either_keeps_the_size_of_the_text_and_not_the_text(s):
    save(s)
    secret = "SELECT 'typed-literal-88'"
    ok(s.dispatch("query.compare", name="orders", sql=secret))
    ok(s.dispatch("query.binds", sql=secret, engine="sqlite"))
    kept = [s.read("runs.show", run_id=r["run_id"]).report for r in
            ok(s.read("runs.list", all=True))["runs"]]  # fmt: skip
    assert {"query.compare", "query.binds"} <= {run["operation"] for run in kept}
    assert "typed-literal-88" not in repr(kept)


def test_diff_says_when_its_answer_is_coarse(s):
    save(s, sql="SELECT 1\n" + "-- a\n-- b\n" * 90_000)
    save(s, sql="SELECT 2\n" + "-- b\n-- b\n-- a\n" * 60_000)
    start = time.perf_counter()
    res = s.dispatch("query.diff", name="orders", a=1, b=2)
    assert time.perf_counter() - start < 30
    assert res.report["coarse"] is True and res.report["added"] > 0
    (w,) = res.warnings
    assert w.code == "DIFF_COARSE" and "hold lines that did not change" in w.message


def test_diff_names_the_lines_that_differ_only_in_how_they_end(s):
    """A terminal shows both of them as the same text."""
    save(s, sql="SELECT id\r\nFROM orders\r\nWHERE id = 1\r\n")
    save(s, sql="SELECT id\nFROM orders\nWHERE id = 2\n")
    res = s.dispatch("query.diff", name="orders", a=1, b=2)
    (w,) = res.warnings
    assert w.code == "LINE_ENDINGS" and "lines 1-2 of revision 2" in w.message
    assert "`\\r\\n`" in w.message
    assert ok(s.dispatch("query.diff", name="orders", a=1, b=1))["coarse"] is False


# -- rename ----------------------------------------------------------------------------------


def test_rename_keeps_the_query_and_its_revisions(s):
    made = save(s, description="Weekly")
    save(s, sql="SELECT 2")
    save(s, name="customers", sql=CUSTOMERS)
    got = ok(s.dispatch("query.rename", name="orders", to="orders-by-region"))
    assert got == {"name": "orders-by-region", "id": made["id"]}
    now = ok(s.dispatch("query.show", name="orders-by-region"))
    assert (now["id"], now["count"], now["description"]) == (made["id"], 2, "Weekly")
    refused(s.dispatch("query.show", name="orders"), "QUERY_NOT_FOUND")
    e = refused(s.dispatch("query.rename", name="orders-by-region", to="customers"), "QUERY_EXISTS")
    assert "Pick another name" in e.hint
    refused(s.dispatch("query.rename", name="customers", to="A B"), "BAD_QUERY_NAME")
    refused(s.dispatch("query.rename", name="nope", to="x"), "QUERY_NOT_FOUND")
    assert save(s, sql="SELECT 9")["rev"] == 1  # the old name is free: a query of its own


# -- text ------------------------------------------------------------------------------------


def test_text_is_only_for_another_operation(s):
    save(s)
    refused(s.dispatch("query.text", name="orders"), "CHILD_ONLY")


def test_text_gives_a_revision_s_exact_sql_to_the_operation_that_asks(asking):
    first = save(asking)
    save(asking, sql="SELECT 2")
    got = ok(asking.dispatch("asker.ask", name="orders"))
    assert (got["sql"], got["rev"], got["engine"], got["binds"]) == ("SELECT 2", 2, "sqlite", [])
    old = ok(asking.dispatch("asker.ask", name="orders", rev=1))
    assert (old["sql"], old["sha256"]) == (ORDERS, first["sha256"])
    e = refused(asking.dispatch("asker.ask", name="order"), "QUERY_NOT_FOUND")
    assert "Did you mean `orders`?" in e.hint
    refused(asking.dispatch("asker.ask", name="orders", rev=9), "QUERY_NOT_FOUND")
    damaged(2)
    refused(asking.dispatch("asker.ask", name="orders"), "QUERY_CORRUPT")


def test_text_is_hidden_from_the_facade_and_the_help():
    text = next(h for m in modules.MODULES for h in m.handlers if h.name == "query.text")
    assert text.hidden and text.child_only
