"""The light part: table names (`alias.table@N`), lake lookup and the module's config."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import FetchConfig
from toft_dataset.configs import DatasetConfig
from toft_dataset.refs import TableRef, find_lake, locate, parse_table, table_not_found

from .conftest import lake_folder, ok, orders, write


def refused(text: str) -> HandlerError:
    with pytest.raises(HandlerError) as e:
        parse_table(text)
    assert e.value.hint, e.value.code
    return e.value


def test_a_table_is_alias_dot_name_with_an_optional_version():
    assert parse_table("sales.orders") == TableRef("sales", "orders")
    assert parse_table("sales.orders@3") == TableRef("sales", "orders", 3)
    assert parse_table("sales.orders@0").version == 0
    assert parse_table("sales.orders@3").name == "sales.orders"  # the name never has @N
    assert parse_table("2026_q3.big-one").table == "big-one"
    assert parse_table("sales.orders@" + "0" * 5000 + "1").version == 1


def test_table_version_invalid():
    for text in ("sales.orders@abc", "sales.orders@", "sales.orders@-1", "sales.orders@1.5"):
        e = refused(text)
        assert (e.code, e.category) == ("TABLE_VERSION_INVALID", ErrorCategory.INVALID_INPUT)
        assert "sales.orders@3" in e.hint and "toft dataset history sales.orders" in e.hint


def test_a_version_must_fit_a_signed_64_bit_integer():
    for big in ("9223372036854775808", "99999999999999999999", "9" * 5000):
        e = refused(f"sales.orders@{big}")
        assert (e.code, e.category) == ("TABLE_VERSION_INVALID", ErrorCategory.INVALID_INPUT)
        assert "9223372036854775807" in e.message and big not in e.message


def test_a_name_without_a_lake_or_with_a_bad_table_is_refused():
    for text in ("sales", ".orders", "sales.", ""):
        e = refused(text)
        assert e.code == "INVALID_NAME" and "alias.table" in e.hint, text
    too_long = "sales." + "x" * 101
    for text in ("sales.Orders", "sales.a.b", "sales._x", "sales.a b", too_long):
        e = refused(text)
        assert e.code == "INVALID_NAME" and "a-z, 0-9" in e.hint, text
    for device in ("con", "nul", "com1", "lpt9", "aux"):  # a Windows device name
        e = refused(f"sales.{device}")
        assert e.code == "INVALID_NAME" and "Windows reserves" in e.hint, device


LAKES = [
    {"name": "work/sales", "kind": "lake", "alias": "sales"},
    {"name": "work/hr", "kind": "lake", "alias": "hr"},
]


def test_a_lake_is_found_by_its_alias_with_close_aliases_when_it_is_not():
    assert find_lake(LAKES, "hr")["name"] == "work/hr"
    with pytest.raises(HandlerError) as e:
        find_lake(LAKES, "sale")
    assert (e.value.code, e.value.category) == ("LAKE_NOT_FOUND", ErrorCategory.NOT_FOUND)
    assert "Did you mean `sales`?" in e.value.hint
    assert "toft storage list --kind lake" in e.value.hint
    with pytest.raises(HandlerError) as e:
        find_lake([], "sales")
    assert "toft storage create NAME --kind lake" in e.value.hint


def test_a_table_is_found_in_its_lakes_folder_by_storage_s_path(s):
    """`locate` asks storage where the lake is and gets the table's folder as a ScopedPath;
    `table_not_found` lists the lake's folders that hold a Delta log, the closest first."""
    found = locate(ask(s), parse_table("sales.order"))
    assert (found.scope, found.level, found.path.relative) == ("work/sales", "internal", "order")
    root = found.lake_root
    assert root.scope == "work/sales" and root.relative == ""
    empty = table_not_found(found)
    assert "no tables yet" in empty.hint and "dataset.write" in empty.hint
    for name in ("orders", "customers"):
        ok(write(s, f"sales.{name}", orders()))
    (lake_folder(s) / "notes").mkdir()  # a folder with no Delta log: no table
    e = table_not_found(found)
    assert (e.code, e.category) == ("TABLE_NOT_FOUND", ErrorCategory.NOT_FOUND)
    assert "Did you mean `sales.orders`?" in e.hint and "customers, orders" in e.hint


class SessionLocator:
    """A `refs.Locator` through the session's own reads, as a person's calls give them."""

    def __init__(self, s) -> None:
        self._s = s

    def __call__(self, operation: str, /, **params: Any) -> Mapping[str, Any]:
        return ok(self._s.dispatch(operation, **params)).report

    def path(self, scope: str, relative: str = "", *, write: bool = False) -> ScopedPath:
        return ok(self._s.dispatch("storage.path", scope=scope, relative=relative)).value


def ask(s) -> SessionLocator:
    return SessionLocator(s)


def test_the_config_caps_the_rows_per_written_batch():
    config = DatasetConfig()
    assert isinstance(config, FetchConfig) and config.write_batch_rows == 100_000
    assert DatasetConfig(write_batch_rows=5).write_batch_rows == 5
    with pytest.raises(HandlerError) as e:
        DatasetConfig(write_batch_rows=0)
    assert e.value.code == "INVALID_CONFIG" and "write_batch_rows" in e.value.hint
    # the fetch verbs', the write's and a check's sample size (test_quality.py) only
    names = {f.name for f in dataclasses.fields(DatasetConfig)}
    assert names - {f.name for f in dataclasses.fields(FetchConfig)} == {
        "write_batch_rows",
        "sample_rows",
    }


def test_the_lake_fixture_has_one_lake(s):
    (lake,) = ok(s.dispatch("storage.list", kind="lake")).report["scopes"]
    assert (lake["name"], lake["alias"]) == ("work/sales", "sales")


def test_a_lake_table_is_named_once_in_core():
    """`lake_table` is the plugin's artifact type, the field type a table name completes as,
    and a type `@last` fills: one constant, core's, which the light-main job has too."""
    from toft.artifacts import LAST
    from toft.dispatch.fetch import LAKE_TABLE
    from toft_dataset import MODULE

    assert MODULE.artifact_types == (LAKE_TABLE,) and LAKE_TABLE in MODULE.names
    assert LAKE_TABLE in LAST


@pytest.mark.parametrize("rows", [[], [{"alias": "sales"}]], ids=["no lake", "another"])
def test_a_lake_that_is_not_there_may_be_in_the_trash(rows):
    """A look at the lakes shows none of the trash: "make one" alone would send a person wrong."""
    with pytest.raises(HandlerError) as refused:
        find_lake(rows, "staff")
    assert refused.value.code == "LAKE_NOT_FOUND" and "yet" not in refused.value.hint
    assert "One in the trash comes back: toft storage trash-list" in refused.value.hint
