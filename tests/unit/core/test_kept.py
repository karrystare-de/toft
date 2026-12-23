"""toft.core.kept: what run history kept of a call's params, read back. Each record here is what
`sanitize` really writes, through JSON as history stores it, so a new mark it makes is read here
too; a value it did not keep whole is never given back as if it had."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from toft.core.config import Config
from toft.core.kept import Why, read_back
from toft.core.params import Params, parse, sanitize, secret_values
from toft.core.redact import Scrubber
from toft.core.scoped_paths import Outside, OutsidePath


@dataclass(frozen=True, kw_only=True)
class Login(Config):
    user: str = "app"
    password: str | None = None


@dataclass(frozen=True, kw_only=True)
class Call(Params):
    name: str
    count: int | None = 5
    token: str | None = field(default=None, metadata={"secret": True})
    binds: Mapping[str, Any] = field(default_factory=dict)
    tags: tuple[str, ...] = field(default=(), metadata={"unrecorded": True})
    text: str | None = field(default=None, metadata={"unrecorded": True})
    settings: Mapping[str, Any] = field(default_factory=dict, metadata={"names_only": True})
    rules: tuple[Mapping[str, Any], ...] = field(default=(), metadata={"bound_keys": ("values",)})
    login: Login | dict[str, Any] | None = None
    sql: str | None = None
    file: OutsidePath | None = field(default=None, metadata={"outside": Outside()})
    files: tuple[OutsidePath, ...] = ()
    near: OutsidePath | None = field(default=None, metadata={"outside": Outside(scope_paths=True)})
    confirm: bool = False
    inner: str | None = field(default=None, metadata={"internal": True})


def record(cls: type[Params] = Call, **given: Any) -> dict[str, Any]:
    """What history holds of a call with these params."""
    params = parse(cls, {"name": "orders", **given}, caller="x")
    scrub = Scrubber(secret_values(params)).scrub
    return json.loads(json.dumps(sanitize(params, scrub=scrub), default=str))


def test_params_that_were_kept_whole_come_back_as_they_were():
    given = {"count": None, "sql": "select 1", "login": {"user": "me"}, "rules": [{"type": "x"}]}
    kept = read_back(Call, record(**given))
    assert not (kept.dropped or kept.gone or kept.inner or kept.added)
    assert parse(Call, kept.params) == parse(Call, {"name": "orders", **given})


ABSOLUTE = str(Path.cwd() / "orders.csv")


@pytest.mark.parametrize(
    ("given", "why"),
    [
        ({"token": "s3cret-token"}, Why.SECRET),
        ({"token": ""}, Why.SECRET),  # that it was empty is not said
        ({"binds": {"id": 7}}, Why.BOUND),
        ({"tags": ["a", "b"]}, Why.COUNTED),
        ({"text": "long"}, Why.COUNTED),
        ({"settings": {"host": "db1"}}, Why.NAMES),
        ({"rules": [{"type": "in", "values": [1, 2]}]}, Why.BOUND),
        ({"rules": [{"type": "in", "values": 1}]}, Why.BOUND),
        ({"login": {"user": "me", "password": "pw-1234"}}, Why.SECRET),
        ({"login": Login(password="pw-1234")}, Why.SECRET),
        ({"sql": "select * from t where password = 'x1y2z3'"}, Why.CHANGED),
        ({"sql": "copy from postgres://me:pw@db/erp"}, Why.CHANGED),
        ({"login": {"DB_PASSWORD=abcd": "x"}}, Why.CHANGED),  # a key too
        ({"file": "orders.csv"}, Why.FOLDER),
        ({"files": [ABSOLUTE, "in/orders.csv"]}, Why.FOLDER),
        ({"near": "in/orders.csv"}, Why.FOLDER),
    ],
)
def test_a_param_that_was_not_kept_whole_is_dropped_and_says_why(given, why):
    kept = read_back(Call, record(**given))
    (name,) = given
    assert {n: d.why for n, d in kept.dropped.items()} == {name: why}
    assert name not in kept.params and kept.params["name"] == "orders"


def test_a_bound_value_quoted_in_the_sql_changes_the_sql_too():
    kept = read_back(Call, record(sql="select * from t where id = 7", binds={"id": 7}))
    assert set(kept.dropped) == {"sql", "binds"}
    assert kept.dropped["sql"].kept == "select * from t where id = <redacted>"


@pytest.mark.parametrize(
    "given",
    [
        {"token": None, "binds": {}, "tags": (), "text": None, "settings": {}},
        {"text": ""},
        {"file": ABSOLUTE},
        {"file": "~/orders.csv"},
        {"near": "raw:in/orders.csv"},  # a path in a scope is taken from no folder
    ],
)
def test_nothing_and_what_says_nothing_are_no_dropped_values(given):
    kept = read_back(Call, record(**given))
    assert kept.dropped == {}
    # history hides the home a path is in as `~`, which every path param takes back
    again, first = parse(Call, kept.params), parse(Call, {"name": "orders", **given})
    if first.file is not None:
        again, first = (
            dataclasses.replace(c, file=OutsidePath(Path(c.file.given).expanduser()))
            for c in (again, first)
        )
    assert again == first


def test_a_record_of_an_older_toft_which_hid_that_nothing_was_given_drops_it():
    kept = read_back(Call, record() | {"token": "<redacted>", "binds": "<redacted>"})
    assert {n: d.why for n, d in kept.dropped.items()} == {
        "token": Why.SECRET,
        "binds": Why.BOUND,
    }


def test_a_confirmation_is_never_kept():
    assert "confirm" not in read_back(Call, record(confirm=True)).params


def test_only_an_operation_gave_an_internal_param():
    assert read_back(Call, record(inner="x")).inner == ("inner",)
    assert read_back(Call, record()).inner == ()


@dataclass(frozen=True, kw_only=True)
class Later(Params):
    """`Call` some versions later: `count` and `sql` are gone, `region` is needed, `mode` new."""

    name: str
    region: str
    mode: str = "fast"


def test_params_that_changed_since_are_told_apart():
    kept = read_back(Later, record(count=None, sql="select 1"))
    assert kept.gone == ("sql",)  # `count` was none: it said nothing that is lost now
    assert kept.dropped["region"].why is Why.NEW
    assert kept.added == ("mode",)
    assert kept.params == {"name": "orders"}


def test_a_record_that_was_too_long_is_no_record_of_the_params():
    assert read_back(Call, {"truncated": True, "bytes": 70000}) is None
