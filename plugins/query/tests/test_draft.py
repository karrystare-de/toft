"""A query's draft: what was typed and not saved yet. It is one row, kept in place and never
recorded; a late text changes nothing, one made from another text than the one there is refused,
and a save or a discard drops it."""

from __future__ import annotations

import dataclasses
import json
import time
from collections.abc import Sequence
from contextlib import nullcontext
from typing import Any, get_args, get_type_hints

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.tenant import toft_home
from toft.dispatch.named import NamedArtifacts
from toft.runs.catalog import RunCatalog
from toft.testing import act_before
from toft_query import drafts as typing
from toft_query import saving
from toft_query.catalog import QueryCatalog
from toft_query.credentials import credential_lines
from toft_query.params import DraftParams, SaveParams

from .conftest import ORDERS, names, ok, refused, save

EDIT = "SELECT id, amount, region FROM orders WHERE region = :region"


def keep(s, of: str, sql: str | None = EDIT, **more: Any) -> dict[str, Any]:
    return ok(s.dispatch("query.draft", of=of, sql=sql, **more))


def typed(s, of: str) -> dict[str, Any]:
    return ok(s.dispatch("query.typed", of=of))


def drafts(s) -> list[dict[str, Any]]:
    return ok(s.dispatch("query.drafts"))["drafts"]


def late(result) -> dict[str, Any]:
    """The report of a text that came late: it was not kept, and the call says so."""
    assert result.ok, result.errors
    assert [w.code for w in result.warnings] == ["TEXT_NOT_KEPT"]
    assert result.report["kept"] is False
    return dict(result.report)


def runs(s) -> list[str]:
    with RunCatalog.for_tenant(s.context) as cat:
        return [row["operation"] for row in cat.query("SELECT operation FROM runs")]


@pytest.fixture
def orders(s) -> str:
    """The id of a query with one revision, ORDERS."""
    return save(s)["id"]


# -- what is kept ----------------------------------------------------------------------------------


def test_a_draft_is_kept_beside_the_revisions_and_leaves_no_run(s, orders):
    before = runs(s)
    kept = keep(s, orders, after=1)
    assert (kept["of"], kept["kept"], kept["draft"], kept["edit"]) == (orders, True, True, 1)
    assert runs(s) == before
    one = typed(s, orders)
    assert (one["sql"], one["after"], one["rev"], one["edit"]) == (EDIT, 1, 1, 1)
    assert (one["name"], one["engine"], one["typed_at"]) == ("orders", "sqlite", kept["typed_at"])
    # what reads the query reads its revision
    shown = ok(s.dispatch("query.show", name="orders"))
    assert (shown["sql"], shown["rev"], shown["count"]) == (ORDERS, 1, 1)
    assert names(s.dispatch("query.search", text="region")) == ["orders"]
    ok(s.dispatch("query.draft", of=orders, sql=f"{EDIT} -- halibut", base=1))
    assert names(s.dispatch("query.search", text="halibut")) == []


def test_the_drafts_of_a_level_are_listed_without_their_text(s, orders):
    assert drafts(s) == []
    keep(s, orders)
    keep(s, "new", "SELECT 1", name="Next one", engine="postgres", description="What it says")
    new, old = sorted(drafts(s), key=lambda row: row["of"] != "new")
    assert (old["of"], old["name"], old["status"], old["engine"]) == (
        orders, "orders", "active", "sqlite")  # fmt: skip
    assert (old["after"], old["bytes"]) == (1, len(EDIT))
    assert (new["of"], new["name"], new["status"], new["engine"], new["after"]) == (
        "new", "Next one", None, "postgres", None)  # fmt: skip
    assert "sql" not in old and EDIT not in json.dumps([old, new])
    one = typed(s, "new")
    assert (one["name"], one["description"], one["sql"]) == ("Next one", "What it says", "SELECT 1")


def test_the_drafts_are_listed_the_one_typed_last_first(s, orders, monkeypatch):
    seconds = iter(range(10, 60))
    monkeypatch.setattr(typing, "stamp", lambda at: f"2026-12-25T09:00:{next(seconds)}Z")
    keep(s, orders)
    keep(s, "new", "SELECT 1")
    assert [row["of"] for row in drafts(s)] == ["new", orders]
    keep(s, orders, "SELECT 1", base=1)
    assert [row["of"] for row in drafts(s)] == [orders, "new"]


@pytest.mark.parametrize(
    "half",
    [
        "SELECT 'x",
        'SELECT "x',
        "SELECT 1 /* and",
        "SELECT :",
        "SELEC",
        "",
        "  \n",
        # a password may come next, and has none yet
        "ALTER USER scott PASSWORD '",
        'ALTER USER scott IDENTIFIED BY "',
        'SELECT password "the na',
    ],
)
def test_half_typed_sql_is_kept_as_it_is(s, orders, half):
    assert keep(s, orders, half)["draft"] is True
    assert typed(s, orders)["sql"] == half
    keep(s, "new", half, name="n")
    assert typed(s, "new")["sql"] == half


def test_a_text_typed_back_to_what_is_saved_is_no_draft(s, orders):
    keep(s, orders)
    back = keep(s, orders, ORDERS, base=1)
    assert (back["kept"], back["draft"], back["edit"]) == (True, False, 2)
    assert drafts(s) == [] and typed(s, orders)["sql"] is None
    # an earlier revision's text is an edit of the latest one
    save(s, sql="SELECT 2")
    assert keep(s, orders, ORDERS, after=2, rev=1)["draft"] is True
    assert (typed(s, orders)["after"], typed(s, orders)["rev"]) == (2, 1)


def test_an_edit_says_which_revision_it_was_made_from_whatever_is_the_latest_by_now(s, orders):
    save(s, sql="SELECT 2")
    keep(s, orders, after=1)  # its page has not seen the second one yet
    assert (typed(s, orders)["after"], typed(s, orders)["rev"]) == (1, 1)
    keep(s, orders, "SELECT 3", base=1)  # and one that says none is of the latest
    assert (typed(s, orders)["after"], typed(s, orders)["rev"]) == (2, 2)


@pytest.mark.parametrize("back_to", [ORDERS, "SELECT 2"], ids=["made from", "the latest by now"])
def test_an_edit_that_is_typed_back_to_what_is_saved_is_no_draft_over_a_save(s, orders, back_to):
    save(s, sql="SELECT 2")
    keep(s, orders, after=1, writer="a", number=1)
    assert keep(s, orders, back_to, after=1, writer="a", number=2)["draft"] is False


def test_a_form_with_nothing_in_it_is_no_draft_of_the_new_query(s):
    assert keep(s, "new", " ", name="", description="", engine="oracle")["draft"] is False
    assert keep(s, "new", "", name="orders", engine="oracle")["draft"] is True
    assert keep(s, "new", "", name=" ", engine="oracle", base=1)["draft"] is False
    assert drafts(s) == []


def test_a_text_no_catalog_can_keep_is_refused_and_the_draft_stays(s, orders):
    keep(s, orders)
    refused(s.dispatch("query.draft", of=orders, sql="x" * 1_000_001, base=1), "QUERY_TOO_LARGE")
    refused(s.dispatch("query.draft", of=orders, sql="\ud800", base=1), "INVALID_PARAMS")
    refused(s.dispatch("query.draft", of="new", sql="", name="\ud800"), "INVALID_PARAMS")
    refused(s.dispatch("query.draft", of="new", sql="", name="x" * 10_001), "INVALID_PARAMS")
    assert typed(s, orders)["sql"] == EDIT


def test_what_it_is_of_is_an_id_or_new(s, orders):
    keep(s, orders)
    for of in ("orders", "01JF3ZK8Q2N4V6W8Y0A2C4E6G8", "scott/tiger@db"):
        for op, more in (("query.draft", {"sql": EDIT}), ("query.typed", {})):
            e = refused(s.dispatch(op, of=of, **more), "QUERY_NOT_FOUND")
            assert of not in e.message + (e.hint or "")
    refused(s.dispatch("query.draft", of=orders), "INVALID_PARAMS")  # neither a text nor a discard
    refused(s.dispatch("query.draft", of=orders, sql="x", discard=True), "INVALID_PARAMS")
    refused(s.dispatch("query.draft", of=orders, sql="x", name="y"), "INVALID_PARAMS")
    refused(s.dispatch("query.draft", of="new", sql="x", after=1), "INVALID_PARAMS")
    refused(s.dispatch("query.draft", of=orders, sql="x", after=0), "INVALID_PARAMS")


# -- the Scratch page's text -----------------------------------------------------------------------


def test_the_scratch_page_has_a_draft_of_its_own_at_each_level(s, orders):
    assert (typed(s, "scratch")["sql"], typed(s, "scratch")["edit"]) == (None, 0)
    text = "SELECT 1;\n\nSELECT 'half"
    kept = keep(s, "scratch", text, engine="postgres", writer="a", number=1)
    assert (kept["of"], kept["draft"], kept["edit"]) == ("scratch", True, 1)
    one = typed(s, "scratch")
    assert (one["sql"], one["engine"], one["name"], one["after"]) == (text, "postgres", None, None)
    assert [row["of"] for row in drafts(s)] == ["scratch"] and typed(s, "new")["sql"] is None
    refused(s.dispatch("query.draft", of="scratch", sql="x", writer="b", number=1), "DRAFT_STALE")
    # a box with nothing in it is no draft
    assert keep(s, "scratch", " \n", engine="postgres", writer="a", number=2)["draft"] is False


@pytest.mark.parametrize("more", [{"after": 1}, {"rev": 1}, {"name": "x"}, {"description": "x"}])
def test_the_scratch_page_s_text_is_of_no_query_and_has_no_name(s, more):
    refused(s.dispatch("query.draft", of="scratch", sql="x", **more), "INVALID_PARAMS")
    assert drafts(s) == []


def test_a_save_leaves_the_scratch_page_s_text(s, orders):
    keep(s, "scratch", "SELECT 1", engine="sqlite")
    save(s, "one", "SELECT 1", after=0)
    assert typed(s, "scratch")["sql"] == "SELECT 1"
    refused(s.dispatch("query.save", name="two", sql="SELECT 2", engine="sqlite", draft="scratch"),
            "QUERY_NOT_FOUND")  # fmt: skip
    assert typed(s, "scratch")["sql"] == "SELECT 1"


def test_the_scratch_page_s_text_is_kept_without_a_password(s):
    text = f"SELECT 1;\nALTER USER scott IDENTIFIED BY {SECRET}"
    kept = but_for(s.dispatch("query.draft", of="scratch", sql=text, engine="oracle"), [2])
    assert kept["draft"] and typed(s, "scratch")["sql"] == "SELECT 1;"
    refused(s.dispatch("query.draft", of="scratch", sql=text.split("\n")[1], base=1),
            "SECRET_IN_TEXT")  # fmt: skip


def test_what_the_scratch_page_was_last_set_to_is_remembered(s):
    assert typed(s, "scratch")["run"] is None
    given = {"profile": "erp", "size": 200, "kinds": {"day": "date"}}
    assert ok(s.dispatch("query.remember", of="scratch", **given))["run"] == given
    assert typed(s, "scratch")["run"] == given
    ok(s.dispatch("query.remember", of="scratch", size=50))  # the lakes, which are no profile
    assert typed(s, "scratch")["run"] == {"profile": None, "size": 50, "kinds": {}}


# -- whose text it is ------------------------------------------------------------------------------


def test_a_text_that_comes_late_and_is_the_draft_already_is_kept(s, orders):
    keep(s, orders, "one", writer="a", number=1)
    again = keep(s, orders, "one", writer="a", number=1)  # its answer was lost: it is sent again
    assert (again["kept"], again["edit"]) == (True, 1)


@pytest.mark.parametrize("writer", ["", "w" * 101])
def test_a_writer_has_a_short_name(s, orders, writer):
    refused(
        s.dispatch("query.draft", of=orders, sql=EDIT, writer=writer, number=1), "INVALID_PARAMS"
    )


def test_a_page_s_next_text_takes_its_own_older_one_s_place(s, orders):
    keep(s, orders, "one", writer="a", number=1)
    keep(s, orders, "one two", writer="a", number=2)  # it had no answer to the first yet
    assert late(s.dispatch("query.draft", of=orders, sql="one", writer="a", number=1))["edit"] == 2
    assert typed(s, orders)["sql"] == "one two"


def test_two_pages_never_overwrite_each_other_unseen(s, orders):
    keep(s, orders, "of a", writer="a", number=1)
    said = refused(
        s.dispatch("query.draft", of=orders, sql="of b", base=0, writer="b", number=1),
        "DRAFT_STALE",
    )
    assert "of a" not in said.message and f"toft query typed {orders}" in said.hint
    refused(s.dispatch("query.draft", of=orders, sql="of nobody"), "DRAFT_STALE")
    refused(s.dispatch("query.draft", of=orders, discard=True, base=0), "DRAFT_STALE")
    assert typed(s, orders)["sql"] == "of a"
    # b has seen it, and goes over it: then a's next text is the one that is refused
    keep(s, orders, "of b", base=1, writer="b", number=2)
    refused(
        s.dispatch("query.draft", of=orders, sql="of a, more", base=1, writer="a", number=2),
        "DRAFT_STALE",
    )
    assert typed(s, orders)["sql"] == "of b"


def test_the_same_text_from_two_pages_is_no_conflict(s, orders):
    keep(s, orders, "one", writer="a", number=1)
    assert keep(s, orders, "one", writer="b", number=1)["edit"] == 1
    keep(s, orders, "one two", writer="a", number=2)


def test_a_discard_drops_it_and_no_late_text_brings_it_back(s, orders):
    keep(s, orders, writer="a", number=1)
    gone = keep(s, orders, None, discard=True, writer="a", number=3)
    assert (gone["kept"], gone["draft"], gone["edit"]) == (True, False, 2)
    late(s.dispatch("query.draft", of=orders, sql="late", writer="a", number=2))
    assert drafts(s) == []
    # its Undo sends the text again, and so may another page: nothing is there to go over
    keep(s, orders, EDIT, base=2, writer="a", number=4)
    keep(s, orders, None, discard=True, base=3)
    assert keep(s, orders, "of b", base=1, writer="b", number=1)["edit"] == 5


def test_a_discard_before_its_draft_came_makes_that_one_late(s, orders):
    assert keep(s, orders, None, discard=True, writer="a", number=2)["edit"] == 0
    late(s.dispatch("query.draft", of=orders, sql=EDIT, writer="a", number=1))
    assert drafts(s) == []


# -- a save drops it -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "told",
    [{"writer": "a", "number": 2}, {"base": 1}, {"base": 1, "writer": "b", "number": 1}],
    ids=["its writer", "made from it", "another page, made from it"],
)
def test_a_save_drops_the_draft_its_text_was_typed_in(s, orders, told):
    keep(s, orders, writer="a", number=1)
    save(s, sql=f"{EDIT} ORDER BY id", after=1, **told)
    assert drafts(s) == [] and typed(s, orders)["edit"] == 2


def test_a_save_of_the_very_text_drops_it_whoever_saves(s, orders):
    keep(s, orders, writer="a", number=1)
    save(s, sql=EDIT)
    assert drafts(s) == []


def test_a_save_of_another_text_leaves_the_draft_and_what_it_was_made_from(s, orders):
    keep(s, orders, after=1, writer="a", number=1)
    save(s, sql="SELECT 2")
    save(s, sql="SELECT 3", base=0, writer="b", number=1)
    one = typed(s, orders)
    assert (one["sql"], one["after"]) == (EDIT, 1)
    assert ok(s.dispatch("query.show", name="orders"))["latest"] == 3


def test_the_help_of_a_save_says_of_base_what_it_does(s, orders):
    """No draft stops a save, as none is lost by it: the help must not say that one does."""
    keep(s, orders, "one", writer="a", number=1)
    keep(s, orders, "two", writer="a", number=2)
    save(s, sql="SELECT 2", base=1)
    assert typed(s, orders)["sql"] == "two"
    told = {one.name: one.metadata["help"] for one in dataclasses.fields(SaveParams)}
    assert "DRAFT_STALE" not in told["base"] and "leaves one that was written since" in told["base"]


def test_what_was_typed_while_it_was_saved_stays(s, orders):
    keep(s, orders, "typed after the save was asked for", writer="a", number=3)
    save(s, sql=EDIT, after=1, writer="a", number=2)
    assert typed(s, orders)["sql"] == "typed after the save was asked for"


def test_the_very_text_sent_again_as_its_page_closed_goes_with_the_save(s, orders):
    keep(s, orders, writer="a", number=3)  # the save was sent before it, and comes after
    save(s, sql=EDIT, writer="a", number=2)
    assert drafts(s) == [] and typed(s, orders)["edit"] == 2  # so no other page's text follows it
    late(s.dispatch("query.draft", of=orders, sql="SELECT 0", writer="a", number=3))
    assert keep(s, orders, "SELECT 0", writer="a", number=4)["draft"] is True


def test_no_text_sent_before_the_save_comes_back_after_it(s, orders):
    save(s, sql=EDIT, after=1, writer="a", number=2)
    late(s.dispatch("query.draft", of=orders, sql="half of it", writer="a", number=1))
    assert drafts(s) == []


@pytest.mark.parametrize(
    "told", [{"sql": EDIT}, {"sql": "SELECT 5", "base": 1}], ids=["the very text", "made from it"]
)
def test_the_order_holds_over_a_save_from_a_terminal(s, orders, told):
    """It names no writer: who wrote last, and how far that page was, is known still."""
    keep(s, orders, writer="a", number=5)
    save(s, **told)
    save(s, sql="SELECT 6")  # and one more, with no draft there
    late(s.dispatch("query.draft", of=orders, sql="half of it", writer="a", number=4))
    late(s.dispatch("query.draft", of=orders, sql=EDIT, writer="a", number=5))
    assert drafts(s) == []
    assert keep(s, orders, "typed since", writer="a", number=6)["draft"] is True


def test_the_order_holds_over_a_discard_from_a_terminal(s, orders):
    keep(s, orders, writer="a", number=5)
    keep(s, orders, None, discard=True, base=1)
    late(s.dispatch("query.draft", of=orders, sql="half of it", writer="a", number=4))
    assert drafts(s) == []


def test_a_text_from_a_terminal_is_nobody_s_so_a_page_does_not_go_over_it_unseen(s, orders):
    keep(s, orders, "of a", writer="a", number=1)
    keep(s, orders, "of a terminal", base=1)
    refused(
        s.dispatch("query.draft", of=orders, sql="of a, more", base=1, writer="a", number=2),
        "DRAFT_STALE",
    )
    assert typed(s, orders)["sql"] == "of a terminal"


def test_a_save_from_a_terminal_leaves_no_row_for_a_query_that_had_no_draft(s, orders):
    save(s, sql="SELECT 2")
    with QueryCatalog.for_tenant(s.context) as catalog:
        assert catalog.query("SELECT * FROM drafts") == []


def test_the_first_save_drops_the_new_query_s_draft_and_no_other_does(s, orders):
    keep(s, "new", EDIT, name="returns", engine="sqlite", writer="a", number=1)
    keep(s, orders)
    save(s, "other", "SELECT 7")
    assert {row["of"] for row in drafts(s)} == {"new", orders}
    save(s, "returns", EDIT, after=0, draft="new", writer="a", number=2)
    assert {row["of"] for row in drafts(s)} == {orders}
    assert typed(s, ok(s.dispatch("query.show", name="returns"))["id"])["sql"] is None


NEW_TEXT = {"of": "new", "name": "returns", "engine": "sqlite", "writer": "a"}


def test_what_was_saved_is_no_draft_when_it_comes_once_more_after_the_save(s):
    """A page that closes as it saves sends its text again: as a later one, which may come last."""
    keep(s, sql=EDIT, number=1, **NEW_TEXT)
    id_ = save(s, "returns", EDIT, after=0, draft="new", writer="a", number=2)["id"]
    closing = keep(s, sql=EDIT, description="", number=3, **{**NEW_TEXT, "name": " returns "})
    assert (closing["kept"], closing["draft"]) == (True, False)
    assert drafts(s) == []
    # so the next new query begins empty, and saves
    assert typed(s, "new")["sql"] is None
    save(s, "other", "SELECT 7", after=0, draft="new", writer="a", number=4)
    # an Undo of the first save archives the query, and then this text is the draft again
    status(s, id_, "archived")
    assert keep(s, sql=EDIT, number=5, **NEW_TEXT)["draft"] is True


def test_it_is_none_too_when_it_is_saved_as_its_name_is_looked_up(s, monkeypatch):
    save(s, "other", EDIT)  # it holds the same text, so names are looked up
    act_before(
        monkeypatch,
        NamedArtifacts,
        "active",
        lambda: act_before(
            monkeypatch,
            QueryCatalog,
            "transaction",
            lambda: save(s, "returns", EDIT, after=0, draft="new", writer="a", number=1),
        ),
    )
    assert keep(s, sql=EDIT, number=2, **NEW_TEXT)["draft"] is False
    assert drafts(s) == []


@pytest.mark.parametrize(
    "more",
    [
        {"name": "other"},
        {"name": "no name of a query: \\"},
        {"name": None},
        {"engine": "oracle"},
        {"description": "What came back."},
        {"sql": f"{EDIT} LIMIT 5"},
    ],
)
def test_a_new_query_that_says_more_than_the_saved_one_is_a_draft(s, more):
    save(s, "returns", EDIT)
    save(s, "other", "SELECT 7")
    assert keep(s, **{**NEW_TEXT, "sql": EDIT, "number": 1, **more})["draft"] is True


@pytest.mark.parametrize(
    ("sql", "more", "code"),
    [
        ("SELECT 5", {"after": 1}, "QUERY_CHANGED"),
        ("SELECT 'x", {}, "SQL_UNREADABLE"),
        ("SELECT 5", {"engine": "oracle"}, "ENGINE_MISMATCH"),
        ("SELECT 5", {"dry_run": True}, None),
    ],
)
def test_a_save_that_keeps_nothing_leaves_the_draft(s, orders, sql, more, code):
    save(s, sql="SELECT 2")
    keep(s, orders, writer="a", number=1)
    params = {"engine": "sqlite", "writer": "a", "number": 2, **more}
    result = s.dispatch("query.save", name="orders", sql=sql, **params)
    if code is None:
        ok(result)
    else:
        refused(result, code)
    assert typed(s, orders)["sql"] == EDIT


def test_the_draft_goes_in_the_transaction_that_makes_the_revision(s, orders, monkeypatch):
    """A crash between the two would leave a draft of what is saved, or lose what was typed."""
    keep(s, orders, writer="a", number=1)

    def dies(*_):
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "locked")

    with monkeypatch.context() as patch:
        patch.setattr(saving, "saved_as", dies)
        result = s.dispatch(
            "query.save", name="orders", sql=EDIT, engine="sqlite", writer="a", number=2
        )
    refused(result, "CATALOG_BUSY")
    assert ok(s.dispatch("query.show", name="orders"))["latest"] == 1
    assert typed(s, orders)["sql"] == EDIT


# -- a credential ----------------------------------------------------------------------------------

SECRET = "tr0ub4dor-9f"
# more than a page of SQLite's, so that a shorter text leaves pages free
LONG = "\n".join(f"  column_{n} AS halibut_{n}," for n in range(400))


def held(text: str = SECRET) -> list[str]:
    """The files under TOFT_HOME that hold the text, SQLite's logs and free pages, run history and
    toft's log too. A lock's file is empty, and Windows lets nobody read one that is held."""
    files = (p for p in sorted(toft_home().rglob("*")) if p.is_file())
    found = [p for p in files if p.suffix != ".lock"]
    return [str(p) for p in found if text.encode() in p.read_bytes()]


@pytest.mark.parametrize(
    "sql",
    [
        f"SELECT 1 -- sqlplus scott/{SECRET}@db7",
        f"SELECT 'password={SECRET}'",
        f"SELECT 'password={SECRET}",  # the string is not ended yet
        f"SELECT 1 /* postgres://scott:{SECRET}@db7/sales",
        f"SELECT 1 /* sqlplus scott/{SECRET}@db7",
        f"ALTER USER scott IDENTIFIED BY {SECRET.replace('-', '_')}",
        f'ALTER USER scott IDENTIFIED BY "{SECRET}',
        f"ALTER USER scott PASSWORD '{SECRET}",
    ],
)
@pytest.mark.parametrize("engine", ["oracle", "postgres", "sqlite"])
def test_a_text_with_a_credential_is_not_kept_nor_told(s, caplog, capfd, sql, engine):
    of = save(s, engine=engine, sql="SELECT 1 AS one FROM t")["id"]
    for target, more in ((of, {}), ("new", {"engine": engine})):
        e = refused(s.dispatch("query.draft", of=target, sql=sql, **more), "SECRET_IN_TEXT")
        assert "not kept" in e.message and SECRET not in e.message + (e.hint or "")
    assert drafts(s) == [] and held() == []
    out, err = capfd.readouterr()
    assert SECRET not in out + err + caplog.text


def test_the_sql_is_read_as_the_query_s_own_engine_reads_it(s):
    of = save(s, engine="postgres", sql="SELECT 1 AS one FROM t")["id"]
    sql = f"ALTER USER scott PASSWORD $${SECRET}$$"
    refused(s.dispatch("query.draft", of=of, sql=sql), "SECRET_IN_TEXT")
    refused(s.dispatch("query.draft", of="new", sql=sql, engine="postgres"), "SECRET_IN_TEXT")


def but_for(result, lines: Sequence[int] = (), texts: Sequence[str] = ()) -> dict[str, Any]:
    """The report of a text that was kept without what holds a credential, which is said."""
    assert result.ok, result.errors
    assert [w.code for w in result.warnings] == ["SECRET_IN_TEXT"]
    assert result.report["left_out"] == {"lines": list(lines), "texts": list(texts)}
    assert SECRET not in str(result)
    return dict(result.report)


PROSE = [
    f"login of the db: password={SECRET}",
    f"pwd: {SECRET}",
    f"token={SECRET}",
    f"postgres://scott:{SECRET}@db7/sales",
    f"host=db7 user=scott password={SECRET[:5]}",
]


def free_texts(params: type[Params]) -> list[str]:
    """The params a caller can put any text in: a new one is asked too."""
    hints = get_type_hints(params)
    return [name for name, hint in hints.items() if hint is str or str in get_args(hint)]


@pytest.mark.parametrize("text", PROSE)
@pytest.mark.parametrize("field", free_texts(DraftParams))
def test_no_text_of_a_draft_holds_a_credential(s, orders, field, text):
    given = {"of": "new", "sql": "SELECT 1", "writer": "a", "number": 1}
    given[field] = f"SELECT 'password={SECRET}'" if field == "sql" else text
    result = s.dispatch("query.draft", **given)
    assert SECRET not in str(result) and held() == []
    if field in ("name", "description"):
        but_for(result, texts=[field])
        assert typed(s, "new")[field] is None
    else:
        assert not result.ok and drafts(s) == []


@pytest.mark.parametrize("text", PROSE)
def test_a_draft_leaves_out_the_description_that_a_save_refuses(s, text):
    more = {"sql": "SELECT 1", "engine": "sqlite", "description": text}
    refused(s.dispatch("query.save", name="orders", **more), "SECRET_IN_TEXT")
    sent = {"of": "new", "writer": "a", "number": 1}
    but_for(s.dispatch("query.draft", **sent, **more), texts=["description"])
    more |= {"sql": "", "description": "password: see the vault"}
    assert keep(s, "new", writer="a", number=2, **more)["left_out"] is None


@pytest.mark.parametrize("text", PROSE)
def test_no_name_that_is_remembered_holds_a_credential(s, orders, text):
    for given in ({"kinds": {"day": "date", text: "text"}}, {"profile": text}):
        result = s.dispatch("query.remember", of=orders, **given)
        assert not result.ok and SECRET not in str(result.errors)
    assert typed(s, orders)["run"] is None and held() == []


GOOD = [f"-- line {n}" for n in range(1, 41)]


def test_a_credential_that_is_typed_slowly_costs_its_own_line_alone(s, orders):
    """What is kept in a pause is the half of a password, which nothing gives away yet."""
    text = "\n".join([*GOOD, "SELECT 1"])
    keep(s, orders, text, writer="a", number=1)
    half = "\n".join([*GOOD[:20], f"-- postgres://bob:{SECRET[:6]}", *GOOD[20:], "SELECT 1"])
    keep(s, orders, half, writer="a", number=2)
    assert held(SECRET[:6]) != []
    whole = half.replace(SECRET[:6], f"{SECRET}@db.corp/sales")
    result = s.dispatch("query.draft", of=orders, sql=whole, writer="a", number=3)
    said = but_for(result, lines=[21])
    assert (said["kept"], said["draft"]) == (True, True)
    assert "line 21 holds what looks like a password" in result.warnings[0].message
    assert typed(s, orders)["sql"] == text and held(SECRET[:6]) == []
    # it stays so while the line is there, and is whole again without it
    more = f"{whole} AS one"
    for _ in range(2):  # and once more, as a closing page sends what may have come already
        but_for(s.dispatch("query.draft", of=orders, sql=more, writer="a", number=4), lines=[21])
    assert typed(s, orders)["sql"] == f"{text} AS one"
    assert keep(s, orders, text, writer="a", number=5)["left_out"] is None


KEY = ["-----BEGIN PRIVATE KEY-----", "MIIEvgIBADANBg", SECRET, "-----END PRIVATE KEY-----"]


@pytest.mark.parametrize(
    ("secret", "lines"),
    [
        ([f"ALTER USER scott IDENTIFIED BY {SECRET.replace('-', '_')};"], [1]),
        (["ALTER USER scott IDENTIFIED", "BY", f'"{SECRET}"', ";"], [3]),
        (["ALTER USER scott PASSWORD", f"'{SECRET}'"], [2]),
        ([f"SELECT 'password={SECRET}'", f"-- sqlplus scott/{SECRET}@db7"], [1, 2]),
        # its quote is not closed yet: what is typed below it is read as part of it
        ([f'ALTER USER scott IDENTIFIED BY "{SECRET}', "FROM b"], [1]),
        (['ALTER USER scott IDENTIFIED BY "', SECRET, "FROM b"], [1, 2]),
        ([f"SELECT 'a, password={SECRET}", "b'"], [1]),
        # without the first line the second one's would be in no string any more
        ([f"SELECT 'a, password={SECRET}", f"b', 'password={SECRET}'"], [1, 2]),
        (KEY, [1, 2, 3, 4]),
        # a comment's marks are no part of a key: its lines go to its end, or to the text's
        ([f"-- {line}" for line in KEY], [1, 2, 3, 4]),
    ],
)
def test_every_line_that_a_credential_stands_on_is_left_out(s, orders, secret, lines):
    text = ["SELECT a", "FROM b", *secret, "ORDER BY c"]
    at = [n + 2 for n in lines]
    result = s.dispatch("query.draft", of=orders, sql="\n".join(text), writer="a", number=1)
    but_for(result, lines=at)
    kept = [line for n, line in enumerate(text, 1) if n not in at]
    assert typed(s, orders)["sql"] == "\n".join(kept) and held() == []


@pytest.mark.parametrize("line", ["-- -----BEGIN " + "PRIVATE KEY-----", "'password=halibut-8y',"])
def test_a_long_text_of_nothing_but_credentials_is_read_in_a_moment(line):
    text = f"{line}\n" * (400_000 // len(line))
    started = time.perf_counter()
    assert len(credential_lines(text, "postgres")) >= text.count("\n")
    assert time.perf_counter() - started < 5


def test_a_key_with_no_end_yet_leaves_out_all_that_follows(s, orders):
    text = "\n".join(["SELECT 1", *(f"-- {line}" for line in KEY[:3]), "-- and more"])
    result = s.dispatch("query.draft", of=orders, sql=text)
    but_for(result, lines=[2, 3, 4, 5])
    assert typed(s, orders)["sql"] == "SELECT 1" and held() == []


def test_what_is_said_beside_the_sql_is_left_out_whole(s):
    new = {"of": "new", "sql": "SELECT 1", "writer": "a"}
    told = {"name": "orders", "description": f"the db: password={SECRET}"}
    result = s.dispatch("query.draft", **new, **told, number=1)
    but_for(result, texts=["description"])
    assert "the description holds" in result.warnings[0].message
    one = typed(s, "new")
    assert (one["sql"], one["name"], one["description"]) == ("SELECT 1", "orders", None)
    sql = f"SELECT 1\n-- postgres://scott:{SECRET}@db7"
    result = s.dispatch("query.draft", **{**new, "sql": sql}, **told, number=2)
    but_for(result, lines=[2], texts=["description"])
    assert "line 2 and the description hold" in result.warnings[0].message and held() == []


def test_the_name_of_a_new_query_stays_when_its_sql_is_one_such_line(s):
    new = {"of": "new", "name": "orders", "writer": "a"}
    keep(s, sql=f"SELECT 'postgres://scott:{SECRET}", number=1, **new)
    whole = f"SELECT 'postgres://scott:{SECRET}@db7'"
    but_for(s.dispatch("query.draft", sql=whole, number=2, **new), lines=[1])
    one = typed(s, "new")
    assert (one["sql"], one["name"]) == ("", "orders") and held() == []
    # it came whole into a line that was kept: that line has more than a name alone
    keep(s, sql="SELECT 'the db', 1", number=3, **new)
    pasted = f"SELECT 'the db postgres://scott:{SECRET}@db7', 1"
    refused(s.dispatch("query.draft", sql=pasted, number=4, **new), "SECRET_IN_TEXT")
    assert typed(s, "new")["sql"] == "SELECT 'the db', 1" and held() == []


def test_a_text_that_is_what_is_saved_but_for_its_credential_is_no_draft(s, orders):
    sql = f"-- postgres://scott:{SECRET}@db7\n{ORDERS}"
    result = s.dispatch("query.draft", of=orders, sql=sql)
    assert but_for(result, lines=[1])["draft"] is False


def test_one_whose_rest_holds_a_credential_too_is_dropped_whole(s, orders):
    """Its second line is in the comment that the first one opens, and a string without it."""
    text = f"/* postgres://scott:{SECRET}@db7/sales\n'scott/{SECRET}@db7' */ SELECT 1"
    assert credential_lines(text, "sqlite") == [1]
    keep(s, orders, text.replace("@db7/sales", ""), writer="a", number=1)
    e = refused(
        s.dispatch("query.draft", of=orders, sql=text, writer="a", number=2), "SECRET_IN_TEXT"
    )
    assert "thrown away" in e.message and drafts(s) == [] and held() == []


def test_a_draft_with_the_beginning_of_the_credential_goes_with_it(s, orders):
    """Nothing is left of a text of that line alone."""
    begun = f"-- postgres://scott:{SECRET}"
    keep(s, orders, begun, writer="a", number=1)  # nothing says yet that it is a password
    whole = f"{begun}@db7/sales\n"
    e = refused(
        s.dispatch("query.draft", of=orders, sql=whole, writer="a", number=2), "SECRET_IN_TEXT"
    )
    assert "thrown away" in e.message
    assert drafts(s) == [] and held() == []
    late(s.dispatch("query.draft", of=orders, sql=begun, writer="a", number=1))
    keep(s, orders, writer="a", number=3)


def test_the_beginning_goes_from_the_log_as_well_while_another_has_the_catalog_open(s, orders):
    with QueryCatalog.for_tenant(s.context) as other:  # so SQLite empties no log as it closes
        assert other.drafts() == []
        begun = f"-- postgres://scott:{SECRET}"
        keep(s, orders, begun, writer="a", number=1)
        assert held() != []  # so that this looks where it is
        whole = f"{begun}@db7/sales\nSELECT 1"
        but_for(s.dispatch("query.draft", of=orders, sql=whole, writer="a", number=2), lines=[1])
        assert held() == []


@pytest.mark.parametrize("open_elsewhere", [False, True])
def test_a_long_text_that_was_refused_is_in_no_file(s, orders, caplog, open_elsewhere):
    """In no row, no free page and no log: neither what was refused, nor the half kept before."""
    begun = f"SELECT\n{LONG}\n-- postgres://scott:{SECRET}"
    with QueryCatalog.for_tenant(s.context) if open_elsewhere else nullcontext():
        for of, more in ((orders, {}), ("new", {"name": "n", "description": f"password={SECRET}"})):
            if of == orders:
                keep(s, of, f"{begun}\n{LONG}", writer="a", number=1)
                assert held() != []  # so that this looks where it is
            whole = f"{begun}@db7/sales\n{LONG}"
            result = s.dispatch("query.draft", of=of, sql=whole, writer="a", number=2, **more)
            assert SECRET not in str(result) + caplog.text
            assert held() == []
        result = s.dispatch("query.save", name="next", sql=whole, engine="sqlite")
        assert not result.ok and SECRET not in str(result) + caplog.text
        assert held() == []


@pytest.mark.parametrize("how", ["discarded", "saved as another text", "written over"])
def test_a_long_draft_that_is_gone_is_in_no_file(s, orders, how):
    """A few letters of what was typed are not to be found once it is thrown away."""
    keep(s, orders, f"SELECT\n{LONG}\n1", writer="a", number=1)
    assert held("halibut_399") != []
    if how == "discarded":
        keep(s, orders, None, discard=True, writer="a", number=2)
    elif how == "written over":
        keep(s, orders, "SELECT 1", writer="a", number=2)
    else:
        save(s, sql="SELECT 1", writer="a", number=2)
    assert held("halibut_") == []


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (f"SELECT '{SECRET}@db7/sales'", f"SELECT 'postgres://scott:{SECRET}@db7/sales'"),
        (f"SELECT 'postgres://scott:{SECRET}'", f"SELECT 'postgres://scott:{SECRET}@db7/sales'"),
    ],
)
def test_a_line_that_had_the_password_already_goes_whichever_end_came_last(
    s, orders, before, after
):
    keep(s, orders, before, writer="a", number=1)
    e = refused(
        s.dispatch("query.draft", of=orders, sql=after, writer="a", number=2), "SECRET_IN_TEXT"
    )
    assert "thrown away" in e.message and drafts(s) == [] and held() == []


def test_a_line_that_it_was_pasted_into_whole_stays_as_it_was_kept(s, orders):
    """There is no other line: without this one nothing would be left of the text."""
    keep(s, orders, writer="a", number=1)
    pasted = EDIT.replace(" FROM", f", 'postgres://scott:{SECRET}@db7/sales' FROM")
    e = refused(
        s.dispatch("query.draft", of=orders, sql=pasted, writer="a", number=2), "SECRET_IN_TEXT"
    )
    assert "thrown away" not in e.message
    assert typed(s, orders)["sql"] == EDIT and held() == []


def test_another_page_s_draft_stays_whatever_this_one_holds(s, orders):
    keep(s, orders, writer="a", number=1)
    text = f"-- postgres://scott:{SECRET}@db7/sales"
    refused(
        s.dispatch("query.draft", of=orders, sql=text, base=0, writer="b", number=1), "DRAFT_STALE"
    )
    assert typed(s, orders)["sql"] == EDIT


# -- what becomes of the query ---------------------------------------------------------------------


def status(s, id_: str, to: str) -> None:
    ok(s.dispatch("artifacts.set_status", id=id_, status=to))


def test_a_rename_and_an_archived_query_keep_the_draft(s, orders):
    keep(s, orders, writer="a", number=1)
    ok(s.dispatch("query.rename", name="orders", to="orders.old"))
    assert typed(s, orders)["name"] == "orders.old"
    status(s, orders, "archived")
    assert [(row["name"], row["status"]) for row in drafts(s)] == [("orders.old", "archived")]
    keep(s, orders, f"{EDIT} -- more", writer="a", number=2)  # its page is still open
    save(s, "orders.old", "SELECT 9")  # another query has the name now
    assert typed(s, orders)["sql"] == f"{EDIT} -- more"


def test_a_name_can_be_drafted_for_the_new_query_that_is_taken(s, orders):
    keep(s, "new", "SELECT 1", name="orders", engine="sqlite")
    assert typed(s, "new")["name"] == "orders"


@pytest.fixture
def replaced(s, orders) -> str:
    """The id of `orders`, with a draft, which was archived since: another query has the name."""
    keep(s, orders, after=1, writer="a", number=1)
    status(s, orders, "archived")
    assert save(s, sql="SELECT 'theirs'")["id"] != orders
    return orders


@pytest.mark.parametrize("more", [{}, {"after": 1}, {"dry_run": True}])
def test_a_save_goes_into_no_other_query_that_has_the_name_now(s, replaced, more):
    told = {"sql": EDIT, "engine": "sqlite", "of": replaced, "writer": "a", "number": 2, **more}
    e = refused(s.dispatch("query.save", name="orders", **told), "QUERY_REPLACED")
    assert "toft query typed" in e.hint and replaced not in e.message + e.hint
    theirs = ok(s.dispatch("query.show", name="orders"))
    assert (theirs["sql"], theirs["latest"]) == ("SELECT 'theirs'", 1)
    assert typed(s, replaced)["sql"] == EDIT  # it is there to be saved under another name


def test_it_goes_into_none_that_takes_the_name_as_it_is_saved(s, orders, monkeypatch):
    other: list[str] = []

    def replace() -> None:  # after the look at the name, and before the save takes its lock
        status(s, orders, "archived")
        other.append(save(s, sql="SELECT 'theirs'")["id"])

    act_before(monkeypatch, NamedArtifacts, "for_save", replace)
    told = {"sql": EDIT, "engine": "sqlite", "after": 1, "of": orders}
    refused(s.dispatch("query.save", name="orders", **told), "QUERY_REPLACED")
    theirs = ok(s.dispatch("query.show", name="orders"))
    assert (theirs["id"], theirs["latest"]) == (other[0], 1)


def test_a_save_of_the_query_it_names_goes_on_and_one_that_was_renamed_is_not_found(s, orders):
    assert save(s, sql=EDIT, of=orders)["rev"] == 2
    ok(s.dispatch("query.rename", name="orders", to="orders.old"))
    told = {"sql": "SELECT 3", "engine": "sqlite", "of": orders}
    refused(s.dispatch("query.save", name="orders", **told), "QUERY_NOT_FOUND")
    assert names(s.dispatch("query.list")) == ["orders.old"]


def test_a_draft_is_saved_as_another_query_and_goes_with_that(s, replaced):
    told = {"after": 0, "draft": replaced, "writer": "a", "number": 2}
    made = save(s, "orders.mine", EDIT, **told)
    assert made["id"] != replaced and drafts(s) == []
    late(s.dispatch("query.draft", of=replaced, sql="half", writer="a", number=1))


def test_a_draft_that_is_none_is_refused_before_a_name_is_taken(s, orders):
    for draft in ("orders", "scott/tiger@db"):
        told = {"sql": EDIT, "engine": "sqlite", "draft": draft}
        e = refused(s.dispatch("query.save", name="next", **told), "QUERY_NOT_FOUND")
        assert draft not in e.message
    assert names(s.dispatch("query.list")) == ["orders"]


# -- what its runs were last given -----------------------------------------------------------------


def test_what_a_run_is_given_is_kept_with_the_query_and_makes_no_revision(s, orders):
    assert typed(s, orders)["run"] is None
    before = runs(s)
    given = {"profile": "sales_ro", "size": 500, "kinds": {"region": "text", "day": "date"}}
    kept = {"of": orders, "run": given, "kept": [], "not_kept": {}}
    assert ok(s.dispatch("query.remember", of=orders, **given)) == kept
    assert runs(s) == before
    ok(s.dispatch("query.rename", name="orders", to="orders.2"))
    save(s, "orders.2", "SELECT 2")
    one = typed(s, orders)
    assert (one["run"], one["sql"], one["edit"]) == (given, None, 0)
    shown = ok(s.dispatch("query.show", name="orders.2"))
    assert shown["count"] == 2
    ok(s.dispatch("query.remember", of=orders, size=50))  # all of it, each time
    assert typed(s, orders)["run"] == {"profile": None, "size": 50, "kinds": {}}


@pytest.mark.parametrize(
    "given",
    [
        {"of": "new", "size": 50},
        {"size": 0},
        {"profile": "no name\n"},
        {"kinds": {"day": "null"}},  # that is a value
        {"kinds": {"day": SECRET}},
        {"kinds": {"d" * 201: "text"}},
        {"kinds": {f"d{n}": "text" for n in range(1001)}},
    ],
)
def test_nothing_else_is_remembered(s, orders, given):
    result = s.dispatch("query.remember", **{"of": orders, **given})
    assert not result.ok and SECRET not in str(result.errors)
    assert typed(s, orders)["run"] is None
