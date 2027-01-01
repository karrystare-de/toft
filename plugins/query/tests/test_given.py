"""What was typed for a query's binds last: the console keeps it for the query alone, so its page
has it again. Never for a bind that is secret, never where anything else of toft keeps or shows
what happened, and gone from the file itself once it is forgotten."""

from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.tenant import toft_home
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.runs.catalog import RunCatalog
from toft.session import Session
from toft.testing import MemorySecrets, add_profile, inline_session, read_all

from .conftest import MODULES, binds_before, ok, refused, save

# small letters past f: no id, digest or time can hold one by chance
VALUE, OTHER, SECRET = "kept-of-my-shop", "other-of-my-shop", "hunts-with-owls-77"
SQL = "SELECT id FROM orders WHERE region = :region AND day >= :day"


@pytest.fixture
def orders(s) -> str:
    return str(save(s, sql=SQL)["id"])


def remember(s: Session, of: str, **values: Any) -> dict[str, Any]:
    return ok(s.dispatch("query.remember", of=of, values=values))


def given(s: Session, name: str = "orders") -> dict[str, Any]:
    return dict(ok(s.dispatch("query.show", name=name))["values"])


def catalog(level: str = "t") -> Path:
    return toft_home() / "tenants" / level / "catalogs" / "query.sqlite"


def holding(text: str) -> list[str]:
    """The files under TOFT_HOME that hold `text`, those beside a catalog too."""
    found = read_all(toft_home())
    return sorted(path.name for path, held in found.items() if text.encode() in held)


# -- kept, for the query alone -------------------------------------------------------------------


def test_the_values_typed_last_are_the_query_s(s, orders):
    assert given(s) == {}
    told = remember(s, orders, region=VALUE, day="2026-07-01")
    assert (told["kept"], told["not_kept"]) == (["region", "day"], {})
    assert given(s) == {"region": VALUE, "day": "2026-07-01"}
    remember(s, orders, region=OTHER)  # all of them, each time
    assert given(s) == {"region": OTHER}


@pytest.mark.parametrize("value", ["", "  a b ", "Đối soát", 0, 12.5, 2**70, True, False, None])
def test_a_value_comes_back_as_it_was_typed(s, orders, value):
    remember(s, orders, region=value)
    got = given(s)["region"]
    assert got == value and type(got) is type(value)


def test_a_value_that_no_bind_takes_is_refused_without_a_word_of_it(s, orders):
    for value in ([VALUE], {"a": VALUE}):
        result = s.dispatch("query.remember", of=orders, values={"region": value})
        assert not result.ok and VALUE not in str(result.errors)
    assert given(s) == {}


def test_a_bind_s_name_is_read_as_its_engine_reads_it(s):
    of = save(s, "ora", "SELECT :Region FROM dual", engine="oracle")["id"]
    assert remember(s, of, REGION=VALUE)["kept"] == ["Region"]
    assert given(s, "ora") == {"Region": VALUE}


def test_a_value_for_no_bind_of_the_saved_sql_is_not_kept(s, orders):
    """The page runs an edited text too, whose binds the query does not have."""
    told = remember(s, orders, region=VALUE, edited=OTHER)
    assert (told["kept"], told["not_kept"]) == (["region"], {})
    assert holding(OTHER) == []


def test_scratch_and_a_query_that_is_not_there_keep_no_value(s, orders):
    told = ok(s.dispatch("query.remember", of="scratch", size=50, values={"region": VALUE}))
    assert (told["kept"], told["not_kept"]) == ([], {})
    refused(s.dispatch("query.remember", of="new", values={"region": VALUE}), "QUERY_NOT_FOUND")
    refused(s.dispatch("query.remember", of=VALUE, values={"a": OTHER}), "QUERY_NOT_FOUND")
    assert holding(VALUE) == holding(OTHER) == []


def test_a_long_value_is_not_kept_rather_than_cut(s, orders):
    told = remember(s, orders, region="é" * 2000, day="x" * 4001)
    assert (told["kept"], told["not_kept"]) == (["region"], {"day": "too_long"})
    assert given(s) == {"region": "é" * 2000}


def test_a_value_that_is_not_kept_takes_the_one_of_before_with_it(s, orders):
    """Or the page would offer an older one as the last."""
    remember(s, orders, region=VALUE)
    remember(s, orders, region="x" * 4001)
    assert given(s) == {} and holding(VALUE) == []


# -- never a secret ------------------------------------------------------------------------------


def test_a_bind_that_is_named_like_a_secret_is_one(s):
    of = save(s, sql="SELECT :region, :api_key, :password")["id"]
    told = remember(s, of, region=VALUE, api_key=SECRET, password=SECRET)
    assert told["not_kept"] == {"api_key": "secret", "password": "secret"}
    shown = ok(s.dispatch("query.show", name="orders"))
    assert (shown["secret_binds"], shown["values"]) == (["api_key", "password"], {"region": VALUE})
    assert holding(SECRET) == []


def test_a_bind_is_secret_once_it_is_marked_so(s, orders):
    made = save(s, sql=SQL, secret=["region"])
    assert made["secret_binds"] == ["region"]
    assert ok(s.dispatch("query.show", name="orders"))["secret_binds"] == ["region"]
    told = remember(s, orders, region=SECRET, day=VALUE)
    assert told["not_kept"] == {"region": "secret"}
    assert given(s) == {"day": VALUE} and holding(SECRET) == []


def test_the_value_of_a_bind_that_becomes_secret_is_gone_from_the_file(s, orders):
    remember(s, orders, region=SECRET, day=VALUE)
    assert holding(SECRET) == ["query.sqlite"]
    save(s, sql=SQL, secret=["region"])  # the same text: no new revision
    assert given(s) == {"day": VALUE} and holding(SECRET) == []
    save(s, sql=SQL, secret=[])
    assert given(s) == {"day": VALUE}  # it does not come back


def test_a_mark_stays_with_its_name_through_each_later_save(s, orders):
    save(s, sql=SQL, secret=["region"])
    save(s, sql="SELECT :day")
    assert ok(s.dispatch("query.show", name="orders"))["secret_binds"] == []
    save(s, sql=f"{SQL} -- again")  # whoever wrote the bind again forgot that it was secret
    told = remember(s, orders, region=SECRET)
    assert told["not_kept"] == {"region": "secret"} and holding(SECRET) == []


def test_a_bind_that_the_sql_lost_loses_its_value_and_a_renamed_one_has_none(s, orders):
    remember(s, orders, region=VALUE, day=OTHER)
    save(s, sql=SQL.replace(":region", ":area"))
    assert given(s) == {"day": OTHER} and holding(VALUE) == []
    save(s, sql=SQL)  # the first revision is the latest again
    assert given(s) == {"day": OTHER}


def test_a_secret_bind_that_is_none_of_the_sql_s_is_refused_by_its_place(s):
    e = refused(
        s.dispatch("query.save", name="a", sql=SQL, engine="sqlite", secret=["day", SECRET]),
        "INVALID_PARAMS",
    )
    assert "`secret` 2" in e.message and SECRET not in f"{e.message} {e.hint}"
    assert holding(SECRET) == []


def test_a_value_that_looks_like_a_secret_is_not_kept(s, orders):
    told = remember(s, orders, region=f"postgres://bob:{SECRET}@db/app", day=f"password={SECRET}")
    assert told["not_kept"] == {"region": "looks_secret", "day": "looks_secret"}
    assert holding(SECRET) == []


def test_a_value_that_holds_a_secret_of_the_vault_is_not_kept():
    with inline_session(modules=MODULES) as s:
        add_profile(s, "erp", "oracle", secret=SECRET)
        of = save(s, sql=SQL)["id"]
        told = remember(s, of, region=f"x{SECRET}x", day=VALUE)
        assert told["not_kept"] == {"region": "in_vault"} and given(s) == {"day": VALUE}
    assert holding(SECRET) == []


def test_no_text_is_kept_when_the_vault_can_t_be_asked(monkeypatch):
    with inline_session(modules=MODULES) as s:
        add_profile(s, "erp", "oracle", secret=SECRET)
        of = save(s, sql=SQL)["id"]

        def locked(self: MemorySecrets, service: str, key: str) -> str | None:
            raise RuntimeError("the keyring is locked")

        monkeypatch.setattr(MemorySecrets, "get", locked)
        told = remember(s, of, region=SECRET, day=None)
        assert told["not_kept"] == {"region": "vault_untold"} and given(s) == {"day": None}
    assert holding(SECRET) == []


# -- nowhere else --------------------------------------------------------------------------------


def test_what_was_typed_is_in_no_run_no_log_no_message_and_no_other_result(
    s, orders, caplog, capfd
):
    caplog.set_level(logging.DEBUG)
    told = [s.dispatch("query.remember", of=orders, values={"region": VALUE, "day": OTHER})]
    told += [s.dispatch("query.remember", of=orders, values={"region": [VALUE], VALUE: 1})]
    for name, params in (
        ("query.list", {"wide": True}), ("query.search", {"text": "orders"}),
        ("query.search", {"text": VALUE}), ("query.typed", {"of": orders}), ("query.drafts", {}),
        ("query.text", {"name": "orders"}), ("query.diff", {"name": "orders", "a": 1, "b": 1}),
        ("query.doctor", {}), ("query.reads", {"table": "sales.orders"}),
        ("query.save", {"name": "orders", "sql": f"{SQL} -- 2", "engine": "sqlite"}),
        ("query.rename", {"name": "orders", "to": "orders.2"}),
        ("artifacts.get", {"id": orders}), ("artifacts.find", {"type": "query"}),
        ("runs.list", {"wide": True}), ("query.forget", {"name": "orders.2"}),
    ):  # fmt: skip
        told.append(s.dispatch(name, **params))
    said = json.dumps([one.to_dict() for one in told], default=str)
    with RunCatalog.for_tenant(s.context) as runs:
        rows = runs.query("SELECT * FROM runs") + runs.query("SELECT * FROM logs")
    out = capfd.readouterr()
    for text in (said, json.dumps(rows, default=str), caplog.text, out.out, out.err):
        assert VALUE not in text and OTHER not in text
    assert holding(VALUE) == holding(OTHER) == []


def test_the_query_s_own_catalog_alone_has_it(s, orders):
    remember(s, orders, region=VALUE)
    ok(s.dispatch("query.show", name="orders"))  # its run is in history, without what it told
    assert holding(VALUE) == ["query.sqlite"]


def test_a_tenant_sees_nothing_of_what_was_typed_in_personal(s, personal):
    remember(personal, save(personal, sql=SQL)["id"], region=VALUE)
    shown = ok(s.dispatch("query.show", name="personal:orders"))
    assert shown["values"] == {} and VALUE not in json.dumps(shown)
    assert VALUE not in json.dumps(ok(s.personal.dispatch("query.show", name="orders")))
    assert given(personal) == {"region": VALUE}


class Ask(Handler):
    """Another module that reads all it can of a query."""

    name = "asker.ask"
    module = "asker"
    safety_tier = "S0"
    params_cls = Params

    def on_handle(self, request: Request[Params]) -> Outcome:
        shown = self.context.read("query.show", name="orders").report
        every = self.context.read("query.overview").report["queries"]
        return Outcome(report={"show": dict(shown), "overview": every})


def test_another_module_that_reads_a_query_gets_no_value():
    """It may put what it got where a value may not be."""
    asker = ModuleSpec("asker", ModuleConfig, (Ask,))
    with inline_session(modules=(*MODULES, asker)) as s:
        remember(s, save(s, sql=SQL)["id"], region=VALUE)
        told = ok(s.dispatch("asker.ask"))
        assert told["show"]["values"] == told["overview"][0]["values"] == {}
        assert VALUE not in json.dumps(told)
        brief = ok(s.dispatch("query.show", name="orders", brief=True))
        assert VALUE not in json.dumps(brief)


# -- with the query ------------------------------------------------------------------------------


def test_it_goes_to_the_trash_with_the_query_and_comes_back_with_it(s, orders):
    remember(s, orders, region=VALUE)
    ok(s.dispatch("artifacts.set_status", id=orders, status="archived"))
    other = save(s, sql=SQL)["id"]  # the name is free: another query's
    assert other != orders and given(s) == {}
    ok(s.dispatch("query.rename", name="orders", to="later"))
    ok(s.dispatch("artifacts.set_status", id=orders, status="active"))
    assert given(s) == {"region": VALUE} and given(s, "later") == {}


def test_forget_overwrites_it_in_the_file(s, orders):
    remember(s, orders, region=VALUE, day=OTHER)
    other = save(s, "other", SQL)["id"]
    remember(s, other, region="of-another-one")
    assert ok(s.dispatch("query.forget", name="orders")) == {"name": "orders", "forgotten": 2}
    assert given(s) == {} and given(s, "other") == {"region": "of-another-one"}
    assert holding(VALUE) == holding(OTHER) == []
    assert ok(s.dispatch("query.forget", name="orders"))["forgotten"] == 0


def test_it_is_gone_from_the_file_s_log_too_while_another_program_has_it_open(s, orders):
    """SQLite then keeps its log beside the file, with what was overwritten in it."""
    with closing(sqlite3.connect(catalog())) as con:
        con.execute("SELECT count(*) FROM binds").fetchall()
        remember(s, orders, region=VALUE)
        assert holding(VALUE)
        remember(s, orders, region=OTHER)
        assert holding(VALUE) == []
        ok(s.dispatch("query.forget", name="orders"))
        assert holding(OTHER) == []
        remember(s, orders, region=VALUE)
        save(s, sql=SQL, secret=["region"])
        assert holding(VALUE) == []


def test_forget_reaches_what_was_called_so_in_the_trash_too(s, orders):
    remember(s, orders, region=VALUE)
    ok(s.dispatch("artifacts.set_status", id=orders, status="archived"))
    save(s, sql=SQL)
    assert ok(s.dispatch("query.forget", name="orders"))["forgotten"] == 1
    assert holding(VALUE) == []
    last = save(s, "last", SQL)["id"]
    remember(s, last, region=OTHER)
    ok(s.dispatch("artifacts.set_status", id=last, status="archived"))  # and no active one
    assert ok(s.dispatch("query.forget", name="last")) == {"name": "last", "forgotten": 1}
    assert holding(OTHER) == []


def test_what_was_typed_for_a_query_that_is_gone_for_good_goes_with_a_repair(s, orders):
    other = save(s, "other", SQL)["id"]
    remember(s, orders, region=VALUE)
    remember(s, other, region=OTHER)
    ok(s.dispatch("artifacts.set_status", id=other, status="archived"))  # in the trash: it stays
    with closing(sqlite3.connect(catalog().with_name("artifacts.sqlite"))) as con, con:
        con.execute("DELETE FROM artifacts WHERE id = ?", (orders,))
    (found,) = s.dispatch("query.doctor").report["findings"]
    assert found["code"] == "VALUES_LEFT"
    assert VALUE not in str(found) and orders in found["what"]
    assert holding(VALUE) == ["query.sqlite"]
    assert s.dispatch("query.doctor", repair=True).ok
    assert holding(VALUE) == [] and holding(OTHER) == ["query.sqlite"]
    assert ok(s.dispatch("query.doctor"))["findings"] == []


def test_each_value_that_another_takes_the_place_of_is_gone_from_the_file(s, orders):
    for n in range(20):
        remember(s, orders, region=f"{VALUE}-{n:02}-")
    assert holding(f"{VALUE}-19-") == ["query.sqlite"]
    assert all(holding(f"{VALUE}-{n:02}-") == [] for n in range(19))


def test_forget_is_for_a_query_of_this_level(s, personal):
    save(personal)
    refused(s.dispatch("query.forget", name="personal:orders"), "PERSONAL_READ_ONLY")
    e = refused(s.dispatch("query.forget", name="nothing"), "QUERY_NOT_FOUND")
    assert "toft query list" in e.hint


# -- the catalog of before -----------------------------------------------------------------------


def as_it_was(path: Path) -> None:
    with closing(sqlite3.connect(path)) as con, con:
        binds_before(con)
        con.execute("PRAGMA user_version = 4")


def test_a_catalog_of_before_has_the_binds_of_each_query(s, orders):
    save(s, "keys", "SELECT :api_key, :day")
    as_it_was(catalog())
    told = remember(s, orders, region=VALUE)
    assert told["kept"] == ["region"] and given(s) == {"region": VALUE}
    assert ok(s.dispatch("query.show", name="keys"))["secret_binds"] == ["api_key"]
    with closing(sqlite3.connect(catalog())) as con:
        rows = con.execute("SELECT name, never_kept, value FROM binds ORDER BY name").fetchall()
    assert [row[:2] for row in rows] == [("api_key", 1), ("day", 0), ("day", 0), ("region", 0)]


def test_a_catalog_whose_search_index_was_broken_keeps_what_is_typed_all_the_same(s, orders):
    with closing(sqlite3.connect(catalog())) as con, con:
        con.execute("DROP TABLE query_words")
    as_it_was(catalog())
    assert remember(s, orders, region=VALUE)["kept"] == ["region"]
    assert given(s) == {"region": VALUE}


def test_no_hand_can_put_a_value_beside_a_secret_mark(s, orders):
    save(s, sql=SQL, secret=["region"])
    with closing(sqlite3.connect(catalog())) as con, pytest.raises(sqlite3.IntegrityError):
        con.execute("UPDATE binds SET value = '\"x\"' WHERE never_kept = 1")
