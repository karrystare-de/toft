"""`dataset.contracts`: which tables have a contract that looks at another one, so that who is about
to drop that one hears of it. The worst would be a contract that is left out."""

from __future__ import annotations

import shutil
from typing import Any

from toft.testing import folder_link, ok

from .conftest import dataset_catalog, lake_folder, orders, write


def contracts(s) -> dict[str, dict[str, Any]]:
    told = ok(s.read("dataset.contracts")).report["contracts"]
    return {one["table"]: one for one in told}


def look_at(s, to: str, of: str = "sales.orders", **more: Any) -> None:
    rule = {"type": "relationship", "column": "id", "to": to, "to_column": "id", **more}
    ok(s.dispatch("dataset.contract", table=of, rules=[rule]))


def other(table: str, there: bool = True, must: bool = True) -> dict[str, Any]:
    return {"table": table, "there": there, "must": must}


def test_a_contract_is_told_with_the_tables_it_looks_at(t):
    assert contracts(t) == {}
    ok(write(t, "sales.customers", orders(3)))
    ok(
        t.dispatch(
            "dataset.contract",
            table="sales.customers",
            rules=[{"type": "not_null", "column": "id"}],
        )
    )
    assert contracts(t) == {}  # it looks at no other
    look_at(t, "sales.customers")
    told = {"table": "sales.orders", "others": [other("sales.customers")], "readable": True}
    assert contracts(t) == {"sales.orders": told}
    look_at(t, "sales.customers", level="warn")
    assert contracts(t)["sales.orders"]["others"] == [other("sales.customers", must=False)]
    look_at(t, "sales.orders")  # its own table, as the write leaves it
    assert contracts(t)["sales.orders"]["others"] == [other("sales.orders")]
    shutil.rmtree(lake_folder(t) / "orders")
    assert contracts(t)["sales.orders"]["others"] == [other("sales.orders")]
    ok(write(t, "sales.orders", orders(2)))


def test_one_that_is_gone_is_told_as_gone_and_a_dropped_table_s_contract_not_at_all(t):
    ok(write(t, "sales.customers", orders(3)))
    look_at(t, "sales.customers")
    gone = ok(t.dispatch("dataset.drop", table="sales.customers")).report["trash_id"]
    assert contracts(t)["sales.orders"]["others"] == [other("sales.customers", there=False)]
    ok(t.dispatch("dataset.restore", trash_id=gone))
    assert contracts(t)["sales.orders"]["others"] == [other("sales.customers")]
    ok(t.dispatch("dataset.drop", table="sales.orders"))
    assert contracts(t) == {}


def test_a_lake_s_new_alias_is_in_the_names_and_the_contract_no_longer_finds_its_table(t):
    ok(write(t, "sales.customers", orders(3)))
    look_at(t, "sales.customers")
    ok(t.dispatch("storage.mark", scope="work/sales", alias="shop"))
    refused = write(t, "shop.orders", orders(1))
    assert [e.code for e in refused.errors] == ["LAKE_NOT_FOUND"]
    assert contracts(t)["shop.orders"]["others"] == [other("shop.customers", there=False)]
    ok(t.dispatch("storage.create", scope="work/other", kind="lake", alias="sales"))
    ok(write(t, "sales.customers", orders(3)))  # another lake's, of the name the contract has
    assert contracts(t)["shop.orders"]["others"] == [other("shop.customers", there=False)]


def test_a_contract_that_looks_at_its_own_table_no_longer_finds_it_by_the_old_alias(t):
    look_at(t, "sales.orders")
    assert contracts(t)["sales.orders"]["others"] == [other("sales.orders")]
    ok(write(t, "sales.orders", orders(1)))
    ok(t.dispatch("storage.mark", scope="work/sales", alias="shop"))
    assert [e.code for e in write(t, "shop.orders", orders(1)).errors] == ["LAKE_NOT_FOUND"]
    assert contracts(t)["shop.orders"]["others"] == [other("shop.orders", there=False)]


def test_a_lake_in_the_trash_takes_its_contracts_along_and_leaves_the_others(t):
    ok(t.dispatch("storage.create", scope="work/base", kind="lake", alias="base"))
    ok(write(t, "base.customers", orders(3)))
    look_at(t, "base.customers")
    ok(t.dispatch("storage.trash", scope="work/base"))
    assert contracts(t)["sales.orders"]["others"] == [other("base.customers", there=False)]
    ok(t.dispatch("storage.trash", scope="work/sales"))
    assert contracts(t) == {}


def test_its_own_table_is_not_another_lake_s_whose_name_it_has_now(t):
    ok(t.dispatch("storage.create", scope="work/base", kind="lake", alias="base"))
    ok(write(t, "base.orders", orders(3)))
    look_at(t, "base.orders")
    ok(t.dispatch("storage.trash", scope="work/base"))
    ok(t.dispatch("storage.mark", scope="work/sales", alias="base"))
    assert [e.code for e in write(t, "base.orders", orders(1)).errors] == ["LAKE_NOT_FOUND"]
    assert contracts(t)["base.orders"]["others"] == [other("base.orders", there=False)]


def test_a_contract_that_can_t_be_read_says_so(t):
    ok(write(t, "sales.customers", orders(3)))
    look_at(t, "sales.customers")
    with dataset_catalog() as cat:
        cat.execute("UPDATE entries SET rules_json = '{'")
    assert contracts(t) == {
        "sales.orders": {"table": "sales.orders", "others": [], "readable": False}
    }


def test_a_table_whose_folder_is_gone_is_gone(t):
    ok(write(t, "sales.customers", orders(3)))
    look_at(t, "sales.customers")
    shutil.rmtree(lake_folder(t) / "customers")
    assert contracts(t)["sales.orders"]["others"] == [other("sales.customers", there=False)]


def test_a_link_in_the_place_of_the_table_is_none(t, tmp_path):
    ok(write(t, "sales.customers", orders(3)))
    look_at(t, "sales.customers")
    folder = lake_folder(t) / "customers"
    shutil.move(folder, tmp_path / "elsewhere")
    folder_link(folder, tmp_path / "elsewhere")
    assert not write(t, "sales.orders", orders(1)).ok
    assert contracts(t)["sales.orders"]["others"] == [other("sales.customers", there=False)]
