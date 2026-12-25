"""What the params of a call name (`toft.dispatch.given_names`), and the same params as a level
calls its own things."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import pytest

from toft.core.params import Params, describe
from toft.dispatch.given_names import GivenName, kept_to, lookup_in, named_by, own_names


@dataclass(frozen=True, kw_only=True)
class Call(Params):
    query: str = field(metadata={"complete": "query"})
    table: str | None = field(default=None, metadata={"complete": "lake_table"})
    kits: tuple[str, ...] = field(default=(), metadata={"complete": "kit"})
    rev: int | None = field(default=None, metadata={"revision_of": "query"})
    sha256: str | None = field(default=None, metadata={"revision_of": "query"})
    body: Mapping[str, Any] | None = field(default=None, metadata={"lookups": True})
    text: str = "personal:x"


@dataclass(frozen=True, kw_only=True)
class Compare(Params):
    name: str = field(metadata={"complete": "query"})
    a: int = field(metadata={"revision_of": "name"})
    b: int | None = field(default=None, metadata={"revision_of": "name"})


def test_a_param_names_what_its_field_says():
    given = {
        "query": "orders", "table": "raw.orders", "kits": ["fixedwidth", "excel"],
        "body": {"day": "{{ lookup:day }}", "of": [{"at": "{{lookup:branch}}-{{day}}"}, 3]},
        "text": "{{lookup:none}}",
    }  # fmt: skip
    assert named_by(Call, given) == [
        GivenName("query", "orders"),
        GivenName("lake_table", "raw.orders"),
        GivenName("kit", "fixedwidth"),
        GivenName("kit", "excel"),
        GivenName("lookup", "day"),
        GivenName("lookup", "branch"),
    ]


def test_a_revision_goes_with_what_it_is_of():
    given = {"query": "orders", "rev": 2, "sha256": "ab", "table": "raw.orders@7"}
    assert named_by(Call, given) == [
        GivenName("query", "orders", "2"),
        GivenName("lake_table", "raw.orders", "7"),
    ]
    assert named_by(Compare, {"name": "orders", "a": 1, "b": 3}) == [
        GivenName("query", "orders", "1"),
        GivenName("query", "orders", "3"),
    ]


@pytest.mark.parametrize("value", [None, "", 7, True, {"a": "b"}, [None, 3, ""]])
def test_what_is_no_name_names_nothing(value):
    """The params of a preset, or a document's as somebody wrote it, may hold anything."""
    given = {"query": value, "table": value, "rev": value, "body": value, "gone": "orders"}
    assert named_by(Call, given) == []
    assert own_names(Call, given).keys() == given.keys() - {"rev"}


def test_what_a_call_keeps_to_is_told_even_with_no_name():
    """A preset has none that it asks for, or that is not recorded: a number is of it all the
    same."""
    given = {"query": "personal:orders", "rev": 2, "sha256": "ab", "table": "raw.orders@7"}
    assert kept_to(Call, given) == [
        GivenName("query", "personal:orders", "2"),
        GivenName("lake_table", "raw.orders", "7"),
    ]
    assert kept_to(Call, {"rev": 2, "table": "raw.orders"}) == [GivenName("query", "", "2")]
    assert kept_to(Compare, {"name": 7, "a": 1, "b": 3}) == [
        GivenName("query", "", "1"),
        GivenName("query", "", "3"),
    ]
    assert kept_to(Call, {"query": "orders", "rev": None, "sha256": "ab"}) == []


def test_as_a_level_s_own_no_name_is_personal_s_and_no_revision_is_there():
    given = {
        "query": "personal:orders", "rev": 2, "sha256": "ab", "table": "personal:raw.orders@7",
        "kits": ["personal:a", "b"], "text": "personal:x", "gone": "personal:y",
        "body": {"personal:a": ["{{ lookup: personal:day }}/{{lookup:personal:b}}", "{{a}}", 1]},
    }  # fmt: skip
    own = own_names(Call, given)
    assert own == {
        "query": "orders", "table": "raw.orders", "kits": ["a", "b"],
        "text": "personal:x", "gone": "personal:y",
        "body": {"personal:a": ["{{ lookup: day }}/{{lookup:b}}", "{{a}}", 1]},
    }  # fmt: skip
    assert given["rev"] == 2  # what was given is as it was
    assert own_names(Call, own) == own


@pytest.mark.parametrize(
    ("hole", "name"),
    [("lookup:day", "day"), (" lookup: day ", "day"), ("lookup", None), ("day", None)],
)
def test_a_hole_names_a_lookup_or_a_bind(hole, name):
    assert lookup_in(hole) == name


def test_a_field_says_so_to_who_describes_the_params():
    fields = {one.name: one for one in describe(Call)}
    assert fields["rev"].revision_of == "query" and fields["query"].revision_of is None
    assert fields["body"].lookups and not fields["text"].lookups
